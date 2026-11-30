#!/usr/bin/env python3
"""Comprueba en el navegador que los badges de calidad aparecen en la UI."""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'vendor'))
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch(channel='msedge', headless=True)
    page = browser.new_page(viewport={'width': 1400, 'height': 1000})
    page.goto('http://127.0.0.1:5000', timeout=30000)
    page.fill('#q', 'mosquito')
    page.click('#btn-search')
    page.wait_for_selector('.card-movie', timeout=90000)
    page.click('.card-movie')
    page.wait_for_selector('.server-item', timeout=90000)

    # Esperar a que se resuelvan los badges (máx 150 s)
    deadline = time.time() + 150
    while time.time() < deadline:
        states = page.eval_on_selector_all('.quality', 'els => els.map(e => e.innerText.trim())')
        if states and all(s not in ('', '…') for s in states):
            break
        page.wait_for_timeout(2000)

    rows = page.eval_on_selector_all(
        '.server-item',
        """els => els.map(e => {
            const name = e.querySelector('.fw-semibold').innerText.trim();
            const lang = e.querySelector('.lang-dot').innerText.trim();
            const q = e.querySelector('.quality').innerText.trim();
            return name + ' | ' + lang + ' | ' + q;
        })""")
    print('Badges en la interfaz:')
    for row in rows:
        print('   ', row)

    page.screenshot(path=os.path.join(os.path.dirname(HERE), 'docs', 'preview-quality.png'))
    browser.close()
