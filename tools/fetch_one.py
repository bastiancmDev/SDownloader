#!/usr/bin/env python3
"""Descarga una película concreta por título/año vía la API local."""
import sys
import time
import requests

B = 'http://127.0.0.1:5000'
title = sys.argv[1] if len(sys.argv) > 1 else 'avatar'
year = sys.argv[2] if len(sys.argv) > 2 else '2009'
source = sys.argv[3] if len(sys.argv) > 3 else 'lamovie'

data = requests.get(B + '/api/search', params={'q': title, 'source': source}, timeout=120).json()
items = [x for x in data.get('results', []) if (x.get('year') or '') == year]
if not items:
    print('no encontrado:', title, year)
    raise SystemExit(1)
movie = items[0]
print('pelicula:', movie['title'], movie['year'])

servers = requests.post(B + '/api/servers', json={'result': movie}, timeout=120).json().get('servers', [])
print('servidores:', len(servers))

job = requests.post(B + '/api/download', json={
    'title': movie['title'], 'year': movie['year'],
    'urls': [s['url'] for s in servers],
}, timeout=60).json()['job']
print('job', job['id'])

for _ in range(240):
    time.sleep(5)
    j = requests.get(B + '/api/job/' + job['id'], timeout=30).json()
    print(f"  {j['status']:12s} {j['percent']:5.1f}% {j['downloaded_mb']:8.1f}MB {j['speed']}")
    if j['status'] in ('completado', 'error'):
        print('FIN:', j['file'] or j['error'])
        break
