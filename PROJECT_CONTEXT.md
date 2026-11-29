# PROJECT_CONTEXT.md

## Project Purpose
Converza is a lightweight, private, self-hosted web file converter (video, audio, image, document, PDF) built with Flask and designed to run on Android via Termux. No accounts, no database, no Docker, no external cloud dependencies.

## Architecture Decisions
- **Strict module separation**:
  - `config.py`: paths (`uploads/`, `outputs/`), upload cap (`500 MB`), TTL (`3600s`), timeout (`900s`).
  - `registry.py`: sole owner of CLI binary/policy discovery (`get_tools()` including `gs`, `pdfunite`, `pdfseparate`, `pdfimages`), supported convert targets, smart defaults, engine status checks, upload metadata probing (`probe_file_info()`), 160px thumbnail commands (`build_thumb_cmd()`), `validate_options()`, `build_steps()`, `collect_multipage_outputs()`.
  - `actions.py`: action metadata (`ACTIONS`, `MULTI_ACTIONS`, `QUICK_TOOLS`), category-filtered action availability (`is_action_available()`, `available_actions()`), next-stronger compress step helper (`next_stronger_compress()`), and strict whitelist validation (`validate_action()`).
  - `tools.py`: subprocess-backed execution for Compress image (presets & `image_to_target` KB binary search), Compress PDF (`gs_pdf` presets & cascades), `keep_smaller()` guard, `merge_pdfs()`, `images_to_pdf()`, `parse_pages()` / `extract_pages()` / `split_all_pages()`, `trim_media()`, `strip_metadata()`, `resize_image()`, `rotate_image()`, `compress_video()`, `compress_audio()`, `mute_video()`, `extract_pdf_images()`, and `ocr_to_text()`.
  - `jobs.py`: single-worker `ThreadPoolExecutor(max_workers=1)` runner supporting both legacy subprocess conversion lists (`run_job()`) and Python tool callables (`run_tool_job()`), live `%`/speed/ETA tracking, lazy 160px cached thumbnails (`ensure_thumbnail()`), thread-safe `JOBS` store + session stats, combine job helper (`create_combined_job()`), bulk ZIP & clear-all cleanup.
  - `app.py`: HTTP routing (`/run/<id>`, `/panel/<id>`, `/combine`, `/convert/<id>`, `/upload` with `preferred_action`, `/jobs/clear`, `/thumb/<id>`, etc.), optional `CONVERZA_PASSWORD` Basic Auth gate, security headers, HTMX OOB partial rendering.
- **No DB / No Redis**: In-memory job store (`JOBS`) protected by `threading.Lock`, single worker thread to prevent phone CPU thermal throttling.
- **Responsive Workshop UI (`CONVERZA_UI_V3.md`, `CONVERZA_UI_V3_1_SPACE_FIX.md`, `CONVERZA_TOOLS_SPEC.md`)**:
  - **Tokens & Aesthetics**: Flat warm-paper light theme (`#f4f1ea` / `#fffdf8` / `#1c1a17`) & charcoal dark theme (`#161513` / `#1f1d1a` / `#f1ece3`), single burnt-orange accent (`#e8590c` light / `#ff7a2f` dark), `2px` ink borders, hard offset shadows (`4px 4px 0`), 4–10px radii (no pills, no gradients except `.stripes` hazard bar, no blurs/glows).
  - **Desktop Split & Tools UI**: Bottom-pinned footer, `1200px` container, centered `820px` empty state with category + Quick tools tiles, transitioning to `1024px+` 2-zone split (`340px` sticky left `#queue-panel` with live counts, total size, Convert/Download/Merge/Images-to-PDF/Clear all actions + right `#file-column` with `.card-modes` action tabs, swap-in option panels, 96px desktop thumbnails, savings comparison + Try stronger, and expanding `#drop-tray`).
  - **Self-Hosted Assets**: `Bricolage Grotesque` 700 (`static/fonts/display.woff2`, `22.4 KB`), flat burnt-orange SVG mark (`static/favicon.svg`, `652 B`), vendored `htmx.min.js`, compiled `static/css/app.css` (`~70.5 KB`), compact inline JS (`~14.5 KB`), inline Lucide SVGs in `_icons.html`.

## Tech Stack
- Python 3.11+, Flask 3.x, Waitress 3.x (`--threads=4`)
- Jinja2 + HTMX 2.0.4 (vendored) + Tailwind CSS 3 + DaisyUI 4 + inline Lucide SVG macros
- CLI tools: `ffmpeg`, `magick`/`convert`, `pandoc`, `pdftoppm`/`pdftotext`/`pdftohtml`/`pdfinfo`/`pdfunite`/`pdfseparate`/`pdfimages` (Poppler), `gs` (Ghostscript), `tesseract`

## File Structure
- `app.py` — Flask app factory and routes (`/`, `/info`, `/healthz`, `/upload`, `/thumb/<id>`, `/panel/<id>`, `/run/<id>`, `/convert/<id>`, `/convert-all`, `/combine`, `/jobs/clear`, `/jobs/<id>` GET/DELETE, `/jobs/<id>/cancel`, `/jobs/<id>/reset`, `/jobs/<id>/text`, `/jobs/<id>/preview`, `/jobs/<id>/media`, `/download/<id>`, `/download/<id>/page/<n>`, `/zip`, `413` toast)
- `actions.py` — Action definitions, tool-filtered tab ordering, strict option validation, combine & quick-tools catalogs
- `tools.py` — Tier 1 & Tier 2 subprocess runners (compress image/PDF/video/audio, `image_to_target` KB binary search, `keep_smaller`, merge/images-to-PDF, extract/split PDF pages, trim, strip metadata, resize, rotate, mute, extract PDF images, scan OCR)
- `config.py` — Constants and `ensure_dirs()`
- `registry.py` — Tool/policy discovery (`gs` + Poppler utilities + converters), convert commands, `probe_file_info()`, `build_thumb_cmd()`, `collect_multipage_outputs()`
- `jobs.py` — Job lifecycle (`submit`, `run_job`, `run_tool_job`, `create_combined_job`, `clear_all_jobs`, `ensure_thumbnail`, `cleanup_expired`, ZIP builder)
- `templates/_icons.html` — 16 inline Lucide SVG icon macros
- `templates/base.html` — Sticky 56px header, bottom-pinned footer, `#toast-area`, Info drawer `<dialog>`, lightbox `<dialog id="preview-modal">` (Prev/Next + keys), `<dialog id="combine-modal">` (reorder + page size)
- `templates/index.html` — Empty state (`intro`, dropzone, categories, Quick tools), 2-zone split workspace (`#left-rail` + `#file-column` + `#drop-tray`), controller JS
- `templates/partials/` — `file_card.html`, `action_panel.html`, `queue_panel.html`, `bulk_bar.html`, `_bulk_inner.html`, `combine_response.html`, `clear_all.html`, `info.html`, `toast.html`, `upload_response.html`, `convert_all.html`, `pages_preview.html`, `media_preview.html`, `text_preview.html`
- `static/css/app.css` — Compiled minified Tailwind 3 + DaisyUI 4 CSS (~70.5 KB)
- `static/fonts/display.woff2` — Self-hosted Bricolage Grotesque 700 Latin font (~22.4 KB)
- `static/favicon.svg` & `static/img/logo.svg` — Flat burnt-orange swap SVG mark (652 B)
- `static/js/htmx.min.js` — Vendored HTMX 2.0.4
- `ui-build/` — PC-only Tailwind/DaisyUI build config
- `tests/` — `test_registry.py`, `test_routes.py`, `test_hardening.py`, `test_tools.py` (55 tests total)

## Completed Work
- **Phases 1–6 & Hardening**: Flask/Waitress backend, tool/policy detection, multi-page PDF handling, previews + lightbox, `Popen` cancellation, Basic Auth + path guards.
- **UI Rebuild & Polish (`v1`–`v3.1`)**: Flat warm workshop UI, `1200px` responsive split layout with sticky `#queue-panel`, expanding `#drop-tray`, pinned footer, `96px` thumbnails, and upload metadata probing.
- **Toolbox Expansion (`CONVERZA_TOOLS_SPEC.md`)**: Implemented `actions.py`, `tools.py`, `/run`, `/panel`, `/combine`, Tier 1 & Tier 2 tools (image/PDF/video/audio compression with target-KB binary search & Ghostscript cascades, merge PDFs, images to PDF with ordering dialog & A4/Original sizing, split/extract PDF pages, trim media, remove metadata, resize, rotate, mute, extract PDF images, scan OCR), per-card `.card-modes` action tabs, savings comparison & `Try stronger`, home Quick tools tiles, Ghostscript + Tools Info drawer updates, and `55/55` passing tests.

## Current Work
- Converza toolbox (`CONVERZA_TOOLS_SPEC.md`) complete and verified (`55/55` tests); pushed to `origin/main` and ready for Termux pull (`pkg install ghostscript`).

## Pending Tasks
- On Termux phone: run `pkg install ghostscript` (`gs --version`), pull (`git pull`), verify `magick -version`, and smoke-test live PDF/image compression, merge, and trim flows on mobile.

## Known Bugs / Environmental Notes
- On Termux: if `imagemagick` is installed without running `pkg upgrade` first, `libgvc.so` can fail to link `XML_GetCurrentLineNumber64` (fixed by `pkg update && pkg upgrade -y` to update `libexpat`); `_is_working_magick()` ensures broken `magick` binaries do not expose broken UI options.
- On Windows dev PC: `tesseract` and `pdftotext` ran live; `ffmpeg`, `magick`, `pandoc`, and `pdftoppm` are not installed on Windows.
- Live Chrome DevTools visual inspection (`chrome_devtools` MCP) was blocked on the dev PC because Chrome remote debugging (`DevToolsActivePort`) was not enabled.
