#!/usr/bin/env python3
"""
Sondeo de calidad: averigua qué resoluciones ofrece un stream y en qué
resolución quedó un archivo ya descargado.
"""

import json
import os
import re
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE_DIR = HERE.parent

YTDLP_CANDIDATES = [
    Path(os.environ.get('YTDLP', '')) if os.environ.get('YTDLP') else None,
    Path(r'C:\Users\piixe\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\Scripts\yt-dlp.exe'),
    BASE_DIR / 'bin' / 'yt-dlp.exe',
]


def _ytdlp():
    for cand in YTDLP_CANDIDATES:
        if cand and Path(cand).exists():
            return str(cand)
    return 'yt-dlp'


def _to_int(value):
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def _probe_once(stream, referer, user_agent, timeout):
    cmd = [_ytdlp(), '-J', '--no-warnings', '--no-playlist', '--skip-download']
    if user_agent:
        cmd += ['--user-agent', user_agent]
    if referer:
        cmd += ['--add-header', f'Referer: {referer}']
    cmd.append(stream)

    try:
        out = subprocess.run(cmd, capture_output=True, text=True,
                             encoding='utf-8', errors='replace', timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, 'tiempo agotado al sondear'
    except Exception as exc:  # noqa: BLE001
        return None, str(exc)[:160]

    if out.returncode != 0 or not out.stdout.strip():
        err = (out.stderr or '').strip().splitlines()
        return None, (err[-1] if err else 'yt-dlp no devolvió datos')[:160]

    try:
        return json.loads(out.stdout), None
    except json.JSONDecodeError:
        return None, 'respuesta no válida de yt-dlp'


def _master_url(stream):
    """Si es una playlist `index*.m3u8`, probar el master de la misma carpeta."""
    if 'index' not in stream or '.m3u8' not in stream:
        return None
    head, _, tail = stream.partition('?')
    base, _, _ = head.rpartition('/')
    if not base:
        return None
    candidate = f'{base}/master.m3u8'
    return candidate + (f'?{tail}' if tail else '')


def _ffmpeg_remote_height(url, referer=None, timeout=30):
    """Altura de un MP4 progresivo leída con ffmpeg (sin descargarlo entero)."""
    ffmpeg = BASE_DIR / 'bin' / 'ffmpeg.exe'
    exe = str(ffmpeg) if ffmpeg.exists() else 'ffmpeg'
    cmd = [exe, '-hide_banner']
    if referer:
        cmd += ['-headers', f'Referer: {referer}\r\n']
    cmd += ['-i', url, '-t', '1', '-f', 'null', '-']

    try:
        out = subprocess.run(cmd, capture_output=True, text=True,
                             encoding='utf-8', errors='replace', timeout=timeout)
    except Exception:  # noqa: BLE001
        return 0
    match = re.search(r'Video:.*?,\s*(\d{2,5})x(\d{2,5})', out.stderr or '')
    if not match:
        return 0
    return _to_int(match.group(2))


def _mp4_height(url, referer=None, timeout=25):
    """
    Lee ancho/alto del átomo `moov` de un MP4 por rangos HTTP.

    Necesario para hosts que sirven MP4 progresivo sin metadatos en la URL
    (StreamTape), donde ni yt-dlp ni ffmpeg informan la resolución.
    """
    try:
        import requests
    except ImportError:
        return 0

    headers = {'User-Agent': 'Mozilla/5.0', 'Range': 'bytes=0-1048575'}
    if referer:
        headers['Referer'] = referer

    def fetch(range_header):
        h = dict(headers)
        h['Range'] = range_header
        try:
            resp = requests.get(url, headers=h, timeout=timeout, verify=False)
        except Exception:  # noqa: BLE001
            return b''
        return resp.content or b''

    def find_tkhd_height(blob):
        idx = blob.find(b'tkhd')
        if idx < 0:
            return 0
        payload = idx + 4  # tras "tkhd"
        if payload + 84 > len(blob):
            return 0
        version = blob[payload]
        base = payload + 4 + (32 if version == 1 else 20)
        # base -> reserved(8) layer(2) alt(2) volume(2) reserved(2) matrix(36)
        offset = base + 8 + 2 + 2 + 2 + 2 + 36
        if offset + 8 > len(blob):
            return 0
        height = int.from_bytes(blob[offset + 4:offset + 8], 'big') >> 16
        return height if 100 < height < 5000 else 0

    head = fetch('bytes=0-1048575')
    height = find_tkhd_height(head)
    if height:
        return height

    # moov al final (sin faststart)
    tail = fetch('bytes=-2097152')
    return find_tkhd_height(tail)


def probe_stream(stream, referer=None, user_agent=None, timeout=60):
    """
    Devuelve las resoluciones disponibles de un stream HLS/DASH.

    Retorna {'best_height': 720, 'heights': [480, 720], 'size_gb': 2.8}
    o {'error': '...'} si no se pudo leer.
    """
    info, err = _probe_once(stream, referer, user_agent, timeout)
    heights, sizes = set(), []

    def collect(payload):
        found_h, found_s = set(), []
        for fmt in (payload.get('formats') or []):
            h = _to_int(fmt.get('height'))
            if h:
                found_h.add(h)
            size = _to_int(fmt.get('filesize') or fmt.get('filesize_approx'))
            if size and h:
                found_s.append((h, size))
        return found_h, found_s

    if info:
        heights, sizes = collect(info)

    # Algunas playlists `index` no traen la lista de calidades: probar el master
    if info and not heights:
        alternative = _master_url(stream)
        if alternative:
            info2, _ = _probe_once(alternative, referer, user_agent, timeout)
            if info2:
                alt_h, alt_s = collect(info2)
                if alt_h:
                    heights, sizes = alt_h, alt_s
                    info = info2

    if not info:
        return {'error': err or 'sin datos'}

    best = max(heights) if heights else _to_int(info.get('height'))

    # MP4 progresivo (StreamTape y similares): yt-dlp no informa la altura
    if not best and '.m3u8' not in stream:
        best = _mp4_height(stream, referer=referer)
        if best:
            heights.add(best)

    size_gb = 0.0
    if sizes:
        top = max((s for h, s in sizes if h == best), default=0)
        if top:
            audio = 150 * 1024 * 1024  # ~150 MB de audio habitual
            size_gb = round((top + audio) / (1024 ** 3), 2)

    if not best:
        return {'error': 'sin datos de resolución'}

    return {
        'best_height': best,
        'heights': sorted(heights, reverse=True),
        'size_gb': size_gb,
    }


def probe_file(path, timeout=30):
    """Resolución real de un archivo de vídeo, leída con ffmpeg."""
    ffmpeg = BASE_DIR / 'bin' / 'ffmpeg.exe'
    exe = str(ffmpeg) if ffmpeg.exists() else 'ffmpeg'
    try:
        out = subprocess.run([exe, '-hide_banner', '-i', str(path)],
                             capture_output=True, text=True,
                             encoding='utf-8', errors='replace', timeout=timeout)
    except Exception:  # noqa: BLE001
        return ''
    match = re.search(r'Video:.*?,\s*(\d{2,5})x(\d{2,5})', out.stderr or '')
    if not match:
        return ''
    return f'{match.group(1)}x{match.group(2)}'


def label(height):
    """Etiqueta legible: 720 -> '720p', 2160 -> '4K'."""
    if not height:
        return ''
    if height >= 2000:
        return '4K'
    if height >= 1400:
        return '1440p'
    return f'{height}p'


if __name__ == '__main__':
    import sys
    target = sys.argv[1]
    if target.startswith('http'):
        print(probe_stream(target))
    else:
        print(probe_file(target))
