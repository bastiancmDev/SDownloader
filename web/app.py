#!/usr/bin/env python3
"""
Servidor web de Netflix Propio.

Busca películas en LaMovie, CineHDPlus y GNula, resuelve el reproductor
con un navegador headless y descarga el vídeo en la carpeta de Jellyfin.
"""

import json
import os
import sys
from pathlib import Path

from flask import Flask, jsonify, render_template, request

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR / 'scripts'))

import sources  # noqa: E402
from downloader import DownloadManager  # noqa: E402
import resolver  # noqa: E402

CONFIG_PATH = BASE_DIR / 'config.json'

app = Flask(__name__, template_folder='templates', static_folder='static')
manager = DownloadManager(CONFIG_PATH)


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/search')
def api_search():
    query = (request.args.get('q') or '').strip()
    source = (request.args.get('source') or 'all').strip().lower()
    if not query:
        return jsonify({'error': 'Consulta vacía'}), 400

    keys = None if source == 'all' else [source]
    try:
        results = sources.search_all(query, sources=keys)
    except Exception as exc:  # noqa: BLE001
        return jsonify({'error': str(exc), 'results': []}), 500

    return jsonify({'results': results})


@app.route('/api/servers', methods=['POST'])
def api_servers():
    data = request.get_json(silent=True) or {}
    result = data.get('result') or {}
    if not result.get('url'):
        return jsonify({'error': 'Falta la URL del resultado', 'servers': []}), 400

    try:
        servers = sources.get_servers(result)
    except Exception as exc:  # noqa: BLE001
        return jsonify({'error': str(exc), 'servers': []}), 500

    return jsonify({'servers': servers})


@app.route('/api/download', methods=['POST'])
def api_download():
    data = request.get_json(silent=True) or {}
    title = (data.get('title') or 'Sin título').strip()
    year = (data.get('year') or '').strip()
    urls = data.get('urls') or []
    referer = data.get('referer')

    if isinstance(urls, str):
        urls = [urls]
    urls = [u for u in urls if u]
    if not urls:
        return jsonify({'error': 'No hay servidores para descargar'}), 400

    job = manager.start(title, year, urls, referer=referer)
    return jsonify({'job': _job_public(job)})


@app.route('/api/jobs')
def api_jobs():
    return jsonify({'jobs': [_job_public(j) for j in manager.list_jobs()]})


@app.route('/api/job/<job_id>')
def api_job(job_id):
    job = manager.get_job(job_id)
    if not job:
        return jsonify({'error': 'Job no encontrado'}), 404
    return jsonify(_job_public(job))


@app.route('/api/library')
def api_library():
    return jsonify(manager.library())


@app.route('/api/config', methods=['GET'])
def api_config_get():
    with open(CONFIG_PATH, 'r', encoding='utf-8-sig') as fh:
        return jsonify(json.load(fh))


@app.route('/api/config', methods=['PUT'])
def api_config_put():
    data = request.get_json(silent=True) or {}
    with open(CONFIG_PATH, 'w', encoding='utf-8') as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
    manager.reload_config()
    return jsonify({'success': True})


def _job_public(job):
    return {
        'id': job['id'],
        'title': job['title'],
        'year': job['year'],
        'status': job['status'],
        'percent': job['percent'],
        'downloaded_mb': round(job['downloaded'] / (1024 ** 2), 1) if job['downloaded'] else 0,
        'total_mb': round(job['total'] / (1024 ** 2), 1) if job['total'] else 0,
        'speed': job['speed'],
        'eta': job['eta'],
        'file': job['file'],
        'error': job['error'],
        'log': job['log'][-6:],
    }


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    debug = os.environ.get('FLASK_DEBUG', 'false').lower() == 'true'

    print()
    print('  Netflix Propio')
    print(f'  http://localhost:{port}')
    print(f'  Descargas: {manager.download_path}')
    print()

    try:
        app.run(host='0.0.0.0', port=port, debug=debug, threaded=True)
    finally:
        resolver.shutdown()
