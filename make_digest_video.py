"""Prototipo: vídeo de Crónicas de más allá de las Tierras Fronterizas.

Lee el guion de una edición en JSON y monta un MP4 vertical 4:5:

1. Cabecera: título, fecha y un resumen breve de la semana.
2. De 5 a 10 noticias: titular, párrafo y, si la hay, una imagen animada.
3. Galería final: fotos rápidas con zoom y desplazamiento (efecto Ken Burns).

El guion tiene la forma que se pedirá a Gemini (ver SCRIPT_SCHEMA); por ahora
puede escribirse a mano. Chrome sin ventana dibuja los rótulos en HTML
(tipografía y tildes sin depender de freetype) y ffmpeg anima las fotos y
encadena las escenas con fundidos. El movimiento usa perspective (fracciones de
píxel) para que sea suave. La música la sintetiza digest_music.py; SIN_MUSICA=1
la quita.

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

from digest_music import make_music

WIDTH, HEIGHT, FPS = 1080, 1350, 30
PHOTO_HEIGHT = 700  # franja superior de las noticias con imagen
READING_SPEED = 19  # caracteres por segundo, cómodo para leer en el móvil
GALLERY_SECONDS = 2.8
PHOTO_FADE = 0.5    # fundido entre fotos de una misma noticia
MIN_PHOTO_SECONDS = 3.0
PAPER = "#f1e8d6"
CHROME_TIMEOUT, CHROME_ATTEMPTS = 60, 2
FFMPEG_TIMEOUT = 600
USER_AGENT = "OathTelegramBot/1.0 (+https://github.com/xerman5/OathTelegramBot)"
CHROME_CANDIDATES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
)

# Forma del guion; es la que se pedirá a Gemini como responseJsonSchema.
SCRIPT_SCHEMA = {
    "type": "object",
    "properties": {
        "resumen": {"type": "string", "description": "1 o 2 frases, máximo 170 caracteres"},
        "noticias": {"type": "array", "minItems": 5, "maxItems": 10, "items": {
            "type": "object",
            "properties": {
                "id": {"type": "integer", "description": "Índice de la novedad en el material"},
                "seccion": {"type": "string", "description": "Dónde ocurrió: BGG, Bluesky, Buried Giant…"},
                "titular": {"type": "string", "description": "Máximo 70 caracteres"},
                "texto": {"type": "string", "description": "Párrafo de 2 o 3 frases, máximo 240 caracteres; usuarios con @"},
                "fotos": {"type": "array", "items": {"type": "integer"}, "maxItems": 4,
                          "description": "Índices de las fotos que la ilustran, en orden; vacío si no hay"},
            },
            "required": ["id", "seccion", "titular", "texto", "fotos"],
        }},
        "galeria": {"type": "array", "items": {"type": "integer"}, "maxItems": 16},
    },
    "required": ["resumen", "noticias", "galeria"],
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
.headline {{ font-size: 58px; line-height: 1.12; font-weight: 600; }}
.body {{ font-size: 40px; line-height: 1.42; color: #3d3326; }}
"""

# Movimientos de cámara (zoom, posición horizontal y vertical del encuadre,
# de 0 a 1) en función del avance p, alternados para que no se repitan.
MOTIONS = (
    ("1+{a}*{p}", "0.5", "0.5"),          # acercar
    ("1+{a}*(1-{p})", "0.5", "0.5"),      # alejar
    ("1+{a}", "{p}", "0.5"),              # izquierda a derecha
    ("1+{a}", "1-{p}", "{p}"),            # diagonal
)


@dataclass
class Scene:
    """Una escena: rótulo encima y, si hay foto, una franja animada debajo."""
    seconds: float
    overlay_html: str
    photos: tuple[Path, ...] = ()
    box_height: int = HEIGHT      # alto de la franja de la foto, desde arriba
    motion: int = 0
    zoom: float = 0.10
    fade: float = 0.6             # fundido con la escena anterior


def find_chrome() -> str:
    for candidate in (os.environ.get("CHROME_BIN", ""), *CHROME_CANDIDATES):
        if candidate and (Path(candidate).exists() or shutil.which(candidate)):
            return candidate
    raise RuntimeError("No encuentro Chrome ni Chromium (define CHROME_BIN).")


def page(body: str) -> str:
    return f"<!DOCTYPE html><html><head><meta charset='utf-8'><style>{BASE_CSS}</style></head><body>{body}</body></html>"


def background(photo: Path | None) -> str:
    """Pergamino con un eco muy tenue de la foto de la semana."""
    if photo is None:
        return "<div class='paper'></div>"
    return (f"<div class='paper'></div><div class='bg' style=\"background-image:url('{photo.as_uri()}')\"></div>"
            "<div class='paper' style='opacity:.45'></div>")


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
<div style='position:absolute; left:0; right:0; top:{PHOTO_HEIGHT - 90}px; bottom:0;
            background:linear-gradient(to bottom, rgba(241,232,214,0), {PAPER} 90px)'></div>
<div style='position:absolute; left:84px; right:84px; top:{PHOTO_HEIGHT - 10}px'>{content}</div>""")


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
    # Chrome headless a veces se queda colgado sin terminar: perfil propio,
    # límite de tiempo y un segundo intento antes de abandonar el vídeo.
    for attempt in range(CHROME_ATTEMPTS):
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
                if attempt == CHROME_ATTEMPTS - 1:
                    raise


def camera(motion: int, zoom: float, frames: int) -> str:
    """Encuadre animado con perspective, que interpola por fracciones de píxel.

    zoompan redondea el encuadre a píxeles enteros y, en movimientos lentos,
    la imagen avanza a saltos; aquí cada fotograma desplaza las cuatro esquinas
    de forma continua.
    """
    progress = f"(in/{frames})"
    z, fx, fy = (part.format(a=zoom, p=progress) for part in MOTIONS[motion % len(MOTIONS)])
    width, height = f"(W/({z}))", f"(H/({z}))"
    left, top = f"((W-{width})*({fx}))", f"((H-{height})*({fy}))"
    right, bottom = f"({left}+{width})", f"({top}+{height})"
    corners = (left, top, right, top, left, bottom, right, bottom)
    names = ("x0", "y0", "x1", "y1", "x2", "y2", "x3", "y3")
    return "perspective=" + ":".join(f"{n}='{c}'" for n, c in zip(names, corners)) + ":interpolation=cubic:eval=frame"


def compose_still(photo: Path, box: int, target: Path) -> None:
    """Foto entera sobre su versión desenfocada, al doble de tamaño para animarla con nitidez."""
    width, height = WIDTH * 2, box * 2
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
            parts.append(f"[{number}:v]{camera(scene.motion + number, scene.zoom, round(segment * FPS))},"
                         f"scale={WIDTH}:{box},setsar=1,format=yuv420p[p{number}]")
            if number:
                offset += segment - PHOTO_FADE
                parts.append(f"{last}[p{number}]xfade=transition=fade:duration={PHOTO_FADE}:offset={offset:.3f}[q{number}]")
                last = f"[q{number}]"
        inputs += ["-loop", "1", "-framerate", str(FPS), "-i", str(overlay)]
        graph = ";".join(parts) + (
            f";{last}pad={WIDTH}:{HEIGHT}:0:0:color=0x{PAPER[1:]}[kb];"
            f"[{count}:v]format=rgba,fade=in:st=0.3:d=0.5:alpha=1[ov];"
            f"[kb][ov]overlay=0:0:eof_action=repeat,format=yuv420p[v]")
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", graph, "-map", "[v]",
         "-frames:v", str(frames), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", str(target)],
        check=True, timeout=FFMPEG_TIMEOUT)


def music_graph(first_input: int, total: float, gallery_start: float | None) -> str:
    """Base en bucle con algo de sala; el refuerzo de percusión entra con la galería."""
    base, drums = f"[{first_input}:a]", f"[{first_input + 1}:a]"
    graph = (f"{base}atrim=0:{total:.3f},lowpass=f=7000,"
             f"aecho=0.85:0.6:45|95:0.18|0.10,volume=0.6[base]")
    if gallery_start is None or gallery_start >= total:
        mix = "[base]anull[mix]"
    else:
        delay = int(gallery_start * 1000)
        graph += (f";{drums}atrim=0:{max(0.1, total - gallery_start):.3f},afade=t=in:d=0.4,"
                  f"highpass=f=150,volume=0.7,adelay={delay}:all=1[drums]")
        mix = "[base][drums]amix=inputs=2:duration=first:normalize=0[mix]"
    return (f"{graph};{mix};[mix]afade=t=in:d=2,afade=t=out:st={max(0.0, total - 3):.3f}:d=3,"
            f"volume=2.6,alimiter=limit=0.9,aformat=channel_layouts=stereo[a]")


def join_scenes(clips: list[Path], scenes: list[Scene], target: Path, music: tuple[Path, Path] | None = None,
                gallery_scene: int | None = None) -> float:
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
        gallery_start = None
        if gallery_scene is not None:
            gallery_start = sum(s.seconds for s in scenes[:gallery_scene]) - sum(s.fade for s in scenes[1:gallery_scene + 1])
        inputs += ["-stream_loop", "-1", "-i", str(music[0]), "-stream_loop", "-1", "-i", str(music[1])]
        chain.append(music_graph(len(clips), total, gallery_start))
        audio = "[a]"
    else:
        inputs += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
        audio = f"{len(clips)}:a"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", ";".join(chain), "-map", last,
         "-map", audio, "-t", f"{total:.3f}", "-c:v", "libx264", "-preset", "medium",
         "-crf", "22", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
         "-movflags", "+faststart", str(target)],
        check=True, timeout=FFMPEG_TIMEOUT)
    return total


def build_scenes(script: dict, files: dict[str, Path | None]) -> tuple[list[Scene], int | None]:
    photos = script["fotos"]
    usable = [i for i, p in enumerate(photos) if files.get(p["url"])]
    backdrop = files[photos[usable[0]]["url"]] if usable else None
    scenes = [Scene(max(4.0, 0.5 + len(script["resumen"]) / READING_SPEED),
                    cover_html(script["titulo"], script["fecha"], script["resumen"], backdrop))]
    stories = script["noticias"]
    for number, story in enumerate(stories, 1):
        seconds = 1.0 + (len(story["titular"]) + len(story["texto"])) / READING_SPEED
        # Cada foto necesita unos segundos en pantalla para lucir.
        room = max(1, int((seconds - PHOTO_FADE) // (MIN_PHOTO_SECONDS - PHOTO_FADE)))
        shots = tuple(files[photos[i]["url"]] for i in story["fotos"] if i in usable)[:room]
        scenes.append(Scene(seconds, story_html(story["seccion"], story["titular"], story["texto"], number,
                                                len(stories), bool(shots), backdrop),
                            shots, box_height=PHOTO_HEIGHT, motion=number, zoom=0.08))
    gallery = [i for i in script["galeria"] if i in usable]
    if gallery:
        gallery_scene = len(scenes)
        scenes.append(Scene(1.2, gallery_title_html(files[photos[gallery[0]]["url"]])))
        for turn, index in enumerate(gallery):
            scenes.append(Scene(GALLERY_SECONDS, gallery_overlay_html(photos[index]["credito"]),
                                (files[photos[index]["url"]],), motion=turn, zoom=0.16, fade=0.35))
    scenes.append(Scene(2.5, closing_html(script["titulo"], backdrop)))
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
        scenes, gallery_scene = build_scenes(script, files)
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
        total = join_scenes(clips, scenes, output, music, gallery_scene)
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
