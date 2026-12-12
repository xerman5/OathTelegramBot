import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import send_daily_card as daily


class DailyCardTests(unittest.TestCase):
    def setUp(self):
        self.card = {
            "id": "OATH-005-NF", "name": "Keep", "text": "Do not burn `symbol:favor`.",
            "tags": ["New Foundations", "Order"], "image_url": "https://example.test/keep.webp",
        }
        self.translation = {"name": "Torre <del> homenaje", "text": "No quemes {favor}. *Nunca.*"}

    def write_catalogs(self, root: Path) -> None:
        def nf(card_id, *tags):
            return {
                "id": card_id, "name": f"{card_id} (NF)", "text": "t", "tags": ["New Foundations", *tags],
                "product": daily.NEW_FOUNDATIONS, "source_image": f"https://example.test/{card_id}.webp",
            }

        def base(card_id, product=daily.BASE_GAME):
            return {"id": card_id, "name": card_id, "description": "d", "product": product,
                    "image": f"https://example.test/{card_id}.webp"}

        (root / "local_cards/new-foundations").mkdir(parents=True)
        (root / daily.BASE_CARDS_FILE).write_text(json.dumps([
            base("OATH-001"), base("OATH-005"), base("OATH-094"), base("OATH-199", "denizen-deck"),
            base("OATH-S01"), base("OATH-R01"),
        ]))
        (root / daily.DEFAULT_CARDS_FILE).write_text(json.dumps([
            nf("OATH-005-NF", "Order"), nf("OATH-263-NF", "Oathkeeper Goal"), nf("OATH-E01a-NF", "Edifice"),
            nf("OATH-S01-NF", "Site"), nf("OATH-R01-NF", "Relic"), nf("OATH-L01-NF", "Legacy"),
        ]))

    def test_pool_keeps_retained_base_nf_denizens_and_edifices_only(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_catalogs(root)
            pool = daily.build_pool(root)
        self.assertEqual([c["id"] for c in pool], ["OATH-001", "OATH-005-NF", "OATH-E01a-NF"])
        self.assertEqual(pool[1]["name"], "OATH-005-NF")
        self.assertEqual(pool[1]["image_url"], "https://example.test/OATH-005-NF.webp")

    def test_real_catalogs_give_the_agreed_pool(self):
        pool = daily.build_pool()
        ids = [c["id"] for c in pool]
        self.assertEqual(len(ids), 255)
        self.assertEqual(len(set(ids)), 255)
        self.assertFalse([i for i in ids if "-S" in i or "-R" in i or "263" in i])

    def test_no_repeats_within_a_cycle(self):
        cards = [{"id": str(n), "name": str(n)} for n in range(30)]
        start = date(2027, 1, 1)
        cycle_start = start - timedelta(days=start.toordinal() % 30)
        picked = [daily.pick_card(cards, cycle_start + timedelta(days=n))["id"] for n in range(30)]
        self.assertEqual(len(set(picked)), 30)
        self.assertEqual(daily.pick_card(cards, start), daily.pick_card(cards, start))

    def test_mounted_image_and_spanish_caption_are_sent_first(self):
        image = daily.JPEG_SIGNATURE + b"test"
        with tempfile.TemporaryDirectory() as directory:
            private = Path(directory)
            (private / "cards").mkdir()
            (private / "cards" / "OATH-005-NF.jpg").write_bytes(image)
            with (
                patch.object(daily, "download_image") as download,
                patch.object(daily, "_api_call", return_value={"ok": True}) as api_call,
            ):
                self.assertTrue(daily.send_card("token", "chat", self.card, private_dir=private,
                                                translation=self.translation))
        download.assert_not_called()
        self.assertEqual(api_call.call_count, 1)
        self.assertEqual(api_call.call_args.kwargs["files"]["photo"], ("OATH-005-NF.jpg", image, "image/jpeg"))
        caption = api_call.call_args.args[2]["caption"]
        self.assertIn("<b>Torre &lt;del&gt; homenaje</b>", caption)
        self.assertIn("No quemes 🪙. <i>Nunca.</i>", caption)
        self.assertIn("<i>Keep</i>", caption)
        self.assertTrue(caption.endswith(f"<i>{daily.TRANSLATION_NOTE}</i>"))

    def test_without_private_assets_falls_back_to_cdn_in_english(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(daily, "_api_call", return_value={"ok": True}) as api_call:
                self.assertTrue(daily.send_card("token", "chat", self.card, private_dir=Path(directory)))
        params = api_call.call_args.args[2]
        self.assertEqual(params["photo"], self.card["image_url"])
        self.assertIn("Do not burn 🪙.", params["caption"])
        self.assertNotIn("fanmade", params["caption"])
        self.assertEqual(daily.load_translations(Path(directory)), {})

    def test_rejected_mounted_image_then_cdn_url(self):
        with tempfile.TemporaryDirectory() as directory:
            private = Path(directory)
            (private / "cards").mkdir()
            (private / "cards" / "OATH-005-NF.jpg").write_bytes(daily.JPEG_SIGNATURE)
            with patch.object(daily, "_api_call", side_effect=[{"ok": False}, {"ok": True}]) as api_call:
                self.assertTrue(daily.send_card("token", "chat", self.card, private_dir=private))
        self.assertEqual(api_call.call_args.args[2]["photo"], self.card["image_url"])

    def test_caption_respects_telegram_limit(self):
        caption = daily.format_caption(self.card, {"name": "N", "text": "**palabra** " * 200})
        self.assertLessEqual(daily._visible_length(caption), daily.CAPTION_LIMIT)
        self.assertEqual(caption.count("<b>"), caption.count("</b>"))
        self.assertIn("…", caption)
