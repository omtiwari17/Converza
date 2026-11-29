# Converza: Tools Spec (Compress and more)

> Give this to the agent after the existing guides. It adds **tools beside "Convert"** (compress, resize, merge, split, trim, and more) without changing the approved theme and layout. Same rules as before: simple, one job at a time, no shell strings, every option whitelisted.

---

## 1. What we are adding (and why)

Converting is only one of the things people do with files on a phone. The most useful extras are about **making files smaller or fixing them** (forms and portals have size limits, WhatsApp and email have limits).

### Tier 1: build first

| Tool | For | What it does |
|---|---|---|
| **Compress image** | jpg, png, webp | Presets, plus **target size** (50 KB, 100 KB, 200 KB, 500 KB, 1 MB, custom) |
| **Compress PDF** | pdf | Presets, plus **target size** |
| **Merge PDFs** | 2+ pdf | One PDF, user-defined order |
| **Images to one PDF** | 2+ images | One PDF, A4 or original size, user-defined order |
| **Pick pages / split PDF** | pdf | Extract pages like `1-3,5`, or split every page into a ZIP |
| **Trim video / audio** | video, audio | Cut a start-to-end section |
| **Remove metadata** | image, video | Strips EXIF, GPS location and tags (privacy) |

### Tier 2: after Tier 1 works

| Tool | For | What it does |
|---|---|---|
| Resize image | image | Width in px or percent |
| Rotate image | image | 90, 180, 270 |
| Compress video | video | Presets (heavy on a phone, show a warning) |
| Compress audio | audio | Bitrate presets |
| Remove audio from video | video | Mute |
| Extract images from PDF | pdf | ZIP of embedded images |
| Scan to text (OCR) | pdf, image | Plain text from scanned pages (slow, warn) |
| Scan documents with camera | phone | Take photos, clean them up, get one PDF |

### Tier 3: optional

Lock and unlock PDF (needs `qpdf`), searchable OCR PDF, video to GIF with custom fps and width.

---

## 2. Extra tools to install (Termux)

```bash
pkg install ghostscript qpdf
```

- `ghostscript` (`gs`) is required for PDF compression.
- `qpdf` is optional (only for Tier 3).
- Merge, split and extract-images use Poppler, which is already installed (`pdfunite`, `pdfseparate`, `pdfinfo`, `pdfimages`).
- Verify with `gs --version`. If `gs` is missing, hide "Compress PDF" and show it as "Not available" in the Info drawer (never offer a broken tool).

---

## 3. Backend design

### 3.1 Concept: actions, not just conversions

Today a job means "convert to a target". Generalize it to an **action**:

```python
# actions.py
ACTIONS = {
    'convert':   {'label': 'Convert',         'categories': {'video', 'audio', 'image', 'document', 'pdf'}},
    'compress':  {'label': 'Compress',        'categories': {'image', 'pdf', 'video', 'audio'}},
    'resize':    {'label': 'Resize',          'categories': {'image'}},
    'rotate':    {'label': 'Rotate',          'categories': {'image'}},
    'strip':     {'label': 'Remove metadata', 'categories': {'image', 'video'}},
    'trim':      {'label': 'Trim',            'categories': {'video', 'audio'}},
    'mute':      {'label': 'Remove audio',    'categories': {'video'}},
    'pages':     {'label': 'Pages',           'categories': {'pdf'}},
    'pdfimages': {'label': 'Extract images',  'categories': {'pdf'}},
    'ocr':       {'label': 'Scan to text',    'categories': {'pdf', 'image'}},
}
MULTI_ACTIONS = {'merge_pdf', 'images_to_pdf'}     # take several jobs as input
```

Job record gets: `action` (default `convert`), `opts` (dict, validated), `note` (string, for messages like "Already optimized"), `meta` (probe info), and `outputs` (list, for ZIP-style results).

The job runner now executes a **Python function** instead of one command, because some tools need loops (target size) or several steps:

```python
# jobs.py (change)
def submit(job_id, fn):               # fn() -> (out_path, note)
    POOL.submit(run_job, job_id, fn)

def run_job(job_id, fn):
    set_status(job_id, 'running')
    try:
        out, note = fn()
        finish(job_id, output=str(out), note=note)
    except ToolError as e:
        fail(job_id, str(e))
    except Exception:
        fail(job_id, 'Something went wrong while processing this file.')
```

Keep `registry.py` as the only place that knows commands. Put the helpers below in `tools.py` and call them from `registry.py`.

### 3.2 tools.py (helpers)

```python
import os, re, shutil, subprocess, zipfile
from pathlib import Path

MAGICK = shutil.which('magick') or shutil.which('convert')
GS = shutil.which('gs')

class ToolError(Exception):
    pass

def sh(cmd, timeout=900):
    try:
        subprocess.run(cmd, check=True, timeout=timeout, capture_output=True)
    except subprocess.TimeoutExpired:
        raise ToolError('Timed out. Try a smaller file.')
    except subprocess.CalledProcessError as e:
        raise ToolError(e.stderr.decode(errors='ignore')[-300:] or 'Tool failed')

def size(p):
    return os.path.getsize(p)

def keep_smaller(src, out):
    """If the result is not smaller, keep the original so we never make files bigger."""
    if size(out) >= size(src):
        shutil.copy(src, out)
        return out, 'Already optimized: no smaller version possible'
    return out, ''

def pdf_pages(src):
    out = subprocess.run(['pdfinfo', str(src)], capture_output=True, text=True, timeout=10).stdout
    m = re.search(r'^Pages:\s+(\d+)', out, re.M)
    return int(m.group(1)) if m else 0
```

### 3.3 Compress image

Presets and target size:

```python
IMG_PRESETS = {'light': (85, None), 'balanced': (75, 2560), 'strong': (60, 1600)}   # quality, max side

def compress_image(src, out_dir, ext, opts):
    if opts.get('target_kb'):
        return image_to_target(src, out_dir / 'out.jpg', int(opts['target_kb']) * 1024)
    q, maxside = IMG_PRESETS[opts['preset']]
    ext = 'jpg' if ext in ('jpg', 'jpeg') else ext
    out = out_dir / f'out.{ext}'
    cmd = [MAGICK, str(src), '-auto-orient', '-strip']
    if maxside:
        cmd += ['-resize', f'{maxside}x{maxside}>']          # only shrink, never enlarge
    if ext in ('jpg', 'webp'):
        cmd += ['-quality', str(q)]
    if ext == 'jpg':
        cmd += ['-sampling-factor', '4:2:0', '-interlace', 'Plane']
    if ext == 'png':
        cmd += ['-define', 'png:compression-level=9']
        if opts['preset'] != 'light':
            cmd += ['-colors', '256' if opts['preset'] == 'balanced' else '128']
    sh(cmd + [str(out)], 120)
    return keep_smaller(src, out)

def image_to_target(src, out, target):
    """Binary search the JPEG quality; if even q=5 is too big, shrink the image and retry."""
    scale = 100
    for _ in range(6):
        lo, hi, best = 5, 95, None
        while lo <= hi:
            q = (lo + hi) // 2
            _encode(src, out, scale, q)
            if size(out) <= target:
                best, lo = q, q + 1
            else:
                hi = q - 1
        if best:
            _encode(src, out, scale, best)
            return out, f'Reached target (quality {best}, scale {scale}%)'
        scale = int(scale * 0.8)
    raise ToolError('Could not reach that size. Try a larger target.')

def _encode(src, out, scale, q):
    sh([MAGICK, str(src), '-auto-orient', '-strip', '-background', 'white', '-alpha', 'remove', '-alpha', 'off',
        '-resize', f'{scale}%', '-quality', str(q), '-sampling-factor', '4:2:0', str(out)], 60)
```

Notes: target-size output is always JPG (tell the user: "Target size saves as JPG"). Animated GIFs: use only the first frame by passing `src + '[0]'` and warn, or hide compress for gif.

### 3.4 Compress PDF (Ghostscript)

```python
PDF_PRESETS = {'light': '/printer', 'balanced': '/ebook', 'strong': '/screen'}

def gs_pdf(src, out, setting, dpi=None):
    cmd = [GS, '-sDEVICE=pdfwrite', '-dCompatibilityLevel=1.4', f'-dPDFSETTINGS={setting}',
           '-dNOPAUSE', '-dQUIET', '-dBATCH', '-dDetectDuplicateImages=true', '-dCompressFonts=true',
           f'-sOutputFile={out}']
    if dpi:
        cmd += ['-dDownsampleColorImages=true', '-dColorImageDownsampleType=/Bicubic', f'-dColorImageResolution={dpi}',
                '-dDownsampleGrayImages=true', '-dGrayImageDownsampleType=/Bicubic', f'-dGrayImageResolution={dpi}']
    sh(cmd + [str(src)], 1800)

def compress_pdf(src, out_dir, opts):
    out = out_dir / 'out.pdf'
    if opts.get('target_kb'):
        target = int(opts['target_kb']) * 1024
        for setting, dpi in [('/printer', None), ('/ebook', None), ('/screen', None), ('/screen', 60), ('/screen', 45)]:
            gs_pdf(src, out, setting, dpi)
            if size(out) <= target:
                return keep_smaller(src, out)
        raise ToolError('Could not reach that size. Try a larger target.')
    gs_pdf(src, out, PDF_PRESETS[opts['preset']])
    return keep_smaller(src, out)
```

- Ghostscript keeps text selectable. Scanned or photo-heavy PDFs (like newspaper pages) shrink the most; text-only PDFs may not shrink, which is why `keep_smaller` exists.
- Each pass can take a while on a phone: use progress text "Compressing..." (indeterminate bar) and the 1800 second timeout.

### 3.5 Merge, images to PDF, pages

```python
def merge_pdfs(paths, out_dir):
    out = out_dir / 'out.pdf'
    sh(['pdfunite', *[str(p) for p in paths], str(out)], 300)
    return out, f'{sum(pdf_pages(p) for p in paths)} pages'

def images_to_pdf(paths, out_dir, page='a4'):
    out = out_dir / 'out.pdf'
    cmd = [MAGICK, *[str(p) for p in paths], '-auto-orient', '-background', 'white', '-alpha', 'remove', '-alpha', 'off']
    if page == 'a4':
        cmd += ['-resize', '1240x1754', '-gravity', 'center', '-extent', '1240x1754']   # A4 at 150 dpi
    cmd += ['-units', 'PixelsPerInch', '-density', '150', '-compress', 'jpeg', '-quality', '85', str(out)]
    sh(cmd, 600)
    return out, f'{len(paths)} pages'

RANGE = re.compile(r'^\d+(-\d+)?(,\d+(-\d+)?)*$')

def parse_pages(spec, total):
    if not RANGE.match(spec):
        raise ToolError('Use pages like 1-3,5')
    pages = []
    for part in spec.split(','):
        a, _, b = part.partition('-')
        a, b = int(a), int(b or a)
        if a < 1 or b < a or b > total:
            raise ToolError(f'Pages must be between 1 and {total}')
        pages += range(a, b + 1)
    return pages

def extract_pages(src, out_dir, spec, total):
    pages = parse_pages(spec, total)
    tmp = out_dir / 'pages'
    tmp.mkdir(exist_ok=True)
    sh(['pdfseparate', str(src), str(tmp / 'p-%d.pdf')], 300)
    files = [tmp / f'p-{n}.pdf' for n in pages]
    out = out_dir / 'out.pdf'
    if len(files) == 1:
        shutil.copy(files[0], out)
    else:
        sh(['pdfunite', *[str(f) for f in files], str(out)], 300)
    return out, f'{len(files)} pages'

def split_all_pages(src, out_dir):
    tmp = out_dir / 'pages'
    tmp.mkdir(exist_ok=True)
    sh(['pdfseparate', str(src), str(tmp / 'page-%d.pdf')], 300)
    return zip_dir(tmp, out_dir / 'out.zip'), 'One PDF per page'

def zip_dir(folder, out_zip):
    with zipfile.ZipFile(out_zip, 'w', zipfile.ZIP_DEFLATED) as z:
        for f in sorted(Path(folder).iterdir()):
            z.write(f, f.name)
    return out_zip
```

### 3.6 Trim, strip, mute, resize, rotate, audio/video compress

```python
TIME = re.compile(r'^(\d{1,2}:)?\d{1,2}:\d{2}(\.\d+)?$|^\d+(\.\d+)?$')   # 1:30, 00:01:30, 90

def to_seconds(t):
    parts = [float(x) for x in t.split(':')]
    s = 0
    for p in parts:
        s = s * 60 + p
    return s

def trim_media(src, out_dir, ext, start, end, precise):
    if not (TIME.match(start) and TIME.match(end)) or to_seconds(end) <= to_seconds(start):
        raise ToolError('Enter a valid start and end time, end after start.')
    out = out_dir / f'out.{ext}'
    cmd = ['ffmpeg', '-y', '-ss', start, '-to', end, '-i', str(src)]
    if not precise:
        cmd += ['-c', 'copy']                      # instant, cuts at the nearest keyframe
    return sh(cmd + [str(out)], 1800) or (out, '')

def strip_metadata(src, out_dir, ext, category):
    out = out_dir / f'out.{ext}'
    if category == 'image':
        sh([MAGICK, str(src), '-strip', str(out)], 120)
    else:
        sh(['ffmpeg', '-y', '-i', str(src), '-map_metadata', '-1', '-c', 'copy', str(out)], 600)
    return out, 'Metadata removed'

def mute_video(src, out_dir, ext):
    out = out_dir / f'out.{ext}'
    sh(['ffmpeg', '-y', '-i', str(src), '-an', '-c:v', 'copy', str(out)], 600)
    return out, ''

def resize_image(src, out_dir, ext, width=None, percent=None):
    out = out_dir / f'out.{ext}'
    geom = f'{int(width)}x' if width else f'{int(percent)}%'
    sh([MAGICK, str(src), '-auto-orient', '-resize', geom, str(out)], 120)
    return out, ''

def rotate_image(src, out_dir, ext, deg):
    if deg not in (90, 180, 270):
        raise ToolError('Invalid rotation')
    out = out_dir / f'out.{ext}'
    sh([MAGICK, str(src), '-auto-orient', '-rotate', str(deg), str(out)], 120)
    return out, ''

VIDEO_PRESETS = {'light': (23, None), 'balanced': (28, 1080), 'strong': (32, 720)}   # crf, max height

def compress_video(src, out_dir, preset):
    crf, maxh = VIDEO_PRESETS[preset]
    out = out_dir / 'out.mp4'
    cmd = ['ffmpeg', '-y', '-i', str(src), '-c:v', 'libx264', '-preset', 'veryfast', '-crf', str(crf), '-threads', '2']
    if maxh:
        cmd += ['-vf', f"scale=-2:'min({maxh},ih)'"]
    cmd += ['-c:a', 'aac', '-b:a', '128k', '-movflags', '+faststart', str(out)]
    sh(cmd, 3600)
    return keep_smaller(src, out)

AUDIO_PRESETS = {'light': 192, 'balanced': 128, 'strong': 96}                         # kbps

def compress_audio(src, out_dir, preset):
    out = out_dir / 'out.mp3'
    sh(['ffmpeg', '-y', '-i', str(src), '-vn', '-c:a', 'libmp3lame', '-b:a', f'{AUDIO_PRESETS[preset]}k', str(out)], 900)
    return keep_smaller(src, out)
```

Extract PDF images: `pdfimages -all in.pdf out_dir/img` then `zip_dir`. Scan to text (OCR): `pdftoppm -r 200 -gray in.pdf tmp/p`, then `tesseract tmp/p-N.pgm out_dir/pN` for each page, concatenate to one `.txt`. Show "Slow on phones" and run page by page with a per-page timeout.

### 3.7 Option validation (must follow)

| Option | Allowed values |
|---|---|
| `preset` | `light`, `balanced`, `strong` only |
| `target_kb` | integer from 20 to 20000 |
| `width` | integer from 16 to 8000; `percent` integer from 5 to 400 |
| `deg` | 90, 180, 270 |
| `pages` | matches `RANGE`, then checked against the real page count |
| `start`, `end` | match `TIME` |
| `page` (images to PDF) | `a4` or `original` |
| `precise` | boolean |
| `action` | key of `ACTIONS` and the file's category is in its `categories` |

Reject everything else with 400 before building any command. Never place raw form text into a command.

### 3.8 Routes (new and changed)

| Method | Path | Purpose |
|---|---|---|
| POST | `/run/<job_id>` | Form: `action` plus options. Validates, then submits. `/convert/<id>` stays and calls the same code with `action=convert` |
| GET | `/panel/<job_id>?action=compress` | Returns the options panel partial for that action (HTMX swap) |
| POST | `/combine` | Form: `kind=merge_pdf` or `images_to_pdf`, `ids=a,b,c` **in the chosen order**, `page`. Creates a new job and returns its card |
| GET | `/info` | Add Ghostscript to the engines list |

On upload, run the quick probe once (`pdfinfo`, `identify`, `ffprobe`) and store `job['meta']` (page count, dimensions, duration) for the card and for validation.

---

## 4. UI changes (same theme, same layout)

### 4.1 Action tabs on each file card

Above "Convert to", add a row of **action tabs** (mono, uppercase, underline on the active one, 40px high, scroll horizontally if needed on phones). Show only the actions valid for that file's category, in this order:

| File | Tabs |
|---|---|
| PDF | CONVERT · COMPRESS · PAGES · IMAGES · SCAN |
| Image | CONVERT · COMPRESS · RESIZE · ROTATE · CLEAN |
| Video | CONVERT · COMPRESS · TRIM · MUTE · CLEAN |
| Audio | CONVERT · COMPRESS · TRIM |
| Document | CONVERT (no tabs shown) |

("CLEAN" is the short label for Remove metadata; "SCAN" is Scan to text; "IMAGES" is Extract images.) Selecting a tab swaps the options area (`hx-get="/panel/<id>?action=..."`, target the card's `.panel`). The primary button label follows the action: `Convert to JPG`, `Compress PDF`, `Extract pages`, `Trim video`.

### 4.2 Option panels

**Compress (image, PDF, video, audio)**
```
 Strength   [ Light ] [ Balanced ] [ Strong ]          (balanced pre-selected)
 or target  (50 KB) (100 KB) (200 KB) (500 KB) (1 MB)  [ custom KB ]     (image and PDF only)
 hint line: "Balanced: good quality, about 40 to 70% smaller"   (mono, muted)
 button:    [ Compress PDF ]
```
- Choosing a target chip or typing a custom value switches off the strength chips (and vice versa).
- Image panel adds a small note under target size: "Target size saves as JPG".
- Video panel shows a warning line: "Heavy on a phone: it can take several minutes and warm the device."

**Resize (image):** two inputs: Width (px) or Percent, with quick chips (1920, 1280, 800, 50%). **Rotate:** three chips (90, 180, 270) with a rotated preview of the thumbnail. **Clean metadata:** single line "Removes EXIF, GPS and other tags." and the button. **Pages (PDF):** text input `1-3,5` with the page count shown ("8 pages") and a second button "Split every page (ZIP)". **Trim:** two time inputs (start, end, `mm:ss`), a checkbox "Precise cut (slower)", and the media duration from the probe.

### 4.3 Result display for size tools

The done state leads with the savings, large and in mono:

```
 [stamp: DONE]
 16.1 MB  ->  5.2 MB        -68%
 [ Download ]  [ Try stronger ]  [ Convert again ]
```
- "Try stronger" appears for compress results, re-runs from the **original** file one preset higher (light, balanced, strong, then a lower target).
- If the note says "Already optimized", show it in muted text and offer only Download and Convert again.
- Include a small before/after thumbnail pair for image compression (original vs result, both at 96px).

### 4.4 Combine (multi-file) in the Queue panel

When 2 or more PDFs are in the list, the Queue panel shows a **"Merge PDFs"** button; with 2 or more images, **"Images to one PDF"**. Clicking opens a dialog:

- A list of the selected files with **up and down arrow buttons** to set the order (no drag library; arrows work on phones and desktops). Each row has a checkbox to include or exclude it.
- For images: page size chips (A4, Original).
- Button: "Create PDF". The result appears as a **new file card** in the list (already in the done state with Download).

On phones the same buttons appear in the fixed bottom bar area as a secondary row.

### 4.5 Home (empty) screen: tool shortcuts

Under the five category tiles, add a row **"Quick tools"** with flat tiles: Compress PDF, Compress image, Merge PDFs, Images to PDF, Split PDF, Trim video. Tapping one opens the file picker (with a matching `accept` filter) and, after upload, the card opens with that action tab already selected (store `preferred_action` in the upload request). Merge and Images to PDF open the file picker with `multiple`, then the combine dialog.

Update the home subtitle to: "Convert, compress and edit. Private, on your device."

### 4.6 Info drawer

Add rows to Engines: `Ghostscript (PDF compression)` with a Ready or Missing badge. Add an accordion section "Tools" listing every action by category.

### 4.7 Copy

| Place | Text |
|---|---|
| Compress done | 16.1 MB -> 5.2 MB (-68%) |
| Already small | Already optimized: no smaller version possible |
| Target missed | Could not reach that size. Try a larger target. |
| Trim error | Enter a valid start and end time, end after start. |
| Pages error | Use pages like 1-3,5 |
| Video warning | Heavy on a phone: it can take several minutes and warm the device. |

---

## 5. Limits to show (Info drawer and footer line)

- Compression gains depend on the file: photos and scanned PDFs shrink a lot; files that are already compressed (small JPG, MP4) shrink little. We never return a bigger file.
- Video compress, OCR and big PDFs are slow on a phone; one job at a time.
- Target size for images always produces JPG.
- No Word, Excel or PowerPoint compression.

---

## 6. Build order and acceptance

**Phase A: Foundation**
1. Add `actions.py`, `tools.py`, the job `action`/`opts`/`note`/`meta` fields, `/run`, `/panel`, option validation, upload probes.
2. Done when: `curl` can run `action=convert` exactly as before.

**Phase B: Tier 1 tools**
3. Compress image (presets and target size), compress PDF (presets and target size), strip metadata, trim.
4. Merge PDFs, images to PDF, pages (extract and split) with the combine dialog.
5. Done when every acceptance test below passes.

**Phase C: UI**
6. Action tabs, option panels, savings result row, Try stronger, Queue panel combine buttons, home Quick tools, Info drawer updates. Keep the approved theme.

**Phase D: Tier 2** (resize, rotate, video and audio compress, mute, extract images, OCR, camera scan), then Tier 3 only if asked.

**Acceptance tests**
- [ ] A 16 MB image-heavy PDF compressed with Balanced is clearly smaller, opens correctly, and its text is still selectable.
- [ ] A 4 MB photo with target 200 KB ends at or under 200 KB.
- [ ] Compressing an already tiny file returns "Already optimized" and the original size, never a bigger file.
- [ ] Merging two PDFs gives a PDF whose page count is the sum, in the chosen order.
- [ ] Three images with "Images to one PDF" produce 3 A4 pages in the chosen order.
- [ ] Pages `2-4,7` extracts exactly 4 pages; `0-3`, `9-2` and `abc` are rejected with a clear message.
- [ ] Trimming a 1 minute video from 0:10 to 0:20 produces about 10 seconds.
- [ ] A photo with GPS EXIF has no GPS data after "Clean" (`identify -verbose` shows none).
- [ ] Invalid `action`, `preset` or numeric values return 400 and never reach a command.
- [ ] Missing Ghostscript hides Compress PDF and shows "Missing" in the Info drawer.
- [ ] The approved theme, layout and the existing Convert flow still work unchanged.
