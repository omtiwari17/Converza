from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from config import CONVERT_TIMEOUT, JOB_TTL_SECONDS, OUTPUT_DIR, UPLOAD_DIR
import registry

_START_TIME = time.time()
_SESSION_CONVERTED = 0
_SESSION_BYTES = 0
_THUMB_SEM = threading.Semaphore(1)
_DONE_HEADLINES = ('Done',)
_REAL_POPEN = subprocess.Popen
_UNSAFE_FILENAME_RE = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*]')

JOBS: dict[str, dict] = {}
LOCK = threading.Lock()
POOL = ThreadPoolExecutor(max_workers=1)
_ACTIVE_PROCS: dict[str, subprocess.Popen] = {}
_CANCELLED_JOBS: set[str] = set()
_CLEANUP_STARTED = False
_CLEANUP_LOCK = threading.Lock()
_CURRENT_JOB = threading.local()


def safe_download_stem(raw_name: str, fallback: str = 'converted') -> str:
    """Return a safe filename stem preserving spaces and Unicode without adding underscores."""
    normalized = (raw_name or '').replace('\\', '/').strip()
    base = normalized.rsplit('/', 1)[-1]
    stem = Path(base).stem if base else ''
    cleaned = _UNSAFE_FILENAME_RE.sub('', stem).strip(' .')
    return cleaned or fallback


def current_job_id() -> str | None:
    """Return the active job_id bound to the current worker thread, if any."""
    return getattr(_CURRENT_JOB, 'id', None)


def is_cancelled(job_id: str | None = None) -> bool:
    """Return True if job_id (or current thread's job) has been cancelled."""
    jid = job_id or current_job_id()
    if not jid:
        return False
    with LOCK:
        return jid in _CANCELLED_JOBS


def register_active_proc(proc: subprocess.Popen, job_id: str | None = None) -> bool:
    """Register running Popen for cancellation; terminate immediately if already cancelled."""
    jid = job_id or current_job_id()
    if not jid:
        return True
    with LOCK:
        if jid in _CANCELLED_JOBS:
            try:
                proc.terminate()
            except OSError:
                pass
            return False
        _ACTIVE_PROCS[jid] = proc
        return True


def unregister_active_proc(job_id: str | None = None) -> None:
    """Clear the active subprocess reference for job_id."""
    jid = job_id or current_job_id()
    if not jid:
        return
    with LOCK:
        _ACTIVE_PROCS.pop(jid, None)


def session_stats() -> dict[str, int]:
    """Return process uptime and in-memory conversion counters for this session."""
    with LOCK:
        return {
            'converted_count': _SESSION_CONVERTED,
            'processed_bytes': _SESSION_BYTES,
            'uptime_seconds': max(0, int(time.time() - _START_TIME)),
        }


def friendly_error_summary(raw_error: str | None, *, timed_out: bool = False) -> str:
    """Map technical stderr/errors to a plain one-sentence message."""
    if timed_out or raw_error == 'Timed out':
        return 'This one is taking too long for the phone. Try a smaller file.'
    if raw_error == 'Cancelled':
        return 'Conversion was cancelled.'
    raw = (raw_error or '').strip()
    low = raw.lower()
    if any(k in low for k in (
        'could not reach that size',
        'use pages like',
        'pages must be between',
        'enter a valid start and end time',
        'no embedded images',
        'was not found in this pdf',
        'invalid rotation',
        'not available on this device',
    )):
        return raw
    if 'policy' in low or 'unsupported' in low or 'not authorized' in low or 'no decode delegate' in low or 'no encode delegate' in low:
        return "That format combination isn't supported."
    return 'Try a smaller file or another format.'


def is_valid_job_id(job_id: str) -> bool:
    """Return True if job_id is a well-formed 32-char lowercase hex UUID."""
    return len(job_id) == 32 and all(ch in '0123456789abcdef' for ch in job_id)


def clear_stale_dirs() -> None:
    """Remove leftover upload/output directories from prior runs."""
    for root in (UPLOAD_DIR, OUTPUT_DIR):
        if not root.exists():
            continue
        for entry in root.iterdir():
            if entry.is_dir():
                shutil.rmtree(entry, ignore_errors=True)


def create_job(orig_name: str, category: str, ext: str, size: int = 0) -> tuple[dict, Path]:
    """Allocate UUID directories, register a new uploaded job, and return (snapshot, input_path)."""
    job_id = uuid.uuid4().hex
    up_dir = UPLOAD_DIR / job_id
    out_dir = OUTPUT_DIR / job_id
    up_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    record = {
        'id': job_id,
        'name': orig_name,
        'category': category,
        'ext': ext,
        'size': size,
        'target': None,
        'status': 'uploaded',
        'error': None,
        'output': None,
        'output_size': None,
        'pages': [],
        'created': time.time(),
        'started_at': None,
        'elapsed': None,
        'progress': None,
        'speed': None,
        'eta_seconds': None,
        'celebrated': False,
        'done_headline': None,
        'details_line': None,
        'action': 'convert',
        'opts': {},
        'note': None,
        'meta': {},
    }
    with LOCK:
        JOBS[job_id] = record
        snapshot = dict(record)
    return snapshot, up_dir / f'in.{ext}'


def set_size(job_id: str, size: int) -> None:
    """Update the byte size recorded for an uploaded job."""
    with LOCK:
        if job_id in JOBS:
            JOBS[job_id]['size'] = size


def set_details(job_id: str, details_line: str | None, meta: dict | None = None) -> None:
    """Cache probed file metadata summary and structured meta for an uploaded job."""
    with LOCK:
        if job_id in JOBS:
            JOBS[job_id]['details_line'] = details_line
            if meta is not None:
                JOBS[job_id]['meta'] = dict(meta)


def get_job(job_id: str) -> dict | None:
    """Return a thread-safe copy of a job record, or None if not found."""
    if not is_valid_job_id(job_id):
        return None
    with LOCK:
        job = JOBS.get(job_id)
        return dict(job) if job is not None else None


def list_jobs() -> list[dict]:
    """Return thread-safe snapshots of all jobs ordered by creation time."""
    with LOCK:
        ordered = sorted(JOBS.values(), key=lambda j: j['created'])
        return [dict(j) for j in ordered]


def delete_job(job_id: str, *, allow_active: bool = False) -> tuple[bool, str | None]:
    """Remove a job record and its upload/output directories.

    Returns (True, None) when removed, or (False, reason) when missing or active.
    """
    if not is_valid_job_id(job_id):
        return False, 'not_found'
    with LOCK:
        job = JOBS.get(job_id)
        if job is None:
            return False, 'not_found'
        if not allow_active and job['status'] in ('queued', 'running'):
            return False, 'active'
        del JOBS[job_id]
    shutil.rmtree(UPLOAD_DIR / job_id, ignore_errors=True)
    shutil.rmtree(OUTPUT_DIR / job_id, ignore_errors=True)
    return True, None


def clear_all_jobs() -> None:
    """Cancel any active jobs and remove every job and its temporary files."""
    for j in list_jobs():
        if j['status'] in ('queued', 'running'):
            cancel_job(j['id'])
        delete_job(j['id'], allow_active=True)


def _clear_job_outputs(job_id: str) -> None:
    """Remove any prior output files before retrying a conversion."""
    out_dir = OUTPUT_DIR / job_id
    if out_dir.exists():
        shutil.rmtree(out_dir, ignore_errors=True)
    out_dir.mkdir(parents=True, exist_ok=True)


def _finalize_output(job_id: str, category: str, target: str, out_path: str | Path) -> tuple[Path, list[str]]:
    """Resolve single or multi-page outputs into (final_deliverable_path, page_filenames)."""
    if registry.is_multipage_target(category, target):
        dst_base = OUTPUT_DIR / job_id / 'out'
        pages = registry.collect_multipage_outputs(dst_base, target)
        if not pages:
            raise RuntimeError('No pages were generated from PDF')
        if len(pages) == 1:
            return pages[0], []
        job = get_job(job_id)
        stem = safe_download_stem(job['name'] if job else '', fallback='page')
        zip_path = OUTPUT_DIR / job_id / 'out.zip'
        with zipfile.ZipFile(zip_path, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
            for idx, page in enumerate(pages, start=1):
                zf.write(page, arcname=f'{stem} PAGE {idx}{page.suffix}')
        return zip_path, [page.name for page in pages]

    final_path = Path(out_path)
    if not final_path.is_file() and final_path.name.endswith('_stage-html.html'):
        alt_path = final_path.with_name(final_path.name.replace('_stage-html.html', '_stage.html'))
        if alt_path.is_file():
            final_path = alt_path
    if not final_path.is_file():
        raise RuntimeError('Converter finished without creating an output file')
    return final_path, []


def mark_celebrated(job_id: str) -> bool:
    """Atomically return True once on the first render of a finished job."""
    with LOCK:
        job = JOBS.get(job_id)
        if job is None or job['status'] != 'done' or job.get('celebrated'):
            return False
        job['celebrated'] = True
        return True


def ensure_thumbnail(job_id: str) -> Path | None:
    """Lazily generate and cache a 160px JPEG thumbnail for an uploaded job."""
    job = get_job(job_id)
    if job is None:
        return None
    up_dir = UPLOAD_DIR / job_id
    thumb_path = up_dir / 'thumb.jpg'
    if thumb_path.is_file():
        return thumb_path
    src_path = up_dir / f"in.{job['ext']}"
    if not src_path.is_file():
        return None

    spec = registry.build_thumb_cmd(job['category'], src_path, thumb_path)
    if spec is None:
        return None
    cmd, expected_out = spec

    with _THUMB_SEM:
        if thumb_path.is_file():
            return thumb_path
        try:
            res = subprocess.run(cmd, capture_output=True, timeout=10)
            if (res.returncode != 0 or not Path(expected_out).is_file()) and job['category'] == 'video':
                fallback_cmd = [('-ss', '0') if idx == 1 else (arg,) for idx, arg in enumerate(cmd)]
                flat = [item for tup in fallback_cmd for item in tup]
                if len(flat) > 2 and flat[1] == '-ss' and flat[2] == '1':
                    flat[2] = '0'
                subprocess.run(flat, capture_output=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return None

    out = Path(expected_out)
    return out if out.is_file() else None


def get_job_page_path(job_id: str, page_num: int) -> Path | None:
    """Return the resolved Path for a 1-based multi-page output, or None if invalid."""
    job = get_job(job_id)
    if job is None or job['status'] != 'done':
        return None
    pages = job.get('pages') or []
    if page_num < 1 or page_num > len(pages):
        return None
    page_path = (OUTPUT_DIR / job_id / pages[page_num - 1]).resolve()
    if not page_path.is_relative_to(OUTPUT_DIR.resolve()) or not page_path.is_file():
        return None
    return page_path


def _normalize_stage_html(cmd: list[str]) -> None:
    """Handle Poppler pdftohtml -s output naming differences before a pandoc step."""
    for arg in cmd:
        if arg.endswith('_stage-html.html'):
            expected = Path(arg)
            alt = expected.with_name(expected.name.replace('_stage-html.html', '_stage.html'))
            if not expected.is_file() and alt.is_file():
                alt.replace(expected)


def _communicate_with_progress(
    job_id: str,
    proc: subprocess.Popen,
    step_cmd: list[str],
    category: str,
    target: str,
    duration: float | None,
    total_pages: int | None,
) -> tuple[bytes, bytes]:
    """Wait for subprocess completion while updating live progress when supported."""
    if not isinstance(proc, _REAL_POPEN):
        return proc.communicate(timeout=CONVERT_TIMEOUT)

    # Real ffmpeg -progress pipe:1 reader
    if '-progress' in step_cmd and duration and duration > 0 and proc.stdout is not None:
        stderr_chunks: list[bytes] = []

        def _drain_stderr() -> None:
            if proc.stderr is None:
                return
            try:
                while True:
                    chunk = proc.stderr.read(4096)
                    if not chunk:
                        break
                    stderr_chunks.append(chunk)
            except OSError:
                pass

        err_thread = threading.Thread(target=_drain_stderr, daemon=True)
        err_thread.start()
        deadline = time.monotonic() + CONVERT_TIMEOUT
        speed_val: str | None = None

        try:
            for raw_line in iter(proc.stdout.readline, b''):
                if time.monotonic() > deadline:
                    raise subprocess.TimeoutExpired(step_cmd, CONVERT_TIMEOUT)
                line = raw_line.decode(errors='ignore').strip()
                if line.startswith('speed='):
                    spd = line.split('=', 1)[1].strip()
                    if spd and spd != 'N/A':
                        speed_val = spd
                elif line.startswith('out_time_ms='):
                    val_str = line.split('=', 1)[1].strip()
                    if val_str.isdigit():
                        secs = int(val_str) / 1_000_000.0
                        pct = max(0, min(99, int((secs / duration) * 100)))
                        eta: int | None = None
                        if speed_val and speed_val.endswith('x'):
                            try:
                                mult = float(speed_val[:-1])
                                if mult > 0:
                                    eta = max(0, int((duration - secs) / mult))
                            except ValueError:
                                eta = None
                        with LOCK:
                            if job_id in JOBS:
                                JOBS[job_id].update(progress=pct, speed=speed_val, eta_seconds=eta)
            remaining = max(1.0, deadline - time.monotonic())
            proc.wait(timeout=remaining)
        finally:
            err_thread.join(timeout=1.0)
        return b'', b''.join(stderr_chunks)

    # Real pdftoppm page-count progress poller
    if registry.is_multipage_target(category, target) and total_pages and total_pages > 0:
        dst_base = OUTPUT_DIR / job_id / 'out'
        deadline = time.monotonic() + CONVERT_TIMEOUT
        while proc.poll() is None:
            if time.monotonic() > deadline:
                raise subprocess.TimeoutExpired(step_cmd, CONVERT_TIMEOUT)
            pages = registry.collect_multipage_outputs(dst_base, target)
            pct = max(0, min(99, int((len(pages) / total_pages) * 100)))
            with LOCK:
                if job_id in JOBS:
                    JOBS[job_id]['progress'] = pct
            time.sleep(0.25)
        return proc.communicate(timeout=5)

    return proc.communicate(timeout=CONVERT_TIMEOUT)


def run_job(job_id: str, cmd_or_steps: list[str] | list[list[str]], out_path: str | Path, category: str, target: str) -> None:
    """Execute one or more conversion commands sequentially and update job state."""
    steps: list[list[str]] = (
        [cmd_or_steps] if cmd_or_steps and isinstance(cmd_or_steps[0], str) else cmd_or_steps  # type: ignore[assignment]
    )
    with LOCK:
        job = JOBS.get(job_id)
        if job is None or job_id in _CANCELLED_JOBS or job['status'] != 'queued':
            _CANCELLED_JOBS.discard(job_id)
            return
        started = time.time()
        in_ext = job['ext']
        in_size = job['size']
        job['status'] = 'running'
        job['started_at'] = started
        job['progress'] = None
        job['speed'] = None
        job['eta_seconds'] = None

    src_path = UPLOAD_DIR / job_id / f'in.{in_ext}'
    duration = registry.probe_duration(src_path) if category in ('video', 'audio') else None
    total_pages = registry.probe_pdf_pages(src_path) if registry.is_multipage_target(category, target) else None

    proc: subprocess.Popen | None = None
    try:
        for step_cmd in steps:
            _normalize_stage_html(step_cmd)
            proc = subprocess.Popen(step_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            with LOCK:
                if job_id in _CANCELLED_JOBS:
                    proc.terminate()
                    raise InterruptedError('Cancelled')
                _ACTIVE_PROCS[job_id] = proc

            stdout, stderr = _communicate_with_progress(
                job_id, proc, step_cmd, category, target, duration, total_pages
            )
            with LOCK:
                was_cancelled = job_id in _CANCELLED_JOBS
                _ACTIVE_PROCS.pop(job_id, None)

            if was_cancelled:
                _CANCELLED_JOBS.discard(job_id)
                _clear_job_outputs(job_id)
                with LOCK:
                    if job_id in JOBS:
                        JOBS[job_id].update(status='error', error='Cancelled', output=None)
                return

            if proc.returncode != 0:
                err_txt = (stderr or b'').decode(errors='ignore').strip()
                out_txt = (stdout or b'').decode(errors='ignore').strip()
                msg = (err_txt or out_txt or 'Conversion failed')[-300:]
                with LOCK:
                    if job_id in JOBS:
                        JOBS[job_id].update(status='error', error=msg, output=None)
                return

        _CANCELLED_JOBS.discard(job_id)
        final_out, page_names = _finalize_output(job_id, category, target, out_path)
        out_size = final_out.stat().st_size if final_out.is_file() else None
        headline = _DONE_HEADLINES[int(job_id[:8], 16) % len(_DONE_HEADLINES)]
        with LOCK:
            global _SESSION_CONVERTED, _SESSION_BYTES
            _SESSION_CONVERTED += 1
            _SESSION_BYTES += (in_size or 0)
            if job_id in JOBS:
                elapsed = max(0, int(time.time() - (JOBS[job_id].get('started_at') or time.time())))
                JOBS[job_id].update(
                    status='done',
                    output=str(final_out),
                    output_size=out_size,
                    pages=page_names,
                    elapsed=elapsed,
                    progress=100,
                    eta_seconds=0,
                    done_headline=headline,
                    celebrated=False,
                    error=None,
                )
    except subprocess.TimeoutExpired:
        if proc is not None:
            proc.kill()
            proc.communicate()
        with LOCK:
            _ACTIVE_PROCS.pop(job_id, None)
            _CANCELLED_JOBS.discard(job_id)
            if job_id in JOBS:
                JOBS[job_id].update(status='error', error='Timed out', output=None)
    except InterruptedError:
        if proc is not None:
            try:
                proc.kill()
                proc.communicate()
            except OSError:
                pass
        _clear_job_outputs(job_id)
        with LOCK:
            _ACTIVE_PROCS.pop(job_id, None)
            _CANCELLED_JOBS.discard(job_id)
            if job_id in JOBS:
                JOBS[job_id].update(status='error', error='Cancelled', output=None)
    except (OSError, RuntimeError) as exc:
        with LOCK:
            _ACTIVE_PROCS.pop(job_id, None)
            _CANCELLED_JOBS.discard(job_id)
            if job_id in JOBS:
                JOBS[job_id].update(status='error', error=str(exc)[-300:], output=None)


def cancel_job(job_id: str) -> tuple[dict | None, str | None]:
    """Cancel a queued or running job. Returns (snapshot, error_code)."""
    if not is_valid_job_id(job_id):
        return None, 'not_found'
    proc: subprocess.Popen | None = None
    with LOCK:
        job = JOBS.get(job_id)
        if job is None:
            return None, 'not_found'
        if job['status'] not in ('queued', 'running'):
            return dict(job), 'not_active'
        _CANCELLED_JOBS.add(job_id)
        proc = _ACTIVE_PROCS.get(job_id)
        job.update(status='error', error='Cancelled', output=None)
        snapshot = dict(job)

    if proc is not None:
        try:
            proc.terminate()
        except OSError:
            pass
    return snapshot, None


def reset_job(job_id: str) -> tuple[dict | None, str | None]:
    """Reset a finished or errored job back to READY ('uploaded') state."""
    if not is_valid_job_id(job_id):
        return None, 'not_found'
    with LOCK:
        job = JOBS.get(job_id)
        if job is None:
            return None, 'not_found'
        if job['status'] in ('queued', 'running'):
            return dict(job), 'active'
        _CANCELLED_JOBS.discard(job_id)
        _clear_job_outputs(job_id)
        job.update(
            status='uploaded',
            error=None,
            output=None,
            output_size=None,
            pages=[],
            started_at=None,
            elapsed=None,
            progress=None,
            speed=None,
            eta_seconds=None,
            celebrated=False,
            done_headline=None,
            note=None,
        )
        return dict(job), None


def run_tool_job(job_id: str, fn) -> None:
    """Execute a Python tool callable in the worker pool and update job state."""
    import tools

    with LOCK:
        job = JOBS.get(job_id)
        if job is None or job_id in _CANCELLED_JOBS or job['status'] != 'queued':
            _CANCELLED_JOBS.discard(job_id)
            return
        in_size = job['size']
        job['status'] = 'running'
        job['started_at'] = time.time()
        job['progress'] = None
        job['speed'] = None
        job['eta_seconds'] = None

    _CURRENT_JOB.id = job_id
    try:
        out_path, note = fn()
        with LOCK:
            was_cancelled = job_id in _CANCELLED_JOBS
        if was_cancelled:
            _CANCELLED_JOBS.discard(job_id)
            _clear_job_outputs(job_id)
            with LOCK:
                if job_id in JOBS:
                    JOBS[job_id].update(status='error', error='Cancelled', output=None)
            return

        final_p = Path(out_path)
        if not final_p.is_file():
            raise tools.ToolError('Tool finished without creating an output file.')
        out_size = final_p.stat().st_size
        with LOCK:
            global _SESSION_CONVERTED, _SESSION_BYTES
            _SESSION_CONVERTED += 1
            _SESSION_BYTES += (in_size or 0)
            if job_id in JOBS:
                elapsed = max(0, int(time.time() - (JOBS[job_id].get('started_at') or time.time())))
                JOBS[job_id].update(
                    status='done',
                    output=str(final_p),
                    output_size=out_size,
                    pages=[],
                    elapsed=elapsed,
                    progress=100,
                    eta_seconds=0,
                    done_headline='Done',
                    celebrated=False,
                    note=note or None,
                    error=None,
                )
    except InterruptedError:
        _clear_job_outputs(job_id)
        with LOCK:
            _CANCELLED_JOBS.discard(job_id)
            if job_id in JOBS:
                JOBS[job_id].update(status='error', error='Cancelled', output=None)
    except tools.ToolError as exc:
        _clear_job_outputs(job_id)
        with LOCK:
            _CANCELLED_JOBS.discard(job_id)
            if job_id in JOBS:
                JOBS[job_id].update(status='error', error=str(exc)[-300:], output=None)
    except Exception:
        _clear_job_outputs(job_id)
        with LOCK:
            _CANCELLED_JOBS.discard(job_id)
            if job_id in JOBS:
                JOBS[job_id].update(
                    status='error',
                    error='Something went wrong while processing this file.',
                    output=None,
                )
    finally:
        unregister_active_proc(job_id)
        _CURRENT_JOB.id = None


def submit(
    job_id: str,
    cmd_or_fn,
    out_path: str | Path | None = None,
    target: str | None = None,
    *,
    action: str = 'convert',
    opts: dict | None = None,
) -> tuple[dict | None, str | None]:
    """Queue a conversion command list or tool callable. Returns (job_snapshot, error_code)."""
    with LOCK:
        job = JOBS.get(job_id)
        if job is None:
            return None, 'not_found'
        if job['status'] in ('queued', 'running'):
            return dict(job), 'already_active'
        category = job['category']
        _CANCELLED_JOBS.discard(job_id)
        _clear_job_outputs(job_id)
        job.update(
            action=action,
            opts=dict(opts or {}),
            target=target,
            status='queued',
            error=None,
            output=None,
            output_size=None,
            pages=[],
            started_at=None,
            elapsed=None,
            progress=None,
            speed=None,
            eta_seconds=None,
            celebrated=False,
            done_headline=None,
            note=None,
        )
        snapshot = dict(job)

    if callable(cmd_or_fn):
        POOL.submit(run_tool_job, job_id, cmd_or_fn)
    else:
        POOL.submit(run_job, job_id, cmd_or_fn, out_path, category, target)
    return snapshot, None


def set_action(job_id: str, action: str) -> None:
    """Persist the selected action tab for an uploaded job."""
    with LOCK:
        if job_id in JOBS:
            JOBS[job_id]['action'] = action


def create_combined_job(
    display_name: str,
    src_pdf: Path,
    note: str,
    action: str,
    details_line: str | None = None,
    meta: dict | None = None,
) -> dict:
    """Register a completed multi-file PDF output as a new downloadable card."""
    snap, in_path = create_job(display_name, 'pdf', 'pdf', size=src_pdf.stat().st_size)
    jid = snap['id']
    final_out = OUTPUT_DIR / jid / 'out.pdf'
    shutil.copy2(src_pdf, final_out)
    shutil.copy2(src_pdf, in_path)
    out_size = final_out.stat().st_size
    with LOCK:
        global _SESSION_CONVERTED, _SESSION_BYTES
        _SESSION_CONVERTED += 1
        _SESSION_BYTES += out_size
        JOBS[jid].update(
            action=action,
            target='pdf',
            status='done',
            output=str(final_out),
            output_size=out_size,
            note=note or None,
            details_line=details_line,
            meta=dict(meta or {}),
            done_headline='Done',
            celebrated=False,
        )
        return dict(JOBS[jid])


def cleanup_expired(ttl_seconds: int = JOB_TTL_SECONDS) -> int:
    """Delete expired jobs and their upload/output directories. Returns deleted count."""
    cutoff = time.time() - ttl_seconds
    with LOCK:
        expired = [
            jid for jid, job in JOBS.items()
            if job['created'] < cutoff and job['status'] != 'running'
        ]
        for jid in expired:
            del JOBS[jid]

    for jid in expired:
        shutil.rmtree(UPLOAD_DIR / jid, ignore_errors=True)
        shutil.rmtree(OUTPUT_DIR / jid, ignore_errors=True)
    return len(expired)


def cleanup_loop() -> None:
    """Periodically remove jobs older than JOB_TTL_SECONDS."""
    while True:
        time.sleep(300)
        cleanup_expired()


def start_cleanup_thread() -> None:
    """Start the background TTL cleanup daemon once per process."""
    global _CLEANUP_STARTED
    with _CLEANUP_LOCK:
        if _CLEANUP_STARTED:
            return
        threading.Thread(target=cleanup_loop, daemon=True, name='converza-cleanup').start()
        _CLEANUP_STARTED = True


def build_zip_archive(job_ids: list[str]) -> Path:
    """Bundle finished job outputs into a temporary ZIP file on disk.

    Raises LookupError if any job is missing or not finished, or FileNotFoundError
    if an output file no longer exists on disk.
    """
    entries: list[tuple[Path, str]] = []
    seen_names: dict[str, int] = {}

    for jid in job_ids:
        job = get_job(jid)
        if job is None or job['status'] != 'done' or not job['output']:
            raise LookupError(jid)
        out_path = Path(job['output']).resolve()
        if not out_path.is_relative_to(OUTPUT_DIR.resolve()):
            raise LookupError(jid)
        if not out_path.is_file():
            raise FileNotFoundError(jid)

        stem = safe_download_stem(job['name'], fallback='converted')
        ext = out_path.suffix
        base_name = f'{stem}{ext}'
        count = seen_names.get(base_name, 0) + 1
        seen_names[base_name] = count
        arcname = base_name if count == 1 else f'{stem} ({count}){ext}'
        entries.append((out_path, arcname))

    fd, tmp_name = tempfile.mkstemp(prefix='converza_', suffix='.zip')
    os.close(fd)
    zip_path = Path(tmp_name)
    try:
        with zipfile.ZipFile(zip_path, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
            for src_path, arcname in entries:
                zf.write(src_path, arcname=arcname)
    except Exception:
        zip_path.unlink(missing_ok=True)
        raise
    return zip_path

