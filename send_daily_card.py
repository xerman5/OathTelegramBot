"""
send_daily_card.py
------------------
Script de un solo disparo: elige la carta del día, la envía a Telegram y termina.
Diseñado para ejecutarse desde GitHub Actions (cron diario).

Pool diario: cartas de New Foundations con formato de carta vertical, sin sitios ni
reliquias. Son los habitantes del juego base que NF conserva, los habitantes propios
de NF y las caras de edificios.

Recursos privados (repositorio privado descargado por Actions en PRIVATE_ASSETS_DIR):
    cards/<ID>.jpg     — carta montada sobre la plantilla
    translations.json  — {"cards": {"<ID>": {"name": ..., "text": ...}}}
Si faltan, se usa la imagen del CDN de Buried Giant y el texto original en inglés.

Uso:
    python send_daily_card.py

Variables de entorno requeridas (GitHub Secrets):
    TELEGRAM_BOT_TOKEN   — token del bot
    TELEGRAM_CHAT_ID     — canal/grupo destino

Variables opcionales:
    TELEGRAM_THREAD_ID   — ID del tema en grupos con temas
    PRIVATE_ASSETS_DIR   — carpeta de los recursos privados (por defecto, private)
"""

import html
import json
import logging
import mimetypes
import os
import random
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

# ── Logging ──────────────────────────────────────────────────────────────────
# Los registros de Actions son públicos: nunca registrar la traducción.

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(message)s",
    level=logging.INFO,
)
log = logging.getLogger(__name__)

# ── Config ────────────────────────────────────────────────────────────────────

TOKEN      = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT_ID    = os.environ.get("TELEGRAM_CHAT_ID", "")
THREAD_ID  = os.environ.get("TELEGRAM_THREAD_ID", "")   # topic General = 143
PRIVATE_DIR = Path(os.environ.get("PRIVATE_ASSETS_DIR", "private"))

NEW_FOUNDATIONS = "oath-newfoundations"
BASE_GAME = "oathbasegame"
BASE_CARDS_FILE = Path("oath_cards.json")
DEFAULT_CARDS_FILE = Path("local_cards/new-foundations/cards.json")
HISTORY_FILE = Path("history.json")
# Habitantes del juego base que New Foundations convierte en edificios.
EDIFICE_CONVERSIONS = {"094", "110", "174"}
TRANSLATION_NOTE = "(traducción fanmade xer, puede tener errores)"
JPEG_SIGNATURE = b"\xff\xd8\xff"
CAPTION_LIMIT = 1024

SUIT_EMOJI = {
    "Order": "⚔️", "Arcane": "✨", "Beast": "🐾",
    "Nomad": "🏕️", "Hearth": "🏠", "Discord": "💀",
}

# ── Cargar cartas ─────────────────────────────────────────────────────────────

def _read_json(path: Path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def build_pool(root: Path = Path(".")) -> list[dict]:
    """
    Construye el pool diario, en un orden estable:
      1. habitantes del juego base (OATH-001 a OATH-198) que NF no retira;
      2. habitantes propios de NF, sin los objetivos de Oathkeeper;
      3. caras de edificios (cada cara cuenta como una carta).
    Una carta de NF numerada OATH-NNN-NF revisa y retira a la OATH-NNN del base.
    """
    base = _read_json(root / BASE_CARDS_FILE)
    nf = [c for c in _read_json(root / DEFAULT_CARDS_FILE) if c.get("product") == NEW_FOUNDATIONS]

    retired = set(EDIFICE_CONVERSIONS)
    nf_denizens, edifices = [], []
    for card in nf:
        if match := re.fullmatch(r"OATH-(\d{3})-NF", card.get("id", "")):
            retired.add(match.group(1))
            if "Oathkeeper Goal" not in (card.get("tags") or []):
                nf_denizens.append(card)
        elif re.fullmatch(r"OATH-E\d{2}[ab]-NF", card.get("id", "")):
            edifices.append(card)

    kept_base = [
        card for card in base
        if card.get("product") == BASE_GAME
        and (match := re.fullmatch(r"OATH-(\d{3})", card.get("id", "")))
        and 1 <= int(match.group(1)) <= 198
        and match.group(1) not in retired
    ]

    pool = []
    for card in kept_base + nf_denizens + edifices:
        image_url = card.get("source_image") or card.get("image") or ""
        if not (card.get("name") and image_url.startswith("https://")):
            continue
        pool.append({
            "id": card["id"],
            "name": card["name"].removesuffix(" (NF)"),
            "text": card.get("description") or card.get("text") or "",
            "tags": card.get("tags") or [],
            "image_url": image_url,
        })
    return pool


def load_translations(private_dir: Path) -> dict:
    """Traducciones privadas por ID; vacío si no están disponibles."""
    try:
        cards = _read_json(private_dir / "translations.json")["cards"]
    except FileNotFoundError:
        log.warning("No hay traducciones privadas; se usará el texto en inglés.")
        return {}
    except (OSError, ValueError, KeyError, TypeError) as error:
        log.warning("Traducciones privadas ilegibles (%s).", type(error).__name__)
        return {}
    return cards if isinstance(cards, dict) else {}


# ── Elegir carta del día ──────────────────────────────────────────────────────

def pick_card(cards: list[dict], today: date | None = None) -> dict:
    """
    Elige la carta del día de forma determinista por fecha, sin repetir.
    Recorre el pool en ciclos de len(cards) días; cada ciclo es una permutación
    distinta, así que ninguna carta se repite dentro del mismo ciclo.
    """
    today = today or date.today()
    cycle, position = divmod(today.toordinal(), len(cards))
    order = list(range(len(cards)))
    random.Random(cycle).shuffle(order)
    card = cards[order[position]]
    log.info(f"Carta del día ({today}): {card['id']} — {card['name']}")
    return card


# ── Formateo del mensaje ──────────────────────────────────────────────────────

SYMBOL_MAP = {
    "symbol:favor":       "🪙",
    "symbol:favorb":      "🔥🪙",
    "symbol:secret":      "📖",
    "symbol:secretb":     "🔥📖",
    "symbol:supply":      "📦",
    "symbol:diceb":       "🎲",
    "symbol:dicer":       "🎲",
    "symbol:dicep":       "🟪🎲",
    "symbol:sword":       "🗡️",
    "symbol:swordh":      "🗡️◌",
    "symbol:shield":      "🛡️",
    "symbol:skull":       "☠️",
    "symbol:suit-order":  "⚔️",
    "symbol:suit-arcane": "✨",
    "symbol:suit-beast":  "🐾",
    "symbol:suit-nomad":  "🏕️",
    "symbol:suit-hearth": "🏠",
    "symbol:suit-discord":"💀",
    "symbol:legacy-favor": "🏳️🪙",
    "symbol:legacy-secret": "🏳️📖",
    "symbol:legacy-sites": "🗺️",
    "symbol:legacy-scepter": "🔱",
    "symbol:legacy-suit": "🎴",
    "symbol:legacy-relic": "🏺",
    "symbol:chancellor": "👑",
}

def format_rules_text(text: str) -> str:
    """Convierte el texto de reglas (inglés del catálogo o español de CBCT) a HTML de Telegram."""
    text = html.escape(text, quote=False)
    # Símbolos: `symbol:favor` (catálogo) y {favor} (traducción)
    text = re.sub(r"`(symbol:[^`]+)`", lambda m: SYMBOL_MAP.get(m.group(1), f"[{m.group(1)}]"), text)
    text = re.sub(
        r"\{([a-z-]+)\}",
        lambda m: SYMBOL_MAP.get(f"symbol:{m.group(1)}", f"[{m.group(1)}]"),
        text,
    )
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)   # **negrita**
    text = re.sub(r"\*(.+?)\*", r"<i>\1</i>", text)         # *cursiva*
    text = re.sub(r"(?<!\w)_(.+?)_(?!\w)", r"<i>\1</i>", text)  # _cursiva_
    return text


def _visible_length(caption: str) -> int:
    return len(html.unescape(re.sub(r"<[^>]+>", "", caption)))


def format_caption(card: dict, translation: dict | None = None) -> str:
    """Genera el caption HTML: en español si hay traducción, si no en inglés."""
    cid = html.escape(card["id"])
    suit = next((SUIT_EMOJI[t] for t in card.get("tags", []) if t in SUIT_EMOJI), "")
    prefix = f"{suit} " if suit else ""
    english_name = html.escape(card["name"])

    if translation and translation.get("name") and translation.get("text"):
        title = [f"{prefix}<b>{html.escape(translation['name'])}</b>", f"<i>{english_name}</i> · <code>{cid}</code>"]
        text = translation["text"]
        note = f"<i>{html.escape(TRANSLATION_NOTE)}</i>"
    else:
        title = [f"{prefix}<b>{english_name}</b>  <code>{cid}</code>"]
        text = card.get("text", "")
        note = ""

    def build(body: str) -> str:
        lines = ["🃏 <b>La Carta del Día · New Foundations</b>", "", *title]
        if body:
            lines += ["", body]
        if note:
            lines += ["", note]
        return "\n".join(lines)

    caption = build(format_rules_text(text))
    # Límite de Telegram: recortar el texto sin romper etiquetas HTML.
    while _visible_length(caption) > CAPTION_LIMIT and text:
        text = text[: max(0, len(text) - 40)].rsplit(" ", 1)[0]
        caption = build(format_rules_text(text) + "…")
    return caption


# ── Envío a Telegram (sin dependencias externas, solo stdlib) ─────────────────

TELEGRAM_API = "https://api.telegram.org/bot{token}/{method}"


def _api_call(token: str, method: str, data: dict, files: dict | None = None) -> dict:
    """
    Llama a la Bot API de Telegram.
    Si se pasa `files`, hace multipart/form-data (para enviar bytes).
    Si no, hace application/x-www-form-urlencoded.
    """
    url = TELEGRAM_API.format(token=token, method=method)

    if files:
        # Multipart manual con stdlib
        boundary = "----TelegramBotBoundary"
        body_parts = []

        for key, value in data.items():
            body_parts.append(
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{key}"\r\n\r\n'
                f"{value}\r\n"
            )

        for field_name, (filename, content_bytes, content_type) in files.items():
            header = (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'
                f"Content-Type: {content_type}\r\n\r\n"
            )
            body_parts_bytes = b"".join(p.encode() for p in body_parts)
            body_parts_bytes += header.encode() + content_bytes + b"\r\n"
            body_parts_bytes += f"--{boundary}--\r\n".encode()

            req = urllib.request.Request(
                url,
                data=body_parts_bytes,
                headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read())

    # Formulario normal
    encoded = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(url, data=encoded, method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read())


def download_image(url: str) -> bytes:
    """Descarga una imagen desde una URL y devuelve los bytes."""
    req = urllib.request.Request(url, headers={"User-Agent": "OathBot/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read()


def mounted_image(card_id: str, private_dir: Path) -> bytes | None:
    """Carta ya montada sobre la plantilla, desde el repositorio privado."""
    try:
        image_bytes = (private_dir / "cards" / f"{card_id}.jpg").read_bytes()
    except FileNotFoundError:
        log.warning("No hay imagen montada para %s.", card_id)
        return None
    except OSError as error:
        log.warning("No se pudo leer la imagen montada (%s).", type(error).__name__)
        return None
    if not image_bytes.startswith(JPEG_SIGNATURE):
        log.warning("La imagen montada de %s no es un JPEG válido.", card_id)
        return None
    return image_bytes


def send_card(
    token: str,
    chat_id: str,
    card: dict,
    thread_id: str = "",
    private_dir: Path = PRIVATE_DIR,
    translation: dict | None = None,
) -> bool:
    """
    Envía la carta como foto a Telegram.
    Estrategia:
      1. Subir la carta montada del repositorio privado.
      2. Si no está o Telegram la rechaza, enviar la URL del CDN de Buried Giant.
      3. Si Telegram rechaza la URL, descargarla del CDN y subirla.
    thread_id: si se especifica, publica en ese topic del grupo.
    Returns True si el envío fue exitoso.
    """
    image_url = card["image_url"]
    base_params = {
        "chat_id":    chat_id,
        "caption":    format_caption(card, translation),
        "parse_mode": "HTML",
    }
    if thread_id:
        base_params["message_thread_id"] = thread_id

    def try_photo(params: dict, files: dict | None = None) -> bool:
        try:
            result = _api_call(token, "sendPhoto", params, files=files)
        except urllib.error.HTTPError as error:
            if error.code == 400:
                log.info("Telegram rechazó la foto (HTTP 400).")
                return False
            raise
        if result.get("ok"):
            return True
        if result.get("error_code", 400) != 400:
            raise ValueError("Telegram devolvió un error ajeno a la foto")
        return False

    try:
        mounted = mounted_image(card["id"], private_dir)
        if mounted and try_photo(base_params, {"photo": (f'{card["id"]}.jpg', mounted, "image/jpeg")}):
            log.info("Enviada la carta montada.")
            return True

        if try_photo({**base_params, "photo": image_url}):
            log.info("Enviado correctamente por URL del CDN.")
            return True

        try:
            image_bytes = download_image(image_url)
        except OSError as error:
            log.warning("No se pudo descargar la imagen del CDN (%s).", type(error).__name__)
        else:
            extension = Path(urllib.parse.urlsplit(image_url).path).suffix.lower()
            filename = f'{card["id"]}{extension}'
            content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
            if try_photo(base_params, {"photo": (filename, image_bytes, content_type)}):
                log.info("Enviado correctamente como fichero del CDN.")
                return True
    except (OSError, ValueError) as error:
        # Si Telegram no confirma el resultado, otro intento podría duplicar el envío.
        log.error("Error en el envío a Telegram (%s).", type(error).__name__)
    return False


def already_sent_today(history_file: Path = HISTORY_FILE, today: date | None = None) -> bool:
    """Indica si el historial ya registra una carta enviada hoy.

    GitHub retrasa a veces las ejecuciones programadas hasta el día siguiente;
    sin esta comprobación, la ejecución atrasada y la del día enviarían la misma carta.
    """
    today = today or date.today()
    try:
        history = _read_json(history_file)
    except (OSError, ValueError):
        return False
    return any(entry.get("date") == today.isoformat() for entry in history or [])


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    # Validar config
    if not TOKEN:
        log.error("Falta TELEGRAM_BOT_TOKEN")
        sys.exit(1)
    if not CHAT_ID:
        log.error("Falta TELEGRAM_CHAT_ID")
        sys.exit(1)

    if already_sent_today():
        log.info("La carta de hoy ya se envió; no se repite.")
        return

    cards = build_pool()
    log.info(f"Pool diario: {len(cards)} cartas")
    if not cards:
        log.error("El pool diario está vacío.")
        sys.exit(1)
    card = pick_card(cards)
    translation = load_translations(PRIVATE_DIR).get(card["id"])
    if not translation:
        log.warning("Sin traducción para %s; se envía en inglés.", card["id"])
    ok = send_card(TOKEN, CHAT_ID, card, THREAD_ID, private_dir=PRIVATE_DIR, translation=translation)

    if not ok:
        log.error("No se pudo enviar la carta.")
        sys.exit(1)

    # Devolver el ID de la carta para que el workflow lo use en el commit
    print(card["id"])


if __name__ == "__main__":
    main()
