# PROJECT_CONTEXT.md

## Project Purpose
Converza is a lightweight, private, self-hosted web file converter (video, audio, image, document, PDF) built with Flask and designed to run on Android via Termux. No accounts, no database, no Docker, no external cloud dependencies.

## Architecture Decisions
- **Strict module separation**:
  - `config.py`: paths (`uploads/`, `outputs/`), upload cap (`500 MB`), TTL (`3600s`), timeout (`900s`).
  - `registry.py`: sole owner of supported categories/targets, default target selection (`default_target()`), engine status checks (`engine_statuses()`, `all_engines_ready()`, `tool_versions()`), whitelisted per-card options (`validate_options()`), `ffprobe`/`pdfinfo` probing (`probe_duration()`, `probe_pdf_pages()`), 160px thumbnail command builders (`build_thumb_cmd()`), `pdftoppm` multi-page output collection, and `subprocess` argument-list builders (never `shell=True`, optional `progress_pipe=True` for `ffmpeg -progress pipe:1`).
  - `jobs.py`: sole owner of `subprocess` execution (`ThreadPoolExecutor(max_workers=1)` via `Popen`), live `%`/speed/ETA progress pipe tracking (`_communicate_with_progress()`), lazily generated cached thumbnails (`ensure_thumbnail()` with `Semaphore(1)`), thread-safe `JOBS` store + session stats (`session_stats()`), plain error summaries (`friendly_error_summary()`), one-time celebration flags (`mark_celebrated()`), elapsed/output-size tracking, reset (`reset_job()`), multi-page output zipping, bulk ZIP archive assembly, and TTL cleanup thread.
  - `app.py`: HTTP routing, upload/target/option validation, `/thumb/<job_id>` cached thumbnails, savings badge calculation, live phone stats (`_phone_stats()`), optional `CONVERZA_PASSWORD` Basic Auth gate, security headers, HTMX OOB partial rendering.
- **No DB / No Redis**: In-memory job store (`JOBS`) protected by `threading.Lock`, single worker thread to prevent phone CPU thermal throttling.
- **Responsive Workshop UI (`CONVERZA_UI_V3.md`)**:
  - **Tokens & Aesthetics**: Flat warm-paper light theme (`#f4f1ea` / `#fffdf8` / `#1c1a17`) & charcoal dark theme (`#161513` / `#1f1d1a` / `#f1ece3`), single burnt-orange accent (`#e8590c` light / `#ff7a2f` dark), `2px` borders, hard offset shadows (`4px 4px 0`), 4–10px radii (no pills, no gradients except `.stripes` hazard progress bar, no blurs/glows/confetti).
  - **Desktop Layout & Mobile Parity**: `1200px` container aligning header, workspace, and footer; centered `820px` empty state transitioning to `1024px+` 2-zone split (`340px` sticky left rail `#left-rail` + `#desktop-bulk` + right `#file-list` horizontal cards); tablet (`768px+`) `760px` horizontal cards; mobile (`<768px`) single-column + fixed bottom `#bulk-bar`; desktop right drawer (`420px`) for `/info`; inline multi-column PDF gallery with keyboard/button lightbox navigation (`ArrowLeft`/`ArrowRight`/`Esc`).
  - **Self-Hosted Assets**: `Bricolage Grotesque` 700 (`static/fonts/display.woff2`, `22.4 KB`), flat burnt-orange SVG mark (`static/favicon.svg`, `652 B`), vendored `htmx.min.js`, compiled `static/css/app.css` (`~66 KB`), compact inline JS (`~10 KB`), inline Lucide SVGs in `_icons.html`.

## Tech Stack
- Python 3.11+, Flask 3.x, Waitress 3.x (`--threads=4`)
- Jinja2 + HTMX 2.0.4 (vendored) + Tailwind CSS 3 + DaisyUI 4 + inline Lucide SVG macros
- CLI converters: `ffmpeg`, `magick`/`convert`, `pandoc`, `pdftoppm`/`pdftotext`/`pdftohtml` (Poppler), `tesseract`

## File Structure
- `app.py` — Flask app factory (`create_app()`) and routes (`/`, `/info`, `/healthz`, `/upload`, `/thumb/<id>`, `/convert/<id>`, `/convert-all`, `/jobs/<id>` GET/DELETE, `/jobs/<id>/delete`, `/jobs/<id>/cancel`, `/jobs/<id>/reset`, `/jobs/<id>/text`, `/jobs/<id>/preview`, `/jobs/<id>/media`, `/download/<id>`, `/download/<id>/page/<n>`, `/zip`, `413` toast handler)
- `config.py` — Constants and `ensure_dirs()`
- `registry.py` — Categories, targets, labels, smart default targets, engine status checks, `tool_versions()`, `probe_duration()`, `probe_pdf_pages()`, `build_thumb_cmd()`, cached tool/policy/`ocr_langs` discovery, `validate_options()`, `build_cmd()`, `build_steps()`, `collect_multipage_outputs()`
- `jobs.py` — `is_valid_job_id()`, `session_stats()`, `friendly_error_summary()`, `mark_celebrated()`, `ensure_thumbnail()`, `create_job()`, `get_job()`, `list_jobs()`, `delete_job()`, `reset_job()`, `cancel_job()`, `submit()`, `run_job()`, `_finalize_output()`, `get_job_page_path()`, `build_zip_archive()`, `cleanup_expired()`, `start_cleanup_thread()`, `clear_stale_dirs()`
- `templates/_icons.html` — 16 inline Lucide SVG icon macros
- `templates/base.html` — Sticky 56px header (gradient SVG logo rotating when `body.is-busy`, `.font-display` wordmark, status dot, icon-only theme toggle), `<main>` (`max-w-[640px]`), `#toast-area`, Info bottom sheet `<dialog>`, lightbox `<dialog id="preview-modal">`
- `templates/index.html` — Rotating empty-state `<h1>`, floating format chips, pulsing gradient upload circle, 5 category quick tiles, slim dropzone, `#file-list`, footer session counter, `#bulk-bar`, compact inline controller JS
- `templates/partials/file_card.html` — `.card-x` depth card with 3px left `--cat` bar, `56x56` `/thumb/<id>` thumbnail over icon tile, `[EXT] → [TARGET]` live-flipping header, radio format chips, per-card Options, live `%`/speed/ETA progress bar + rotating status, one-time `data-celebrate="1"` confetti & savings badge, plain error summary
- `templates/partials/bulk_bar.html` — Fixed bottom bar (`Convert all (N)` / segmented conversion bar / `Download all (ZIP)`) + OOB `#session-count-pill`
- `templates/partials/info.html` — Info bottom sheet content (`Running on this phone` live stats & tool versions, Engines, accordion Supported formats with `data-info-cat`, Known limits)
- `templates/partials/toast.html` — Auto-dismissing DaisyUI toast alert
- `templates/partials/upload_response.html` & `convert_all.html` — Multi-card + OOB bulk bar/toast responses
- `templates/partials/pages_preview.html`, `media_preview.html`, `text_preview.html` — 3-column `.page-thumb-card` grid + inline image/audio/video/HTML/text previews
- `static/css/app.css` — Compiled minified Tailwind 3 + DaisyUI 4 CSS (~86.6 KB)
- `static/fonts/display.woff2` — Self-hosted Space Grotesk Latin variable font (~22.4 KB)
- `static/favicon.svg` — Gradient rounded favicon (772 B)
- `static/js/htmx.min.js` — Vendored HTMX 2.0.4
- `static/img/logo.svg` — Converza SVG icon
- `ui-build/` — PC-only Tailwind/DaisyUI build config
- `tests/` — `test_registry.py`, `test_routes.py`, `test_hardening.py` (45 tests total)

## Completed Work
- **Phases 1–6 & Features**: Core Flask/Waitress backend, tool/policy detection, `PDF → DOCX/HTML/MD/ODT/EPUB`, multi-page PDF single-page download (`Pages (N)`), inline previews + `<dialog>` lightbox, `Popen` cancellation, hardening (`CONVERZA_PASSWORD`, UUID & path guards).
- **UI Rebuild v1–v3.1 (`CONVERZA_UI_SPEC.md`, `CONVERZA_UI_POLISH.md`, `CONVERZA_UI_V3.md`, `CONVERZA_UI_V3_1_SPACE_FIX.md`)**: Built flat warm workshop identity, `1200px` responsive container with bottom-pinned footer, `1024px+` flush-top 2-zone split (`#queue-panel` with live counts, total size, Convert/Download/Clear all actions, session & Engines drawer button + `#file-column` with `96px` desktop thumbnails, upload-time metadata probing via `probe_file_details()`, and expanding `#drop-tray`), horizontal cards (`768px+`), desktop right-side `/info` drawer, inline multi-column PDF gallery + Prev/Next lightbox, hazard-stripe progress + live ffmpeg `%`, one-time `DONE` stamp, cached `160px` thumbnails (`/thumb/<id>`), and `47/47` passing unit tests.

## Current Work
- UI v3.1 layout & metadata probe updates complete and verified (`47/47` tests); pushed to `origin/main` and ready to pull/test on Termux.

## Pending Tasks
- Pull on Termux phone (`git pull`), verify `magick -version` after `pkg upgrade -y`, and verify live mobile UX + 30-minute screen-off stability.

## Known Bugs / Environmental Notes
- On Termux: if `imagemagick` is installed without running `pkg upgrade` first, `libgvc.so` can fail to link `XML_GetCurrentLineNumber64` (fixed by `pkg update && pkg upgrade -y` to update `libexpat`); `_is_working_magick()` ensures broken `magick` binaries do not expose broken UI options.
- On Windows dev PC: `tesseract` and `pdftotext` ran live; `ffmpeg`, `magick`, `pandoc`, and `pdftoppm` are not installed on Windows.
- Live Chrome DevTools visual inspection (`chrome_devtools` MCP) was blocked on the dev PC because Chrome remote debugging (`DevToolsActivePort`) was not enabled.
