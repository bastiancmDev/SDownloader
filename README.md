# SDownloader

Descarga películas **en latino** desde LaMovie, CineHDPlus y GNula, y las deja
ordenadas en carpetas que Jellyfin detecta automáticamente. Incluye una interfaz
web local para buscar, elegir servidor y ver el progreso en vivo.

![Interfaz de SDownloader](docs/preview.png)

## El problema que resuelve

Esas tres webs no sirven el vídeo directamente: lo esconden en reproductores de
terceros (voe, vimeos, streamwish, vidara, uqload…) con JavaScript ofuscado y
dominios que rotan cada pocas semanas. `yt-dlp` no entiende esas páginas, así que
pasarle la URL de la película termina siempre en `Unsupported URL`.

SDownloader abre el reproductor en un **navegador headless**, intercepta la
petición real del vídeo (`.m3u8` / `.mp4`) y descarga *ese* stream con `yt-dlp`.
Al usar un navegador de verdad, los cambios de dominio y la ofuscación dejan de
importar.

## Cómo funciona

```
 Búsqueda  ──►  LaMovie (API videoapi.la)
                CineHDPlus (WordPress + data-domain/data-lang)
                GNula (API de sugerencias + trembed)
                        │
                        ▼
 Servidores  ──►  lista con etiqueta Latino / España
                        │
                        ▼
 Resolución  ──►  Edge headless abre el player → captura el .m3u8
                        │
                        ▼
 Descarga    ──►  yt-dlp + ffmpeg (une audio y vídeo si vienen separados)
                        │
                        ▼
 Jellyfin    ──►  downloads/Películas/Título (Año)/Título (Año).mp4
```

## Requisitos

- **Windows** (probado en Windows 11).
- **Python 3.10+**.
- **Microsoft Edge** o Chrome instalado (se usa para resolver los reproductores).
- ~3 GB libres por película.

`ffmpeg` y `Playwright` **no** hace falta descargarlos a mano: `start.bat` los
instala la primera vez.

## Uso

```bat
git clone https://github.com/bastiancmDev/SDownloader.git
cd SDownloader
start.bat
```

La primera ejecución instala lo que falte y luego abre el servidor en
<http://localhost:5000>.

1. Escribe el título y pulsa **Buscar**.
2. Haz clic en la película.
3. Elige un servidor (los **Latino** van primero) o pulsa **Automático** para
   que pruebe todos hasta que uno funcione.
4. Sigue el progreso en la pestaña **Descargas**.

### Arranque manual

```bat
python install_playwright.py      REM solo la primera vez
python install_ffmpeg.py          REM solo la primera vez
cd web
python app.py
```

### Utilidades

```bat
python tools\test_sources.py avatar          REM comprobar búsqueda y servidores
python tools\fetch_one.py avatar 2009 lamovie REM descargar por consola
```

## Estructura

```
SDownloader/
├── start.bat                  # Lanzador (instala lo que falte)
├── config.json                # Carpeta de destino, formato, reintentos
├── install_playwright.py      # Descarga Playwright a vendor/
├── install_ffmpeg.py          # Descarga ffmpeg a bin/
├── scripts/
│   ├── sources.py             # Búsqueda y servidores de las 3 webs
│   ├── resolver.py            # Navegador headless → stream real
│   └── downloader.py          # yt-dlp, progreso y organización
├── web/
│   ├── app.py                 # API Flask
│   └── templates/index.html   # Interfaz
├── docs/preview.png
└── downloads/
    ├── Películas/Título (Año)/Título (Año).mp4
    └── Series/
```

## API

| Método | Ruta | Descripción |
|---|---|---|
| `GET` | `/api/search?q=&source=all` | Busca en las 3 fuentes (`all`, `lamovie`, `cinehdplus`, `gnula`) |
| `POST` | `/api/servers` | `{result}` → servidores disponibles con idioma |
| `POST` | `/api/download` | `{title, year, urls[]}` → lanza la descarga y devuelve el job |
| `GET` | `/api/jobs` | Todas las descargas |
| `GET` | `/api/job/<id>` | Estado, %, velocidad, ETA y log |
| `GET` | `/api/library` | Archivos descargados y espacio usado |
| `GET`/`PUT` | `/api/config` | Leer o guardar `config.json` |

## Configuración (`config.json`)

| Clave | Para qué sirve |
|---|---|
| `downloadPath` | Carpeta raíz de descargas (absoluta o relativa al proyecto) |
| `organization.movies` / `series` | Nombres de las subcarpetas |
| `organization.includeYear` | Añadir `(Año)` a carpetas y archivos |
| `ytDlpOptions.format` | `auto` elige la mejor pista disponible |
| `ytDlpOptions.concurrentFragments` | Fragmentos HLS en paralelo (más velocidad) |
| `ytDlpOptions.retries` | Reintentos por fragmento |

## Jellyfin

Añade `downloads/` como biblioteca de *Películas* (y `downloads/Series` como
*Series*). Los archivos se nombran `Título (Año)` justo para que el escáner los
reconozca y baje los metadatos solo.

## Notas

- Entre pulsar *Descargar* y ver los primeros MB pasan **5–20 s**: el navegador
  está cargando el player y pasando el anuncio. No está colgado.
- Los nombres largos se recortan por palabra completa porque Windows limita la
  ruta a 260 caracteres (los temporales de yt-dlp añaden ~23 más).
- Si un servidor falla, prueba otro: cada película suele tener entre 1 y 10
  alternativas. El modo **Automático** ya las recorre en orden.
- Calidad habitual: 720p–1080p según el servidor elegido.

## Aviso

Herramienta para uso personal. Descarga solo contenido al que tengas derecho de
acceso; los derechos pertenecen a sus respectivos titulares.

## Licencia

MIT.
