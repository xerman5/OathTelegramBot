"""
welcome_new_members.py
----------------------
Script de un solo disparo: lee de Telegram las altas recientes del grupo, envía un
único saludo con todas ellas al tema Bienvenida y termina. GitHub Actions lo ejecuta
cada 30 minutos, así que las entradas que llegan juntas comparten saludo.

Telegram guarda las actualizaciones pendientes 24 horas. Solo se confirman después
de enviar el saludo: si el envío falla, la siguiente ejecución lo vuelve a intentar.
Las altas se detectan por el mensaje de servicio «X se ha unido» y, si el bot es
administrador, por las actualizaciones chat_member, que llegan aunque el grupo
oculte esos mensajes.

Shieldy pide un captcha a quien entra y expulsa a quien no lo resuelve. Por eso las
actualizaciones de los últimos SETTLE_SECONDS esperan a la siguiente ejecución: para
entonces quien no pasó el captcha ya ha salido y no se le saluda.

Uso:
    python welcome_new_members.py             # saluda y confirma las actualizaciones
    python welcome_new_members.py --dry-run   # muestra el saludo sin enviar ni confirmar
    python welcome_new_members.py --check     # diagnóstico: bot, webhook, grupo; no toca las altas
    python welcome_new_members.py --test-send # envía un saludo de ejemplo al bot mismo,
                                              # sin leer ni confirmar las altas

Variables de entorno requeridas (GitHub Secrets):
    TELEGRAM_BOT_TOKEN   — token del bot
    TELEGRAM_CHAT_ID     — grupo destino

El saludo va al tema Bienvenida, que es el tema General del grupo renombrado
(ID 1). No usa TELEGRAM_THREAD_ID: ese es el tema de la carta diaria.
"""

import html
import json
import logging
import os
import sys
import time
import urllib.error

from send_daily_card import _api_call

# ── Logging ──────────────────────────────────────────────────────────────────
# Los registros de Actions son públicos: nunca registrar nombres de usuario.

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(message)s",
    level=logging.INFO,
)
log = logging.getLogger(__name__)

ALLOWED_UPDATES = ["message", "chat_member"]
MEMBER_STATUSES = {"creator", "administrator", "member"}
SETTLE_SECONDS = 5 * 60  # margen para el captcha de Shieldy
# Bienvenida es el tema General renombrado (ID 1). Telegram rechaza message_thread_id=1:
# los mensajes enviados sin tema llegan a él.

WELCOME_ONE = (
    "Hola {names}. Te damos la bienvenida al grupo. Aquí nos encanta {oath} y {other_games} "
    "como {others}... ya ves por dónde vamos. Hay topics "
    "para distintas provincias de España por si quieres programar una partida. "
    "Diviértete, mantén siempre respeto y comparte tu amor por los juegos de mesa. "
    "Disfruta."
)
WELCOME_MANY = (
    "Hola {names}. Os damos la bienvenida al grupo. Aquí nos encanta {oath} y {other_games} "
    "como {others}... ya veis por dónde vamos. Hay topics "
    "para distintas provincias de España por si queréis programar una partida. "
    "Divertíos, mantened siempre respeto y compartid vuestro amor por los juegos de mesa. "
    "Disfrutad."
)

# Temas de cada juego: ID del tema (el número final de su enlace; en Telegram Web,
# el que sigue al guion bajo). Oath no tiene tema: es el propio grupo. Los juegos sin
# tema propio se comentan en «Otros juegos». Solo se guarda el
# número; el enlace se construye con TELEGRAM_CHAT_ID. Sin ID, el nombre va sin enlace.
GAMES = ["Oath", "Root", "Arcs", "Pax Pamir", "John Company"]
GAME_TOPICS: dict[str, int] = {
    "Root": 4517,
    "Arcs": 4173,
    "Pax Pamir": 5240,
    "John Company": 1342,
    "otros juegos": 1342,
}


# ── Lectura de altas ──────────────────────────────────────────────────────────

def fetch_updates(token: str) -> list[dict]:
    """Actualizaciones pendientes, sin esperar a que lleguen otras."""
    try:
        result = _api_call(token, "getUpdates", {
            "timeout": 0,
            "allowed_updates": json.dumps(ALLOWED_UPDATES),
        })
    except urllib.error.HTTPError as error:
        if error.code == 409:
            raise RuntimeError("El bot tiene un webhook activo: getUpdates no está disponible") from error
        raise
    if not result.get("ok"):
        raise RuntimeError(f"Telegram rechazó getUpdates (error {result.get('error_code')})")
    return result.get("result", [])


def confirm_updates(token: str, last_update_id: int) -> None:
    """Marca como leídas todas las actualizaciones hasta last_update_id incluida."""
    _api_call(token, "getUpdates", {"offset": last_update_id + 1, "limit": 1, "timeout": 0})


def same_chat(chat: dict, chat_id: str) -> bool:
    """TELEGRAM_CHAT_ID puede ser el ID numérico o el @nombre público del grupo."""
    if str(chat.get("id")) == chat_id:
        return True
    username = chat.get("username")
    return bool(username) and chat_id.lstrip("@").lower() == username.lower()


def is_member(chat_member: dict) -> bool:
    status = chat_member.get("status")
    return status in MEMBER_STATUSES or (status == "restricted" and chat_member.get("is_member", False))


def new_members(updates: list[dict], chat_id: str) -> list[dict]:
    """
    Personas que han entrado en el grupo, en orden de llegada y sin repetir.
    Se ignoran los bots y quien ha vuelto a salir antes del saludo.
    """
    members: dict[int, dict] = {}
    for update in updates:
        message = update.get("message") or {}
        if message and same_chat(message.get("chat", {}), chat_id):
            for user in message.get("new_chat_members", []):
                if not user.get("is_bot"):
                    members.setdefault(user["id"], user)
            left = message.get("left_chat_member")
            if left:
                members.pop(left["id"], None)

        change = update.get("chat_member") or {}
        if change and same_chat(change.get("chat", {}), chat_id):
            user = change.get("new_chat_member", {}).get("user", {})
            if not user or user.get("is_bot"):
                continue
            was_in = is_member(change.get("old_chat_member", {}))
            now_in = is_member(change.get("new_chat_member", {}))
            if now_in and not was_in:
                members.setdefault(user["id"], user)
            elif was_in and not now_in:
                members.pop(user["id"], None)
    return list(members.values())


def describe(updates: list[dict], chat_id: str) -> str:
    """Recuento por tipo, sin nombres, para diagnosticar altas no detectadas."""
    counts: dict[str, int] = {}
    for update in updates:
        message = update.get("message") or {}
        change = update.get("chat_member") or {}
        chat = (message or change).get("chat", {})
        if not same_chat(chat, chat_id):
            kind = "otro chat"
        elif message.get("new_chat_members"):
            kind = "mensaje de alta"
        elif message.get("left_chat_member"):
            kind = "mensaje de salida"
        elif message:
            kind = "mensaje"
        elif change:
            old = change.get("old_chat_member", {}).get("status")
            new = change.get("new_chat_member", {}).get("status")
            kind = f"chat_member {old}->{new}"
        else:
            kind = "otro"
        counts[kind] = counts.get(kind, 0) + 1
    return ", ".join(f"{kind}: {n}" for kind, n in sorted(counts.items())) or "ninguna"


def settled(updates: list[dict], now: float) -> list[dict]:
    """
    Actualizaciones anteriores a la primera demasiado reciente. Telegram las entrega
    en orden y la confirmación es acumulativa, así que se corta ahí.
    """
    ready = []
    for update in updates:
        event = update.get("message") or update.get("chat_member") or {}
        if now - event.get("date", 0) < SETTLE_SECONDS:
            break
        ready.append(update)
    return ready


# ── Saludo ────────────────────────────────────────────────────────────────────

def mention(user: dict) -> str:
    """@usuario si lo tiene; si no, su nombre enlazado a su perfil."""
    if user.get("username"):
        return "@" + html.escape(user["username"])
    name = " ".join(filter(None, [user.get("first_name"), user.get("last_name")])) or "persona nueva"
    return f'<a href="tg://user?id={user["id"]}">{html.escape(name)}</a>'


def topic_url(chat_id: str, topic_id: int) -> str:
    """Enlace a un tema: t.me/<usuario>/<tema> si el grupo es público, t.me/c/... si no."""
    if chat_id.startswith("@"):
        return f"https://t.me/{chat_id[1:]}/{topic_id}"
    return f"https://t.me/c/{chat_id.removeprefix('-100')}/{topic_id}"


def game_link(game: str, chat_id: str) -> str:
    topic_id = GAME_TOPICS.get(game)
    if not topic_id or not chat_id:
        return game
    return f'<a href="{topic_url(chat_id, topic_id)}">{game}</a>'


def format_welcome(users: list[dict], chat_id: str = "") -> str:
    mentions = [mention(user) for user in users]
    names = mentions[0] if len(mentions) == 1 else ", ".join(mentions[:-1]) + " y " + mentions[-1]
    games = [game_link(game, chat_id) for game in GAMES]
    template = WELCOME_ONE if len(users) == 1 else WELCOME_MANY
    return template.format(names=names, oath=games[0], others=", ".join(games[1:]),
                           other_games=game_link("otros juegos", chat_id))


def send_welcome(token: str, chat_id: str, text: str) -> bool:
    params = {
        "chat_id": chat_id, "text": text, "parse_mode": "HTML",
        "link_preview_options": json.dumps({"is_disabled": True}),
    }
    try:
        result = _api_call(token, "sendMessage", params)
    except (OSError, ValueError) as error:
        log.error("Error al enviar el saludo (%s).", type(error).__name__)
        return False
    if not result.get("ok"):
        log.error("Telegram rechazó el saludo (error %s).", result.get("error_code"))
        return False
    return True


# ── Main ──────────────────────────────────────────────────────────────────────

def check(token: str, chat_id: str) -> int:
    """Diagnóstico sin nombres de miembros: no lee ni confirma las altas pendientes."""
    me = _api_call(token, "getMe", {}).get("result", {})
    log.info("Bot: lee todos los mensajes del grupo (privacidad desactivada): %s.",
             me.get("can_read_all_group_messages"))
    hook = _api_call(token, "getWebhookInfo", {}).get("result", {})
    log.info("Webhook configurado: %s. Actualizaciones pendientes: %s. Suscritas: %s.",
             bool(hook.get("url")), hook.get("pending_update_count"),
             hook.get("allowed_updates", "por defecto"))
    chat = _api_call(token, "getChat", {"chat_id": chat_id})
    if not chat.get("ok"):
        log.error("getChat falló (error %s): TELEGRAM_CHAT_ID no corresponde a un chat del bot.",
                  chat.get("error_code"))
        return 1
    info = chat.get("result", {})
    log.info("Grupo: tipo %s, con temas: %s, el ID coincide con TELEGRAM_CHAT_ID: %s.",
             info.get("type"), info.get("is_forum", False), same_chat(info, chat_id))
    member = _api_call(token, "getChatMember", {"chat_id": chat_id, "user_id": me.get("id")})
    status = member.get("result", {})
    log.info("Estado del bot en el grupo: %s.", status.get("status"))
    return 0


def send_test(token: str, chat_id: str) -> int:
    """Saludo de ejemplo que menciona al propio bot, para no nombrar a nadie real."""
    me = _api_call(token, "getMe", {}).get("result", {})
    if not me.get("username"):
        log.error("No se pudo leer el usuario del bot.")
        return 1
    if not send_welcome(token, chat_id, format_welcome([me], chat_id)):
        return 1
    log.info("Saludo de prueba enviado.")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    dry_run = "--dry-run" in args
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()  # un espacio en el secreto impediría reconocer el grupo
    if not token or not chat_id:
        log.error("Faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID")
        return 1

    if "--check" in args:
        return check(token, chat_id)

    if "--test-send" in args:
        return send_test(token, chat_id)

    pending = fetch_updates(token)
    updates = settled(pending, time.time())
    if len(updates) < len(pending):
        log.info("%d actualizaciones recientes esperan a la próxima ejecución.", len(pending) - len(updates))
    if not updates:
        log.info("No hay actualizaciones listas.")
        return 0

    users = new_members(updates, chat_id)
    log.info("%d actualizaciones, %d altas nuevas.", len(updates), len(users))
    log.info("Tipos: %s.", describe(updates, chat_id))

    if dry_run:
        print(format_welcome(users, chat_id) if users else "Nadie a quien saludar.")
        return 0

    if users and not send_welcome(token, chat_id, format_welcome(users, chat_id)):
        return 1  # sin confirmar: la próxima ejecución lo reintenta

    confirm_updates(token, max(update["update_id"] for update in updates))
    if users:
        log.info("Saludo enviado.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
