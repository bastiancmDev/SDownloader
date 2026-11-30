#!/usr/bin/env python3
"""
Búsqueda y obtención de servidores de las tres fuentes:
LaMovie, CineHDPlus y GNula.

Cada resultado se normaliza a:
    {id, title, year, poster, source, url, kind}
donde `url` es la página/embed del que se obtienen los servidores.
"""

import re
import html
import base64
import codecs
from urllib.parse import urljoin

import requests

UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')

SESSION = requests.Session()
SESSION.headers.update({'User-Agent': UA})

# Prefijo del "anonimizador" de CineHDPlus: player.php -> goto -> rd -> go_ddh
# -> redir_ddh -> (base64 + rot13) host final.
IR_BASE = 'https://api.cinehdplus.org/ir/'

CINEHDPLUS = 'https://cinehdplus.org'
GNULA = 'https://ver.gnula.one'
VIDEOAPI = 'https://videoapi.la'


def _get(url, **kwargs):
    kwargs.setdefault('timeout', 25)
    return SESSION.get(url, **kwargs)


def _clean(text):
    text = re.sub(r'<[^>]+>', ' ', text or '')
    text = html.unescape(text)
    return re.sub(r'\s+', ' ', text).strip()


def _slug_title(url):
    """Título aproximado a partir del slug de una URL."""
    slug = url.rstrip('/').rsplit('/', 1)[-1]
    slug = re.sub(r'\.html?$', '', slug)
    return slug.replace('-', ' ').title()


# --------------------------------------------------------------------------
# LaMovie (API pública de videoapi.la; embed por TMDB)
# --------------------------------------------------------------------------
def search_lamovie(query, limit=20):
    try:
        r = _get(f'{VIDEOAPI}/api/v1/public/catalog', params={'q': query, 'per_page': limit})
        data = r.json()
    except Exception as exc:  # noqa: BLE001
        print(f'[lamovie] error: {exc}')
        return []

    out = []
    for item in data.get('items', [])[:limit]:
        embed = item.get('embed_url')
        if not embed:
            continue
        out.append({
            'id': f"lamovie-{item.get('tmdb') or item.get('title')}",
            'title': item.get('title') or 'Sin título',
            'year': str(item.get('year') or ''),
            'poster': item.get('poster_url'),
            'source': 'LaMovie',
            'url': embed,
            'kind': 'embed',
        })
    return out


def servers_lamovie(url, result=None):
    """LaMovie entrega un único embed que ya apunta al reproductor."""
    return [{'name': 'LaMovie', 'lang': 'Latino', 'url': url, 'kind': 'embed'}]


# --------------------------------------------------------------------------
# CineHDPlus (WordPress; 8 servidores con data-domain / data-lang)
# --------------------------------------------------------------------------
def search_cinehdplus(query, limit=20):
    try:
        r = _get(f'{CINEHDPLUS}/', params={'s': query})
    except Exception as exc:  # noqa: BLE001
        print(f'[cinehdplus] error: {exc}')
        return []

    text = r.text
    # Cada tarjeta: <a href=".../pelicula-ID/slug/" ... aria-label="Título">
    cards = re.findall(
        r'href="(' + re.escape(CINEHDPLUS) + r'/pelicula-\d+/[^"]+)"[^>]*aria-label="([^"]*)"',
        text)

    out, seen = [], set()
    for href, label in cards:
        if href in seen:
            continue
        seen.add(href)

        window = text[text.find(href): text.find(href) + 4000]

        poster = None
        pm = re.search(r'src="(' + re.escape(CINEHDPLUS) + r'/wp-json/rm/v1/img/\?src=[^"&]+)', window)
        if pm:
            poster = html.unescape(pm.group(1))
        else:
            pm = re.search(r'src="(https://image\.tmdb\.org[^"]+)"', window)
            if pm:
                poster = pm.group(1)

        year = ''
        for ypat in (r'\((\d{4})\)', r'>\s*(\d{4})\s*<'):
            ym = re.search(ypat, window)
            if ym and 1900 <= int(ym.group(1)) <= 2100:
                year = ym.group(1)
                break

        title = html.unescape(label).strip() or _slug_title(href)
        out.append({
            'id': f'cinehdplus-{href.rstrip("/").rsplit("/", 2)[-2]}',
            'title': title[:120],
            'year': year,
            'poster': poster,
            'source': 'CineHDPlus',
            'url': href,
            'kind': 'page',
        })
        if len(out) >= limit:
            break
    return out


def servers_cinehdplus(url, result=None):
    try:
        r = _get(url)
    except Exception as exc:  # noqa: BLE001
        print(f'[cinehdplus] servidores error: {exc}')
        return []

    text = r.text
    found, seen = [], set()
    for m in re.finditer(r'<button[^>]*>', text):
        tag = m.group(0)
        u = re.search(r'data-url="([^"]+)"', tag)
        dom = re.search(r'data-domain="([^"]*)"', tag)
        lang = re.search(r'data-lang="([^"]*)"', tag)
        kind = re.search(r'data-type="([^"]*)"', tag)
        if not u or not dom:
            continue
        if kind and kind.group(1) == 'trailer':
            continue
        embed = u.group(1)
        if embed.startswith('//'):
            embed = 'https:' + embed
        if embed in seen:
            continue
        seen.add(embed)
        lang_txt = lang.group(1) if lang else ''
        if 'latino' in lang_txt.lower():
            lang_label = 'Latino'
            priority = 0
        elif 'españa' in lang_txt.lower() or 'espana' in lang_txt.lower():
            lang_label = 'España'
            priority = 1
        else:
            lang_label = lang_txt or 'Latino'
            priority = 2
        found.append({
            'name': dom.group(1).title(),
            'lang': lang_label,
            'url': embed,
            'kind': 'embed',
            '_priority': priority,
        })

    for s in found:
        s.pop('_priority', None)
    return _rank_servers(found)


# --------------------------------------------------------------------------
# GNula (API de sugerencias + servidores trembed)
# --------------------------------------------------------------------------
def search_gnula(query, limit=20):
    try:
        r = _get(f'{GNULA}/wp-json/gnula/v1/suggest', params={'q': query})
        data = r.json()
    except Exception as exc:  # noqa: BLE001
        print(f'[gnula] error: {exc}')
        return []

    out = []
    for item in data[:limit]:
        url = item.get('url')
        if not url:
            continue
        thumb = item.get('thumb') or ''
        if thumb.startswith('//'):
            thumb = 'https:' + thumb
        out.append({
            'id': f"gnula-{item.get('id')}",
            'title': item.get('title') or _slug_title(url),
            'year': str(item.get('year') or ''),
            'poster': thumb or None,
            'source': 'GNula',
            'url': url,
            'kind': 'page',
        })
    return out


# Players (players que suelen resolver sin problemas, en orden de preferencia)
GOOD_HOSTS = ('voe', 'vidara', 'uqload', 'vimeos', 'dood', 'streamtape',
              'mxdrop', 'waaw', 'netu', 'streamplay')


def _rank_servers(servers):
    """Latino primero y, dentro de cada idioma, los hosts más fiables."""
    def key(server):
        host = (server.get('host') or server.get('url') or '').lower()
        lang_rank = 0 if server.get('lang') == 'Latino' else 1
        host_rank = next((i for i, good in enumerate(GOOD_HOSTS) if good in host),
                         len(GOOD_HOSTS))
        return (lang_rank, host_rank)

    servers.sort(key=key)
    uniq, seen = [], set()
    for s in servers:
        if s['url'] in seen:
            continue
        seen.add(s['url'])
        uniq.append(s)
    return uniq


# Players que en realidad son una lista de servidores (no reproducen nada).
LIST_PLAYERS = ('fiuxy', 'cuevana.ac/play', 'player.cuevana', 'links.')


def _expand_list_player(url, lang='Latino'):
    """Desdobla un player-listado en los servidores reales que contiene."""
    try:
        page = _get(url).text
    except Exception as exc:  # noqa: BLE001
        print(f'[expand] {url}: {exc}')
        return []

    found, seen = [], set()
    candidates = re.findall(r'data-src="([^"]+)"', page) + \
                 re.findall(r'<iframe[^>]+src="([^"]+)"', page, re.I)
    for raw in candidates:
        embed = html.unescape(raw)
        if not embed.startswith('http'):
            continue
        embed_lang = lang
        if 'lang=SUB' in embed.upper():
            embed_lang = 'Subtitulado'
        elif 'lang=LAT' in embed.upper():
            embed_lang = 'Latino'
        clean = embed.split('#')[0]
        if clean in seen or clean.rstrip('/') == url.rstrip('/'):
            continue
        seen.add(clean)
        host = re.sub(r'^https?://', '', clean).split('/')[0]
        found.append({
            'name': host.split('.')[0].title(),
            'host': host,
            'lang': embed_lang,
            'url': clean,
            'kind': 'embed',
        })
    return found


def cinehdplus_final_host(player_url, timeout=20):
    """
    Sigue el anonimizador de CineHDPlus hasta el host real (voe, mxdrop…).

    Cadena: player.php -> goto.php -> rd.php -> go_ddh.php -> redir_ddh.php
    El último paso devuelve un `vid` en base64 que, tras ROT13, es la URL final.
    """
    try:
        r = _get(player_url, timeout=timeout)
        m = re.search(r'href="(goto\.php\?h=[^"]+)"', r.text)
        if not m:
            return None
        r = _get(urljoin(IR_BASE, m.group(1)), timeout=timeout)
        m = re.search(r'name="url"\s+value="([^"]+)"', r.text)
        if not m:
            return None

        p = SESSION.post(f'{IR_BASE}rd.php', data={'url': m.group(1)},
                         timeout=timeout, allow_redirects=False)
        location = p.headers.get('Location')
        if not location:
            return None

        r = _get(urljoin(f'{IR_BASE}rd.php', location), timeout=timeout)
        m_url = re.search(r'name="url"\s+value="([^"]+)"', r.text)
        if not m_url:
            ifr = re.search(r'<iframe[^>]+src="([^"]+)"', r.text, re.I)
            return html.unescape(ifr.group(1)) if ifr else None
        m_dl = re.search(r'name="dl"\s+value="([^"]*)"', r.text)

        p = SESSION.post(f'{IR_BASE}redir_ddh.php',
                         data={'url': m_url.group(1), 'dl': m_dl.group(1) if m_dl else '0'},
                         timeout=timeout, allow_redirects=False)

        m = re.search(r'id="vid"\s+name="vid"\s+value="([^"]+)"', p.text)
        if m:
            raw = base64.b64decode(m.group(1)).decode('utf-8', 'ignore')
            return codecs.decode(raw, 'rot13')

        ifr = re.search(r'<iframe[^>]+src="([^"]+)"', p.text, re.I)
        if ifr:
            return html.unescape(ifr.group(1))
        return None
    except Exception as exc:  # noqa: BLE001
        print(f'[cinehdplus] cadena fallida: {exc}')
        return None


def direct_stream(embed_url, timeout=20):
    """
    Algunos hosts publican el MP4 directo en el HTML (StreamTape).

    Evita abrir el navegador: más rápido y sin depender del anuncio previo.
    """
    if re.search(r'\.(mp4|m3u8)(\?|$)', embed_url, re.I):
        return embed_url

    try:
        page = _get(embed_url, timeout=timeout).text
    except Exception as exc:  # noqa: BLE001
        print(f'[direct] {exc}')
        return None

    if 'streamtape' in embed_url.lower():
        # El enlace viene partido en el HTML (/streamtape.to/get_video?...)
        match = re.search(r'/streamtape\.[a-z]+/get_video\?[^"\'<>\s]+', page)
        if match:
            return 'https://' + html.unescape(match.group(0)).lstrip('/')

    return None


def verify_direct(url, referer=None, timeout=20):
    """Comprueba que un enlace directo sirve vídeo de verdad (y no un error)."""
    headers = {'Range': 'bytes=0-1023'}
    if referer:
        headers['Referer'] = referer
    try:
        r = SESSION.get(url, headers=headers, timeout=timeout)
    except Exception:  # noqa: BLE001
        return False
    ctype = (r.headers.get('Content-Type') or '').lower()
    return r.status_code in (200, 206) and ('video' in ctype or 'octet-stream' in ctype)


def servers_gnula(url, result=None):
    try:
        page = _get(url).text
    except Exception as exc:  # noqa: BLE001
        print(f'[gnula] servidores error: {exc}')
        return []

    m = re.search(r'gn-frame-(\d+)', page) or re.search(r'trid=(\d+)', page)
    if not m:
        return []
    trid = m.group(1)

    servers, seen = [], set()
    for idx in range(8):
        try:
            r = _get(GNULA + '/', params={'trembed': idx, 'trid': trid, 'trtype': 1})
        except Exception:
            continue
        ifr = re.search(r'<iframe[^>]+src="([^"]+)"', r.text, re.I)
        if not ifr:
            continue
        embed = html.unescape(ifr.group(1))
        lang = 'Latino'
        if 'lang=SUB' in embed.upper():
            lang = 'Subtitulado'
        embed_clean = embed.split('#')[0]
        if embed_clean in seen:
            continue
        seen.add(embed_clean)

        # Algunos "servidores" son en realidad un listado de otros servidores.
        if any(marker in embed_clean.lower() for marker in LIST_PLAYERS):
            expanded = _expand_list_player(embed_clean, lang)
            if expanded:
                servers.extend(expanded)
                continue

        host = re.sub(r'^https?://', '', embed_clean).split('/')[0]
        servers.append({
            'name': host.split('.')[0].title(),
            'host': host,
            'lang': lang,
            'url': embed_clean,
            'kind': 'embed',
        })

    # Latino primero, y sin duplicados
    return _rank_servers(servers)


# --------------------------------------------------------------------------
# Fachada
# --------------------------------------------------------------------------
SEARCHERS = {
    'lamovie': search_lamovie,
    'cinehdplus': search_cinehdplus,
    'gnula': search_gnula,
}

SERVER_GETTERS = {
    'LaMovie': servers_lamovie,
    'CineHDPlus': servers_cinehdplus,
    'GNula': servers_gnula,
}


def search_all(query, sources=None, limit_per_source=10):
    sources = sources or ['lamovie', 'cinehdplus', 'gnula']
    results = []
    for key in sources:
        fn = SEARCHERS.get(key)
        if not fn:
            continue
        try:
            found = fn(query, limit=limit_per_source)
        except Exception as exc:  # noqa: BLE001
            print(f'[{key}] excepción: {exc}')
            found = []
        print(f'[{key}] {len(found)} resultados para {query!r}')
        results.extend(found)
    return results


def get_servers(result):
    fn = SERVER_GETTERS.get(result.get('source'))
    if not fn:
        return []
    try:
        return fn(result.get('url'), result)
    except Exception as exc:  # noqa: BLE001
        print(f"[servers] {exc}")
        return []


if __name__ == '__main__':
    import json
    import sys

    q = sys.argv[1] if len(sys.argv) > 1 else 'avatar'
    for res in search_all(q):
        print(json.dumps(res, ensure_ascii=False))
