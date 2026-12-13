from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

TIMEOUT_SHORT = 120
TIMEOUT_MED = 600
TIMEOUT_LONG = 1800
TIMEOUT_VIDEO = 3600

IMG_PRESETS: dict[str, tuple[int, int | None]] = {
    'light': (85, None),
    'balanced': (75, 2560),
    'strong': (60, 1600),
}

PDF_PRESETS: dict[str, str] = {
    'light': '/printer',
    'balanced': '/ebook',
    'strong': '/screen',
}

VIDEO_PRESETS: dict[str, tuple[int, int | None]] = {
    'light': (23, None),
    'balanced': (28, 1080),
    'strong': (32, 720),
}

AUDIO_PRESETS: dict[str, int] = {
    'light': 192,
    'balanced': 128,
    'strong': 96,
}

RANGE_RE = re.compile(r'^\d+(-\d+)?(,\d+(-\d+)?)*$')
TIME_RE = re.compile(r'^(\d{1,2}:)?\d{1,2}:\d{2}(\.\d+)?$|^\d+(\.\d+)?$')


class ToolError(Exception):
    """User-facing processing failure from a CLI tool or validation check."""


def _find_magick() -> str | None:
    import registry
    return str(registry.get_tools().get('magick') or '') or None


def _find_bin(key: str, default_name: str) -> str:
    import registry
    return str(registry.get_tools().get(key) or default_name)


def _check_cancelled() -> None:
    import jobs
    if jobs.is_cancelled():
        raise InterruptedError('Cancelled')


def sh(cmd: list[str], timeout: int = 900) -> subprocess.CompletedProcess | None:
    """Execute a subprocess safely (never shell=True), supporting live job cancellation."""
    import jobs
    jid = jobs.current_job_id()
    if jid:
        _check_cancelled()
        proc: subprocess.Popen | None = None
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            if not jobs.register_active_proc(proc, jid):
                raise InterruptedError('Cancelled')
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            if proc is not None:
                try:
                    proc.kill()
                    proc.communicate()
                except OSError:
                    pass
            if jobs.is_cancelled(jid):
                raise InterruptedError('Cancelled')
            raise ToolError('Timed out. Try a smaller file.')
        except OSError as e:
            raise ToolError(str(e) or 'Required tool could not be started.')
        finally:
            jobs.unregister_active_proc(jid)

        _check_cancelled()
        if proc.returncode != 0:
            err = (stderr or b'').decode(errors='ignore').strip()
            raise ToolError(err[-300:] if err else 'Tool failed')
        return None

    try:
        return subprocess.run(cmd, check=True, timeout=timeout, capture_output=True)
    except subprocess.TimeoutExpired:
        raise ToolError('Timed out. Try a smaller file.')
    except subprocess.CalledProcessError as e:
        err = (e.stderr or b'').decode(errors='ignore').strip()
        raise ToolError((err[-300:] if err else 'Tool failed'))
    except OSError as e:
        raise ToolError(str(e) or 'Required tool could not be started.')


def size(p: str | Path) -> int:
    return os.path.getsize(p)


def keep_smaller(src: str | Path, out: str | Path) -> tuple[Path, str]:
    """Keep the original file whenever output is not smaller."""
    out_p = Path(out)
    src_p = Path(src)
    if not out_p.is_file() or size(out_p) >= size(src_p):
        shutil.copy(src_p, out_p)
        return out_p, 'Already optimized: no smaller version possible'
    return out_p, ''


def pdf_pages(src: str | Path) -> int:
    pdfinfo = _find_bin('pdfinfo', 'pdfinfo')
    try:
        res = subprocess.run([pdfinfo, str(src)], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return 0
    m = re.search(r'^Pages:\s+(\d+)', res.stdout or '', re.M)
    return int(m.group(1)) if m else 0


def _encode_jpg_at(magick: str, src: str | Path, out: Path, scale: int, q: int) -> None:
    sh(
        [
            magick, str(src), '-auto-orient', '-strip',
            '-background', 'white', '-alpha', 'remove', '-alpha', 'off',
            '-resize', f'{scale}%', '-quality', str(q),
            '-sampling-factor', '4:2:0', str(out),
        ],
        60,
    )


def image_to_target(src: str | Path, out: str | Path, target_bytes: int) -> tuple[Path, str]:
    """Binary search JPEG quality and fallback scale down until output <= target_bytes."""
    magick = _find_magick()
    if not magick:
        raise ToolError('ImageMagick is not available on this device.')
    out_p = Path(out)
    src_spec = f'{src}[0]' if str(src).lower().endswith('.gif') else str(src)
    scale = 100
    for _ in range(6):
        lo, hi, best = 5, 95, None
        while lo <= hi:
            _check_cancelled()
            q = (lo + hi) // 2
            _encode_jpg_at(magick, src_spec, out_p, scale, q)
            if size(out_p) <= target_bytes:
                best, lo = q, q + 1
            else:
                hi = q - 1
        if best is not None:
            _encode_jpg_at(magick, src_spec, out_p, scale, best)
            return out_p, f'Reached target (quality {best}, scale {scale}%)'
        scale = max(10, int(scale * 0.8))
    raise ToolError('Could not reach that size. Try a larger target.')


def _writable_image_ext(ext: str) -> str:
    """Return an ImageMagick-writable extension, falling back to jpg if HEIC encoding is unavailable."""
    clean = 'jpg' if ext.lower() in ('jpg', 'jpeg') else ext.lower()
    if clean in ('heic', 'heif'):
        import registry
        if not registry.get_tools().get('magick_heic'):
            return 'jpg'
    return clean


def compress_image(src: str | Path, out_dir: Path, ext: str, opts: dict) -> tuple[Path, str]:
    magick = _find_magick()
    if not magick:
        raise ToolError('ImageMagick is not available on this device.')
    if opts.get('target_kb'):
        return image_to_target(src, out_dir / 'out.jpg', int(opts['target_kb']) * 1024)
    preset = opts.get('preset', 'balanced')
    q, maxside = IMG_PRESETS[preset]
    clean_ext = 'jpg' if ext.lower() in ('jpg', 'jpeg') else ext.lower()
    out_ext = 'png' if clean_ext == 'gif' else _writable_image_ext(clean_ext)
    src_spec = f'{src}[0]' if clean_ext == 'gif' else str(src)
    out = out_dir / f'out.{out_ext}'
    cmd = [magick, src_spec, '-auto-orient', '-strip']
    if maxside:
        cmd += ['-resize', f'{maxside}x{maxside}>']
    if out_ext in ('jpg', 'webp', 'avif', 'heic', 'heif'):
        cmd += ['-quality', str(q)]
    if out_ext == 'jpg':
        cmd += ['-sampling-factor', '4:2:0', '-interlace', 'Plane']
    if clean_ext in ('png', 'gif'):
        cmd += ['-define', 'png:compression-level=9']
        if preset != 'light':
            cmd += ['-colors', '256' if preset == 'balanced' else '128']
    sh(cmd + [str(out)], TIMEOUT_SHORT)
    if clean_ext == 'gif':
        return out, ''
    return keep_smaller(src, out)


def gs_pdf(src: str | Path, out: Path, setting: str, dpi: int | None = None) -> None:
    gs = _find_bin('gs', '')
    if not gs:
        raise ToolError('Ghostscript is not available on this device.')
    cmd = [
        gs, '-sDEVICE=pdfwrite', '-dCompatibilityLevel=1.4',
        f'-dPDFSETTINGS={setting}', '-dNOPAUSE', '-dQUIET', '-dBATCH',
        '-dDetectDuplicateImages=true', '-dCompressFonts=true',
        f'-sOutputFile={out}',
    ]
    if dpi:
        cmd += [
            '-dDownsampleColorImages=true', '-dColorImageDownsampleType=/Bicubic',
            f'-dColorImageResolution={dpi}',
            '-dDownsampleGrayImages=true', '-dGrayImageDownsampleType=/Bicubic',
            f'-dGrayImageResolution={dpi}',
        ]
    sh(cmd + [str(src)], TIMEOUT_LONG)


def compress_pdf(src: str | Path, out_dir: Path, opts: dict) -> tuple[Path, str]:
    out = out_dir / 'out.pdf'
    if opts.get('target_kb'):
        target = int(opts['target_kb']) * 1024
        for setting, dpi in [('/printer', None), ('/ebook', None), ('/screen', None), ('/screen', 60), ('/screen', 45)]:
            _check_cancelled()
            gs_pdf(src, out, setting, dpi)
            if size(out) <= target:
                return keep_smaller(src, out)
        raise ToolError('Could not reach that size. Try a larger target.')
    preset = opts.get('preset', 'balanced')
    gs_pdf(src, out, PDF_PRESETS[preset])
    return keep_smaller(src, out)


def zip_dir(folder: Path, out_zip: Path) -> Path:
    with zipfile.ZipFile(out_zip, 'w', zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(Path(folder).iterdir()):
            if f.is_file():
                zf.write(f, f.name)
    return out_zip


def merge_pdfs(paths: list[Path], out_dir: Path) -> tuple[Path, str]:
    pdfunite = _find_bin('pdfunite', 'pdfunite')
    out = out_dir / 'out.pdf'
    sh([pdfunite, *[str(p) for p in paths], str(out)], 300)
    total = sum(pdf_pages(p) for p in paths)
    return out, (f'{total} pages' if total else '')


def images_to_pdf(paths: list[Path], out_dir: Path, page: str = 'a4') -> tuple[Path, str]:
    magick = _find_magick()
    if not magick:
        raise ToolError('ImageMagick is not available on this device.')
    out = out_dir / 'out.pdf'
    cmd = [magick, *[str(p) for p in paths], '-auto-orient', '-background', 'white', '-alpha', 'remove', '-alpha', 'off']
    if page == 'a4':
        cmd += ['-resize', '1240x1754', '-gravity', 'center', '-extent', '1240x1754']
    cmd += ['-units', 'PixelsPerInch', '-density', '150', '-compress', 'jpeg', '-quality', '85', str(out)]
    sh(cmd, TIMEOUT_MED)
    return out, f"{len(paths)} page{'s' if len(paths) != 1 else ''}"


def parse_pages(spec: str, total: int | None) -> list[int]:
    clean = (spec or '').strip()
    if not RANGE_RE.match(clean):
        raise ToolError('Use pages like 1-3,5')
    pages: list[int] = []
    for part in clean.split(','):
        a_s, _, b_s = part.partition('-')
        a = int(a_s)
        b = int(b_s or a_s)
        if a < 1 or b < a or (total and total > 0 and b > total):
            limit_txt = str(total) if (total and total > 0) else 'total'
            raise ToolError(f'Pages must be between 1 and {limit_txt}')
        pages.extend(range(a, b + 1))
    return pages


def extract_pages(src: str | Path, out_dir: Path, spec: str, total: int | None) -> tuple[Path, str]:
    real_total = total or pdf_pages(src) or None
    pages = parse_pages(spec, real_total)
    pdfseparate = _find_bin('pdfseparate', 'pdfseparate')
    pdfunite = _find_bin('pdfunite', 'pdfunite')
    with tempfile.TemporaryDirectory(dir=out_dir) as tmp_dir:
        tmp = Path(tmp_dir)
        sh([pdfseparate, str(src), str(tmp / 'p-%d.pdf')], 300)
        files = [tmp / f'p-{n}.pdf' for n in pages]
        for f in files:
            if not f.is_file():
                raise ToolError(f'Page {f.stem.removeprefix("p-")} was not found in this PDF.')
        out = out_dir / 'out.pdf'
        if len(files) == 1:
            shutil.copy(files[0], out)
        else:
            sh([pdfunite, *[str(f) for f in files], str(out)], 300)
    return out, f"{len(files)} page{'s' if len(files) != 1 else ''}"


def split_all_pages(src: str | Path, out_dir: Path) -> tuple[Path, str]:
    pdfseparate = _find_bin('pdfseparate', 'pdfseparate')
    with tempfile.TemporaryDirectory(dir=out_dir) as tmp_dir:
        tmp = Path(tmp_dir)
        sh([pdfseparate, str(src), str(tmp / 'page-%d.pdf')], 300)
        out_zip = out_dir / 'out.zip'
        zip_dir(tmp, out_zip)
    return out_zip, 'One PDF per page'


def to_seconds(t: str) -> float:
    parts = [float(x) for x in t.strip().split(':')]
    s = 0.0
    for p in parts:
        s = s * 60.0 + p
    return s


def trim_media(src: str | Path, out_dir: Path, ext: str, start: str, end: str, precise: bool) -> tuple[Path, str]:
    start_s = (start or '').strip()
    end_s = (end or '').strip()
    if not (TIME_RE.match(start_s) and TIME_RE.match(end_s)) or to_seconds(end_s) <= to_seconds(start_s):
        raise ToolError('Enter a valid start and end time, end after start.')
    ffmpeg = _find_bin('ffmpeg', 'ffmpeg')
    out = out_dir / f'out.{ext}'
    cmd = [ffmpeg, '-y', '-ss', start_s, '-to', end_s, '-i', str(src)]
    if not precise:
        cmd += ['-c', 'copy']
    sh(cmd + [str(out)], TIMEOUT_LONG)
    return out, ''


def strip_metadata(src: str | Path, out_dir: Path, ext: str, category: str) -> tuple[Path, str]:
    if category == 'image':
        magick = _find_magick()
        if not magick:
            raise ToolError('ImageMagick is not available on this device.')
        out = out_dir / f'out.{_writable_image_ext(ext)}'
        sh([magick, str(src), '-strip', str(out)], TIMEOUT_SHORT)
    else:
        ffmpeg = _find_bin('ffmpeg', 'ffmpeg')
        out = out_dir / f'out.{ext}'
        sh([ffmpeg, '-y', '-i', str(src), '-map_metadata', '-1', '-c', 'copy', str(out)], TIMEOUT_MED)
    return out, 'Metadata removed'


def mute_video(src: str | Path, out_dir: Path, ext: str) -> tuple[Path, str]:
    ffmpeg = _find_bin('ffmpeg', 'ffmpeg')
    out = out_dir / f'out.{ext}'
    sh([ffmpeg, '-y', '-i', str(src), '-an', '-c:v', 'copy', str(out)], TIMEOUT_MED)
    return out, 'Audio removed'


def resize_image(src: str | Path, out_dir: Path, ext: str, width: int | None = None, percent: int | None = None) -> tuple[Path, str]:
    magick = _find_magick()
    if not magick:
        raise ToolError('ImageMagick is not available on this device.')
    out = out_dir / f'out.{_writable_image_ext(ext)}'
    geom = f'{int(width)}x' if width else f'{int(percent)}%'
    sh([magick, str(src), '-auto-orient', '-resize', geom, str(out)], TIMEOUT_SHORT)
    return out, ''


def rotate_image(src: str | Path, out_dir: Path, ext: str, deg: int) -> tuple[Path, str]:
    if deg not in (90, 180, 270):
        raise ToolError('Invalid rotation')
    magick = _find_magick()
    if not magick:
        raise ToolError('ImageMagick is not available on this device.')
    out = out_dir / f'out.{_writable_image_ext(ext)}'
    sh([magick, str(src), '-auto-orient', '-rotate', str(deg), str(out)], TIMEOUT_SHORT)
    return out, ''


def compress_video(src: str | Path, out_dir: Path, preset: str) -> tuple[Path, str]:
    ffmpeg = _find_bin('ffmpeg', 'ffmpeg')
    crf, maxh = VIDEO_PRESETS[preset]
    out = out_dir / 'out.mp4'
    cmd = [ffmpeg, '-y', '-i', str(src), '-c:v', 'libx264', '-preset', 'veryfast', '-crf', str(crf), '-threads', '2']
    if maxh:
        cmd += ['-vf', f"scale=-2:'min({maxh},ih)'"]
    cmd += ['-c:a', 'aac', '-b:a', '128k', '-movflags', '+faststart', str(out)]
    sh(cmd, TIMEOUT_VIDEO)
    return keep_smaller(src, out)


def compress_audio(src: str | Path, out_dir: Path, preset: str) -> tuple[Path, str]:
    ffmpeg = _find_bin('ffmpeg', 'ffmpeg')
    out = out_dir / 'out.mp3'
    sh([ffmpeg, '-y', '-i', str(src), '-vn', '-c:a', 'libmp3lame', '-b:a', f'{AUDIO_PRESETS[preset]}k', str(out)], 900)
    return keep_smaller(src, out)


def extract_pdf_images(src: str | Path, out_dir: Path) -> tuple[Path, str]:
    pdfimages = _find_bin('pdfimages', 'pdfimages')
    with tempfile.TemporaryDirectory(dir=out_dir) as tmp_dir:
        tmp = Path(tmp_dir)
        sh([pdfimages, '-all', str(src), str(tmp / 'img')], 300)
        found = [f for f in tmp.iterdir() if f.is_file()]
        if not found:
            raise ToolError('No embedded images were found in this PDF.')
        out_zip = out_dir / 'out.zip'
        zip_dir(tmp, out_zip)
    return out_zip, f"{len(found)} image{'s' if len(found) != 1 else ''}"


def ocr_to_text(src: str | Path, out_dir: Path, category: str, lang: str = 'eng') -> tuple[Path, str]:
    tesseract = _find_bin('tesseract', 'tesseract')
    out = out_dir / 'out.txt'
    if category == 'image':
        src_path = Path(src)
        ocr_src = src_path
        if src_path.suffix.lower() in ('.heic', '.heif', '.avif'):
            magick = _find_magick()
            if not magick:
                raise ToolError('ImageMagick is not available on this device.')
            ocr_src = out_dir / 'ocr_stage.png'
            sh([magick, str(src_path), str(ocr_src)], TIMEOUT_SHORT)
        try:
            sh([tesseract, str(ocr_src), str(out_dir / 'out'), '-l', lang], 180)
        finally:
            if ocr_src != src_path:
                ocr_src.unlink(missing_ok=True)
        return out, ''
    pdftoppm = _find_bin('pdftoppm', 'pdftoppm')
    with tempfile.TemporaryDirectory(dir=out_dir) as tmp_dir:
        tmp = Path(tmp_dir)
        sh([pdftoppm, '-r', '200', '-gray', str(src), str(tmp / 'p')], 600)
        rendered = sorted(tmp.glob('p-*.pgm'))
        if not rendered:
            raise ToolError('No pages could be rendered from this PDF.')
        chunks: list[str] = []
        for idx, img_p in enumerate(rendered, start=1):
            _check_cancelled()
            txt_base = tmp / f'ocr_{idx}'
            sh([tesseract, str(img_p), str(txt_base), '-l', lang], 120)
            txt_file = txt_base.with_suffix('.txt')
            if txt_file.is_file():
                chunks.append(txt_file.read_text(encoding='utf-8', errors='replace').strip())
        out.write_text('\n\n'.join(chunks) + ('\n' if chunks else ''), encoding='utf-8')
    return out, f"{len(rendered)} page{'s' if len(rendered) != 1 else ''} scanned"


def run_action(action: str, category: str, src: Path, out_dir: Path, ext: str, opts: dict, meta: dict) -> tuple[Path, str]:
    """Execute any validated Tier 1 or Tier 2 non-convert tool action."""
    if action == 'compress':
        if category == 'image':
            return compress_image(src, out_dir, ext, opts)
        if category == 'pdf':
            return compress_pdf(src, out_dir, opts)
        if category == 'video':
            return compress_video(src, out_dir, opts['preset'])
        if category == 'audio':
            return compress_audio(src, out_dir, opts['preset'])
    elif action == 'resize':
        return resize_image(src, out_dir, ext, width=opts.get('width'), percent=opts.get('percent'))
    elif action == 'rotate':
        return rotate_image(src, out_dir, ext, opts['deg'])
    elif action == 'strip':
        return strip_metadata(src, out_dir, ext, category)
    elif action == 'mute':
        return mute_video(src, out_dir, ext)
    elif action == 'trim':
        return trim_media(src, out_dir, ext, opts['start'], opts['end'], opts['precise'])
    elif action == 'pages':
        if opts.get('pages_mode') == 'split':
            return split_all_pages(src, out_dir)
        return extract_pages(src, out_dir, opts['pages'], meta.get('pages'))
    elif action == 'pdfimages':
        return extract_pdf_images(src, out_dir)
    elif action == 'ocr':
        return ocr_to_text(src, out_dir, category, lang=opts.get('ocr_lang') or 'eng')
    raise ToolError('Unsupported action')
