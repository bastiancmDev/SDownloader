#!/usr/bin/env python3
"""Depurar por qué algunos reproductores no exponen el stream."""
import sys, os, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'vendor'))
from playwright.sync_api import sync_playwright

UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')

URLS = [
    'https://streamtape.to/e/J9Pjd98oBauZQ2',
    'https://mxdrop.to/e/03z1g693ikev8m',
    'https://streamplay.to/embed-adt0989fyc8b.html',
]

JS_VIDEOS = "els => els.map(e => e.currentSrc || e.src || '(sin src)')"
JS_IFRAMES = "els => els.map(e => e.src)"

for url in URLS:
    print('=' * 70)
    print(url)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel='msedge', headless=True, args=['--mute-audio'])
        page = browser.new_context(user_agent=UA, viewport={'width': 1280, 'height': 720}).new_page()
        reqs = []
        page.on('request', lambda r: reqs.append(r.url))
        try:
            page.goto(url, timeout=30000, wait_until='domcontentloaded')
        except Exception as exc:
            print('  goto:', str(exc)[:70])
        page.wait_for_timeout(12000)
        print('  title  :', (page.title() or '')[:60])
        try:
            print('  videos :', page.eval_on_selector_all('video', JS_VIDEOS))
        except Exception as exc:
            print('  videos : err', exc)
        try:
            print('  iframes:', [u[:80] for u in page.eval_on_selector_all('iframe', JS_IFRAMES)][:4])
        except Exception:
            pass
        try:
            txt = page.evaluate('() => document.body.innerText').replace('\n', ' ')
            print('  texto  :', txt[:180])
        except Exception:
            pass
        media = [u[:95] for u in reqs if any(k in u for k in ('.m3u8', '.mp4', 'get_video', '/dl?'))]
        print('  media  :', media[:4] or '(ninguno)')
        browser.close()
