#!/usr/bin/env python3
"""
Instala Playwright (y sus dependencias) dentro de `vendor/`.

No usa pip porque en algunos equipos el directorio temporal del sistema está
restringido; descarga los wheels desde PyPI y los descomprime directamente.
"""

import io
import json
import os
import sys
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
VENDOR = os.path.join(HERE, 'vendor')
os.makedirs(VENDOR, exist_ok=True)

PACKAGES = ['greenlet', 'pyee', 'playwright', 'typing-extensions']


def pypi_release(pkg):
    with urllib.request.urlopen(f'https://pypi.org/pypi/{pkg}/json', timeout=60) as fh:
        data = json.load(fh)
    version = data['info']['version']
    return version, data['releases'][version]


def pick_wheel(files):
    wheels = [f for f in files if f['filename'].endswith('.whl')]
    for tag in ('cp312', 'cp311', 'cp313'):
        for f in wheels:
            name = f['filename']
            if tag in name and ('win_amd64' in name or 'win32' in name):
                return f
    for f in wheels:
        if 'py3-none-any' in f['filename']:
            return f
    for f in wheels:
        if 'py3-none-win_amd64' in f['filename']:
            return f
    return wheels[0] if wheels else None


def install(pkg):
    try:
        version, files = pypi_release(pkg)
    except Exception as exc:  # noqa: BLE001
        print(f'  [aviso] {pkg}: no se pudo consultar PyPI ({exc})')
        return False

    wheel = pick_wheel(files)
    if not wheel:
        print(f'  [aviso] {pkg}: sin wheel compatible')
        return False

    print(f'  {pkg} {version}  ({wheel["size"] / 1e6:.1f} MB)')
    with urllib.request.urlopen(wheel['url'], timeout=300) as fh:
        blob = fh.read()
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        zf.extractall(VENDOR)
    return True


def main():
    print('Instalando Playwright en vendor/ ...')
    ok = 0
    for pkg in PACKAGES:
        if install(pkg):
            ok += 1

    # Verificación
    sys.path.insert(0, VENDOR)
    try:
        import playwright  # noqa: F401
        print(f'\nListo: {ok}/{len(PACKAGES)} paquetes instalados.')
        print('Playwright importa correctamente.')
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f'\n[ERROR] Playwright no importa: {exc}')
        return 1


if __name__ == '__main__':
    sys.exit(main())
