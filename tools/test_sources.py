#!/usr/bin/env python3
"""Prueba de fuentes: busqueda + servidores.  Uso: python tools/test_sources.py [titulo]"""
import sys, os
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'scripts'))
import sources

QUERY = sys.argv[1] if len(sys.argv) > 1 else 'avatar'

for key in ('lamovie', 'cinehdplus', 'gnula'):
    print("=" * 70)
    fn = sources.SEARCHERS[key]
    res = fn(QUERY, limit=5)
    print(f"{key}: {len(res)} resultados")
    for r in res[:3]:
        print("   ", r['title'], '|', r['year'], '|', r['poster'] and 'poster' or 'sin poster', '|', r['url'][:70])
    if res:
        srv = sources.get_servers(res[0])
        print(f"   servidores de '{res[0]['title']}': {len(srv)}")
        for s in srv[:6]:
            print("      -", s['name'], '|', s['lang'], '|', s['url'][:80])
