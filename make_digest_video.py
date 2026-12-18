"""Vídeo semanal de Crónicas de más allá de las Tierras Fronterizas.

Lee el guion de una edición en JSON y monta un MP4 vertical 4:5:

1. Cabecera: título, fecha y un resumen breve de la semana.
2. Hasta 10 diapositivas: noticias (titular, texto breve, logos de la fuente y
   del juego y, si las hay, fotos) y breves de la comunidad agrupados de dos en
   dos o de tres en tres.
3. Galería final: tantas fotos como quepan para que el vídeo no pase de unos
   dos minutos.

Gemini responde con la forma de SCRIPT_SCHEMA; send_weekly_digestv3 la valida y
la convierte en el guion que lee este módulo, que también puede escribirse a mano
para probar el diseño. Chrome sin ventana dibuja los rótulos en HTML
(tipografía y tildes sin depender de freetype) y ffmpeg encadena las escenas
con fundidos. Las fotos van quietas: sin movimiento de cámara el vídeo se
comprime mucho mejor (unos 5 MB en vez de 25). La música la sintetiza
digest_music.py; SIN_MUSICA=1 la quita.

Uso: python3 make_digest_video.py guion.json salida.mp4
Requiere ffmpeg y Chrome o Chromium (CHROME_BIN si no está en su sitio).
"""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from digest_music import make_music

WIDTH, HEIGHT = 1080, 1350
FPS = 24  # los fundidos son lo que más ocupa: con menos fotogramas por fundido, menos megas
PHOTO_HEIGHT = 700  # franja superior de las noticias con imagen
READING_SPEED = 19  # caracteres por segundo, cómodo para leer en el móvil
BRIEF_READING_SPEED = 30  # los breves son frases sueltas y se leen más deprisa
GALLERY_SECONDS = 2.8
ASSETS = Path(__file__).resolve().parent / "assets"
BGG_LOGO = ASSETS / "powered_by_bgg.png"
COVER_TEMPLATE = ASSETS / "portada_cronicas.jpg"  # pergamino con mapa; sin él, la portada clásica
# Logos de editoriales, BGG y juegos (nombre.png o nombre.jpg). Son marcas ajenas: viven en el
# repositorio privado, que Actions descarga en PRIVATE_ASSETS_DIR. Sin ellos, el vídeo sale sin logos.
LOGOS = Path(os.environ.get("PRIVATE_ASSETS_DIR", "private")) / "logos"
LOGO_ART = {"oath", "arcs", "vast"}  # ilustraciones de caja: van enmarcadas, no sobre el pergamino
HOTNESS_SECONDS = 8.0  # diapositiva del top de la BGG
GALLERY_TITLE_SECONDS = 2.5  # rótulo «Galería de la semana»: tiempo para leerlo
GALLERY_MIN, GALLERY_MAX = 8, 16  # fotos de la galería
TARGET_SECONDS = 120  # la galería se acorta (hasta GALLERY_MIN) para no pasar de aquí
PHOTO_FADE = 0.4    # fundido entre fotos de una misma noticia
GALLERY_FADE = 0.3  # fundido entre fotos de la galería
MIN_PHOTO_SECONDS = 3.0
PAPER = "#f1e8d6"
CHROME_TIMEOUT, CHROME_ATTEMPTS = 60, 2
FFMPEG_TIMEOUT = 600
# Compresión final: imágenes quietas con fundidos, así que se puede apretar sin que se note.
# Si aun así pasa de VIDEO_TARGET_BYTES (unos 5 MB), se vuelve a comprimir con el CRF siguiente.
VIDEO_CRFS, VIDEO_PRESET, AUDIO_BITRATE = (29, 32, 35), "slow", "64k"
VIDEO_TARGET_BYTES = 5 * 1_048_576
USER_AGENT = "OathTelegramBot/1.0 (+https://github.com/xerman5/OathTelegramBot)"
CHROME_CANDIDATES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
)

# Forma de la respuesta que se pide a Gemini (responseJsonSchema); send_weekly_digestv3
# la valida y la convierte en el guion que lee este módulo (ver build_scenes).
NEWS_SLIDE = {
    "type": "object",
    "properties": {
        "id": {"type": "integer", "description": "Índice de la novedad principal en el material"},
        "seccion": {"type": "string", "description": "1 a 3 palabras: Buried Giant, Leder Games, Reseñas…"},
        "titular": {"type": "string", "description": "Máximo 60 caracteres"},
        "texto": {"type": "string", "description": "1 o 2 frases, máximo 140 caracteres; usuarios con @"},
        "fotos": {"type": "array", "items": {"type": "integer"}, "maxItems": 4,
                  "description": "Índices de las fotos que la ilustran, en orden; vacío si no hay"},
        "enlace": {"type": "string",
                   "description": "Texto del enlace en el mensaje: «Juego – qué – de quién», máximo 70 caracteres"},
    },
    "required": ["id", "seccion", "titular", "texto", "fotos", "enlace"],
}
SCRIPT_SCHEMA = {
    "type": "object",
    "properties": {
        "resumen": {"type": "string", "description": "1 frase, máximo 150 caracteres"},
        "oficiales": {"type": "array", "maxItems": 4, "items": NEWS_SLIDE},
        "bgg_opina": {"type": "array", "maxItems": 2, "items": {
            "type": "object",
            "properties": {
                "id": {"type": "integer", "description": "Índice del hilo con debate en el material"},
                "tema": {"type": "string", "description": "Qué se debatió, máximo 40 caracteres"},
                "conclusion": {"type": "string", "description": "1 frase, máximo 120 caracteres"},
            },
            "required": ["id", "tema", "conclusion"],
        }},
        "mundillo": {"type": "array", "maxItems": 5, "items": NEWS_SLIDE},
        "galeria": {"type": "array", "items": {"type": "integer"}, "maxItems": GALLERY_MAX},
    },
    "required": ["resumen", "oficiales", "mundillo", "galeria"],
}

# Estilo común de los rótulos: pergamino, tinta oscura, óxido y serifa.
BASE_CSS = f"""
* {{ margin: 0; box-sizing: border-box; }}
html, body {{ width: {WIDTH}px; height: {HEIGHT}px; background: transparent; overflow: hidden; }}
body {{ font-family: "Iowan Old Style", "Palatino Linotype", Palatino, "P052", "TeX Gyre Pagella", Georgia,
        "DejaVu Serif", serif;
        color: #2a2216; }}
.accent {{ color: #9a3f1c; }}
.rule {{ width: 160px; height: 3px; background: #9a3f1c; margin: 30px 0; }}
.kicker {{ font-size: 28px; letter-spacing: 6px; text-transform: uppercase; color: #9a3f1c; }}
.card {{ position: absolute; inset: 0; padding: 110px 92px; display: flex; flex-direction: column;
         justify-content: center; }}
.paper {{ position: absolute; inset: 0;
          background: radial-gradient(ellipse at 35% 25%, #f8f2e4, {PAPER} 55%, #e2d3b4 100%); }}
.bg {{ position: absolute; inset: -60px; background-size: cover; background-position: center;
       filter: blur(30px) saturate(0.7); opacity: 0.22; }}
.bg.strong {{ opacity: 0.4; }}
.headline {{ font-size: 58px; line-height: 1.12; font-weight: 600; }}
.body {{ font-size: 40px; line-height: 1.42; color: #3d3326; }}
.solo .headline {{ font-size: 68px; }}
.solo .body {{ font-size: 46px; }}
.brief {{ margin-top: 34px; }}
.brief .topic {{ font-size: 30px; letter-spacing: 3px; text-transform: uppercase; color: #9a3f1c;
                 margin-bottom: 6px; }}
.brief .body {{ font-size: 40px; line-height: 1.36; }}
"""

@dataclass
class Scene:
    """Una escena: rótulo encima y, si hay fotos, una franja debajo que pasa de una a otra."""
    seconds: float
    overlay_html: str
    photos: tuple[Path, ...] = ()
    box_height: int = HEIGHT      # alto de la franja de la foto, desde arriba
    fade: float = 0.5             # fundido con la escena anterior


def find_chrome() -> str:
    for candidate in (os.environ.get("CHROME_BIN", ""), *CHROME_CANDIDATES):
        if candidate and (Path(candidate).exists() or shutil.which(candidate)):
            return candidate
    raise RuntimeError("No encuentro Chrome ni Chromium (define CHROME_BIN).")


def page(body: str) -> str:
    return f"<!DOCTYPE html><html><head><meta charset='utf-8'><style>{BASE_CSS}</style></head><body>{body}</body></html>"


def background(photo: Path | None, strong: bool = False) -> str:
    """Pergamino con un eco de una foto de la semana (más visible en las tarjetas sin foto)."""
    if photo is None:
        return "<div class='paper'></div>"
    return (f"<div class='paper'></div><div class='bg{' strong' if strong else ''}' "
            f"style=\"background-image:url('{photo.as_uri()}')\"></div>"
            "<div class='paper' style='opacity:.45'></div>")


def logo_file(name: str) -> Path | None:
    for suffix in (".png", ".jpg"):
        path = LOGOS / f"{name}{suffix}"
        if path.exists():
            return path.resolve()
    return None


def logos_html(names: list[str], height: int = 120) -> str:
    """Logos al pie de la diapositiva, centrados; los de fondo blanco se funden con el pergamino
    y las ilustraciones van enmarcadas."""
    tags = []
    for name in names:
        path = logo_file(name)
        if not path:
            continue
        style = (f"height:{height}px; border-radius:8px; box-shadow:0 4px 14px rgba(42,34,22,.35)"
                 if name in LOGO_ART else f"max-height:{height}px; max-width:{height * 3}px; mix-blend-mode:multiply")
        tags.append(f"<img src='{path.as_uri()}' style='{style}'>")
    if not tags:
        return ""
    return (f"<div style='position:absolute; left:0; right:0; bottom:70px; display:flex; gap:60px; "
            f"justify-content:center; align-items:center'>{''.join(tags)}</div>")


def cover_html(title: str, label: str, summary: str, photo: Path | None) -> str:
    if COVER_TEMPLATE.exists():
        return template_cover_html(title, label, summary)
    return page(f"""{background(photo)}
<div class='card'>
  <div class='kicker'>{html.escape(label)}</div>
  <div class='rule'></div>
  <div style='font-size:86px; line-height:1.06; font-weight:600'>{html.escape(title)}</div>
  <div class='rule'></div>
  <div class='body' style='font-size:42px'>{html.escape(summary)}</div>
</div>""")


def template_cover_html(title: str, label: str, summary: str) -> str:
    """Portada sobre la plantilla: fecha arriba a la izquierda, título y resumen en el hueco central."""
    # «Edición del miércoles 9 de diciembre de 2026» en dos líneas: tras el día de la semana.
    parts = re.match(r"(.*?\b(?:lunes|martes|miércoles|jueves|viernes|sábado|domingo))\s+(.+)", label, re.IGNORECASE)
    date = "<br>".join(html.escape(part) for part in parts.groups()) if parts else html.escape(label)
    # Un resumen largo se achica para no pisar el pueblo y el río de la parte de abajo.
    summary_size = 36 if len(summary) <= 150 else 31
    return page(f"""<div style="position:absolute; inset:0; background:url('{COVER_TEMPLATE.as_uri()}') center/cover"></div>
<div style='position:absolute; left:130px; top:120px; width:520px'>
  <div class='kicker' style='font-size:27px; line-height:1.55; white-space:nowrap'>{date}</div>
  <div class='rule' style='margin:22px 0 0'></div>
</div>
<div style='position:absolute; left:150px; right:150px; top:440px; text-align:center'>
  <div style='font-size:90px; line-height:1.04; font-weight:600; color:#3a2a1a'>{html.escape(title)}</div>
  <div class='rule' style='margin:30px auto'></div>
  <div class='body' style='font-size:{summary_size}px; line-height:1.3'>{html.escape(summary)}</div>
</div>""")


def story_html(section: str, headline: str, text: str, number: int, total: int, with_photo: bool,
               photo: Path | None, logos: list[str] = ()) -> str:
    kicker = f"<div class='kicker'>{number}/{total} · {html.escape(section)}</div>"
    words = (f"<div class='headline' style='margin:22px 0 26px'>"
             f"{html.escape(headline)}</div><div class='body'>{html.escape(text)}</div>")
    badges = logos_html(list(logos))
    if not with_photo:
        # Sin foto: texto más grande y centrado sobre una foto desenfocada.
        return page(f"{background(photo, strong=True)}<div class='card solo'>{kicker}{words}</div>{badges}")
    # Franja de la foto transparente arriba; panel de texto opaco abajo.
    return page(f"""
<div style='position:absolute; left:0; right:0; top:{PHOTO_HEIGHT - 90}px; bottom:0;
            background:linear-gradient(to bottom, rgba(241,232,214,0), {PAPER} 90px)'></div>
<div style='position:absolute; left:84px; right:84px; top:{PHOTO_HEIGHT - 10}px'>{kicker}{words}</div>{badges}""")


def briefs_html(section: str, headline: str, briefs: list[dict], number: int, total: int,
                photo: Path | None, logos: list[str] = ()) -> str:
    """Varios breves de la comunidad en una tarjeta: tema en versalitas y una frase."""
    items = "".join(f"<div class='brief'><div class='topic'>{html.escape(brief['tema'])}</div>"
                    f"<div class='body'>{html.escape(brief['texto'])}</div></div>" for brief in briefs)
    return page(f"""{background(photo, strong=True)}{logos_html(list(logos))}
<div class='card'>
  <div class='kicker'>{number}/{total} · {html.escape(section)}</div>
  <div class='headline' style='margin:22px 0 4px'>{html.escape(headline)}</div>
  {items}
</div>""")


def slide_seconds(slide: dict) -> float:
    """Tiempo de lectura de una diapositiva."""
    if slide.get("tipo") == "breves":
        letters = len(slide["titular"]) + sum(len(b["tema"]) + len(b["texto"]) for b in slide["breves"])
        return 1.0 + letters / BRIEF_READING_SPEED
    return 1.0 + (len(slide["titular"]) + len(slide["texto"])) / READING_SPEED


def hotness_html(data: dict, photo: Path | None) -> str:
    """Top 10 de la hotness de la BGG, nuestros juegos destacados y el logo que exige su API."""
    def row(entry: dict) -> str:
        name = html.escape(entry["juego"])
        name = f"<b class='accent'>{name}</b>" if entry.get("nuestro") else name
        move = html.escape(entry.get("movimiento", ""))
        move = f"<span style='font-size:26px; color:#7a6a52; flex-shrink:0'>{move}</span>" if move else ""
        # Una línea por juego: los nombres largos se cortan con puntos suspensivos.
        return (f"<div style='display:flex; gap:14px; align-items:baseline; white-space:nowrap'>"
                f"<span class='accent'>{entry['puesto']}.</span>"
                f"<span style='overflow:hidden; text-overflow:ellipsis'>{name}</span>{move}</div>")

    rows = "".join(row(entry) for entry in data["top"])
    ours = " · ".join(f"<b class='accent'>{html.escape(e['juego'])}</b>, puesto {e['puesto']}" for e in data["nuestros"])
    ours = f"<div style='font-size:32px; margin-top:26px'>Y además: {ours}</div>" if ours else ""
    comment = (f"<div style='font-size:30px; font-style:italic; color:#3d3326; margin-top:20px'>"
               f"{html.escape(data['comentario'])}</div>") if data.get("comentario") else ""
    logo = (f"<img src='{BGG_LOGO.as_uri()}' style='position:absolute; bottom:60px; left:50%; "
            f"transform:translateX(-50%); width:260px'>") if BGG_LOGO.exists() else ""
    return page(f"""{background(photo, strong=True)}
<div class='card' style='justify-content:flex-start; padding-top:120px'>
  <div class='kicker'>Lo más caliente en la BGG</div>
  <div class='rule'></div>
  <div style='font-size:40px; line-height:1.45'>{rows}</div>
  {ours}{comment}
</div>{logo}""")


def gallery_title_html(photo: Path | None) -> str:
    return page(f"""{background(photo)}
<div class='card' style='align-items:center; text-align:center'>
  <div class='kicker'>Galería de la semana</div>
  <div class='rule'></div>
</div>""")


def gallery_overlay_html(credit: str) -> str:
    return page(f"""
<div style='position:absolute; left:52px; bottom:52px; padding:12px 26px; border-radius:6px;
            background:rgba(241,232,214,.9); font-size:28px; font-style:italic;
            color:#3d3326'>{html.escape(credit)}</div>""")


def closing_html(title: str, photo: Path | None) -> str:
    # Logo «Powered by BGG»: lo exige la API XML de BGG a las aplicaciones públicas.
    logo = (f"<img src='{BGG_LOGO.as_uri()}' style='position:absolute; bottom:60px; left:50%; "
            f"transform:translateX(-50%); width:300px'>") if BGG_LOGO.exists() else ""
    return page(f"""{background(photo)}
<div class='card' style='align-items:center; text-align:center'>
  <div class='kicker'>{html.escape(title)}</div>
  <div class='rule'></div>
  <div style='font-size:56px; line-height:1.25'>Los enlaces, en el mensaje<br>de abajo</div>
</div>{logo}""")


def download(url: str, folder: Path, name: str) -> Path | None:
    target = folder / f"{name}.jpg"
    # Algunos vídeos de YouTube no tienen miniatura en máxima resolución: entonces, la de 480×360.
    if "/maxresdefault." in url:
        return download_one(url, target) or download_one(url.replace("/maxresdefault.", "/hqdefault."), target)
    return download_one(url, target)


def download_one(url: str, target: Path) -> Path | None:
    try:
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=30) as response:
            target.write_bytes(response.read())
        return target
    except OSError as error:
        print(f"No pude bajar {url}: {error}", file=sys.stderr)
        return None


def render_png(chrome: str, markup: str, target: Path) -> None:
    source = target.with_suffix(".html")
    source.write_text(markup, encoding="utf-8")
    # Chrome headless a veces se queda colgado: perfil propio, límite de tiempo y un
    # segundo intento. Si se cuelga al cerrar, la captura ya está escrita y sirve.
    for attempt in range(CHROME_ATTEMPTS):
        target.unlink(missing_ok=True)
        with tempfile.TemporaryDirectory(prefix="chrome-") as profile:
            try:
                subprocess.run(
                    [chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-sandbox",
                     "--no-first-run", "--no-default-browser-check", f"--user-data-dir={profile}",
                     "--force-device-scale-factor=1", "--default-background-color=00000000",
                     f"--window-size={WIDTH},{HEIGHT}", f"--screenshot={target}", source.as_uri()],
                    check=True, capture_output=True, timeout=CHROME_TIMEOUT)
                return
            except subprocess.TimeoutExpired:
                if png_complete(target):
                    return
                if attempt == CHROME_ATTEMPTS - 1:
                    raise


def png_complete(path: Path) -> bool:
    """Un PNG entero termina con el bloque IEND."""
    try:
        with path.open("rb") as handle:
            handle.seek(-12, os.SEEK_END)
            return handle.read(12)[4:8] == b"IEND"
    except OSError:
        return False


def compose_still(photo: Path, box: int, target: Path) -> None:
    """Foto entera sobre su versión desenfocada, al tamaño exacto de la franja."""
    width, height = WIDTH, box
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(photo), "-filter_complex",
         f"[0:v]split[a][b];"
         f"[a]scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},"
         f"gblur=sigma=60,eq=brightness=0.06:saturation=0.75[bg];"
         f"[b]scale={width}:{height}:force_original_aspect_ratio=decrease[fg];"
         f"[bg][fg]overlay=(W-w)/2:(H-h)/2", "-frames:v", "1", str(target)],
        check=True, timeout=FFMPEG_TIMEOUT)


def render_scene(scene: Scene, overlay: Path, target: Path) -> None:
    frames = round(scene.seconds * FPS)
    if not scene.photos:
        # Tarjeta de texto: el fondo va en el propio rótulo.
        graph = "[0:v]format=yuv420p[v]"
        inputs = ["-loop", "1", "-framerate", str(FPS), "-i", str(overlay)]
    else:
        # Varias fotos: se reparten el tiempo de la escena y se funden entre sí.
        box, count = scene.box_height, len(scene.photos)
        segment = (scene.seconds + (count - 1) * PHOTO_FADE) / count
        inputs, parts, last, offset = [], [], "[p0]", 0.0
        for number, photo in enumerate(scene.photos):
            still = target.with_name(f"{target.stem}_{number}.png")
            compose_still(photo, box, still)
            inputs += ["-loop", "1", "-framerate", str(FPS), "-t", f"{segment:.3f}", "-i", str(still)]
            parts.append(f"[{number}:v]setsar=1,format=yuv420p[p{number}]")
            if number:
                offset += segment - PHOTO_FADE
                parts.append(f"{last}[p{number}]xfade=transition=fade:duration={PHOTO_FADE}:offset={offset:.3f}[q{number}]")
                last = f"[q{number}]"
        inputs += ["-loop", "1", "-framerate", str(FPS), "-i", str(overlay)]
        graph = ";".join(parts) + (
            f";{last}pad={WIDTH}:{HEIGHT}:0:0:color=0x{PAPER[1:]}[kb];"
            f"[{count}:v]format=rgba,fade=in:st=0.2:d=0.4:alpha=1[ov];"
            f"[kb][ov]overlay=0:0:eof_action=repeat,format=yuv420p[v]")
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", graph, "-map", "[v]",
         "-frames:v", str(frames), "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
         "-tune", "stillimage", str(target)],
        check=True, timeout=FFMPEG_TIMEOUT)


def music_graph(first_input: int, total: float) -> str:
    """Bucle de música con algo de sala, entrada y salida suaves."""
    return (f"[{first_input}:a]atrim=0:{total:.3f},aecho=0.85:0.7:60|120:0.12|0.06,volume=0.6,"
            f"afade=t=in:d=2,afade=t=out:st={max(0.0, total - 3):.3f}:d=3,"
            f"volume=2.6,alimiter=limit=0.9,aformat=channel_layouts=stereo[a]")


def join_scenes(clips: list[Path], scenes: list[Scene], target: Path, music: Path | None = None) -> float:
    """Encadena las escenas con fundidos y añade la música (o una pista muda)."""
    inputs, chain, offset, last = [], [], 0.0, "[0:v]"
    for clip in clips:
        inputs += ["-i", str(clip)]
    for index in range(1, len(clips)):
        fade = scenes[index].fade
        offset += scenes[index - 1].seconds - fade
        label = f"[x{index}]"
        chain.append(f"{last}[{index}:v]xfade=transition=fade:duration={fade}:offset={offset:.3f}{label}")
        last = label
    total = sum(s.seconds for s in scenes) - sum(s.fade for s in scenes[1:])
    if music:
        inputs += ["-stream_loop", "-1", "-i", str(music)]
        chain.append(music_graph(len(clips), total))
        audio = "[a]"
    else:
        inputs += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
        audio = f"{len(clips)}:a"
    for crf in VIDEO_CRFS:
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", ";".join(chain), "-map", last,
             "-map", audio, "-t", f"{total:.3f}", "-c:v", "libx264", "-preset", VIDEO_PRESET, "-tune", "stillimage",
             "-crf", str(crf), "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", AUDIO_BITRATE,
             "-movflags", "+faststart", str(target)],
            check=True, timeout=FFMPEG_TIMEOUT)
        if target.stat().st_size <= VIDEO_TARGET_BYTES:
            break
    return total


def build_scenes(script: dict, files: dict[str, Path | None]) -> tuple[list[Scene], int | None]:
    photos = script["fotos"]
    usable = [i for i, p in enumerate(photos) if files.get(p["url"])]
    backdrop = files[photos[usable[0]]["url"]] if usable else None
    gallery = [i for i in script["galeria"] if i in usable]
    # Las tarjetas sin foto se apoyan en fotos de la galería, una distinta cada vez.
    echoes = [files[photos[i]["url"]] for i in gallery] or [backdrop]
    scenes = [Scene(max(4.0, 0.5 + len(script["resumen"]) / READING_SPEED),
                    cover_html(script["titulo"], script["fecha"], script["resumen"], backdrop))]
    slides = script["noticias"]
    for number, slide in enumerate(slides, 1):
        seconds = slide_seconds(slide)
        echo = echoes[(number - 1) % len(echoes)]
        if slide.get("tipo") == "breves":
            scenes.append(Scene(seconds, briefs_html(slide["seccion"], slide["titular"], slide["breves"], number,
                                                     len(slides), echo, slide.get("logos", []))))
            continue
        # Cada foto necesita unos segundos en pantalla para lucir.
        room = max(1, int((seconds - PHOTO_FADE) // (MIN_PHOTO_SECONDS - PHOTO_FADE)))
        shots = tuple(files[photos[i]["url"]] for i in slide["fotos"] if i in usable)[:room]
        scenes.append(Scene(seconds, story_html(slide["seccion"], slide["titular"], slide["texto"], number,
                                                len(slides), bool(shots), echo, slide.get("logos", [])),
                            shots, box_height=PHOTO_HEIGHT))
    if script.get("hotness"):
        scenes.append(Scene(HOTNESS_SECONDS, hotness_html(script["hotness"], echoes[len(slides) % len(echoes)])))
    closing = Scene(2.5, closing_html(script["titulo"], backdrop))
    # La galería ocupa el tiempo que queda hasta TARGET_SECONDS, entre GALLERY_MIN y GALLERY_MAX fotos.
    used = sum(scene.seconds - scene.fade for scene in scenes[1:]) + scenes[0].seconds + closing.seconds
    room = int((TARGET_SECONDS - used - GALLERY_TITLE_SECONDS) // (GALLERY_SECONDS - GALLERY_FADE))
    gallery = gallery[:max(GALLERY_MIN, min(GALLERY_MAX, room))]
    if gallery:
        gallery_scene = len(scenes)
        scenes.append(Scene(GALLERY_TITLE_SECONDS, gallery_title_html(files[photos[gallery[0]]["url"]])))
        for index in gallery:
            scenes.append(Scene(GALLERY_SECONDS, gallery_overlay_html(photos[index]["credito"]),
                                (files[photos[index]["url"]],), fade=GALLERY_FADE))
    scenes.append(closing)
    return scenes, (gallery_scene if gallery else None)


def render_video(script: dict, output: Path) -> float:
    """Monta el vídeo del guion en output y devuelve su duración en segundos."""
    output = output.resolve()
    chrome = find_chrome()
    with tempfile.TemporaryDirectory(prefix="video-cronicas-") as tmp:
        folder = Path(tmp)
        urls = list(dict.fromkeys(photo["url"] for photo in script["fotos"]))
        with ThreadPoolExecutor(max_workers=8) as pool:
            downloaded = pool.map(lambda pair: download(pair[1], folder, f"foto{pair[0]:02d}"), enumerate(urls))
        files = dict(zip(urls, downloaded))
        scenes, _ = build_scenes(script, files)
        music = None if os.environ.get("SIN_MUSICA") else make_music(folder)

        def render(pair: tuple[int, Scene]) -> Path:
            number, scene = pair
            overlay = folder / f"rotulo{number:02d}.png"
            render_png(chrome, scene.overlay_html, overlay)
            clip = folder / f"escena{number:02d}.mp4"
            render_scene(scene, overlay, clip)
            return clip

        with ThreadPoolExecutor(max_workers=4) as pool:
            clips = list(pool.map(render, enumerate(scenes)))
        total = join_scenes(clips, scenes, output, music)
    return total


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__)
        return 2
    script = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    output = Path(argv[2]).resolve()
    total = render_video(script, output)
    print(f"Vídeo listo: {output} ({total:.0f} s, "
          f"{output.stat().st_size / 1_048_576:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
