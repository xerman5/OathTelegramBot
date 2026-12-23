# Repository Guidelines

## Scope & Orientation

Read [README.md](README.md) and [the project state](docs/ESTADO_PROYECTO.md) first. Four flows generate the public catalog, post daily cards, publish weekly news, and greet new group members (`welcome_new_members.py`, every 30 minutes, one grouped greeting in the Bienvenida topic (the renamed General, ID 1); never log member names). Local NF/Denizen images and terminology are prepared; Daily delivery picks from 255 New Foundations cards (retained base denizens, NF denizens, edifice faces; no sites or relics) and sends the mounted image and fan translation from the private repo `xerman5/oathbot-private`, falling back to the Buried Giant CDN and English text. It sends nothing if `history.json` already holds today's UTC date (GitHub can delay a scheduled run into the next day).

## Project Structure

- `generate_cards.py`, `tests/`: catalog export and offline `unittest` coverage.
- `send_daily_card.py`: daily delivery; `send_weekly_digestv3.py`: active digest. Other digest versions are historical.
- `oath_cards.json`: base + Denizen export. `local_cards/new-foundations/cards.json`: NF catalog; with `oath_cards.json` it feeds `build_pool()`.
- `history.json`, `digest_history.json`: workflow-managed publication history; `restore_nf_images.py`: restore the audited NF PNGs.
- `local_cards/`: NF + Denizen originals, translation placeholders, guides, and dated audits; excludes base.
- `local_cards/translation/glossary.csv`: canonical terminology decisions. Markdown views require synchronization; context JSON is historical evidence.
- `assets/`: original automatic transcripts; preserve them and record interpretations separately.
- `.github/workflows/`: authoritative runtime schedules and entry points.

## Build, Test & Development

Use Python 3.12 and the standard library; no installation or build is required.

- `python3 -m unittest discover -s tests -v`: offline bot and generator tests.
- `python3 -m py_compile *.py`: syntax check.
- `python3 -m json.tool oath_cards.json > /dev/null`: JSON validation; repeat for history and local catalogs.
- `python3 generate_cards.py --dry-run`: network validation without writing.

The daily and active digest scripts send real Telegram messages. Use `python3 send_weekly_digestv3.py --dry-run` to list digest candidates and `--preview` (needs `GEMINI_API_KEY`) to print the message and photo album without sending. `--test-send` (workflow input `test_send`) really posts the current edition, text and album, to the group without saving history; use it only when the user asks. The message carries no emojis and opens with a Gemini chronicle followed by bare linked headlines, no per-item summaries (user decisions); a chronicle without Spanish accents is rejected and retried with another model; the digest is titled «Crónicas de más allá de las Tierras Fronterizas»; user credits carry @; photos come from official Bluesky and Kickstarter, Kyle Ferrin (`artist`), a Bluesky community search (`api.bsky.app` searchPosts, exact phrases) and BGG (12 reserved candidate slots), with credit and link. The BGG XML API (`BGG_API_TOKEN`, approved non-commercial) feeds the hotness and the game image for video slides without a photo; public use requires «Powered by BGG» (hotness link and closing-slide logo, `assets/powered_by_bgg.png`). The video cover uses the user's parchment template `assets/portada_cronicas.jpg`; both assets are `.gitignore` exceptions. With `DIGEST_VIDEO=1` (set in the workflow) Gemini also writes a video script of at most two minutes (summary; up to 10 slides: 3–4 official, 1–2 grouped community briefs, 2–3 creator/media; then a gallery; users with @) that `make_digest_video.py` renders with ffmpeg and headless Chrome (`digest_music.py` plays the user's MIDI theme `assets/sintonia_cronicas.mid` with FluidSynth and a GM soundfont, falling back to synthetic instruments); photos stay still (no camera motion) and the encode targets about 5 MB; source and game logos (`add_logos`, decided by code, not Gemini) come from `logos/` in the private repo, never this one; the video goes before the text and replaces the album; with it, the text drops the chronicle and lists the slide links in order («Juego – qué – de quién», `build_video_message`), then «Más enlaces» and the hotness top 5, all folded in an expandable blockquote under «Enlaces del vídeo» so the video stays the star, «Powered by BGG» outside it (user decisions); any video failure falls back to the chronicle message plus album; only the summary call waits out Gemini saturation (new round of models every 5 minutes within `GEMINI_PATIENCE`, 45 minutes; keep the workflow timeout above that plus the video); previews save `video_preview.mp4` as an Actions artifact. Digest sources live in `digest_sources.json` (BGG via `/rss/thing/ID`; the old `/rss/boardgame/ID/forums` route is dead); Gemini must not use Google Search grounding (its terms forbid republishing results). Tests must never publish. Use `tests/test_*.py`, mock network/date dependencies, and cover meaningful behavior; no coverage threshold is configured.

## Coding & Data Conventions

Use four spaces, `snake_case`, `UPPER_SNAKE_CASE` constants, existing type hints, Spanish comments, and two-space JSON indentation. No formatter is configured. Keep daily stdout limited to its selected ID.

Preserve official IDs, `legacy_id`, history, original text, symbol tokens, and PNG originals. Keep all images local; public Git must not track originals, references, or derivatives. Never overwrite local catalogs with generator output: it drops translation fields. Preserve `translations` by ID/product/locale. Use established 2Tomatoes vocabulary and current English NF rules; ASR cannot certify exact titles. Approval of terminology policy does not approve every draft.

## Commits, Pull Requests & Configuration

Use short descriptive commit subjects; no prefix convention is enforced. PRs explain behavior, validation, and related issues; include sample output for formatting changes. Leave automated card-history commits to Actions. Check tracking status before assuming local assets exist in a clone.

Use environment variables or Actions secrets for Telegram credentials and `GEMINI_API_KEY`; never log credentials. Optional settings include `TELEGRAM_THREAD_ID`, daily `PRIVATE_ASSETS_DIR` and digest `YOUTUBE_API_KEY` (YouTube API data must leave `digest_history.json` after 30 days; `prune_history` does it). The fan translation is private: never commit it here, never log it (Actions logs are public), and keep `private/` ignored. `.env` files are not loaded automatically.
