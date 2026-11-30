#!/usr/bin/env python3
"""Prueba: servidores frescos de una pelicula y su calidad."""
import sys
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'scripts'))

import sources
import resolver
import quality

query = sys.argv[1] if len(sys.argv) > 1 else 'mosquito'
movie_source = sys.argv[2] if len(sys.argv) > 2 else 'cinehdplus'

fn = sources.SEARCHERS[movie_source]
results = fn(query, limit=3)
if not results:
    print('sin resultados')
    raise SystemExit(1)
movie = results[0]
print('pelicula:', movie['title'], movie['year'])

servers = sources.get_servers(movie)
print('servidores:', len(servers))

for server in servers[:5]:
    start = time.time()
    got = resolver.resolve(server['url'], timeout=18, fast=True)
    if not got:
        print(f"  {server['name']:12s} {server['lang']:8s} -> sin stream ({time.time()-start:.0f}s)")
        continue
    info = quality.probe_stream(got['stream'], referer=got.get('referer'), user_agent=got.get('user_agent'))
    label = info.get('label') or quality.label(info.get('best_height')) or info.get('error')
    print(f"  {server['name']:12s} {server['lang']:8s} -> {label} ({time.time()-start:.0f}s)")
