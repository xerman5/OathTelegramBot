"""Prototipo: vídeo de Noticias de las Tierras Fronterizas.

Lee una edición en JSON (crónica, titulares por sección y fotos con pie y
crédito) y monta un MP4 vertical 4:5. Chrome sin ventana dibuja los rótulos en
HTML (tipografía y tildes sin depender de freetype) y ffmpeg anima las fotos
(zoom lento sobre fondo desenfocado) y encadena las escenas con fundidos.

Uso: python3 make_digest_video.py edicion.json salida.mp4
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

WIDTH, HEIGHT, FPS = 1080, 1350, 30
FADE = 0.6
USER_AGENT = "OathTelegramBot/1.0 (+https://github.com/xerman5/OathTelegramBot)"
CHROME_CANDIDATES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
)

# Estilo común de los rótulos: tinta oscura, oro viejo y serifa.
BASE_CSS = f"""
* {{ margin: 0; box-sizing: border-box; }}
html, body {{ width: {WIDTH}px; height: {HEIGHT}px; background: transparent; overflow: hidden; }}
body {{ font-family: "Iowan Old Style", "Palatino Linotype", Palatino, Georgia, "DejaVu Serif", serif;
        color: #f3ead7; }}
.gold {{ color: #d6b25e; }}
.rule {{ width: 160px; height: 3px; background: #d6b25e; margin: 34px 0; }}
.kicker {{ font-size: 30px; letter-spacing: 6px; text-transform: uppercase; color: #d6b25e; }}
.card {{ position: absolute; inset: 0; padding: 120px 96px; display: flex; flex-direction: column;
         justify-content: center; }}
.bg {{ position: absolute; inset: -60px; background-size: cover; background-position: center;
       filter: blur(28px) brightness(0.32) saturate(0.8); }}
.plain {{ position: absolute; inset: 0; background: radial-gradient(circle at 30% 20%, #2a2d22, #0e0f0b 70%); }}
"""


@dataclass
class Scene:
    """Una escena: imagen de fondo animada (opcional) y rótulo encima."""
    seconds: float
    overlay_html: str
    photo: Path | None = None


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


def cover_html(title: str, label: str, photo: Path | None) -> str:
    return page(f"""{background(photo)}
<div class='card'>
  <div class='kicker'>Boletín semanal</div>
  <div class='rule'></div>
  <div style='font-size:96px; line-height:1.05; font-weight:600'>{html.escape(title)}</div>
  <div class='rule'></div>
  <div style='font-size:40px' class='gold'>{html.escape(label)}</div>
</div>""")


def chronicle_html(text: str, part: int, total: int, photo: Path | None) -> str:
    counter = f" · {part}/{total}" if total > 1 else ""
    return page(f"""{background(photo)}
<div class='card'>
  <div class='kicker'>La semana{counter}</div>
  <div class='rule'></div>
  <div style='font-size:50px; line-height:1.42'>{html.escape(text)}</div>
</div>""")


def headlines_html(section: str, titles: list[str], photo: Path | None) -> str:
    items = "".join(
        f"<li style='margin:0 0 30px; padding-left:34px; text-indent:-34px'>"
        f"<span class='gold'>—&nbsp;</span>{html.escape(t)}</li>" for t in titles)
    return page(f"""{background(photo)}
<div class='card'>
  <div class='kicker'>{html.escape(section)}</div>
  <div class='rule'></div>
  <ul style='list-style:none; padding:0; font-size:44px; line-height:1.28'>{items}</ul>
</div>""")


def photo_overlay_html(caption: str, credit: str, section: str) -> str:
    return page(f"""
<div style='position:absolute; left:0; right:0; bottom:0; height:560px;
            background:linear-gradient(to top, rgba(8,8,6,.92) 30%, rgba(8,8,6,0))'></div>
<div style='position:absolute; left:84px; right:84px; bottom:96px'>
  <div class='kicker' style='font-size:26px'>{html.escape(section)}</div>
  <div style='font-size:52px; line-height:1.2; margin:22px 0 18px'>{html.escape(caption)}</div>
  <div style='font-size:30px; font-style:italic; color:#cbbf9f'>{html.escape(credit)}</div>
</div>""")


def closing_html(photo: Path | None) -> str:
    return page(f"""{background(photo)}
<div class='card' style='align-items:center; text-align:center'>
  <div class='kicker'>Noticias de las Tierras Fronterizas</div>
  <div class='rule'></div>
  <div style='font-size:60px; line-height:1.25'>Los enlaces, en el mensaje<br>de abajo</div>
</div>""")


def split_chronicle(text: str, limit: int = 260) -> list[str]:
    """Reparte la crónica en tarjetas legibles, cortando por frases."""
    sentences = re.split(r"(?<=[.!?…])\s+", text.strip())
    parts, current = [], ""
    for sentence in sentences:
        if current and len(current) + len(sentence) + 1 > limit:
            parts.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        parts.append(current)
    return parts


def download(url: str, folder: Path, index: int) -> Path | None:
    target = folder / f"foto{index:02d}.jpg"
    try:
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=30) as response:
            target.write_bytes(response.read())
        return target
    except OSError as error:
        print(f"No pude bajar la foto {index}: {error}", file=sys.stderr)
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
        # Tarjeta de texto: fondo incluido en el propio rótulo, sin movimiento.
        graph = "[0:v]format=yuv420p[v]"
        inputs = ["-loop", "1", "-framerate", str(FPS), "-i", str(overlay)]
    else:
        # Foto entera sobre su versión desenfocada, con zoom lento (efecto Ken Burns).
        graph = (
            f"[0:v]split[a][b];"
            f"[a]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,crop={WIDTH}:{HEIGHT},"
            f"gblur=sigma=40,eq=brightness=-0.12[bg];"
            f"[b]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,scale={WIDTH * 2}:{HEIGHT * 2},"
            f"zoompan=z='1+0.10*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
            f":d={frames}:s={WIDTH}x{HEIGHT}:fps={FPS}[kb];"
            f"[1:v]format=rgba,fade=in:st=0.5:d=0.6:alpha=1[ov];"
            f"[kb][ov]overlay=0:0:shortest=1,format=yuv420p[v]")
        inputs = ["-i", str(scene.photo), "-loop", "1", "-framerate", str(FPS), "-i", str(overlay)]
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", graph, "-map", "[v]",
         "-frames:v", str(frames), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", str(target)],
        check=True)


def join_scenes(clips: list[Path], seconds: list[float], target: Path) -> None:
    """Encadena las escenas con fundidos y añade una pista de audio muda."""
    inputs, chain, offset, last = [], [], 0.0, "[0:v]"
    for clip in clips:
        inputs += ["-i", str(clip)]
    for index in range(1, len(clips)):
        offset += seconds[index - 1] - FADE
        label = f"[x{index}]"
        chain.append(f"{last}[{index}:v]xfade=transition=fade:duration={FADE}:offset={offset:.3f}{label}")
        last = label
    graph = ";".join(chain) if chain else "[0:v]null[x0]"
    last = last if chain else "[x0]"
    total = sum(seconds) - FADE * (len(clips) - 1)
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", *inputs, "-f", "lavfi", "-i",
         "anullsrc=r=48000:cl=stereo", "-filter_complex", graph, "-map", last,
         "-map", f"{len(clips)}:a", "-t", f"{total:.3f}", "-c:v", "libx264", "-preset", "medium",
         "-crf", "22", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "64k",
         "-movflags", "+faststart", str(target)],
        check=True)


def build_scenes(edition: dict, photos: list[Path | None]) -> list[Scene]:
    shots = [(p, info) for p, info in zip(photos, edition["photos"]) if p is not None]
    backdrop = shots[0][0] if shots else None
    scenes = [Scene(3.5, cover_html(edition["title"], edition["label"], backdrop))]
    parts = split_chronicle(edition["chronicle"])
    for number, part in enumerate(parts, 1):
        # Unos 15 caracteres por segundo, con un mínimo cómodo.
        scenes.append(Scene(max(5.0, len(part) / 15), chronicle_html(part, number, len(parts), backdrop)))
    sections = edition["sections"]
    # Alterna fotos y bloques de titulares para que el ritmo no decaiga.
    for index in range(max(len(shots), len(sections))):
        if index < len(shots):
            photo, info = shots[index]
            scenes.append(Scene(4.5, photo_overlay_html(info["caption"], info["credit"], info.get("section", "")), photo))
        if index < len(sections):
            section = sections[index]
            titles = section["titles"][:4]
            seconds = 2.5 + sum(len(t) for t in titles) / 18
            scenes.append(Scene(seconds, headlines_html(section["name"], titles, backdrop)))
    scenes.append(Scene(3.0, closing_html(backdrop)))
    return scenes


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__)
        return 2
    edition = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    output = Path(argv[2]).resolve()
    chrome = find_chrome()
    with tempfile.TemporaryDirectory(prefix="video-resumen-") as tmp:
        folder = Path(tmp)
        with ThreadPoolExecutor(max_workers=6) as pool:
            photos = list(pool.map(lambda pair: download(pair[1]["url"], folder, pair[0]),
                                   enumerate(edition["photos"])))
        scenes = build_scenes(edition, photos)
        clips = []
        for number, scene in enumerate(scenes):
            overlay = folder / f"rotulo{number:02d}.png"
            render_png(chrome, scene.overlay_html, overlay)
            clip = folder / f"escena{number:02d}.mp4"
            render_scene(scene, overlay, clip)
            clips.append(clip)
        join_scenes(clips, [s.seconds for s in scenes], output)
    total = sum(s.seconds for s in scenes) - FADE * (len(scenes) - 1)
    print(f"Vídeo listo: {output} ({len(scenes)} escenas, {total:.0f} s, "
          f"{output.stat().st_size / 1_048_576:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
