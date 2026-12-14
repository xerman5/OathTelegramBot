import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import welcome_new_members as welcome

CHAT = {"id": -100123, "type": "supergroup", "username": "OathES"}


NOW = 1_800_000_000
OLD = NOW - 3600


def joined(update_id, *users, chat=CHAT, date=OLD):
    return {"update_id": update_id, "message": {"chat": chat, "date": date, "new_chat_members": list(users)}}


def member_change(update_id, user, old, new, chat=CHAT, date=OLD):
    return {"update_id": update_id, "chat_member": {
        "chat": chat, "date": date,
        "old_chat_member": {"user": user, **old},
        "new_chat_member": {"user": user, **new},
    }}


ANA = {"id": 1, "is_bot": False, "first_name": "Ana", "username": "ana_oath"}
LUIS = {"id": 2, "is_bot": False, "first_name": "Luis", "last_name": "<Pérez>"}
BOT = {"id": 3, "is_bot": True, "first_name": "Spam", "username": "spam_bot"}
LEFT = {"status": "left"}
MEMBER = {"status": "member"}


class NewMembersTests(unittest.TestCase):
    def test_service_message_and_chat_member_are_merged_without_duplicates(self):
        updates = [joined(10, ANA, BOT), member_change(11, ANA, LEFT, MEMBER), member_change(12, LUIS, LEFT, MEMBER)]
        self.assertEqual([u["id"] for u in welcome.new_members(updates, "-100123")], [1, 2])

    def test_other_chats_promotions_and_leavers_are_ignored(self):
        other = {"id": -100999, "type": "supergroup"}
        updates = [
            joined(10, ANA, chat=other),
            member_change(11, LUIS, MEMBER, {"status": "administrator"}),
            joined(12, ANA),
            member_change(13, ANA, MEMBER, LEFT),
        ]
        self.assertEqual(welcome.new_members(updates, "-100123"), [])

    def test_restricted_user_counts_only_while_member(self):
        updates = [member_change(10, LUIS, LEFT, {"status": "restricted", "is_member": True})]
        self.assertEqual(len(welcome.new_members(updates, "@oathes")), 1)
        updates = [member_change(10, LUIS, LEFT, {"status": "restricted", "is_member": False})]
        self.assertEqual(welcome.new_members(updates, "@oathes"), [])


class FormatWelcomeTests(unittest.TestCase):
    def test_single_user_gets_singular_text(self):
        text = welcome.format_welcome([ANA])
        self.assertTrue(text.startswith("Hola @ana_oath. Te damos la bienvenida al grupo."))
        self.assertIn("ya ves por dónde vamos", text)
        self.assertTrue(text.endswith("Disfruta."))

    def test_several_users_get_plural_text_and_escaped_link(self):
        text = welcome.format_welcome([ANA, LUIS, {"id": 4, "first_name": "Eva", "username": "eva"}])
        self.assertTrue(text.startswith(
            'Hola @ana_oath, <a href="tg://user?id=2">Luis &lt;Pérez&gt;</a> y @eva. Os damos la bienvenida'))
        self.assertIn("por si queréis programar una partida", text)
        self.assertTrue(text.endswith("Disfrutad."))

    def test_games_with_topic_link_to_it(self):
        with patch.dict(welcome.GAME_TOPICS, {"Oath": 7, "Arcs": 9, "otros juegos": 5}, clear=True):
            private = welcome.format_welcome([ANA], "-100123")
            public = welcome.format_welcome([ANA], "@OathES")
        self.assertIn('nos encanta <a href="https://t.me/c/123/7">Oath</a> y '
                      '<a href="https://t.me/c/123/5">otros juegos</a> como Root, '
                      '<a href="https://t.me/c/123/9">Arcs</a>, Pax Pamir, John Company...', private)
        self.assertIn('<a href="https://t.me/OathES/7">Oath</a>', public)

    def test_games_without_topic_stay_plain(self):
        with patch.dict(welcome.GAME_TOPICS, {}, clear=True):
            text = welcome.format_welcome([ANA], "-100123")
        self.assertIn("nos encanta Oath y otros juegos como Root, Arcs, Pax Pamir, John Company...", text)


class MainTests(unittest.TestCase):
    ENV = {"TELEGRAM_BOT_TOKEN": "t", "TELEGRAM_CHAT_ID": "-100123", "TELEGRAM_THREAD_ID": "143"}  # tema de la carta, no se usa

    def run_main(self, updates, send_ok=True, argv=()):
        calls = []

        def fake_api(token, method, data, files=None):
            calls.append((method, data))
            if method == "getMe":
                return {"ok": True, "result": {"id": 99, "is_bot": True, "username": "oath_bot"}}
            if method == "getUpdates":
                return {"ok": True, "result": updates if "offset" not in data else []}
            return {"ok": send_ok}

        with patch.dict(welcome.os.environ, self.ENV, clear=True), \
             patch.object(welcome, "_api_call", side_effect=fake_api), \
             patch.object(welcome.time, "time", return_value=NOW), \
             redirect_stdout(io.StringIO()) as out:
            code = welcome.main(list(argv))
        return code, calls, out.getvalue()

    def test_sends_one_greeting_to_welcome_topic_and_confirms(self):
        code, calls, _ = self.run_main([joined(10, ANA), member_change(11, LUIS, LEFT, MEMBER)])
        self.assertEqual(code, 0)
        self.assertEqual([m for m, _ in calls], ["getUpdates", "sendMessage", "getUpdates"])
        self.assertNotIn("message_thread_id", calls[1][1])
        self.assertIn("Os damos la bienvenida", calls[1][1]["text"])
        self.assertEqual(calls[2][1]["offset"], 12)

    def test_failed_send_leaves_updates_unconfirmed(self):
        code, calls, _ = self.run_main([joined(10, ANA)], send_ok=False)
        self.assertEqual(code, 1)
        self.assertEqual([m for m, _ in calls], ["getUpdates", "sendMessage"])

    def test_updates_without_joins_are_confirmed_silently(self):
        code, calls, _ = self.run_main([{"update_id": 7, "message": {"chat": CHAT, "date": OLD, "text": "hola"}}])
        self.assertEqual(code, 0)
        self.assertEqual([m for m, _ in calls], ["getUpdates", "getUpdates"])

    def test_recent_joins_wait_for_the_captcha(self):
        code, calls, _ = self.run_main([joined(10, ANA), joined(11, LUIS, date=NOW - 60)])
        self.assertEqual(code, 0)
        self.assertNotIn("Luis", calls[1][1]["text"])
        self.assertEqual(calls[2][1]["offset"], 11)

    def test_only_recent_updates_are_left_untouched(self):
        code, calls, _ = self.run_main([joined(10, ANA, date=NOW - 60)])
        self.assertEqual(code, 0)
        self.assertEqual([m for m, _ in calls], ["getUpdates"])

    def test_test_send_greets_the_bot_without_touching_updates(self):
        code, calls, _ = self.run_main([joined(10, ANA)], argv=["--test-send"])
        self.assertEqual(code, 0)
        self.assertEqual([m for m, _ in calls], ["getMe", "sendMessage"])
        self.assertTrue(calls[1][1]["text"].startswith("Hola @oath_bot. Te damos"))
        self.assertNotIn("message_thread_id", calls[1][1])

    def test_check_never_reads_or_sends(self):
        code, calls, _ = self.run_main([joined(10, ANA)], argv=["--check"])
        self.assertEqual(code, 0)
        self.assertNotIn("getUpdates", [m for m, _ in calls])
        self.assertNotIn("sendMessage", [m for m, _ in calls])

    def test_dry_run_prints_without_sending_or_confirming(self):
        code, calls, out = self.run_main([joined(10, ANA)], argv=["--dry-run"])
        self.assertEqual(code, 0)
        self.assertEqual([m for m, _ in calls], ["getUpdates"])
        self.assertIn("@ana_oath", out)


if __name__ == "__main__":
    unittest.main()
