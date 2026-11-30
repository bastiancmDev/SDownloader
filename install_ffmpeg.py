#!/usr/bin/env python3
"""Descarga ffmpeg desde el wheel de imageio-ffmpeg (mucho más pequeño)."""
import io
import json
import os
import shutil
import sys
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
BIN = os.path.join(HERE, 'bin')
os.makedirs(BIN, exist_ok=True)

with urllib.request.urlopen('https://pypi.org/pypi/imageio-ffmpeg/json', timeout=60) as r:
    data = json.load(r)

version = data['info']['version']
files = data['releases'][version]
wheel = None
for f in files:
    if f['filename'].endswith('.whl') and 'win_amd64' in f['filename']:
        wheel = f
for f in files:
    if wheel:
        break
    if f['filename'].endswith('.whl'):
        wheel = f

print('wheel:', wheel['filename'], f"{wheel['size']/1e6:.1f} MB")
with urllib.request.urlopen(wheel['url'], timeout=300) as r:
    blob = r.read()

found = []
with zipfile.ZipFile(io.BytesIO(blob)) as z:
    for name in z.namelist():
        base = os.path.basename(name).lower()
        if base in ('ffmpeg.exe', 'ffmpeg-win64-v4.2.2.exe', 'ffmpeg-win64.exe') or (base.startswith('ffmpeg') and base.endswith('.exe')):
            found.append(name)

print('binarios encontrados:', found)
if not found:
    print('contenido:', [n for n in zipfile.ZipFile(io.BytesIO(blob)).namelist()][:20])
    sys.exit(1)

with zipfile.ZipFile(io.BytesIO(blob)) as z:
    src = found[0]
    target = os.path.join(BIN, 'ffmpeg.exe')
    with z.open(src) as fin, open(target, 'wb') as fout:
        shutil.copyfileobj(fin, fout)

size = os.path.getsize(target)
print(f'instalado: {target} ({size/1e6:.1f} MB)')
