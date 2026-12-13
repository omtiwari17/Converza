from __future__ import annotations

import hmac
import os
import platform
import re
import shutil
import tempfile
import time
from pathlib import Path

from flask import Flask, Response, abort, render_template, request, send_file

from config import BASE, MAX_UPLOAD_MB, OUTPUT_DIR, UPLOAD_DIR, ensure_dirs
import actions
import jobs
import registry
import tools

_CTRL_RE = re.compile(r'[\x00-\x1f\x7f]')


def _format_size(num_bytes: int) -> str:
    """Format byte size into a compact human-readable string."""
    size = float(max(0, num_bytes or 0))
    for unit in ('B', 'KB', 'MB', 'GB'):
        if size < 1024.0 or unit == 'GB':
            return f'{int(size)} B' if unit == 'B' else f'{size:.1f} {unit}'
        size /= 1024.0
    return f'{int(num_bytes)} B'


def _parse_upload_name(raw_filename: str) -> tuple[str, str]:
    """Extract sanitized display filename and normalized extension without breaking Unicode."""
    normalized = (raw_filename or '').replace('\\', '/')
    base = _CTRL_RE.sub('', Path(normalized).name).strip()
    ext = Path(base).suffix.lstrip('.').lower()
    if not base:
        return '', ''
    return base, ext


def _format_duration(seconds: int | float | None) -> str:
    """Format elapsed seconds as MM:SS."""
    secs = max(0, int(seconds or 0))
    return f'{secs // 60:02d}:{secs % 60:02d}'


def _format_uptime(seconds: int) -> str:
    """Format server uptime concisely."""
    mins, secs = divmod(max(0, seconds), 60)
    hours, mins = divmod(mins, 60)
    days, hours = divmod(hours, 24)
    if days:
        return f'{days}d {hours}h'
    if hours:
        return f'{hours}h {mins}m'
    if mins:
        return f'{mins}m {secs}s'
    return f'{secs}s'


def _savings_badge(job: dict) -> tuple[str | None, str]:
    """Return (badge_text, kind) where kind is 'saved', 'larger', 'pages', or ''."""
    pages = job.get('pages') or []
    if pages:
        return f'{len(pages)} pages', 'pages'
    in_size = job.get('size') or 0
    out_size = job.get('output_size')
    if job['status'] != 'done' or not out_size or in_size <= 0:
        return None, ''
    diff = in_size - out_size
    if diff > 0:
        pct = max(1, round((diff / in_size) * 100))
        return f'Saved {_format_size(diff)} (-{pct}%)', 'saved'
    if diff < 0:
        return f'+{_format_size(-diff)}', 'larger'
    return None, ''


def _row_context(job: dict, *, consume_celebration: bool = False) -> dict:
    """Attach target options, progress, savings, preview, and celebration flags."""
    targets = registry.available_targets(job['category'])
    default_target = job.get('target')
    if not default_target and targets:
        default_target = registry.default_target(job['category'], job['ext'], targets)

    out_val = job.get('output') or ''
    ext = Path(out_val).suffix.lower().lstrip('.') if out_val else ''
    pages = job.get('pages') or []
    is_done = job['status'] == 'done'

    preview_kind = None
    if is_done:
        if pages:
            preview_kind = 'pages'
        elif ext in ('txt', 'md'):
            preview_kind = 'text'
        elif ext in ('png', 'jpg', 'jpeg', 'webp', 'avif', 'gif', 'bmp'):
            preview_kind = 'image'
        elif ext in ('mp3', 'wav', 'flac', 'ogg', 'm4a'):
            preview_kind = 'audio'
        elif ext in ('mp4', 'webm'):
            preview_kind = 'video'
        elif ext == 'html':
            preview_kind = 'html'

    elapsed_secs = job.get('elapsed')
    if job['status'] == 'running' and job.get('started_at'):
        elapsed_secs = int(time.time() - job['started_at'])

    celebrate = bool(consume_celebration and is_done and jobs.mark_celebrated(job['id']))
    savings_label, savings_kind = _savings_badge(job)
    eta_val = job.get('eta_seconds')
    in_size = job.get('size') or 0
    out_size = job.get('output_size') or 0
    saved_pct = round(((in_size - out_size) / in_size) * 100) if (is_done and out_size and in_size > out_size) else 0
    actions_list = actions.available_actions(job['category'])
    valid_ids = [a['id'] for a in actions_list]
    active_action = job.get('action') or 'convert'
    if active_action not in valid_ids:
        active_action = 'convert'
    note_txt = job.get('note') or ''
    next_compress = (
        actions.next_stronger_compress(job.get('opts') or {}, job['category'])
        if is_done and active_action == 'compress' and 'already optimized' not in note_txt.lower()
        else None
    )
    flow_target_label = None
    if active_action == 'convert':
        flow_target_label = registry.target_label(default_target) if default_target else '?'
    elif active_action == 'compress':
        opts = job.get('opts') or {}
        if job['category'] == 'image' and (
            opts.get('target_kb')
            or (job['ext'] in ('heic', 'heif') and not registry.get_tools().get('magick_heic'))
        ):
            flow_target_label = 'JPG'
        else:
            flow_target_label = job['ext'].upper()
    elif active_action == 'ocr':
        flow_target_label = 'TXT'
    elif active_action == 'pdfimages':
        flow_target_label = 'ZIP'
    elif active_action == 'pages':
        flow_target_label = 'ZIP' if ((job.get('opts') or {}).get('pages_mode') == 'split') else 'PDF'
    else:
        flow_target_label = job['ext'].upper()

    error_summary = (
        jobs.friendly_error_summary(job.get('error'), timed_out=(job.get('error') == 'Timed out'))
        if job['status'] == 'error'
        else None
    )

    return {
        **job,
        'targets': targets,
        'default_target': default_target,
        'can_preview_text': preview_kind == 'text',
        'preview_kind': preview_kind,
        'page_count': len(pages),
        'elapsed_str': _format_duration(elapsed_secs),
        'elapsed_secs': int(elapsed_secs or 0),
        'eta_str': _format_duration(eta_val) if eta_val is not None else None,
        'celebrate': celebrate,
        'savings_label': savings_label,
        'savings_kind': savings_kind,
        'saved_pct': saved_pct,
        'actions': actions_list,
        'active_action': active_action,
        'next_compress': next_compress,
        'flow_target_label': flow_target_label,
        'ocr_langs': registry.get_tools().get('ocr_langs') or ['eng'],
        'compress_hints': actions.COMPRESS_HINTS,
        'action_button_label': actions.action_button_label(
            active_action,
            job['category'],
            registry.target_label(default_target) if default_target else '',
        ),
        'error_summary': error_summary,
        'has_thumb': job['category'] in ('image', 'pdf', 'video'),
    }


def _bulk_context() -> dict:
    """Compute bulk action bar state and segments from all active in-memory jobs."""
    all_jobs = jobs.list_jobs()
    total = len(all_jobs)
    ready_count = sum(1 for j in all_jobs if j['status'] == 'uploaded')
    active_count = sum(1 for j in all_jobs if j['status'] in ('queued', 'running'))
    done_ids = [j['id'] for j in all_jobs if j['status'] == 'done']
    done_count = len(done_ids)
    error_count = sum(1 for j in all_jobs if j['status'] == 'error')
    pdf_jobs = [{'id': j['id'], 'name': j['name'], 'ext': j['ext']} for j in all_jobs if j['category'] == 'pdf']
    image_jobs = [{'id': j['id'], 'name': j['name'], 'ext': j['ext']} for j in all_jobs if j['category'] == 'image']
    total_size = sum(int(j.get('size') or 0) for j in all_jobs)
    engines = registry.engine_statuses()
    sess = jobs.session_stats()
    segments = [
        'done' if j['status'] == 'done'
        else ('active' if j['status'] in ('queued', 'running') else 'pending')
        for j in all_jobs
    ]
    return {
        'total': total,
        'ready_count': ready_count,
        'active_count': active_count,
        'done_ids': done_ids,
        'done_count': done_count,
        'error_count': error_count,
        'total_size_str': _format_size(total_size),
        'engines_ready': sum(1 for e in engines if e['ready']),
        'engines_total': len(engines),
        'converting_index': min(done_count + 1, total) if active_count else done_count,
        'all_done': total >= 2 and ready_count == 0 and active_count == 0 and done_count >= 2,
        'visible': total >= 2,
        'segments': segments,
        'session': sess,
        'session_size_str': _format_size(sess['processed_bytes']),
        'pdf_jobs': pdf_jobs,
        'image_jobs': image_jobs,
        'can_merge_pdf': actions.is_multi_available('merge_pdf') and len(pdf_jobs) >= 2,
        'can_images_to_pdf': actions.is_multi_available('images_to_pdf') and len(image_jobs) >= 2,
    }


def _phone_stats() -> dict:
    """Gather device/process metrics for the Info sheet."""
    disk_free = None
    try:
        disk_free = _format_size(shutil.disk_usage(BASE).free)
    except OSError:
        pass
    cpu_load = None
    try:
        if hasattr(os, 'getloadavg'):
            load1 = os.getloadavg()[0]
            cpu_load = f'{load1:.2f}'
    except OSError:
        pass
    sess = jobs.session_stats()
    return {
        'disk_free': disk_free,
        'cpu_load': cpu_load,
        'python_version': platform.python_version(),
        'uptime': _format_uptime(sess['uptime_seconds']),
        'converted_count': sess['converted_count'],
        'processed_size': _format_size(sess['processed_bytes']),
        'tool_versions': registry.tool_versions(),
    }


def _extract_options(form, prefix: str = '') -> dict[str, str]:
    """Read optional conversion settings from submitted form data."""
    return {
        'video_height': form.get(f'{prefix}video_size', form.get(f'{prefix}video_height', '')),
        'video_quality': form.get(f'{prefix}video_quality', ''),
        'audio_bitrate': form.get(f'{prefix}audio_bitrate', ''),
        'image_quality': form.get(f'{prefix}image_quality', ''),
        'image_width': form.get(f'{prefix}image_width', ''),
        'ocr_lang': form.get(f'{prefix}ocr_lang', ''),
    }


def _capabilities() -> list[dict]:
    """Return active categories, accepted input extensions, and available targets."""
    caps: list[dict] = []
    for cat, exts in registry.CATEGORIES.items():
        targets = registry.available_targets(cat)
        if targets:
            caps.append({
                'category': cat,
                'inputs': sorted(exts),
                'targets': [registry.target_label(t) for t in targets],
            })
    return caps


def _parse_bulk_targets(form) -> list[tuple[str, str]]:
    """Extract (job_id, target) pairs from target_<id> or paired job_id/target fields."""
    pairs: list[tuple[str, str]] = []
    seen: set[str] = set()

    for key, value in form.items():
        if key.startswith('target_'):
            jid = key.removeprefix('target_').strip()
            target = value.strip()
            if jid and jid not in seen:
                seen.add(jid)
                pairs.append((jid, target))

    for jid, target in zip(form.getlist('job_id'), form.getlist('target')):
        clean_id = jid.strip()
        if clean_id and clean_id not in seen:
            seen.add(clean_id)
            pairs.append((clean_id, target.strip()))

    return pairs


def create_app(*, start_cleanup: bool = True, clean_on_start: bool = True) -> Flask:
    """Create and configure the Converza Flask application."""
    ensure_dirs()
    if clean_on_start:
        jobs.clear_stale_dirs()
    if start_cleanup:
        jobs.start_cleanup_thread()

    application = Flask(__name__)
    application.config['MAX_CONTENT_LENGTH'] = MAX_UPLOAD_MB * 1024 * 1024
    application.jinja_env.filters['format_size'] = _format_size
    application.jinja_env.globals['target_label'] = registry.target_label

    @application.before_request
    def optional_password_gate():
        password = os.environ.get('CONVERZA_PASSWORD', '')
        if not password or request.path == '/healthz':
            return None
        auth = request.authorization
        if not auth or not hmac.compare_digest(auth.password or '', password):
            return Response(
                'Authentication required',
                401,
                {'WWW-Authenticate': 'Basic realm="Converza"'},
            )
        return None

    @application.after_request
    def security_headers(response):
        response.headers.setdefault('X-Content-Type-Options', 'nosniff')
        response.headers.setdefault('X-Frame-Options', 'SAMEORIGIN')
        return response

    @application.errorhandler(413)
    def file_too_large(_err):
        return render_template(
            'partials/toast.html',
            message=f'File too large (max {MAX_UPLOAD_MB} MB)',
            level='error',
            oob=False,
        ), 413

    @application.get('/')
    def index():
        current_jobs = [_row_context(j) for j in jobs.list_jobs()]
        quick_tools = [
            qt for qt in actions.QUICK_TOOLS
            if (qt['action'] in actions.MULTI_ACTIONS and actions.is_multi_available(qt['action']))
            or actions.is_action_available(qt['category'], qt['action'])
        ]
        return render_template(
            'index.html',
            max_upload_mb=MAX_UPLOAD_MB,
            jobs=current_jobs,
            bulk=_bulk_context(),
            session=jobs.session_stats(),
            all_ready=registry.all_engines_ready(),
            quick_tools=quick_tools,
        )

    @application.get('/info')
    def info_sheet():
        return render_template(
            'partials/info.html',
            engines=registry.engine_statuses(),
            capabilities=_capabilities(),
            tools_catalog=actions.action_tools_catalog(),
            phone=_phone_stats(),
            max_upload_mb=MAX_UPLOAD_MB,
        )

    @application.get('/thumb/<job_id>')
    def thumbnail(job_id: str):
        thumb_path = jobs.ensure_thumbnail(job_id)
        if thumb_path is None:
            abort(404)
        return send_file(thumb_path, mimetype='image/jpeg', max_age=3600)

    @application.get('/healthz')
    def healthz():
        return 'ok', 200, {'Content-Type': 'text/plain; charset=utf-8'}

    @application.post('/upload')
    def upload():
        rows: list[dict] = []
        skipped: list[str] = []
        raw_files = [f for f in request.files.getlist('files') if (f.filename or '').strip()]
        pref_action = request.form.get('preferred_action', '').strip()

        for storage in raw_files:
            display_name, ext = _parse_upload_name(storage.filename or '')
            if not display_name:
                continue
            category = registry.detect_category(ext)
            targets = registry.available_targets(category) if category else []
            if not category or not targets:
                skipped.append(display_name)
                continue

            job, in_path = jobs.create_job(display_name, category, ext)
            try:
                storage.save(in_path)
            except OSError:
                jobs.delete_job(job['id'], allow_active=True)
                abort(500)
            size = in_path.stat().st_size if in_path.is_file() else 0
            details, meta = registry.probe_file_info(category, in_path, ext)
            jobs.set_size(job['id'], size)
            jobs.set_details(job['id'], details, meta)
            job['size'] = size
            job['details_line'] = details
            job['meta'] = meta
            if pref_action and actions.is_action_available(category, pref_action):
                jobs.set_action(job['id'], pref_action)
                job['action'] = pref_action
            rows.append(_row_context(job))

        return render_template(
            'partials/upload_response.html',
            rows=rows,
            skipped=skipped,
            empty=not raw_files,
            bulk=_bulk_context(),
        )

    def _execute_job_action(job_id: str, default_action: str = 'convert'):
        job = jobs.get_job(job_id) or abort(404)
        action = (request.form.get('action') or default_action).strip()
        try:
            validated = actions.validate_action(
                job['category'], action, request.form, meta=job.get('meta')
            )
        except ValueError as exc:
            return Response(str(exc), status=400, mimetype='text/plain')

        src = UPLOAD_DIR / job_id / f"in.{job['ext']}"
        out_dir = OUTPUT_DIR / job_id

        if action == 'convert':
            target = validated['target']
            steps, out = registry.build_steps(
                job['category'], src, out_dir / 'out', target,
                options=validated['conv_opts'], progress_pipe=True,
            )
            updated, err = jobs.submit(job_id, steps, out, target)
        else:
            if action == 'compress':
                if job['category'] == 'image' and (
                    validated.get('target_kb')
                    or (job['ext'] in ('heic', 'heif') and not registry.get_tools().get('magick_heic'))
                ):
                    target_badge = 'jpg'
                else:
                    target_badge = job['ext']
            elif action == 'ocr':
                target_badge = 'txt'
            elif action == 'pdfimages' or (action == 'pages' and validated.get('pages_mode') == 'split'):
                target_badge = 'zip'
            elif action == 'pages':
                target_badge = 'pdf'
            else:
                target_badge = job['ext']

            meta_snap = dict(job.get('meta') or {})
            cat = job['category']
            ext = job['ext']
            opts_snap = dict(validated)

            def _runner():
                return tools.run_action(action, cat, src, out_dir, ext, opts_snap, meta_snap)

            updated, err = jobs.submit(
                job_id, _runner, target=target_badge, action=action, opts=opts_snap
            )

        if err == 'not_found' or updated is None:
            abort(404)
        status_code = 409 if err == 'already_active' else 200
        return render_template(
            'partials/file_card.html',
            job=_row_context(updated),
            bulk=_bulk_context(),
            include_bulk_oob=True,
        ), status_code

    @application.post('/convert/<job_id>')
    def convert(job_id: str):
        return _execute_job_action(job_id, default_action='convert')

    @application.post('/run/<job_id>')
    def run_action_route(job_id: str):
        return _execute_job_action(job_id, default_action='convert')

    @application.get('/panel/<job_id>')
    def action_panel(job_id: str):
        job = jobs.get_job(job_id) or abort(404)
        req_action = (request.args.get('action') or 'convert').strip()
        if req_action not in actions.ACTIONS or not actions.is_action_available(job['category'], req_action):
            abort(400)
        jobs.set_action(job_id, req_action)
        job['action'] = req_action
        ctx = _row_context(job)
        return render_template('partials/action_panel.html', job=ctx)

    @application.post('/combine')
    def combine_route():
        kind = (request.form.get('kind') or '').strip()
        if kind not in actions.MULTI_ACTIONS or not actions.is_multi_available(kind):
            abort(400)
        page = (request.form.get('page') or 'a4').strip().lower()
        if page not in ('a4', 'original'):
            abort(400)

        raw_ids = [s.strip() for s in (request.form.get('ids') or '').split(',') if s.strip()]
        seen: set[str] = set()
        ordered_ids: list[str] = []
        for jid in raw_ids:
            if jid not in seen:
                seen.add(jid)
                ordered_ids.append(jid)
        if len(ordered_ids) < 2:
            return Response('Select at least 2 files.', status=400, mimetype='text/plain')

        expected_cat = 'pdf' if kind == 'merge_pdf' else 'image'
        src_paths: list[Path] = []
        first_stem = 'combined'
        for idx, jid in enumerate(ordered_ids):
            j = jobs.get_job(jid)
            if j is None:
                abort(404)
            if j['category'] != expected_cat:
                abort(400)
            p = (UPLOAD_DIR / jid / f"in.{j['ext']}").resolve()
            if not p.is_relative_to(UPLOAD_DIR.resolve()) or not p.is_file():
                abort(404)
            src_paths.append(p)
            if idx == 0:
                first_stem = jobs.safe_download_stem(j['name'], fallback='combined')

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            try:
                if kind == 'merge_pdf':
                    out_pdf, note = tools.merge_pdfs(src_paths, tmp_dir)
                    disp_name = f'{first_stem} merged.pdf'
                else:
                    out_pdf, note = tools.images_to_pdf(src_paths, tmp_dir, page=page)
                    disp_name = f'{first_stem} album.pdf'
            except tools.ToolError as exc:
                return Response(str(exc), status=400, mimetype='text/plain')

            details, meta = registry.probe_file_info('pdf', out_pdf, 'pdf')
            created = jobs.create_combined_job(
                disp_name, out_pdf, note, kind,
                details_line=details or note, meta=meta,
            )

        return render_template(
            'partials/combine_response.html',
            job=_row_context(created, consume_celebration=True),
            bulk=_bulk_context(),
        )

    @application.post('/convert-all')
    def convert_all():
        pairs = _parse_bulk_targets(request.form)
        if not pairs:
            abort(400)

        queued_rows: list[dict] = []
        pending_specs: list[tuple[dict, list[list[str]], str, str]] = []
        matched_any = False

        try:
            shared_options = registry.validate_options(_extract_options(request.form))
        except ValueError:
            abort(400)

        for jid, target in pairs:
            job = jobs.get_job(jid)
            if job is None:
                continue
            matched_any = True
            if job['status'] not in ('uploaded', 'error'):
                continue
            if not registry.is_target_available(job['category'], target):
                abort(400)
            per_job_opts = _extract_options(request.form, prefix=f'opt_{jid}_')
            merged_opts = {
                k: per_job_opts[k] or shared_options[k]
                for k in shared_options
            }
            try:
                validated_opts = registry.validate_options(merged_opts)
            except ValueError:
                abort(400)
            src = UPLOAD_DIR / jid / f"in.{job['ext']}"
            dst_base = OUTPUT_DIR / jid / 'out'
            steps, out = registry.build_steps(
                job['category'], src, dst_base, target, options=validated_opts, progress_pipe=True
            )
            pending_specs.append((job, steps, out, target))

        if not matched_any:
            abort(404)

        for job, steps, out, target in pending_specs:
            updated, err = jobs.submit(job['id'], steps, out, target)
            if updated is not None and err != 'not_found':
                queued_rows.append(_row_context(updated))

        is_htmx = request.headers.get('HX-Request') == 'true'
        return render_template(
            'partials/convert_all.html',
            rows=queued_rows,
            oob=is_htmx,
            bulk=_bulk_context(),
            include_bulk_oob=is_htmx,
        )

    @application.get('/jobs/<job_id>')
    def job_status(job_id: str):
        job = jobs.get_job(job_id) or abort(404)
        return render_template(
            'partials/file_card.html',
            job=_row_context(job, consume_celebration=True),
            bulk=_bulk_context(),
            include_bulk_oob=True,
        )

    @application.get('/jobs/<job_id>/text')
    def preview_text(job_id: str):
        job = jobs.get_job(job_id) or abort(404)
        if job['status'] != 'done' or not job['output']:
            abort(404)
        out_path = Path(job['output']).resolve()
        if (
            not out_path.is_relative_to(OUTPUT_DIR.resolve())
            or out_path.suffix.lower() not in ('.txt', '.md')
            or not out_path.is_file()
        ):
            abort(404)
        raw = out_path.read_text(encoding='utf-8', errors='replace')
        truncated = len(raw) > 65536
        text = raw[:65536]
        return render_template(
            'partials/text_preview.html',
            job=job,
            text=text,
            truncated=truncated,
        )

    @application.get('/jobs/<job_id>/preview')
    def preview_partial(job_id: str):
        job = jobs.get_job(job_id) or abort(404)
        if job['status'] != 'done':
            abort(404)
        ctx = _row_context(job)
        if ctx['preview_kind'] == 'pages':
            return render_template('partials/pages_preview.html', job=ctx)
        if ctx['preview_kind'] in ('image', 'audio', 'video', 'html'):
            return render_template('partials/media_preview.html', job=ctx)
        abort(404)

    @application.get('/jobs/<job_id>/media')
    def serve_media(job_id: str):
        job = jobs.get_job(job_id) or abort(404)
        if job['status'] != 'done' or not job['output']:
            abort(404)
        out_path = Path(job['output']).resolve()
        if not out_path.is_relative_to(OUTPUT_DIR.resolve()) or not out_path.is_file():
            abort(404)
        return send_file(out_path, conditional=True)

    @application.get('/download/<job_id>/page/<int:page_num>')
    def download_page(job_id: str, page_num: int):
        job = jobs.get_job(job_id) or abort(404)
        page_path = jobs.get_job_page_path(job_id, page_num)
        if page_path is None:
            abort(404)
        if request.args.get('inline') == '1':
            return send_file(page_path, conditional=True)
        stem = jobs.safe_download_stem(job['name'], fallback='page')
        return send_file(
            page_path,
            as_attachment=True,
            download_name=f'{stem} PAGE {page_num}{page_path.suffix}',
        )

    @application.delete('/jobs/<job_id>')
    @application.post('/jobs/<job_id>/delete')
    def remove_job(job_id: str):
        deleted, reason = jobs.delete_job(job_id)
        if not deleted:
            abort(409 if reason == 'active' else 404)
        return render_template(
            'partials/bulk_bar.html',
            bulk=_bulk_context(),
            oob=True,
        )

    @application.post('/jobs/clear')
    def clear_jobs_route():
        jobs.clear_all_jobs()
        return render_template(
            'partials/clear_all.html',
            bulk=_bulk_context(),
        )

    @application.post('/jobs/<job_id>/cancel')
    def cancel_job_route(job_id: str):
        updated, err = jobs.cancel_job(job_id)
        if err == 'not_found' or updated is None:
            abort(404)
        status_code = 409 if err == 'not_active' else 200
        return render_template(
            'partials/file_card.html',
            job=_row_context(updated),
            bulk=_bulk_context(),
            include_bulk_oob=True,
        ), status_code

    @application.post('/jobs/<job_id>/reset')
    def reset_job_route(job_id: str):
        updated, err = jobs.reset_job(job_id)
        if err == 'not_found' or updated is None:
            abort(404)
        status_code = 409 if err == 'active' else 200
        return render_template(
            'partials/file_card.html',
            job=_row_context(updated),
            bulk=_bulk_context(),
            include_bulk_oob=True,
        ), status_code

    @application.get('/download/<job_id>')
    def download(job_id: str):
        job = jobs.get_job(job_id) or abort(404)
        if job['status'] != 'done' or not job['output']:
            abort(404)
        out_path = Path(job['output']).resolve()
        if not out_path.is_relative_to(OUTPUT_DIR.resolve()) or not out_path.is_file():
            abort(404)
        stem = jobs.safe_download_stem(job['name'], fallback='converted')
        return send_file(
            out_path,
            as_attachment=True,
            download_name=f'{stem}{out_path.suffix}',
        )

    @application.get('/zip')
    def download_zip():
        raw_ids = request.args.get('ids', '')
        job_ids: list[str] = []
        seen: set[str] = set()
        for part in raw_ids.split(','):
            jid = part.strip()
            if jid and jid not in seen:
                seen.add(jid)
                job_ids.append(jid)
        if not job_ids:
            abort(400)

        try:
            zip_path = jobs.build_zip_archive(job_ids)
        except (LookupError, FileNotFoundError):
            abort(404)

        zip_size = zip_path.stat().st_size

        def _stream_and_delete():
            try:
                with zip_path.open('rb') as fh:
                    while True:
                        chunk = fh.read(65536)
                        if not chunk:
                            break
                        yield chunk
            finally:
                zip_path.unlink(missing_ok=True)

        return Response(
            _stream_and_delete(),
            mimetype='application/zip',
            headers={
                'Content-Disposition': 'attachment; filename="converza_files.zip"',
                'Content-Length': str(zip_size),
            },
        )

    return application


app = create_app()

if __name__ == '__main__':
    app.run(host='127.0.0.1', port=5000, debug=False)
