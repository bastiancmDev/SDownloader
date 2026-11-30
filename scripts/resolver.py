#!/usr/bin/env python3
"""
Resuelve URLs de reproductores embebidos (voe, vimeos, streamwish, vidara...)
a un stream directo (.m3u8 / .mp4) usando un navegador headless (Edge/Chromium).

Los sitios (LaMovie, CineHDPlus, GNula) usan reproductores con JavaScript
ofuscado, por lo que interceptar la petición HLS del navegador es el método
más fiable.
"""

import glob
import os
import shutil
import sys
import time
import threading
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)
VENDOR = os.path.join(BASE, 'vendor')
if os.path.isdir(VENDOR) and VENDOR not in sys.path:
    sys.path.insert(0, VENDOR)

import subprocess  # noqa: E402

# Temporales locales fuera del proyecto: si el proyecto está en OneDrive,
# sincronizar miles de archivos de perfil de Edge / fragmentos de yt-dlp
# ralentiza todo el equipo.
LOCAL_DIR = os.path.join(
    os.environ.get('LOCALAPPDATA') or os.path.join(BASE, '.tmp-local'), 'SDownloader')
YTDLP_TMP = os.path.join(LOCAL_DIR, 'yt-dlp')
_PROJECT_TMP = os.path.join(BASE, '.tmp')


def _node_can_write(folder):
    """
    El node.exe de Playwright a veces no puede escribir fuera del proyecto
    (antivirus / políticas de Windows), aunque Python sí. Se comprueba de verdad.
    """
    node = os.path.join(VENDOR, 'playwright', 'driver', 'node.exe')
    if not os.path.isfile(node):
        return True
    script = ("const fs=require('fs'),p=require('path');"
              "const d=fs.mkdtempSync(p.join(process.argv[1],'probe-'));fs.rmdirSync(d)")
    try:
        os.makedirs(folder, exist_ok=True)
        res = subprocess.run([node, '-e', script, folder], capture_output=True, timeout=15,
                             creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        return res.returncode == 0
    except Exception:  # noqa: BLE001
        return False


def _pick_tmp():
    local = os.path.join(LOCAL_DIR, 'tmp')
    if _node_can_write(local):
        return local
    print('[resolver] Playwright no puede escribir en', local, '-> usando', _PROJECT_TMP)
    return _PROJECT_TMP


_TMP = _pick_tmp()
os.makedirs(_TMP, exist_ok=True)
os.makedirs(YTDLP_TMP, exist_ok=True)

# Perfiles de navegador de ejecuciones anteriores: al arrancar no hay ninguno
# vivo, y se acumulaban por cientos (GB y miles de archivos).
for _dir in {_TMP, _PROJECT_TMP}:
    for _old in glob.glob(os.path.join(_dir, 'playwright*')):
        shutil.rmtree(_old, ignore_errors=True)

os.environ['TMP'] = _TMP
os.environ['TEMP'] = _TMP
os.environ['TMPDIR'] = _TMP

import tempfile  # noqa: E402

tempfile.tempdir = _TMP

UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')

# Dominios de anuncios / relleno que no son la pelicula
AD_HINTS = ('jugabet', 'preroll', 'amd-cdn-1.ffb7df5a', 'vast', 'doubleclick', 'googlesyndication')


class _Browser:
    """
    Un navegador por hilo (los objetos sync de Playwright no son thread-safe).

    Solo se usa desde los hilos fijos de `_POOL`, así que nunca hay más de
    `BROWSER_WORKERS` navegadores vivos, aunque Flask cree un hilo por petición.
    """

    _local = threading.local()

    @classmethod
    def get(cls):
        from playwright.sync_api import sync_playwright

        state = cls._local
        browser = getattr(state, 'browser', None)
        if browser is not None and browser.is_connected():
            return browser

        if getattr(state, 'pw', None) is None:
            state.pw = sync_playwright().start()

        errors = []
        for kwargs in (
            {'channel': 'msedge', 'headless': True},
            {'channel': 'chrome', 'headless': True},
            {'headless': True},
        ):
            try:
                state.browser = state.pw.chromium.launch(
                    args=['--mute-audio', '--autoplay-policy=no-user-gesture-required'],
                    **kwargs)
                return state.browser
            except Exception as exc:  # noqa: BLE001
                errors.append(f'{kwargs}: {exc}')

        raise RuntimeError('No se pudo iniciar el navegador: ' + ' | '.join(errors))

    @classmethod
    def close(cls):
        state = cls._local
        try:
            if getattr(state, 'browser', None) is not None:
                state.browser.close()
        except Exception:
            pass
        state.browser = None
        try:
            if getattr(state, 'pw', None) is not None:
                state.pw.stop()
        except Exception:
            pass
        state.pw = None


# Hilos fijos dueños de los navegadores: cada uno mantiene el suyo y lo reutiliza.
BROWSER_WORKERS = 2
_POOL = ThreadPoolExecutor(max_workers=BROWSER_WORKERS, thread_name_prefix='browser')
_pool_lock = threading.Lock()
_pool_closed = False


def _is_ad(url):
    low = url.lower()
    return any(h in low for h in AD_HINTS)


def _candidate_links(page):
    """URLs de servidores incrustadas en una página-listado."""
    try:
        raw = page.evaluate("""() => {
            const out = [];
            document.querySelectorAll('[data-src],[data-url],[data-file]').forEach(el => {
                const v = el.getAttribute('data-src') || el.getAttribute('data-url') || el.getAttribute('data-file');
                if (v && /^https?:/i.test(v)) out.push(v);
            });
            document.querySelectorAll('iframe[src]').forEach(el => {
                if (/^https?:/i.test(el.src)) out.push(el.src);
            });
            return out;
        }""")
    except Exception:
        return []
    seen, out = set(), []
    for u in raw or []:
        u = u.split('#')[0]
        if u in seen:
            continue
        seen.add(u)
        out.append(u)
    return out


PLAY_SELECTORS = (
    '.plyr__control--overlaid',
    '.jw-icon-display',
    '.vjs-big-play-button',
    '.play-btn',
    '[class*="play"]',
)


def _try_play(page):
    """Pulsa el botón de play real (no un anuncio) o, si no, el centro."""
    for selector in PLAY_SELECTORS:
        try:
            element = page.query_selector(selector)
            if element and element.is_visible():
                element.click(timeout=1500)
                return True
        except Exception:
            continue
    try:
        page.mouse.click(640, 360)
    except Exception:
        pass
    return False


def _unwrap(embed_url):
    """
    Convierte intermediarios conocidos en la URL del host real.

    CineHDPlus usa un "anonimizador" de 5 saltos que se puede seguir por HTTP,
    mucho más rápido y fiable que hacerlo con el navegador.
    """
    if 'api.cinehdplus.org/ir/player.php' in embed_url:
        try:
            import sources  # import local: evita ciclos al cargar módulos
            final = sources.cinehdplus_final_host(embed_url)
            if final:
                return final, 'https://cinehdplus.org/'
        except Exception as exc:  # noqa: BLE001
            print(f'[resolver] cadena cinehdplus: {exc}')
    return embed_url, None


def resolve(embed_url, timeout=45, referer=None, click=True, fast=False):
    """
    Abre `embed_url` y devuelve el primer stream de vídeo real.

    Si la página es en realidad una lista de servidores (fiuxy, cuevana…),
    navega al primero y sigue esperando.

    `fast=True` acorta los tiempos (para sondear calidad sin esperar de más).

    Retorna dict: {'stream': url, 'referer': ..., 'user_agent': ...} o None.
    """
    embed_url, pre_referer = _unwrap(embed_url)
    referer = referer or pre_referer

    # Algunos hosts exponen el MP4 en el HTML: sin navegador de por medio.
    try:
        import sources
        direct = sources.direct_stream(embed_url)
        if direct and not sources.verify_direct(direct, referer=referer or embed_url):
            direct = None
    except Exception:
        direct = None
    if direct:
        return {
            'stream': direct,
            'referer': referer or embed_url,
            'user_agent': UA,
            'title': '',
            'is_hls': '.m3u8' in direct,
        }

    with _pool_lock:
        if _pool_closed:
            raise RuntimeError('el resolvedor se está cerrando')
        future = _POOL.submit(_resolve_in_browser, embed_url, timeout, referer, click, fast)
    return future.result()


def _resolve_in_browser(embed_url, timeout, referer, click, fast):
    """Parte de `resolve` que usa el navegador. Corre siempre en un hilo de `_POOL`."""
    browser = _Browser.get()
    context = browser.new_context(
        user_agent=UA,
        viewport={'width': 1280, 'height': 720},
        extra_http_headers={'Referer': referer} if referer else None,
    )
    try:
        return _capture(context, embed_url, timeout, click, fast)
    finally:
        try:
            context.close()
        except Exception:
            pass


def _capture(context, embed_url, timeout, click, fast):
    page = context.new_page()
    hls, mp4 = [], []

    def on_request(req):
        url = req.url
        if '.m3u8' in url:
            if not _is_ad(url):
                hls.append(url)
        elif any(k in url for k in ('.mp4', 'get_video', '/dl?op=', 'videoplayback')):
            if not _is_ad(url):
                mp4.append(url)

    page.on('request', on_request)

    def wait_for_media(seconds):
        deadline = time.time() + seconds
        while time.time() < deadline and not hls and not mp4:
            page.wait_for_timeout(400)

    try:
        page.goto(embed_url, timeout=15000 if fast else 30000, wait_until='domcontentloaded')
    except Exception:
        pass  # algunos reproductores no terminan de cargar nunca

    if click:
        # Los reproductores requieren un gesto para arrancar el vídeo.
        for _ in range(1 if fast else 3):
            _try_play(page)
            page.wait_for_timeout(1200 if fast else 1500)

    wait_for_media(timeout)

    # Página-listado: entrar al primer servidor y seguir esperando.
    if not hls and not mp4:
        for candidate in _candidate_links(page)[:1 if fast else 3]:
            if candidate.rstrip('/') == embed_url.rstrip('/'):
                continue
            try:
                page.goto(candidate, timeout=15000 if fast else 20000, wait_until='domcontentloaded')
            except Exception:
                continue
            for _ in range(1 if fast else 2):
                _try_play(page)
                page.wait_for_timeout(1000)
            wait_for_media(8 if fast else 20)
            if hls or mp4:
                break

    page_referer = page.url or embed_url
    page_title = ''

    # Último recurso: leer el src real del <video> ya montado
    if not hls and not mp4:
        try:
            srcs = page.evaluate("""() => {
                const out = [];
                document.querySelectorAll('video, source').forEach(v => {
                    const s = v.currentSrc || v.src;
                    if (s && /^https?:/i.test(s)) out.push(s);
                });
                return out;
            }""")
            for src in (srcs or []):
                if not _is_ad(src):
                    mp4.append(src)
        except Exception:
            pass

    try:
        page_title = page.title() or ''
    except Exception:
        pass

    stream = (hls or mp4 or [None])[0]
    if not stream:
        return None
    return {
        'stream': stream,
        'referer': page_referer,
        'user_agent': UA,
        'title': page_title,
        'is_hls': bool(hls),
    }


def resolve_any(embed_urls, timeout=45, referer=None):
    """Prueba varias URLs de servidor hasta que una resuelva."""
    errors = []
    for url in embed_urls:
        try:
            got = resolve(url, timeout=timeout, referer=referer)
            if got:
                got['embed'] = url
                return got
            errors.append(f'{url}: sin stream')
        except Exception as exc:  # noqa: BLE001
            errors.append(f'{url}: {exc}')
    return {'error': '; '.join(errors[:4])} if errors else None


def shutdown():
    """Cierra el navegador de cada hilo del pool y el propio pool."""
    global _pool_closed
    with _pool_lock:
        if _pool_closed:
            return
        _pool_closed = True

    # Una tarea por hilo: la barrera obliga a que cada una caiga en un hilo distinto.
    barrier = threading.Barrier(BROWSER_WORKERS)

    def close_here():
        try:
            barrier.wait(timeout=10)
        except threading.BrokenBarrierError:
            pass
        _Browser.close()

    futures = [_POOL.submit(close_here) for _ in range(BROWSER_WORKERS)]
    for fut in futures:
        try:
            fut.result(timeout=30)
        except Exception:
            pass
    _POOL.shutdown(wait=False, cancel_futures=True)


if __name__ == '__main__':
    target = sys.argv[1] if len(sys.argv) > 1 else 'https://voe.sx/e/uqestws0mao0'
    print('Resolviendo', target)
    print(resolve(target))
