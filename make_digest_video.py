"""Prototipo: vídeo de Crónicas de más allá de las Tierras Fronterizas.

Lee el guion de una edición en JSON y monta un MP4 vertical 4:5:

1. Cabecera: título, fecha y un resumen breve de la semana.
2. De 5 a 10 noticias: titular, párrafo y, si la hay, una imagen animada.
3. Galería final: fotos rápidas con zoom y desplazamiento (efecto Ken Burns).

El guion tiene la forma que se pedirá a Gemini (ver SCRIPT_SCHEMA); por ahora
puede escribirse a mano. Chrome sin ventana dibuja los rótulos en HTML
(tipografía y tildes sin depender de freetype) y ffmpeg anima las fotos y
encadena las escenas con fundidos.

Uso: python3 make_digest_video.py guion.json salida.mp4
Requiere ffmpeg y Chrome o Chromium (CHROME_BIN si no está en su sitio).
"""

from __future__ import annotations

import html
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

WIDTH, HEIGHT, FPS = 1080, 1350, 30
PHOTO_HEIGHT = 700  # franja superior de las noticias con imagen
READING_SPEED = 15  # caracteres por segundo, holgado para leer en el móvil
GALLERY_SECONDS = 1.8
USER_AGENT = "OathTelegramBot/1.0 (+https://github.com/xerman5/OathTelegramBot)"
CHROME_CANDIDATES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
)

# Forma del guion; es la que se pedirá a Gemini como responseJsonSchema.
SCRIPT_SCHEMA = {
    "type": "object",
    "properties": {
        "resumen": {"type": "string", "description": "2 o 3 frases, máximo 260 caracteres"},
        "noticias": {"type": "array", "minItems": 5, "maxItems": 10, "items": {
            "type": "object",
            "properties": {
                "id": {"type": "integer", "description": "Índice de la novedad en el material"},
                "seccion": {"type": "string", "description": "Dónde ocurrió: BGG, Bluesky, Buried Giant…"},
                "titular": {"type": "string", "description": "Máximo 70 caracteres"},
                "texto": {"type": "string", "description": "Párrafo de 2 a 4 frases, máximo 320 caracteres"},
                "foto": {"type": "integer", "description": "Índice de la foto que la ilustra, o -1"},
            },
            "required": ["id", "seccion", "titular", "texto", "foto"],
        }},
        "galeria": {"type": "array", "items": {"type": "integer"}, "maxItems": 16},
    },
    "required": ["resumen", "noticias", "galeria"],
}

# Estilo común de los rótulos: tinta oscura, oro viejo y serifa.
BASE_CSS = f"""
* {{ margin: 0; box-sizing: border-box; }}
html, body {{ width: {WIDTH}px; height: {HEIGHT}px; background: transparent; overflow: hidden; }}
body {{ font-family: "Iowan Old Style", "Palatino Linotype", Palatino, Georgia, "DejaVu Serif", serif;
        color: #f3ead7; }}
.gold {{ color: #d6b25e; }}
.rule {{ width: 160px; height: 3px; background: #d6b25e; margin: 30px 0; }}
.kicker {{ font-size: 28px; letter-spacing: 6px; text-transform: uppercase; color: #d6b25e; }}
.card {{ position: absolute; inset: 0; padding: 110px 92px; display: flex; flex-direction: column;
         justify-content: center; }}
.bg {{ position: absolute; inset: -60px; background-size: cover; background-position: center;
       filter: blur(28px) brightness(0.30) saturate(0.8); }}
.plain {{ position: absolute; inset: 0; background: radial-gradient(circle at 30% 20%, #2a2d22, #0e0f0b 70%); }}
.headline {{ font-size: 58px; line-height: 1.12; font-weight: 600; }}
.body {{ font-size: 40px; line-height: 1.42; color: #e9dfc8; }}
"""

# Movimientos de cámara, alternados para que la galería no se repita.
MOTIONS = (
    ("1+{a}*on/{f}", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"),            # acercar
    ("1+{a}-{a}*on/{f}", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"),        # alejar
    ("1+{a}", "(iw-iw/zoom)*on/{f}", "ih/2-(ih/zoom/2)"),                # izquierda a derecha
    ("1+{a}", "(iw-iw/zoom)*(1-on/{f})", "(ih-ih/zoom)*on/{f}"),         # diagonal
)


@dataclass
class Scene:
    """Una escena: rótulo encima y, si hay foto, una franja animada debajo."""
    seconds: float
    overlay_html: str
    photo: Path | None = None
    box_height: int = HEIGHT      # alto de la franja de la foto, desde arriba
    motion: int = 0
    zoom: float = 0.10
    fade: float = 0.6             # fundido con la escena anterior


def find_chrome() -> str:
    for candidate in (os.environ.get("CHROME_BIN", ""), *CHROME_CANDIDATES):
        if candidate and (Path(candidate).exists() or shutil.which(candidate)):
            return candidate
    raise SystemExit("No encuentro Chrome ni Chromium (define CHROME_BIN).")


def page(body: str) -> str:
    return f"<!DOCTYPE html><html><head><meta charset='utf-8'><style>{BASE_CSS}</style></head><body>{body}</body></html>"


def background(photo: Path | None) -> str:
    if photo is None:
        return "<div class='plain'></div>"
    return f"<div class='bg' style=\"background-image:url('{photo.as_uri()}')\"></div>"


def cover_html(title: str, label: str, summary: str, photo: Path | None) -> str:
    return page(f"""{background(photo)}
<div class='card'>
  <div class='kicker'>{html.escape(label)}</div>
  <div class='rule'></div>
  <div style='font-size:86px; line-height:1.06; font-weight:600'>{html.escape(title)}</div>
  <div class='rule'></div>
  <div class='body' style='font-size:42px'>{html.escape(summary)}</div>
</div>""")


def story_html(section: str, headline: str, text: str, number: int, total: int, with_photo: bool,
               photo: Path | None) -> str:
    kicker = f"{number}/{total} · {html.escape(section)}"
    content = (f"<div class='kicker'>{kicker}</div><div class='headline' style='margin:22px 0 26px'>"
               f"{html.escape(headline)}</div><div class='body'>{html.escape(text)}</div>")
    if not with_photo:
        return page(f"{background(photo)}<div class='card'>{content}</div>")
    # Franja de la foto transparente arriba; panel de texto opaco abajo.
    return page(f"""
<div style='position:absolute; left:0; right:0; top:{PHOTO_HEIGHT - 120}px; bottom:0;
            background:linear-gradient(to bottom, rgba(14,15,11,0), #0e0f0b 120px)'></div>
<div style='position:absolute; left:84px; right:84px; top:{PHOTO_HEIGHT - 10}px'>{content}</div>""")


def gallery_title_html(photo: Path | None) -> str:
    return page(f"""{background(photo)}
<div class='card' style='align-items:center; text-align:center'>
  <div class='kicker'>Galería de la semana</div>
  <div class='rule'></div>
</div>""")


def gallery_overlay_html(credit: str) -> str:
    return page(f"""
<div style='position:absolute; left:0; right:0; bottom:0; height:220px;
            background:linear-gradient(to top, rgba(8,8,6,.75), rgba(8,8,6,0))'></div>
<div style='position:absolute; left:60px; bottom:48px; font-size:28px; font-style:italic;
            color:#e2d7bb'>{html.escape(credit)}</div>""")


def closing_html(title: str, photo: Path | None) -> str:
    return page(f"""{background(photo)}
<div class='card' style='align-items:center; text-align:center'>
  <div class='kicker'>{html.escape(title)}</div>
  <div class='rule'></div>
  <div style='font-size:56px; line-height:1.25'>Los enlaces, en el mensaje<br>de abajo</div>
</div>""")


def download(url: str, folder: Path, name: str) -> Path | None:
    target = folder / f"{name}.jpg"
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
    subprocess.run(
        [chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-sandbox",
         "--force-device-scale-factor=1", "--default-background-color=00000000",
         f"--window-size={WIDTH},{HEIGHT}", f"--screenshot={target}", source.as_uri()],
        check=True, capture_output=True)


def render_scene(scene: Scene, overlay: Path, target: Path) -> None:
    frames = round(scene.seconds * FPS)
    if scene.photo is None:
        # Tarjeta de texto: el fondo va en el propio rótulo.
        graph = "[0:v]format=yuv420p[v]"
        inputs = ["-loop", "1", "-framerate", str(FPS), "-i", str(overlay)]
    else:
        box = scene.box_height
        zoom, x, y = (part.format(a=scene.zoom, f=frames) for part in MOTIONS[scene.motion % len(MOTIONS)])
        # Foto entera sobre su versión desenfocada; zoom sobre el doble de tamaño para que no tiemble.
        graph = (
            f"[0:v]split[a][b];"
            f"[a]scale={WIDTH}:{box}:force_original_aspect_ratio=increase,crop={WIDTH}:{box},"
            f"gblur=sigma=40,eq=brightness=-0.12[bg];"
            f"[b]scale={WIDTH}:{box}:force_original_aspect_ratio=decrease[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,scale={WIDTH * 2}:{box * 2},"
            f"zoompan=z='{zoom}':x='{x}':y='{y}':d={frames}:s={WIDTH}x{box}:fps={FPS},"
            f"pad={WIDTH}:{HEIGHT}:0:0:color=0x0e0f0b[kb];"
            f"[1:v]format=rgba,fade=in:st=0.3:d=0.5:alpha=1[ov];"
            f"[kb][ov]overlay=0:0:shortest=1,format=yuv420p[v]")
        inputs = ["-i", str(scene.photo), "-loop", "1", "-framerate", str(FPS), "-i", str(overlay)]
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", graph, "-map", "[v]",
         "-frames:v", str(frames), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", str(target)],
        check=True)


def join_scenes(clips: list[Path], scenes: list[Scene], target: Path) -> float:
    """Encadena las escenas con fundidos y añade una pista de audio muda."""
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
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", *inputs, "-f", "lavfi", "-i",
         "anullsrc=r=48000:cl=stereo", "-filter_complex", ";".join(chain), "-map", last,
         "-map", f"{len(clips)}:a", "-t", f"{total:.3f}", "-c:v", "libx264", "-preset", "medium",
         "-crf", "22", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "64k",
         "-movflags", "+faststart", str(target)],
        check=True)
    return total


def build_scenes(script: dict, files: dict[str, Path | None]) -> list[Scene]:
    photos = script["fotos"]
    usable = [i for i, p in enumerate(photos) if files.get(p["url"])]
    backdrop = files[photos[usable[0]]["url"]] if usable else None
    scenes = [Scene(max(6.0, 2.5 + len(script["resumen"]) / READING_SPEED),
                    cover_html(script["titulo"], script["fecha"], script["resumen"], backdrop))]
    stories = script["noticias"]
    for number, story in enumerate(stories, 1):
        photo = files.get(photos[story["foto"]]["url"]) if story["foto"] >= 0 else None
        seconds = 3.0 + (len(story["titular"]) + len(story["texto"])) / READING_SPEED
        scenes.append(Scene(seconds, story_html(story["seccion"], story["titular"], story["texto"], number,
                                                len(stories), photo is not None, backdrop),
                            photo, box_height=PHOTO_HEIGHT, motion=number, zoom=0.08))
    gallery = [i for i in script["galeria"] if i in usable]
    if gallery:
        scenes.append(Scene(1.6, gallery_title_html(files[photos[gallery[0]]["url"]])))
        for turn, index in enumerate(gallery):
            scenes.append(Scene(GALLERY_SECONDS, gallery_overlay_html(photos[index]["credito"]),
                                files[photos[index]["url"]], motion=turn, zoom=0.16, fade=0.35))
    scenes.append(Scene(3.0, closing_html(script["titulo"], backdrop)))
    return scenes


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__)
        return 2
    script = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    output = Path(argv[2]).resolve()
    chrome = find_chrome()
    with tempfile.TemporaryDirectory(prefix="video-cronicas-") as tmp:
        folder = Path(tmp)
        urls = list(dict.fromkeys(photo["url"] for photo in script["fotos"]))
        with ThreadPoolExecutor(max_workers=8) as pool:
            downloaded = pool.map(lambda pair: download(pair[1], folder, f"foto{pair[0]:02d}"), enumerate(urls))
        files = dict(zip(urls, downloaded))
        scenes = build_scenes(script, files)

        def render(pair: tuple[int, Scene]) -> Path:
            number, scene = pair
            overlay = folder / f"rotulo{number:02d}.png"
            render_png(chrome, scene.overlay_html, overlay)
            clip = folder / f"escena{number:02d}.mp4"
            render_scene(scene, overlay, clip)
            return clip

        with ThreadPoolExecutor(max_workers=4) as pool:
            clips = list(pool.map(render, enumerate(scenes)))
        total = join_scenes(clips, scenes, output)
    print(f"Vídeo listo: {output} ({len(scenes)} escenas, {total:.0f} s, "
          f"{output.stat().st_size / 1_048_576:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
