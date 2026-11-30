#!/usr/bin/env python3
"""
Gestor de descargas: resuelve el reproductor, descarga con yt-dlp y organiza
el archivo final para Jellyfin.

Las descargas corren en hilos; el estado se expone mediante `jobs`.
"""

import json
import os
import re
import subprocess
import threading
import time
import uuid
from pathlib import Path

try:
    from . import resolver as stream_resolver
    from . import quality
except ImportError:  # ejecutado como script suelto
    import resolver as stream_resolver
    import quality

HERE = Path(__file__).resolve().parent
BASE_DIR = HERE.parent

YTDLP_CANDIDATES = [
    Path(os.environ.get('YTDLP', '')) if os.environ.get('YTDLP') else None,
    Path(r'C:\Users\piixe\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\Scripts\yt-dlp.exe'),
    Path('yt-dlp'),
]

PROGRESS_RE = re.compile(
    r'^PROG\|(?P<down>[^|]*)\|(?P<total>[^|]*)\|(?P<speed>[^|]*)\|(?P<eta>[^|]*)')


def _find_ytdlp():
    for cand in YTDLP_CANDIDATES:
        if cand is None:
            continue
        if str(cand) == 'yt-dlp':
            return 'yt-dlp'
        if Path(cand).exists():
            return str(cand)
    return 'yt-dlp'


def sanitize(name):
    for ch in '<>:"/\\|?*':
        name = name.replace(ch, '_')
    return re.sub(r'\s+', ' ', name).strip().strip('.')


class DownloadManager:
    def __init__(self, config_path=None):
        self.config_path = Path(config_path) if config_path else BASE_DIR / 'config.json'
        self.config = self._load_config()
        self._reload_paths()
        self.jobs = {}
        self._lock = threading.Lock()
        self.ytdlp = _find_ytdlp()

    # ------------------------------------------------------------------ config
    def _load_config(self):
        try:
            with open(self.config_path, 'r', encoding='utf-8-sig') as fh:
                return json.load(fh)
        except Exception:
            return {
                'downloadPath': 'downloads',
                'organization': {'movies': 'Películas', 'series': 'Series',
                                 'includeYear': True, 'includeQuality': True},
                'ytDlpOptions': {},
            }

    def reload_config(self):
        self.config = self._load_config()
        self._reload_paths()

    def _reload_paths(self):
        raw = Path(self.config.get('downloadPath', 'downloads'))
        self.download_path = raw if raw.is_absolute() else (BASE_DIR / raw)
        org = self.config.get('organization', {})
        self.movies_dir = self.download_path / org.get('movies', 'Películas')
        self.series_dir = self.download_path / org.get('series', 'Series')
        self.movies_dir.mkdir(parents=True, exist_ok=True)
        self.series_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------- jobs
    def _new_job(self, title, year):
        job_id = uuid.uuid4().hex[:12]
        job = {
            'id': job_id,
            'title': title,
            'year': year,
            'status': 'en_cola',
            'percent': 0.0,
            'downloaded': 0,
            'total': 0,
            'speed': '',
            'eta': '',
            'file': None,
            'resolution': '',
            'error': None,
            'log': [],
            'created': time.time(),
            'finished': None,
        }
        with self._lock:
            self.jobs[job_id] = job
        return job

    def _log(self, job, line):
        line = line.strip()
        if not line:
            return
        job['log'].append(line)
        if len(job['log']) > 200:
            job['log'] = job['log'][-200:]

    def get_job(self, job_id):
        return self.jobs.get(job_id)

    def list_jobs(self):
        return sorted(self.jobs.values(), key=lambda j: j['created'], reverse=True)

    # ---------------------------------------------------------------- download
    def start(self, title, year, embed_urls, referer=None):
        """Lanza una descarga en segundo plano. Devuelve el job."""
        if isinstance(embed_urls, str):
            embed_urls = [embed_urls]
        job = self._new_job(title, year)
        thread = threading.Thread(
            target=self._run, args=(job, embed_urls, referer), daemon=True)
        thread.start()
        return job

    def _run(self, job, embed_urls, referer):
        try:
            job['status'] = 'resolviendo'
            self._log(job, 'Resolviendo reproductor…')
            found = stream_resolver.resolve_any(embed_urls, referer=referer)
            if not found or 'stream' not in found:
                err = (found or {}).get('error', 'no se pudo extraer el stream')
                job['status'] = 'error'
                job['error'] = f'No se encontró el vídeo: {err}'
                job['finished'] = time.time()
                return

            stream = found['stream']
            self._log(job, f"Stream: {stream[:110]}")
            job['status'] = 'descargando'
            job['percent'] = 0.0

            folder, base = self._names(job['title'], job['year'])
            target_dir = self.movies_dir / folder
            target_dir.mkdir(parents=True, exist_ok=True)

            cmd = self._build_cmd(stream, found, target_dir, base)
            self._log(job, 'Ejecutando: ' + ' '.join(cmd[:6]) + ' …')

            proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding='utf-8', errors='replace', bufsize=1,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))

            for line in proc.stdout:
                self._handle_line(job, line)
            proc.wait()

            if proc.returncode != 0:
                job['status'] = 'error'
                job['error'] = 'yt-dlp terminó con errores'
                tail = [l for l in job['log'][-12:] if 'ERROR' in l.upper()]
                if tail:
                    job['error'] = tail[-1][:300]
                job['finished'] = time.time()
                return

            final = self._finalize(target_dir, base)
            job['file'] = str(final) if final else str(target_dir)
            if final:
                job['resolution'] = quality.probe_file(final)
            job['status'] = 'completado'
            job['percent'] = 100.0
            job['finished'] = time.time()
            self._log(job, f"Listo: {job['file']}")
        except Exception as exc:  # noqa: BLE001
            job['status'] = 'error'
            job['error'] = str(exc)[:300]
            job['finished'] = time.time()

    def _build_cmd(self, stream, found, target_dir, base):
        opts = self.config.get('ytDlpOptions', {})
        frags = str(opts.get('concurrentFragments', 8))
        retries = str(opts.get('retries', 10))

        ffmpeg_dir = BASE_DIR / 'bin'
        has_ffmpeg = (ffmpeg_dir / 'ffmpeg.exe').exists()

        # Sin ffmpeg no se pueden unir pistas separadas: elegir un formato muxado.
        fmt = opts.get('format') or 'auto'
        if fmt in ('auto', 'best'):
            fmt = 'bv*+ba/b' if has_ffmpeg else 'b'

        cmd = [
            self.ytdlp,
            '--no-warnings',
            '--newline',
            '--no-playlist',
            '--retries', retries,
            '--fragment-retries', retries,
            '--concurrent-fragments', frags,
            '--progress-template',
            'PROG|%(progress.downloaded_bytes)s|%(progress.total_bytes_estimate)s|'
            '%(progress.speed)s|%(progress.eta)s',
            '-f', fmt,
            # Los fragmentos (.part-FragNNN) se escriben en la carpeta temporal
            # local y solo el archivo terminado llega a la biblioteca: así
            # OneDrive / Jellyfin no procesan miles de archivos intermedios.
            # El nombre de salida debe ser relativo para que yt-dlp use `-P`.
            '-P', f'home:{target_dir}',
            '-P', f'temp:{stream_resolver.YTDLP_TMP}',
            '-o', base + '.%(ext)s',
            '--user-agent', found.get('user_agent', ''),
        ]
        if has_ffmpeg:
            cmd += ['--ffmpeg-location', str(ffmpeg_dir)]
        referer = found.get('referer')
        if referer:
            cmd += ['--add-header', f'Referer: {referer}']
        cmd.append(stream)
        return cmd

    def _handle_line(self, job, line):
        line = line.rstrip('\n')
        m = PROGRESS_RE.match(line)
        if m:
            down = m.group('down')
            total = m.group('total')
            try:
                down_b = float(down) if down not in ('NA', 'None', '') else 0
            except ValueError:
                down_b = 0
            try:
                total_b = float(total) if total not in ('NA', 'None', '') else 0
            except ValueError:
                total_b = 0
            job['downloaded'] = int(down_b)
            job['total'] = int(total_b)
            if total_b > 0:
                job['percent'] = round(min(down_b / total_b * 100, 99.9), 1)
            job['speed'] = self._fmt_speed(m.group('speed'))
            job['eta'] = self._fmt_eta(m.group('eta'))
            return
        if 'Merger' in line or 'Merging formats' in line or 'Fixup' in line:
            job['status'] = 'uniendo'
            job['percent'] = 99.9
            job['eta'] = ''
            self._log(job, line)
            return
        if 'ERROR' in line.upper() or '[download] Destination' in line:
            self._log(job, line)

    @staticmethod
    def _fmt_speed(raw):
        try:
            val = float(raw)
        except (TypeError, ValueError):
            return ''
        if val <= 0:
            return ''
        for unit in ('B/s', 'KB/s', 'MB/s', 'GB/s'):
            if val < 1024:
                return f'{val:.1f} {unit}'
            val /= 1024
        return f'{val:.1f} TB/s'

    @staticmethod
    def _fmt_eta(raw):
        try:
            secs = int(float(raw))
        except (TypeError, ValueError):
            return ''
        if secs <= 0:
            return ''
        mins, secs = divmod(secs, 60)
        hours, mins = divmod(mins, 60)
        if hours:
            return f'{hours}h {mins:02d}m'
        return f'{mins}m {secs:02d}s'

    # Ruta máxima segura en Windows (260) dejando margen para los temporales
    # que crea yt-dlp al bajar fragmentos: ".mp4.part-Frag190.part".
    MAX_PATH = 252
    _TMP_SUFFIX = '.mp4.part-Frag9999.part'

    def _names(self, title, year):
        """Devuelve (carpeta, nombre_base) recortados para no romper MAX_PATH."""
        safe = sanitize(title)
        org = self.config.get('organization', {})
        suffix = f' ({year})' if (year and org.get('includeYear', True)) else ''

        def worst_len(candidate):
            folder = candidate + suffix
            full = self.movies_dir / folder / (folder + self._TMP_SUFFIX)
            return len(str(full))

        while worst_len(safe) > self.MAX_PATH and len(safe) > 22:
            safe = safe[:-1].rstrip(' .')

        # Preferir cortar en una palabra completa
        if worst_len(safe) < len(str(self.movies_dir / (sanitize(title) + suffix))):
            trimmed = safe.rsplit(' ', 1)[0]
            if len(trimmed) >= 22 and worst_len(trimmed) <= self.MAX_PATH:
                safe = trimmed

        # Evitar terminar en una palabra de enlace ("... cantores y")
        for stop in (' y', ' e', ' o', ' de', ' del', ' la', ' el', ' los', ' las',
                     ' que', ' con', ' para', ' en', ' al', ' un', ' una'):
            if safe.lower().endswith(stop) and len(safe) - len(stop) >= 22:
                safe = safe[:-len(stop)]
                break

        name = safe + suffix
        return name, name

    def _finalize(self, target_dir, base):
        """Renombra la salida de yt-dlp a un nombre limpio para Jellyfin."""
        target_dir = Path(target_dir)
        candidates = [p for p in target_dir.glob(base + '.*')
                      if p.suffix.lower() in ('.mp4', '.mkv', '.ts', '.webm')]
        if not candidates:
            candidates = [p for p in target_dir.iterdir()
                          if p.is_file() and p.suffix.lower() in ('.mp4', '.mkv', '.ts', '.webm')]
        if not candidates:
            return None
        main = max(candidates, key=lambda p: p.stat().st_size)
        final = target_dir / (base + main.suffix.lower())
        if main.name != final.name:
            try:
                if final.exists():
                    final.unlink()
                main.rename(final)
            except OSError:
                return main
        return final

    # --------------------------------------------------------------- library
    def library(self):
        items = []
        for folder in (self.movies_dir, self.series_dir):
            if not folder.exists():
                continue
            for video in sorted(folder.rglob('*')):
                if video.suffix.lower() not in ('.mp4', '.mkv', '.ts', '.webm', '.avi'):
                    continue
                st = video.stat()
                items.append({
                    'name': video.name,
                    'folder': video.parent.name,
                    'kind': folder.name,
                    'size_gb': round(st.st_size / (1024 ** 3), 2),
                    'modified': time.strftime('%Y-%m-%d %H:%M', time.localtime(st.st_mtime)),
                })
        items.sort(key=lambda i: i['modified'], reverse=True)
        total = sum(i['size_gb'] for i in items)
        return {
            'items': items[:100],
            'movies': sum(1 for i in items if i['kind'] == self.movies_dir.name),
            'series': sum(1 for i in items if i['kind'] == self.series_dir.name),
            'total_size_gb': round(total, 2),
            'download_path': str(self.download_path),
        }


if __name__ == '__main__':
    dm = DownloadManager()
    print('yt-dlp:', dm.ytdlp)
    print(json.dumps(dm.library(), ensure_ascii=False, indent=2))
