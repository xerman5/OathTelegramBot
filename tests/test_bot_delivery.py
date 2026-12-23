import io
import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import send_daily_card as daily
import send_weekly_digestv3 as digest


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

    def test_delayed_run_does_not_resend_todays_card(self):
        with tempfile.TemporaryDirectory() as tmp:
            history = Path(tmp) / "history.json"
            history.write_text(json.dumps([{"date": "2026-12-16", "card_id": "OATH-E03b-NF"}]))
            self.assertTrue(daily.already_sent_today(history, date(2026, 12, 16)))
            self.assertFalse(daily.already_sent_today(history, date(2026, 12, 17)))
            self.assertFalse(daily.already_sent_today(Path(tmp) / "falta.json", date(2026, 12, 16)))

    def test_main_skips_sending_when_already_sent(self):
        with patch.object(daily, "TOKEN", "t"), patch.object(daily, "CHAT_ID", "c"), \
             patch.object(daily, "already_sent_today", return_value=True), \
             patch.object(daily, "send_card") as send, \
             patch("sys.stdout", new_callable=io.StringIO) as out:
            daily.main()
        send.assert_not_called()
        self.assertEqual(out.getvalue(), "")


class DigestTests(unittest.TestCase):
    def setUp(self):
        # Las noticias puntuales reales no deben colarse en las pruebas.
        extra = patch.object(digest, "EXTRA_FILE", Path("/nonexistent/digest_extra.json"))
        extra.start()
        self.addCleanup(extra.stop)
        self.wednesday = datetime(2026, 12, 9, 4, 7, tzinfo=timezone.utc)
        self.sunday = datetime(2026, 12, 16, 4, 7, tzinfo=timezone.utc)  # Miércoles siguiente
        self.official = digest.Source("Blog de Buried Giant", "official", "https://example.test/feed")
        self.creator = digest.Source("Misut Meeple", "creator", "https://example.test/misut", lang="es")
        self.leder = digest.Source("Blog de Leder Games", "leder", "https://example.test/leder")

    def news(self, source, title, link, **kwargs):
        return digest.NewsItem(source, title, link, kwargs.get("published", self.sunday - timedelta(days=1)))

    def test_weekly_cutoff_survives_delayed_runs(self):
        self.assertEqual(digest.edition_cutoff(self.sunday - timedelta(seconds=1)), self.wednesday)
        self.assertEqual(digest.edition_cutoff(self.sunday + timedelta(hours=14)), self.sunday)
        self.assertEqual(digest.edition_cutoff(self.wednesday + timedelta(days=4)), self.wednesday)
        self.assertEqual(digest.edition_label(self.sunday), "Edición del miércoles 16 de diciembre de 2026")

    def test_sources_file_is_valid(self):
        sources = digest.load_sources()
        self.assertGreaterEqual(len(sources), 40)
        self.assertEqual(len({s.name for s in sources}), len(sources))
        self.assertEqual({s.group for s in sources}, {"official", "leder", "creator", "bgg", "artist"})

    def test_categories_follow_fixed_keywords(self):
        ahoy = digest.Source("Backerkit de Ahoy", "leder", "https://example.test/ahoy", kind="backerkit")
        self.assertEqual(digest.categorize(self.official, "Christmas card"), "bgs")
        self.assertEqual(digest.categorize(self.leder, "Vast: The Mysterious Manor reprint"), "radar")
        self.assertEqual(digest.categorize(self.leder, "Holiday sale"), "leder")
        self.assertEqual(digest.categorize(ahoy, "Fulfillment begins"), "radar")
        self.assertEqual(digest.categorize(self.creator, "Reseña: John Company"), "creator")
        self.assertEqual(digest.categorize(self.creator, "Oathsworn: how to root for the heroes"), "mesa")

    def test_atom_uses_publication_date_and_skips_undated_items(self):
        raw = b'''<feed xmlns="http://www.w3.org/2005/Atom" xmlns:media="http://search.yahoo.com/mrss/">
          <entry><title>Arcs update</title><published>2026-12-01T10:00:00-05:00</published>
          <updated>2026-12-12T20:00:00Z</updated><link rel="self" href="https://example.test/feed"/>
          <link rel="alternate" href="https://example.test/news"/>
          <media:group><media:description>Video &amp; notes</media:description></media:group></entry>
          <entry><title>Old update</title><updated>2026-12-12T20:00:00Z</updated>
          <link href="https://example.test/unknown"/></entry></feed>'''
        items = digest.parse_feed(self.official, raw)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].link, "https://example.test/news")
        self.assertEqual(items[0].excerpt, "Video & notes")
        self.assertEqual(items[0].published, datetime(2026, 12, 1, 15, tzinfo=timezone.utc))
        self.assertEqual(digest.select_items(items, self.wednesday, self.sunday, []), [])

    def test_backerkit_updates_take_the_preceding_date(self):
        raw = b'''<time datetime="2025-05-19T08:28:50-07:00"></time>
          <a data-turbo-frame="_top" class="community-object-title" href="/c/projects/l/a/updates/22791">
          <p class="mb-2">Fulfillment is Complete!</p></a>
          <time datetime="2025-04-11T13:31:24-07:00"></time>
          <a class="community-object-title" href="/c/projects/l/a/updates/21011"><p>Next week</p></a>'''
        items = digest.parse_backerkit(self.leder, raw)
        self.assertEqual([i.link.rsplit("/", 1)[-1] for i in items], ["22791", "21011"])
        self.assertEqual(items[1].published, datetime(2025, 4, 11, 20, 31, 24, tzinfo=timezone.utc))

    def test_bgg_feed_is_condensed_by_thread_photos_and_videos(self):
        bgg = digest.Source("BGG · Oath", "bgg", "https://boardgamegeek.com/rss/thing/291572")
        later = self.sunday - timedelta(hours=1)
        items = [
            self.news(bgg, "Thread: Oath:: Rules:: Relics and visions", "https://boardgamegeek.com/thread/1/relics"),
            digest.NewsItem(bgg, "Reply: Oath:: Rules:: Re: Relics and visions", "https://boardgamegeek.com/thread/1/article/9#9",
                            later, "by Ana: Yes, it counts."),
            self.news(bgg, "New Image for Oath", "https://boardgamegeek.com/image/5/oath"),
            self.news(bgg, "New Image for Oath", "https://boardgamegeek.com/image/6/oath"),
            self.news(bgg, "New Video for Oath", "https://boardgamegeek.com/video/7/oath/oath-new-foundations-unboxing"),
            self.news(bgg, "Review: Oath: New Foundations:: Oath 2.0", "https://boardgamegeek.com/thread/2/oath-20"),
            self.news(bgg, "Reply: Oath: New Foundations:: Reviews:: Re: Oath 2.0", "https://boardgamegeek.com/thread/2/article/3#3"),
            self.news(bgg, "Thread: Oath:: Find Players:: Madrid", "https://boardgamegeek.com/thread/4/madrid"),
            self.news(self.creator, "Reseña: Container", "https://example.test/c"),
        ]
        grouped = {item.title: item for item in digest.group_bgg(items)}
        thread = grouped["Oath · Rules: Relics and visions"]
        self.assertEqual(thread.link, "https://boardgamegeek.com/thread/1")
        self.assertEqual(thread.published, later)
        self.assertTrue(thread.excerpt.startswith("Hilo nuevo. 2 mensajes nuevos. Último: by Ana"))
        self.assertEqual(grouped["2 fotos nuevas de Oath"].link, "https://boardgamegeek.com/boardgame/291572/images")
        self.assertIn("Vídeo de Oath: oath new foundations unboxing", grouped)
        review = grouped["Oath: New Foundations · Reseña: Oath 2.0"]
        self.assertEqual((review.link, review.category), ("https://boardgamegeek.com/thread/2", "bgg"))
        self.assertTrue(review.excerpt.startswith("Hilo nuevo. 2 mensajes nuevos."))
        self.assertEqual(len(grouped), 5)

    def test_youtube_search_keeps_our_games_and_hides_the_key(self):
        response = json.dumps({"items": [
            {"id": {"videoId": "a1"}, "snippet": {"title": "Oath New Foundations &#39;review&#39;", "channelTitle": "Canal",
                                                  "publishedAt": "2026-12-14T10:00:00Z", "description": "d"}},
            {"id": {"videoId": "b2"}, "snippet": {"title": "How to root tomatoes", "channelTitle": "Huerto",
                                                  "publishedAt": "2026-12-14T10:00:00Z"}},
            {"id": {"videoId": "c3"}, "snippet": {"title": "Arcs in 60 seconds #shorts", "channelTitle": "X",
                                                  "publishedAt": "2026-12-14T10:00:00Z"}},
        ]}).encode()
        opened = []

        class Response(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_urlopen(request, timeout):
            opened.append(request)
            return Response(response)

        with patch.object(digest, "YOUTUBE_QUERIES", ("Oath board game",)), patch.object(digest.urllib.request, "urlopen", fake_urlopen):
            items = digest.search_youtube("secret", self.wednesday, self.sunday)
        self.assertEqual([(i.title, i.link, i.source.name, i.category) for i in items],
                         [("Oath New Foundations 'review'", "https://www.youtube.com/watch?v=a1", "Canal", "creator")])
        self.assertNotIn("secret", opened[0].full_url)
        self.assertEqual(opened[0].get_header("X-goog-api-key"), "secret")

    def test_youtube_api_data_is_pruned_after_thirty_days(self):
        old, recent = self.sunday - timedelta(days=31), self.sunday - timedelta(days=7)
        history = [
            {"cutoff": old.isoformat(), "items": [{"title": "v", "link": "l", "origin": "youtube_api"}, {"title": "rss", "link": "r"}]},
            {"cutoff": recent.isoformat(), "items": [{"title": "v", "link": "l", "origin": "youtube_api"}]},
        ]
        pruned = digest.prune_history(history, self.sunday)
        self.assertEqual(pruned[0]["items"], [{"title": "rss", "link": "r"}])
        self.assertEqual(len(pruned[1]["items"]), 1)

    def test_adjacent_windows_and_cross_source_republishing(self):
        old = self.news(self.official, "Other Oath news", "https://example.test/old", published=self.wednesday - timedelta(seconds=1))
        first = self.news(self.official, "New Arcs campaign!", "https://example.test/news", published=self.wednesday)
        same = self.news(self.official, "📯 New Arcs campaign! More details", "https://other.test/new", published=self.wednesday)
        boundary = self.news(self.official, "Arcs cards", "https://example.test/cards", published=self.sunday)
        tracked = self.news(self.official, "Arcs video", "https://youtu.be/abcd?si=2", published=self.wednesday)
        history = [{"items": [{"title": "Video from last edition", "link": "https://www.youtube.com/watch?v=abcd&utm_source=feed"}]}]
        items = [old, first, same, boundary, tracked]
        self.assertEqual(digest.select_items(items, self.wednesday, self.sunday, history), [first])

    def test_mesa_candidates_are_varied_and_skip_shorts(self):
        items = [self.news(self.creator, f"Reseña {n}", f"https://example.test/{n}", published=self.sunday - timedelta(hours=n))
                 for n in range(6)]
        items.append(self.news(self.creator, "Corto", "https://www.youtube.com/shorts/x"))
        items.append(self.news(self.creator, "Reseña de Arcs", "https://example.test/arcs"))
        items.append(self.news(self.creator, "Organizadores para Oath", "https://www.youtube.com/shorts/oath"))
        kept = digest.limit_mesa(items)
        self.assertEqual(sum(i.category == "mesa" for i in kept), digest.MESA_PER_SOURCE)
        self.assertIn("https://example.test/arcs", [i.link for i in kept])
        self.assertFalse(any("/shorts/" in i.link for i in kept))

    def test_gemini_ids_must_match_their_section(self):
        items = [self.news(self.official, "Oath news", "https://example.test/a"),
                 self.news(self.creator, "Reseña de Container", "https://example.test/b")]
        featured, mesa, chronicle, _ = digest.validate_selection(items, {
            "cronica": "Semana  <tranquila>",
            "destacadas": [{"id": 0, "titular": "T"}, {"id": 1, "titular": "X"}, {"id": 9, "titular": "Z"}],
            "mesa": [{"id": 0, "etiqueta": "no"}, {"id": 1, "etiqueta": "Análisis de Container de Misut Meeple"}],
        })
        self.assertEqual(featured, [(0, "T")])
        self.assertEqual(chronicle, "Semana")
        self.assertEqual(mesa, [(1, "Análisis de Container de Misut Meeple")])
        with self.assertRaises(ValueError):
            digest.validate_selection(items, {"cronica": "", "destacadas": [{"id": 1, "titular": "X"}], "mesa": []})
        with self.assertRaises(ValueError):
            digest.validate_selection(items, {"cronica": "Semana tranquila en la convencion " * 6, "destacadas": [], "mesa": []})
        _, _, chronicle, _ = digest.validate_selection(items, {"cronica": "Semana tranquila en la convención " * 6, "destacadas": [], "mesa": []})
        self.assertTrue(chronicle.startswith("Semana tranquila en la convención"))

    def test_gemini_retries_saturation_then_falls_back(self):
        items = [self.news(self.official, "Oath news", "https://example.test/a")]
        busy = digest.urllib.error.HTTPError("https://example.test", 503, "busy", {}, None)
        forbidden = digest.urllib.error.HTTPError("https://example.test", 404, "missing", {}, None)
        answer = {"candidates": [{"content": {"parts": [{"text": json.dumps(
            {"cronica": "C", "destacadas": [{"id": 0, "titular": "T"}], "mesa": []})}]}}]}
        with (
            patch.object(digest, "post_json", side_effect=[busy, busy, forbidden, answer]) as post,
            patch.object(digest.time, "sleep") as sleep,
        ):
            featured, _, chronicle, _ = digest.summarize_with_gemini(items, [], "key")
        self.assertEqual((featured, chronicle), ([(0, "T")], "C"))
        models = [call.args[0].rsplit("/", 1)[-1].split(":")[0] for call in post.call_args_list]
        self.assertEqual(models, ["gemini-3.8-flash", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"])
        self.assertEqual(sleep.call_count, 1)

    def test_gemini_waits_out_saturation_only_for_the_summary(self):
        items = [self.news(self.official, "Oath news", "https://example.test/a")]
        busy = digest.urllib.error.HTTPError("https://example.test", 503, "busy", {}, None)
        forbidden = digest.urllib.error.HTTPError("https://example.test", 403, "forbidden", {}, None)
        answer = {"candidates": [{"content": {"parts": [{"text": json.dumps(
            {"cronica": "C", "destacadas": [{"id": 0, "titular": "T"}], "mesa": []})}]}}]}
        clock = [0.0]

        def advance(seconds):
            clock[0] += seconds

        with (
            patch.object(digest.time, "monotonic", side_effect=lambda: clock[0]),
            patch.object(digest.time, "sleep", side_effect=advance) as sleep,
        ):
            # Una ronda entera saturada, como el 23/12/2026: espera y la siguiente responde.
            with patch.object(digest, "post_json", side_effect=[busy] * 6 + [answer]):
                featured, _, _, _ = digest.summarize_with_gemini(items, [], "key")
            self.assertEqual(featured, [(0, "T")])
            self.assertIn(digest.GEMINI_ROUND_DELAY, [call.args[0] for call in sleep.call_args_list])

            # La saturación que no cede se corta dentro del margen.
            clock[0] = 0.0
            with patch.object(digest, "post_json", side_effect=busy) as post, self.assertRaises(RuntimeError):
                digest.summarize_with_gemini(items, [], "key")
            self.assertGreater(post.call_count, 6)
            self.assertLessEqual(clock[0], digest.GEMINI_PATIENCE + digest.GEMINI_ROUND_DELAY)

            # Un error definitivo (clave rechazada) no espera, y las llamadas prescindibles tampoco.
            with patch.object(digest, "post_json", side_effect=forbidden) as post, self.assertRaises(RuntimeError):
                digest.summarize_with_gemini(items, [], "key")
            self.assertEqual(post.call_count, 3)
            with patch.object(digest, "post_json", side_effect=busy) as post, self.assertRaises(RuntimeError):
                digest.call_gemini("key", "prompt", {}, dict, "las fotos")
            self.assertEqual(post.call_count, 6)

    def test_photos_come_from_bluesky_embeds_and_bgg_images(self):
        embed = {"$type": "app.bsky.embed.recordWithMedia#view", "media": {"images": [
            {"thumb": "https://cdn.test/t1", "fullsize": "https://cdn.test/f1", "alt": "Booth <2263>"},
            {"thumb": "https://cdn.test/t2", "fullsize": "javascript:alert(1)"}]}}
        photos = digest.bluesky_photos(embed, "Cole Wehrle en Bluesky")
        self.assertEqual(photos, (digest.Photo("https://cdn.test/f1", "https://cdn.test/t1", "Cole Wehrle en Bluesky", "Booth <2263>"),))
        gallery = {"$type": "app.bsky.embed.gallery#view", "items": [{"thumbnail": "https://cdn.test/t3", "fullsize": "https://cdn.test/f3"}]}
        self.assertEqual(digest.bluesky_photos(gallery, "Kyle")[0].thumb, "https://cdn.test/t3")

        rss = b"""<rss xmlns:dc="http://purl.org/dc/elements/1.1/"><channel><item>
          <title>New Image for Oath</title>
          <description>&lt;p&gt;by &lt;a href='https://boardgamegeek.com/user/ana'&gt;ana&lt;/a&gt;&lt;/p&gt;
            <![CDATA[<a href="https://boardgamegeek.com/image/9/oath"><img srcset="https://cf.test/small.jpg, https://cf.test/big.jpg 2x" src="https://cf.test/small.jpg"></a>]]>
            &amp;lt;div&amp;gt;3D printed inserts&amp;lt;/div&amp;gt;</description>
          <link>https://boardgamegeek.com/image/9/oath</link>
          <pubDate>Mon, 14 Dec 2026 07:54:43 +0000</pubDate><dc:creator>ana</dc:creator>
        </item></channel></rss>"""
        bgg = digest.Source("BGG · Oath", "bgg", "https://boardgamegeek.com/rss/thing/291572")
        item = digest.parse_feed(bgg, rss)[0]
        self.assertEqual(item.photos, (digest.Photo("https://cf.test/big.jpg", "https://cf.test/small.jpg", "@ana en la BGG", "3D printed inserts"),))
        self.assertEqual(digest.parse_feed(self.creator, rss)[0].photos, ())

    def test_kickstarter_updates_bring_their_images(self):
        atom = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry>
          <title>Fulfillment update</title><link rel="alternate" href="https://www.kickstarter.com/projects/x/y/posts/1"/>
          <published>2026-12-14T10:00:00-05:00</published>
          <content type="html">&lt;img src="https://i.kickstarter.com/a.jpeg?width=700&amp;amp;sig=1"&gt;
            &lt;img data-src="https://i.kickstarter.com/b.gif"&gt;&lt;img src="https://i.kickstarter.com/a.jpeg?width=700&amp;amp;sig=1"&gt;</content>
        </entry></feed>"""
        kickstarter = digest.Source("Kickstarter de Oath: New Foundations", "official", "https://example.test/ks")
        item = digest.parse_feed(kickstarter, atom)[0]
        self.assertEqual(item.photos, (digest.Photo("https://i.kickstarter.com/a.jpeg?width=700&sig=1",
                                                    "https://i.kickstarter.com/a.jpeg?width=700&sig=1", kickstarter.name),))
        self.assertEqual(digest.parse_feed(self.creator, atom)[0].photos, ())

    def test_bluesky_search_keeps_community_photos_of_our_games(self):
        def post(uri, handle, text, likes, images=True):
            embed = {"images": [{"thumb": f"https://cdn.test/t{uri}", "fullsize": f"https://cdn.test/f{uri}"}]} if images else {}
            return {"uri": f"at://did/app.bsky.feed.post/{uri}", "author": {"did": "did:plc:x", "handle": handle},
                    "record": {"text": text, "createdAt": "2026-12-14T10:00:00Z"}, "likeCount": likes, "embed": embed}

        posts = [post("1", "ana.bsky.social", "Partida a Oath esta noche", 3),
                 post("2", "bob.bsky.social", "Played Root with friends", 9),
                 post("3", "colewehrle.bsky.social", "Oath booth", 50),
                 post("4", "eve.bsky.social", "My garden roots", 99),
                 post("5", "dan.bsky.social", "Arcs tonight", 5, images=False)]
        requested = []

        def fake_get(url):
            requested.append(url)
            return json.dumps({"posts": posts}).encode()

        with patch.object(digest, "get_response", fake_get), patch.object(digest, "BSKY_QUERIES", ("a", "b")):
            found = digest.search_bluesky_photos(self.wednesday, self.sunday, {"colewehrle.bsky.social"})
        self.assertEqual([item.photos[0].credit for item in found], ["@bob en Bluesky", "@ana en Bluesky"])
        self.assertEqual(found[0].link, "https://bsky.app/profile/did:plc:x/post/2")
        self.assertTrue(requested[0].startswith("https://api.bsky.app/") and "since=2026-12-09T04%3A07%3A00Z" in requested[0])

    def test_bgg_photos_keep_their_slots_and_videos_get_thumbnails(self):
        community = digest.Source("Bluesky", "community")
        bgg = digest.Source("BGG · Oath", "bgg", "https://boardgamegeek.com/rss/thing/291572")
        items = [digest.NewsItem(community, f"Partida {n}", f"https://bsky.test/{n}", self.sunday - timedelta(days=1),
                                 photos=(digest.Photo(f"https://bsky.test/{n}.jpg", f"https://bsky.test/{n}.jpg", "@a en Bluesky"),))
                 for n in range(60)]
        items.append(digest.NewsItem(bgg, "New Image for Oath", "https://boardgamegeek.com/image/1/oath",
                                     self.sunday - timedelta(days=2),
                                     photos=(digest.Photo("https://cf.test/1.jpg", "https://cf.test/1.jpg", "@b en la BGG"),)))
        items.append(self.news(self.creator, "Oath: New Foundations, partida", "https://www.youtube.com/watch?v=abc123XYZ_-"))
        album = digest.photo_candidates(items, [])
        self.assertEqual(len(album), digest.PHOTO_CANDIDATES)
        self.assertIn("https://cf.test/1.jpg", [photo.url for _, photo in album])
        self.assertFalse(any("ytimg" in photo.url for _, photo in album))
        video = digest.photo_candidates(items, [], videos=True)
        thumb = next(photo for _, photo in video if "ytimg" in photo.url)
        self.assertEqual(thumb.url, "https://i.ytimg.com/vi/abc123XYZ_-/maxresdefault.jpg")
        self.assertEqual(thumb.credit, "Misut Meeple en YouTube")
        self.assertEqual(len(video), digest.PHOTO_CANDIDATES)

    def test_news_without_photo_get_the_game_image(self):
        games = digest.bgg_games(digest.load_sources())
        for title, game in (("Oath, reseña", "291572"), ("New Foundations unboxing", "420719"),
                            ("John Company strategy", "332686"), ("the root of all evil", ""), ("Root: Homeland", "237182")):
            self.assertEqual(digest.game_of(self.news(self.creator, title, "https://x.test"), games), game, title)
        item = self.news(self.creator, "John Company strategy", "https://x.test/jc")
        script = {"fotos": [], "noticias": [
            {"tipo": "noticia", "fotos": [], "enlace": item.link},
            {"tipo": "breves", "fotos": [], "enlace": item.link}]}
        with patch.object(digest, "fetch_game_image", return_value="https://cf.test/jc.jpg") as fetch:
            digest.add_game_images(script, [item], games, "token")
        fetch.assert_called_once_with("token", "332686")
        self.assertEqual(script["fotos"], [{"url": "https://cf.test/jc.jpg", "credito": "BoardGameGeek",
                                            "enlace": "https://boardgamegeek.com/boardgame/332686"}])
        self.assertEqual([slide["fotos"] for slide in script["noticias"]], [[0], []])

    def test_video_hotness_slide_has_top_ten_our_games_and_bgg_logo(self):
        import make_digest_video as video
        ranking = [{"id": str(n), "rank": n, "name": f"Juego {n}"} for n in range(1, 41)]
        ranking[7]["name"], ranking[32]["name"] = "Root", "Oath"
        data = digest.hotness_for_video(ranking, [{"id": "8", "rank": 11, "name": "Root"}], "Root sube <tres>")
        self.assertEqual(len(data["top"]), 10)
        self.assertEqual(data["top"][7], {"puesto": 8, "juego": "Root", "movimiento": "↑3", "nuestro": True})
        self.assertEqual([entry["juego"] for entry in data["nuestros"]], ["Oath"])
        markup = video.hotness_html(data, None)
        self.assertIn("Lo más caliente en la BGG", markup)
        self.assertIn("Root sube &lt;tres&gt;", markup)
        self.assertIn("powered_by_bgg.png", markup)

    def test_video_gallery_skips_youtube_thumbnails_and_mesa_section(self):
        items, candidates = self.video_material()
        candidates[4] = (candidates[4][0], digest.Photo("https://i.ytimg.com/vi/x/maxresdefault.jpg", "t", "Canal en YouTube"))
        slide = self.slide(0)
        slide["seccion"] = "Mesa"
        response = {"resumen": "Una semana con reseñas.", "oficiales": [slide, self.slide(1), self.slide(2)],
                    "mundillo": [], "galeria": [4, 3]}
        with patch.object(digest, "categorize", side_effect=lambda source, title: "bgs"):
            script = digest.validate_video_script(items, candidates, set(range(5)), response, self.wednesday)
        self.assertEqual([script["fotos"][i]["url"] for i in script["galeria"]], ["https://cdn.test/3.jpg"])
        self.assertEqual(script["noticias"][0]["seccion"], "Industria")

    def test_cover_template_puts_the_date_in_two_lines(self):
        import make_digest_video as video
        markup = video.template_cover_html("Crónicas", "Edición del miércoles 9 de diciembre de 2026", "Resumen")
        self.assertIn("Edición del miércoles<br>9 de diciembre de 2026", markup)
        self.assertIn("portada_cronicas.jpg", markup)

    def test_video_logos_come_from_the_source_and_the_named_game(self):
        bgg_oath = digest.Source("BGG · Oath", "bgg", "https://boardgamegeek.com/rss/thing/291572")
        items = [self.news(self.official, "Blog post", "https://o.test/1"),
                 self.news(self.leder, "Update", "https://l.test/2"),
                 self.news(bgg_oath, "Thread", "https://b.test/3"),
                 self.news(self.creator, "Reseña", "https://c.test/4")]
        script = {"noticias": [
            {"tipo": "noticia", "titular": "Arcs y Oath en tiendas", "texto": "Llega New Foundations.",
             "enlace": "https://o.test/1"},
            {"tipo": "noticia", "titular": "Novedades", "texto": "Reimpresión de Root.", "enlace": "https://l.test/2"},
            {"tipo": "noticia", "titular": "Dudas", "texto": "Sobre el exilio.", "enlace": "https://b.test/3"},
            {"tipo": "noticia", "titular": "Una reseña", "texto": "Un juego vast.", "enlace": "https://c.test/4"},
            {"tipo": "breves", "seccion": "La BGG opina", "titular": "Foros", "breves": []},
        ]}
        digest.add_logos(script, items)
        self.assertEqual([slide["logos"] for slide in script["noticias"]],
                         [["buried_giant", "arcs"], ["leder", "root"], ["bgg", "oath"], [], ["bgg"]])

    def test_video_slides_show_their_logos(self):
        import make_digest_video as video
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "leder.png").write_bytes(b"")
            (Path(folder) / "oath.jpg").write_bytes(b"")
            with patch.object(video, "LOGOS", Path(folder)):
                markup = video.story_html("Leder Games", "Titular", "Texto", 1, 3, True, None,
                                          ["leder", "oath", "nada"])
        self.assertIn("/leder.png", markup)
        self.assertIn("/oath.jpg", markup)
        self.assertIn("mix-blend-mode:multiply", markup)  # el de Leder se funde con el pergamino
        self.assertIn("box-shadow", markup)  # la ilustración de Oath va enmarcada
        self.assertNotIn("nada", markup)
        self.assertNotIn("<img", video.story_html("S", "T", "X", 1, 3, False, None))

    def test_video_music_plays_the_midi_theme_in_whole_bars(self):
        import digest_music as music
        notes, seconds = music.read_midi(music.MIDI_FILE)
        self.assertEqual(len(notes), 740)
        self.assertAlmostEqual(seconds, 16 * 4 * 60 / (60_000_000 / 508_474), places=2)  # 16 compases a 118 ppm
        self.assertEqual({note.channel for note in notes}, {9, 1, 2, 3, 4})

    def test_video_music_folds_the_fluidsynth_tail_into_an_exact_loop(self):
        import wave
        from array import array
        import digest_music as music
        loop = int(music.read_midi(music.MIDI_FILE)[1] * music.FLUID_RATE) * 2

        def fake_fluidsynth(command, **kwargs):
            with wave.open(command[command.index("-F") + 1], "wb") as output:
                output.setnchannels(2)
                output.setsampwidth(2)
                output.setframerate(music.FLUID_RATE)
                output.writeframes(array("h", [100] * (loop + 2000)).tobytes())

        with tempfile.TemporaryDirectory() as folder, \
                patch.object(music.shutil, "which", return_value="/bin/fluidsynth"), \
                patch.object(music, "find_soundfont", return_value="/sf/gm.sf2"), \
                patch.object(music.subprocess, "run", side_effect=fake_fluidsynth):
            target = music.make_music(Path(folder))
            with wave.open(str(target), "rb") as result:
                self.assertEqual(result.getnframes() * 2, loop)
                samples = array("h", result.readframes(result.getnframes()))
        self.assertEqual((samples[0], samples[1999], samples[2000]), (200, 200, 100))

    def test_photo_candidates_are_ordered_and_not_repeated(self):
        artist = digest.Source("Bluesky de Kyle Ferrin", "artist", kind="bluesky", actor="kyle")
        bgg_arcs = digest.Source("BGG · Arcs", "bgg", "https://boardgamegeek.com/rss/thing/359871")
        bgg_oath = digest.Source("BGG · Oath", "bgg", "https://boardgamegeek.com/rss/thing/291572")
        community = digest.Source("Bluesky de la comunidad", "community")
        photo = lambda name: digest.Photo(f"https://cdn.test/{name}", f"https://cdn.test/t/{name}", "x")
        items = [digest.NewsItem(source, name, f"https://example.test/{name}", self.sunday - timedelta(days=1), photos=(photo(name),))
                 for source, name in ((bgg_arcs, "arcs"), (bgg_oath, "oath"), (community, "liked"), (artist, "art"),
                                      (self.official, "cole"), (community, "less"), (self.creator, "blog"), (self.official, "old"))]
        history = [{"items": [{"title": "t", "link": "l", "photo": "https://cdn.test/old"}]}]
        names = [item.title for item, _ in digest.photo_candidates(items, history)]
        self.assertEqual(names, ["cole", "art", "liked", "less", "oath", "arcs"])
        self.assertEqual(digest.categorize(artist, "Oath art"), "artist")

    def test_gemini_sees_thumbnails_and_picks_valid_photos(self):
        photos = [(self.news(self.official, f"Post {n}", f"https://example.test/{n}"),
                   digest.Photo(f"https://cdn.test/{n}", f"https://cdn.test/t{n}", f"Autor {n} en Bluesky")) for n in range(3)]
        sent = []

        def fake_gemini(api_key, parts, schema, parse, label):
            sent.append(parts)
            return parse({"fotos": [{"id": 2, "pie": "Puesto en PAX"}, {"id": 1, "pie": "Sin miniatura"},
                                    {"id": 9, "pie": "No existe"}, {"id": 2, "pie": "Repetida"}]})

        def fake_download(url):
            if url.endswith("t1"):
                raise OSError("404")
            return b"jpeg"

        with patch.object(digest, "get_response", fake_download), patch.object(digest, "call_gemini", fake_gemini):
            chosen = digest.pick_photos("key", photos)
        self.assertEqual([(item.title, caption) for item, _, caption in chosen], [("Post 2", "Puesto en PAX")])
        self.assertEqual(sum("inline_data" in part for part in sent[0]), 2)
        caption = digest.photo_caption(chosen)
        self.assertEqual(caption, '<b>Imágenes de la semana</b>\n• <a href="https://example.test/2">Puesto en PAX</a> <i>(Autor 2 en Bluesky)</i>')

    def test_album_uses_media_group_and_failure_is_not_fatal(self):
        chosen = [(self.news(self.official, f"P{n}", f"https://example.test/{n}"),
                   digest.Photo(f"https://cdn.test/{n}", "t", "Cole"), f"Pie {n}") for n in range(2)]
        with patch.object(digest, "post_json", return_value={"ok": True}) as post:
            self.assertTrue(digest.send_photos("token", "chat", chosen))
        url, params = post.call_args.args
        self.assertTrue(url.endswith("/sendMediaGroup"))
        self.assertEqual([media["media"] for media in params["media"]], ["https://cdn.test/0", "https://cdn.test/1"])
        self.assertIn("Imágenes de la semana", params["media"][0]["caption"])
        self.assertNotIn("caption", params["media"][1])
        with patch.object(digest, "post_json", return_value={"ok": True}) as post:
            digest.send_photos("token", "chat", chosen[:1])
        self.assertTrue(post.call_args.args[0].endswith("/sendPhoto"))
        with patch.object(digest, "post_json", side_effect=OSError("400")):
            self.assertFalse(digest.send_photos("token", "chat", chosen))

    def test_hotness_ranking_movement_and_our_games(self):
        ranking = [{"id": str(n), "rank": n, "name": f"Juego {n}"} for n in range(1, 13)]
        ranking[1]["name"] = "Arcs"
        ranking[11]["name"] = "Oath: New Foundations"
        previous = [{"id": "1", "rank": 1, "name": "Juego 1"}, {"id": "2", "rank": 5, "name": "Arcs"},
                    {"id": "3", "rank": 2, "name": "Juego 3"}, {"id": "12", "rank": 20, "name": "Oath: New Foundations"}]
        block = digest.format_hotness(ranking, previous, "Arcs sube <tres> puestos")
        lines = block.split("\n")
        self.assertEqual(lines[0], "<b>Lo más caliente en la BGG</b>")
        self.assertIn('1. <a href="https://boardgamegeek.com/boardgame/1">Juego 1</a> =', lines[1])
        self.assertIn('2. <b><a href="https://boardgamegeek.com/boardgame/2">Arcs</a></b> ↑3', lines[1])
        self.assertIn("Juego 3</a> ↓1", lines[1])
        self.assertIn("Juego 4</a> nuevo", lines[1])
        # Top 5 en el texto (el vídeo enseña el top 10); nuestros juegos de más abajo, aparte.
        self.assertIn("Juego 5</a>", lines[1])
        self.assertNotIn("Juego 6", block)
        self.assertEqual(lines[2], '<b><a href="https://boardgamegeek.com/boardgame/12">Oath: New Foundations</a></b> ↑8, puesto 12')
        self.assertEqual(lines[3], "<i>Arcs sube &lt;tres&gt; puestos</i>")
        self.assertEqual(lines[4], '<a href="https://boardgamegeek.com">Powered by BGG</a>')
        self.assertNotIn("↑", digest.format_hotness(ranking, None))
        self.assertEqual(digest.previous_hotness([{"hotness": previous}, {"items": []}]), previous)

    def test_hotness_is_read_from_the_official_api_with_token(self):
        xml = b'''<items termsofuse="https://boardgamegeek.com/xmlapi/termsofuse">
          <item id="359871" rank="2"><name value="Arcs"/></item>
          <item id="224517" rank="1"><name value="Brass: Birmingham"/></item></items>'''
        opened = []

        class Response(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_urlopen(request, timeout):
            opened.append(request)
            return Response(xml)

        with patch.object(digest.urllib.request, "urlopen", fake_urlopen):
            ranking = digest.fetch_hotness("token")
        self.assertEqual([entry["name"] for entry in ranking], ["Brass: Birmingham", "Arcs"])
        self.assertEqual(opened[0].get_header("Authorization"), "Bearer token")
        message, _ = digest.build_message([], [], [], self.sunday, digest.format_hotness(ranking, None))
        self.assertIn("2. <b><a href=\"https://boardgamegeek.com/boardgame/359871\">Arcs</a></b>", message)
        self.assertTrue(message.endswith('<a href="https://boardgamegeek.com">Powered by BGG</a>'))

    def test_message_sections_format_and_limits(self):
        video = digest.Source("Heavy Cardboard", "creator", "https://example.test/hc")
        items = [self.news(self.official, "Arcs <update>", "https://example.test/a?x=1&y=2"),
                 self.news(self.leder, "Sale 1", "https://example.test/l1"),
                 self.news(self.leder, "Sale 2", "https://example.test/l2"),
                 self.news(self.leder, "Sale 3", "https://example.test/l3"),
                 self.news(video, "Oath NF playthrough", "https://www.youtube.com/watch?v=1"),
                 self.news(self.creator, "Reseña: Container", "https://example.test/c")]
        featured = [(0, "Arcs <novedad>"), (1, "L1"), (2, "L2"), (3, "L3"), (4, "Partida a Oath")]
        message, published = digest.build_message(items, featured, [(5, "Análisis de Container de Misut Meeple")], self.sunday,
                                                  chronicle="Semana de Arcs & Root.")
        self.assertTrue(message.startswith(f"<b>{digest.DIGEST_TITLE}</b>\n<i>Edición del miércoles 16 de diciembre de 2026</i>\n\nSemana de Arcs &amp; Root.\n\n<b>Buried Giant</b>"))
        self.assertIn('• <a href="https://example.test/a?x=1&amp;y=2">Arcs &lt;novedad&gt;</a>\n', message)
        self.assertNotIn("—", message)
        self.assertIn("\n<b>Root · Ahoy · Vast</b>\n", message)
        self.assertNotIn("L3", message)
        self.assertIn("• <a href=\"https://www.youtube.com/watch?v=1\">Partida a Oath</a> <i>(Heavy Cardboard)</i>", message)
        self.assertTrue(message.endswith('<b>También en la mesa</b>\n<a href="https://example.test/c">Análisis de Container de Misut Meeple</a>'))
        self.assertEqual([p["section"] for p in published], ["bgs", "radar", "radar", "creator", "mesa"])

    def test_group_extras_only_in_their_edition_and_first(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "extra.json"
            path.write_text(json.dumps({"noticias": [
                {"edicion": "2026-12-16", "titular": "¡Llega a España!", "texto": "Envíos por DHL.", "bgg": "420719"},
            ]}), encoding="utf-8")
            extras = digest.load_extras(self.sunday, path)
            self.assertEqual(len(extras), 1)
            self.assertEqual(digest.load_extras(self.sunday + timedelta(days=7), path), [])
        items = [self.news(self.official, "Nuevo blog", "https://example.test/a")]
        message, published = digest.build_message(items, [(0, "Blog nuevo")], [], self.sunday,
                                                   chronicle="Crónica.", extras=extras)
        self.assertLess(message.index("Desde el grupo"), message.index("Buried Giant</b>"))
        self.assertIn("<b>¡Llega a España!</b> Envíos por DHL.", message)
        self.assertEqual([p["section"] for p in published], ["grupo", "bgs"])
        script = {"noticias": [{"tipo": "noticia"}] * 10, "fotos": [{"url": "x"}]}
        digest.add_extra_slides(script, extras, {"420719": "https://cf.geekdo-images.com/nf.jpg"})
        self.assertEqual(len(script["noticias"]), 10)
        self.assertEqual(script["noticias"][0]["seccion"], "Desde el grupo")
        self.assertEqual(script["fotos"][script["noticias"][0]["fotos"][0]]["url"], "https://cf.geekdo-images.com/nf.jpg")

    def test_message_without_main_news_and_length_limit(self):
        message, published = digest.build_message([], [], [], self.sunday)
        self.assertIn("Sin novedades de Buried Giant ni de Leder", message)
        self.assertEqual(published, [])
        items = [self.news(self.official, f"N{n}", f"https://example.test/{n}") for n in range(6)]
        long_featured = [(n, "T" * 90) for n in range(6)]
        mesa_items = [self.news(self.creator, f"M{n}", f"https://example.test/m{n}/" + "x" * 300) for n in range(5)]
        message, published = digest.build_message(items + mesa_items, long_featured,
                                                  [(6 + n, "E" * 60) for n in range(5)], self.sunday, chronicle="C" * 700)
        self.assertLessEqual(len(message), digest.MESSAGE_LIMIT)
        self.assertEqual(sum(p["section"] == "bgs" for p in published), 6)

    def run_main(self, path, argv, post_side_effect, photos=(), video=None, video_sent=True, calls=None):
        news = digest.NewsItem(self.official, "Novedades de Oath", "https://example.test/news",
                               self.sunday - timedelta(days=1), photos=tuple(photos))
        picked = [(news, photo, "Foto del puesto") for photo in photos]
        config = {"TELEGRAM_BOT_TOKEN": "test", "TELEGRAM_CHAT_ID": "test", "GEMINI_API_KEY": "test",
                  "DIGEST_VIDEO": "1" if video else "0"}
        calls = calls if calls is not None else []

        def post(url, params, *args):
            calls.append(url.rsplit("/", 1)[-1])
            outcome = post_effects.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        def upload(*args):
            calls.append("sendVideo")
            return video_sent

        post_effects = list(post_side_effect)
        with (
            patch.dict(digest.os.environ, config),
            patch.object(digest.sys, "argv", ["send_weekly_digestv3.py", *argv]),
            patch.object(digest, "HISTORY_FILE", path),
            patch.object(digest, "datetime", wraps=datetime) as clock,
            patch.object(digest, "load_sources", return_value=(self.official,)),
            patch.object(digest, "fetch_source", return_value=[news]),
            patch.object(digest, "summarize_with_gemini", return_value=([(0, "Novedades de Oath")], [], "Crónica de la semana.", {})),
            patch.object(digest, "post_json", side_effect=post) as posted,
            patch.object(digest, "pick_photos", return_value=picked),
            patch.object(digest, "search_bluesky_photos", return_value=[]),
            patch.object(digest, "make_edition_video", return_value=video) as made,
            patch.object(digest, "send_video", side_effect=upload),
        ):
            clock.now.return_value = self.sunday
            digest.main()
        if not video:
            made.assert_not_called()
        return posted

    def test_history_is_persisted_after_success_and_prevents_rerun(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "digest_history.json"
            with self.assertRaises(SystemExit):
                self.run_main(path, [], [{"ok": False}])
            self.assertFalse(path.exists())
            post = self.run_main(path, [], [{"ok": True}])
            self.assertEqual(post.call_count, 1)
            self.assertIn("Novedades de Oath", post.call_args.args[1]["text"])
            post = self.run_main(path, [], [])
            post.assert_not_called()
            self.assertEqual(json.loads(path.read_text())[0]["items"][0]["link"], "https://example.test/news")

    def test_album_follows_the_text_and_is_saved_only_if_sent(self):
        photo = digest.Photo("https://cdn.test/booth.jpg", "https://cdn.test/t.jpg", "Cole Wehrle en Bluesky")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "digest_history.json"
            post = self.run_main(path, [], [{"ok": True}, {"ok": True}], [photo])
            self.assertEqual([call.args[0].rsplit("/", 1)[-1] for call in post.call_args_list], ["sendMessage", "sendPhoto"])
            saved = json.loads(path.read_text())[0]["items"]
            self.assertEqual(saved[-1], {"section": "fotos", "title": "Foto del puesto", "link": "https://example.test/news",
                                         "photo": "https://cdn.test/booth.jpg"})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "digest_history.json"
            self.run_main(path, [], [{"ok": True}, OSError("400")], [photo])
            self.assertEqual([item["section"] for item in json.loads(path.read_text())[0]["items"]], ["bgs"])

    def test_test_send_repeats_a_published_edition_without_saving(self):
        photo = digest.Photo("https://cdn.test/booth.jpg", "https://cdn.test/t.jpg", "Cole Wehrle en Bluesky")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "digest_history.json"
            self.run_main(path, [], [{"ok": True}])
            saved = path.read_text()
            post = self.run_main(path, ["--test-send"], [{"ok": True}, {"ok": True}], [photo])
            self.assertEqual([call.args[0].rsplit("/", 1)[-1] for call in post.call_args_list], ["sendMessage", "sendPhoto"])
            self.assertEqual(path.read_text(), saved)

    def video_script(self):
        return {"titulo": digest.DIGEST_TITLE, "fecha": "Edición", "resumen": "Semana intensa.", "duracion": 90.0,
                "noticias": [{"seccion": "Buried Giant", "titular": "Novedades", "texto": "Texto.", "fotos": [0]}],
                "galeria": [1], "fotos": [
                    {"url": "https://cdn.test/a.jpg", "credito": "Cole Wehrle en Bluesky", "enlace": "https://example.test/a"},
                    {"url": "https://cdn.test/b.jpg", "credito": "@ana en Bluesky", "enlace": "https://example.test/b"}]}

    def test_video_opens_the_edition_and_replaces_the_album(self):
        photo = digest.Photo("https://cdn.test/booth.jpg", "https://cdn.test/t.jpg", "Cole Wehrle en Bluesky")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "digest_history.json"
            calls = []
            post = self.run_main(path, [], [{"ok": True}], [photo], video=self.video_script(), calls=calls)
            self.assertEqual(calls, ["sendVideo", "sendMessage"])
            # Debajo del vídeo, solo los enlaces en el orden de las diapositivas; la crónica ya la cuenta el vídeo.
            text = post.call_args.args[1]["text"]
            self.assertTrue(text.startswith("<b>Enlaces del vídeo</b>\n<blockquote expandable>1. <b>Novedades</b>"))
            self.assertNotIn("Crónica de la semana.", text)
            saved = json.loads(path.read_text())[0]["items"]
            self.assertEqual([item["photo"] for item in saved if item["section"] == "video"],
                             ["https://cdn.test/a.jpg", "https://cdn.test/b.jpg"])
            self.assertFalse(any(item["section"] == "fotos" for item in saved))

    def test_album_is_sent_when_the_video_fails(self):
        photo = digest.Photo("https://cdn.test/booth.jpg", "https://cdn.test/t.jpg", "Cole Wehrle en Bluesky")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "digest_history.json"
            calls = []
            post = self.run_main(path, [], [{"ok": True}, {"ok": True}], [photo], video=self.video_script(),
                                 video_sent=False, calls=calls)
            self.assertEqual(calls, ["sendVideo", "sendMessage", "sendPhoto"])
            # Sin vídeo, el mensaje de siempre, con su crónica.
            self.assertIn("Crónica de la semana.", post.call_args_list[0].args[1]["text"])
            sections = [item["section"] for item in json.loads(path.read_text())[0]["items"]]
            self.assertIn("fotos", sections)
            self.assertNotIn("video", sections)

    def test_group_bgg_keeps_the_thread_messages_for_the_video(self):
        source = digest.Source("BGG · Oath", "bgg", "https://boardgamegeek.com/rss/thing/291572")
        posts = [digest.NewsItem(source, title, "https://boardgamegeek.com/thread/42/article/1", self.wednesday + timedelta(hours=hour),
                                 excerpt)
                 for hour, title, excerpt in (
                     (2, "Reply: Oath:: General:: Re: Back to base?", "by bob No reason to go back."),
                     (1, "Thread: Oath:: General:: Back to base?", "by ana Is there a reason?"))]
        thread = digest.group_bgg(posts)[0]
        self.assertEqual(thread.posts, ("by ana Is there a reason?", "by bob No reason to go back."))

    def test_bgg_forum_threads_only_stay_as_debates_read_with_the_api(self):
        xml = b"""<thread id="7" numarticles="3"><articles>
          <article username="ana"><body>Is 3 the best count? [q="bob"]old quote[/q]</body></article>
          <article username="bob"><body>&lt;b&gt;Three&lt;/b&gt;, clearly.</body></article>
          <article username="eva"><body></body></article></articles></thread>"""

        class Response(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        with patch.object(digest.urllib.request, "urlopen", lambda request, timeout: Response(xml)):
            self.assertEqual(digest.fetch_thread("token", "7"), ["by ana: Is 3 the best count?", "by bob: Three , clearly."])
        bgg = digest.Source("BGG · Arcs", "bgg", "https://boardgamegeek.com/rss/thing/359871")
        debate = digest.NewsItem(bgg, "Arcs · General: Best count", "https://boardgamegeek.com/thread/1", self.wednesday, replies=9)
        question = digest.NewsItem(bgg, "Arcs · Rules: Monday or Tuesday?", "https://boardgamegeek.com/thread/2", self.wednesday, replies=2)
        review = digest.NewsItem(bgg, "Arcs · Reseña: Great", "https://boardgamegeek.com/thread/3", self.wednesday)
        threads = {"1": [f"by u{n}: opinión {n}" for n in range(50)], "2": ["by a: ?", "by b: lunes"]}
        with patch.object(digest, "fetch_thread", side_effect=lambda token, thread: threads[thread]):
            kept = digest.read_debates([debate, question, review], "token")
        self.assertEqual([item.link for item in kept], [debate.link, review.link])
        self.assertTrue(kept[0].debate)
        self.assertEqual(len(kept[0].posts), digest.DEBATE_POSTS)
        self.assertEqual((kept[0].posts[0], kept[0].posts[-1]), ("by u0: opinión 0", "by u49: opinión 49"))

    def test_debates_need_a_conclusion_that_goes_under_the_headline(self):
        bgg = digest.Source("BGG · Arcs", "bgg", "https://boardgamegeek.com/rss/thing/359871")
        items = [digest.NewsItem(bgg, f"Arcs · General: Tema {n}", f"https://boardgamegeek.com/thread/{n}", self.wednesday,
                                 posts=("by a: x",), replies=6, debate=True) for n in range(2)]
        featured, _, _, conclusions = digest.validate_selection(items, {"cronica": "", "mesa": [], "destacadas": [
            {"id": 0, "titular": "Se comentó el mejor número de jugadores de Arcs",
             "conclusion": "Hay opiniones para todo, pero la mayoría prefiere jugar a 3."},
            {"id": 1, "titular": "Una pregunta sin respuesta"}]})
        self.assertEqual([index for index, _ in featured], [0])
        message, _ = digest.build_message(items, featured, [], self.sunday, conclusions=conclusions)
        self.assertIn('Arcs</a>\n<i>Hay opiniones para todo, pero la mayoría prefiere jugar a 3.</i>', message)

    def test_video_bgg_opina_only_takes_debates(self):
        items, candidates = self.video_material()
        items[5] = digest.NewsItem(items[5].source, items[5].title, items[5].link, self.wednesday, debate=True, replies=7)
        response = {"resumen": "Una semana con reseñas.", "oficiales": [self.slide(0), self.slide(1), self.slide(2)],
                    "mundillo": [], "galeria": [], "bgg_opina": [
                        {"id": 5, "tema": "Mejor número en Arcs", "conclusion": "La mayoría prefiere jugar a 3."},
                        {"id": 3, "tema": "No es debate", "conclusion": "Nada."}]}
        with patch.object(digest, "categorize", side_effect=lambda source, title: "mesa" if "another" in title else "bgs"):
            script = digest.validate_video_script(items, candidates, set(range(5)), response, self.wednesday)
        opina = [slide for slide in script["noticias"] if slide["seccion"] == "La BGG opina"]
        self.assertEqual([brief["tema"] for brief in opina[0]["breves"]], ["Mejor número en Arcs"])

    def video_material(self):
        items = [digest.NewsItem(self.official, f"Noticia {n}", f"https://example.test/{n}", self.wednesday) for n in range(4)]
        items.append(digest.NewsItem(digest.Source("Otro canal", "creator", "https://example.test/m"),
                                     "Review of another game", "https://example.test/mesa", self.wednesday))
        bgg = digest.Source("BGG · Oath", "bgg", "https://boardgamegeek.com/rss/thing/291572")
        items.append(digest.NewsItem(bgg, "Duda de reglas", "https://example.test/5", self.wednesday))
        items += [digest.NewsItem(self.creator, f"Reseña {n}", f"https://example.test/{n}", self.wednesday) for n in (6, 7)]
        candidates = [(items[n % 4], digest.Photo(f"https://cdn.test/{n}.jpg", f"https://cdn.test/t{n}.jpg",
                                                  f"@autor{n} en Bluesky")) for n in range(5)]
        return items, candidates

    @staticmethod
    def slide(index, photos=(), text="Ánimo en el foro."):
        return {"id": index, "seccion": "Sección", "titular": f"Titular {index}", "texto": text, "fotos": list(photos),
                "enlace": f"Juego – Noticia {index}"}

    def test_video_message_lists_the_slide_links_in_order(self):
        items, _ = self.video_material()
        response = {"oficiales": [self.slide(1), self.slide(0), {**self.slide(2), "enlace": ""}],
                    "bgg_opina": [], "mundillo": [self.slide(6)]}
        script = self.validate(response)
        script["noticias"].insert(2, {"tipo": "breves", "seccion": "La BGG opina", "titular": "Lo que se debate <hoy>",
                                      "breves": [{"tema": "Mejor a 3", "texto": "Sí.", "enlace": "https://example.test/5"}],
                                      "fotos": [], "enlace": "https://example.test/5"})
        script["noticias"].insert(0, {"tipo": "noticia", "seccion": digest.EXTRA_SECTION, "titular": "Quedada",
                                      "texto": "", "fotos": [], "enlace": ""})
        extras = [{"titular": "Quedada", "texto": "El sábado.", "bgg": ""}]
        featured = [(0, "Noticia cero"), (3, "Noticia tres"), (7, "Reseña siete")]
        message, published = digest.build_video_message(script, items, featured, [(4, "Otra reseña de Canal")],
                                                        self.wednesday, "<b>Lo más caliente en la BGG</b>\n"
                                                        '<a href="https://boardgamegeek.com">Powered by BGG</a>', extras)
        lines = message.split("\n")
        # A la vista, solo el rótulo; lo demás, en una cita plegada; la atribución a la BGG, fuera.
        self.assertEqual(lines[0], "<b>Enlaces del vídeo</b>")
        self.assertEqual(lines[-1], '<a href="https://boardgamegeek.com">Powered by BGG</a>')
        self.assertEqual(lines[-2], "<b>Lo más caliente en la BGG</b></blockquote>")
        self.assertNotIn(digest.DIGEST_TITLE, message)
        self.assertEqual(lines[1:8], [
            "<blockquote expandable>1. <b>Quedada</b>",
            '2. <a href="https://example.test/1">Juego – Noticia 1</a>',
            '3. <a href="https://example.test/0">Juego – Noticia 0</a>',
            "4. <b>Lo que se debate &lt;hoy&gt;</b>",
            '   • <a href="https://example.test/5">Mejor a 3</a>',
            '5. <a href="https://example.test/2">Titular 2</a>',
            '6. <a href="https://example.test/6">Juego – Noticia 6</a>'])
        more = lines.index("<b>Más enlaces</b>")
        self.assertEqual(lines[more + 1:more + 4], [
            '• <a href="https://example.test/3">Noticia tres</a>',
            '• <a href="https://example.test/7">Reseña siete</a>',
            '• <a href="https://example.test/mesa">Otra reseña de Canal</a>'])
        self.assertNotIn("Noticia cero", message)  # ya salió en el vídeo
        self.assertEqual([entry["link"] for entry in published],
                         ["", "https://example.test/1", "https://example.test/0", "https://example.test/5",
                          "https://example.test/2", "https://example.test/6", "https://example.test/3",
                          "https://example.test/7", "https://example.test/mesa"])
        self.assertEqual(published[0]["section"], "grupo")

    def validate(self, response, usable=frozenset(range(5))):
        items, candidates = self.video_material()
        response = {"resumen": "Una semana con reseñas.", "oficiales": [], "comunidad": [], "mundillo": [],
                    "galeria": [], **response}
        with patch.object(digest, "categorize", side_effect=lambda source, title: "mesa" if "another" in title else "bgs"):
            return digest.validate_video_script(items, candidates, set(usable), response, self.wednesday)

    def test_video_script_orders_blocks_and_keeps_unused_photos(self):
        slide = self.slide
        brief = lambda index: {"id": index, "tema": f"Tema {index}", "texto": f"@ana preguntó y @bob respondió {index}."}
        script = self.validate({
            # Repetida, fuera de los grupos oficiales (pasa al mundillo) y con una foto ya usada.
            "oficiales": [slide(0, [2, 2, 7]), slide(0, [3]), slide(6), slide(1, [2])],
            "comunidad": [{"titular": "Dudas de reglas", "breves": [brief(3), brief(5), brief(0)]},
                          {"titular": "Vacía", "breves": [brief(99)]}],
            "mundillo": [slide(4, [1]), slide(2)],
            "galeria": [1, 3, 4, 9, 4],
        })
        self.assertEqual([s["titular"] for s in script["noticias"]],
                         ["Titular 0", "Titular 1", "Dudas de reglas", "Titular 4", "Titular 2", "Titular 6"])
        self.assertEqual([s["tipo"] for s in script["noticias"]],
                         ["noticia", "noticia", "breves", "noticia", "noticia", "noticia"])
        self.assertEqual([b["tema"] for b in script["noticias"][2]["breves"]], ["Tema 3", "Tema 5"])
        self.assertEqual([s["fotos"] for s in script["noticias"]], [[0], [], [], [1], [], []])
        self.assertEqual(script["galeria"], [2, 3])
        self.assertEqual([photo["url"] for photo in script["fotos"]],
                         [f"https://cdn.test/{n}.jpg" for n in (2, 1, 3, 4)])
        self.assertEqual(script["titulo"], digest.DIGEST_TITLE)

    def test_video_script_drops_slides_beyond_the_text_budget(self):
        slide = self.slide
        with patch.object(digest, "VIDEO_TEXT_BUDGET", 140):  # 26 letras por diapositiva
            script = self.validate({"oficiales": [slide(0), slide(1), slide(2), slide(3, [1])],
                                    "mundillo": [slide(4), slide(6), slide(7)], "galeria": [0]})
        self.assertEqual([s["titular"] for s in script["noticias"]],
                         ["Titular 0", "Titular 1", "Titular 2", "Titular 4", "Titular 6"])
        # La foto de la diapositiva descartada no viaja si no está en la galería.
        self.assertEqual([photo["url"] for photo in script["fotos"]], ["https://cdn.test/0.jpg"])

    def test_video_script_rejects_thin_or_unaccented_answers(self):
        with self.assertRaises(ValueError):
            self.validate({"oficiales": [self.slide(0), self.slide(1)]})
        plain = "Una semana tranquila con partidas y preguntas de reglas en los foros de la comunidad"
        with self.assertRaises(ValueError):
            self.validate({"resumen": plain, "oficiales": [self.slide(n, text=plain) for n in range(3)]})

    def test_video_scenes_fit_the_gallery_into_two_minutes(self):
        import make_digest_video as video

        photos = [{"url": f"https://cdn.test/{n}.jpg", "credito": f"@a{n}", "enlace": ""} for n in range(20)]
        files = {photo["url"]: Path(f"/tmp/{n}.jpg") for n, photo in enumerate(photos)}
        news = {"tipo": "noticia", "seccion": "Buried Giant", "titular": "T" * 50, "texto": "x" * 130, "fotos": [0]}
        briefs = {"tipo": "breves", "seccion": "Comunidad", "titular": "Dudas de reglas",
                  "breves": [{"tema": "Tema", "texto": "y" * 90}] * 3, "fotos": []}
        script = {"titulo": "Crónicas", "fecha": "Hoy", "resumen": "Resumen.", "galeria": list(range(1, 20)),
                  "fotos": photos, "noticias": [news] * 6 + [briefs]}
        scenes, gallery_at = video.build_scenes(script, files)
        total = sum(scene.seconds for scene in scenes) - sum(scene.fade for scene in scenes[1:])
        gallery = len(scenes) - gallery_at - 2  # sin el rótulo de la galería ni el cierre
        self.assertGreaterEqual(gallery, video.GALLERY_MIN)
        self.assertLess(gallery, 19)
        self.assertLessEqual(total, video.TARGET_SECONDS + 1)
        self.assertIn("Dudas de reglas", scenes[7].overlay_html)
        self.assertEqual(scenes[7].photos, ())

    def test_long_video_paragraphs_are_trimmed_at_a_sentence(self):
        text = "Primera frase completa. " * 20
        trimmed = digest.trim_sentences(text.strip(), 100)
        self.assertTrue(trimmed.endswith("completa."))
        self.assertLessEqual(len(trimmed), 100)

    def test_a_hung_video_render_falls_back_to_the_text_edition(self):
        import subprocess
        import make_digest_video

        script = {"noticias": [], "fotos": []}
        with patch.object(digest, "write_video_script", return_value=script), \
                patch.object(make_digest_video, "render_video",
                             side_effect=subprocess.TimeoutExpired("chrome", 60)):
            self.assertIsNone(digest.make_edition_video("k", [], [], datetime.now(timezone.utc),
                                                        Path("nada.mp4")))

    def test_chrome_gets_a_second_try_with_its_own_profile(self):
        import subprocess
        import make_digest_video

        calls = []

        def fake_run(command, **kwargs):
            calls.append(command)
            if len(calls) == 1:
                raise subprocess.TimeoutExpired(command, kwargs["timeout"])

        with tempfile.TemporaryDirectory() as folder, \
                patch.object(make_digest_video.subprocess, "run", side_effect=fake_run):
            make_digest_video.render_png("chrome", "<p>hola</p>", Path(folder) / "card.png")
        self.assertEqual(len(calls), 2)
        self.assertTrue(all(any(arg.startswith("--user-data-dir=") for arg in call) for call in calls))

    def test_a_finished_screenshot_survives_a_chrome_that_hangs_on_exit(self):
        import subprocess
        import make_digest_video

        def fake_run(command, **kwargs):
            target = Path(next(arg for arg in command if arg.startswith("--screenshot=")).split("=", 1)[1])
            target.write_bytes(b"\x89PNG...cuerpo" + b"\x00\x00\x00\x00IEND\xaeB`\x82")
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])

        with tempfile.TemporaryDirectory() as folder, \
                patch.object(make_digest_video.subprocess, "run", side_effect=fake_run) as run:
            make_digest_video.render_png("chrome", "<p>hola</p>", Path(folder) / "card.png")
        self.assertEqual(run.call_count, 1)

    def test_send_video_uploads_the_file_as_multipart(self):
        class Response(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "v.mp4"
            video.write_bytes(b"MP4DATA")
            with patch.object(digest.urllib.request, "urlopen", return_value=Response(b'{"ok": true}')) as opened:
                self.assertTrue(digest.send_video("token", "chat", video, "<b>Crónicas</b>", 91.6))
            request = opened.call_args.args[0]
            self.assertTrue(request.full_url.endswith("/sendVideo"))
            self.assertIn("multipart/form-data", request.headers["Content-type"])
            self.assertIn(b"MP4DATA", request.data)
            self.assertIn(b'name="duration"\r\n\r\n92', request.data)
            self.assertIn("<b>Crónicas</b>".encode(), request.data)
            with patch.object(digest.urllib.request, "urlopen", side_effect=OSError("413")):
                self.assertFalse(digest.send_video("token", "chat", video, "c", 10))

    def test_preview_prints_without_sending_or_saving(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "digest_history.json"
            with patch("builtins.print") as printed:
                post = self.run_main(path, ["--preview"], [])
            post.assert_not_called()
            self.assertFalse(path.exists())
            self.assertIn("Novedades de Oath", printed.call_args.args[0])
