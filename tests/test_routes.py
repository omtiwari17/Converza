import io
import re
import shutil
import struct
import sys
import tempfile
import time
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import create_app
import config
import jobs
import registry


def _make_sample_pdf(text: str = 'Hello Converza') -> bytes:
    stream = f'BT /F1 12 Tf 20 100 Td ({text}) Tj ET\n'.encode('ascii')
    return (
        b'%PDF-1.4\n'
        b'1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n'
        b'2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj\n'
        b'3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]'
        b'/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>endobj\n'
        b'4 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj\n'
        + f'5 0 obj<</Length {len(stream)}>>stream\n'.encode('ascii')
        + stream
        + b'endstream\nendobj\n'
        b'xref\n0 6\n'
        b'0000000000 65535 f \n'
        b'0000000009 00000 n \n'
        b'0000000056 00000 n \n'
        b'0000000111 00000 n \n'
        b'0000000229 00000 n \n'
        b'0000000297 00000 n \n'
        b'trailer<</Size 6/Root 1 0 R>>\nstartxref\n391\n%%EOF\n'
    )


def _make_png(width: int = 32, height: int = 32) -> bytes:
    raw = b''.join(b'\x00' + b'\xff\xff\xff' * width for _ in range(height))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack('!I', len(data))
            + tag
            + data
            + struct.pack('!I', zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    return (
        b'\x89PNG\r\n\x1a\n'
        + chunk(b'IHDR', struct.pack('!IIBBBBB', width, height, 8, 2, 0, 0, 0))
        + chunk(b'IDAT', zlib.compress(raw))
        + chunk(b'IEND', b'')
    )


class RoutesTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp())
        self.orig_up = config.UPLOAD_DIR
        self.orig_out = config.OUTPUT_DIR
        self.orig_jobs_up = jobs.UPLOAD_DIR
        self.orig_jobs_out = jobs.OUTPUT_DIR
        self.orig_app_up = None

        config.UPLOAD_DIR = self.tmp_dir / 'uploads'
        config.OUTPUT_DIR = self.tmp_dir / 'outputs'
        jobs.UPLOAD_DIR = config.UPLOAD_DIR
        jobs.OUTPUT_DIR = config.OUTPUT_DIR
        import app as app_mod
        self.orig_app_up = app_mod.UPLOAD_DIR
        self.orig_app_out = app_mod.OUTPUT_DIR
        app_mod.UPLOAD_DIR = config.UPLOAD_DIR
        app_mod.OUTPUT_DIR = config.OUTPUT_DIR

        with jobs.LOCK:
            jobs.JOBS.clear()
        self.app = create_app(start_cleanup=False, clean_on_start=False)
        self.client = self.app.test_client()

    def tearDown(self):
        import app as app_mod
        with jobs.LOCK:
            jobs.JOBS.clear()
        config.UPLOAD_DIR = self.orig_up
        config.OUTPUT_DIR = self.orig_out
        jobs.UPLOAD_DIR = self.orig_jobs_up
        jobs.OUTPUT_DIR = self.orig_jobs_out
        app_mod.UPLOAD_DIR = self.orig_app_up
        app_mod.OUTPUT_DIR = self.orig_app_out
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _extract_job_id(self, html: str) -> str:
        m = re.search(r'data-job-id="([0-9a-f]+)"', html)
        self.assertIsNotNone(m, msg=f'No job id found in:\n{html}')
        return m.group(1)

    def _wait_until_finished(self, job_id: str, timeout: float = 10.0) -> str:
        deadline = time.time() + timeout
        while time.time() < deadline:
            res = self.client.get(f'/jobs/{job_id}')
            self.assertEqual(res.status_code, 200)
            html = res.get_data(as_text=True)
            if 'data-job-status="done"' in html or 'data-job-status="error"' in html:
                return html
            time.sleep(0.1)
        self.fail(f'Job {job_id} did not finish within {timeout}s')

    def test_index_and_static_assets_load(self):
        res = self.client.get('/')
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        self.assertIn('Converza', html)
        self.assertIn('Turn any file into', html)
        self.assertIn('Drop files here, or choose them', html)
        self.assertIn('Up to 500 MB per file', html)
        self.assertIn('id="queue-panel"', html)
        self.assertIn('id="drop-tray"', html)
        self.assertIn('id="workspace"', html)
        self.assertIn('/static/css/app.css', html)
        self.assertIn('/static/js/htmx.min.js', html)
        self.assertIn('/static/favicon.svg', html)
        self.assertIn('id="info-modal"', html)
        self.assertIn('id="preview-modal"', html)

        css_res = self.client.get('/static/css/app.css')
        self.assertEqual(css_res.status_code, 200)
        self.assertGreater(len(css_res.data), 1000)
        self.assertLessEqual(len(css_res.data), 122880)
        css_text = css_res.get_data(as_text=True)
        self.assertNotIn('#38bdf8', css_text)
        self.assertNotIn('#818cf8', css_text)
        self.assertNotIn('radial-gradient', css_text)
        self.assertNotIn('blur(', css_text)
        css_res.close()

        js_res = self.client.get('/static/js/htmx.min.js')
        self.assertEqual(js_res.status_code, 200)
        self.assertGreater(len(js_res.data), 1000)
        js_res.close()

        fav_res = self.client.get('/static/favicon.svg')
        self.assertEqual(fav_res.status_code, 200)
        self.assertLess(len(fav_res.data), 2048)
        self.assertIn(b'<svg', fav_res.data)
        fav_res.close()

        font_res = self.client.get('/static/fonts/display.woff2')
        self.assertEqual(font_res.status_code, 200)
        self.assertLessEqual(len(font_res.data), 30720)
        self.assertTrue(font_res.data.startswith(b'wOF2'))
        font_res.close()

        logo_res = self.client.get('/static/img/logo.svg')
        self.assertEqual(logo_res.status_code, 200)
        self.assertIn(b'<svg', logo_res.data)
        logo_res.close()

    def test_info_sheet_endpoint(self):
        res = self.client.get('/info')
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        self.assertIn('Running on this phone', html)
        self.assertIn('Engines on this device', html)
        self.assertIn('Supported formats', html)
        self.assertIn('Known limits', html)

    def test_upload_unicode_traversal_and_skipped(self):
        tools = registry.get_tools()
        if not tools['pdftotext']:
            self.skipTest('pdftotext not installed')

        data = {
            'files': [
                (io.BytesIO(_make_sample_pdf()), '../测试 sample (1).pdf'),
                (io.BytesIO(b'MZ...'), 'malware.exe'),
            ]
        }
        res = self.client.post('/upload', data=data, content_type='multipart/form-data')
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        self.assertIn('测试 sample', html)
        self.assertIn('.pdf', html)
        self.assertIn('1 file(s) skipped: unsupported type', html)
        job_id = self._extract_job_id(html)
        self.assertTrue((config.UPLOAD_DIR / job_id / 'in.pdf').is_file())

    def test_end_to_end_pdf_to_txt_and_download(self):
        if not registry.get_tools()['pdftotext']:
            self.skipTest('pdftotext not installed')

        res = self.client.post(
            '/upload',
            data={'files': (io.BytesIO(_make_sample_pdf('Phase3 Live Test')), 'doc with spaces.pdf')},
            content_type='multipart/form-data',
        )
        self.assertEqual(res.status_code, 200)
        job_id = self._extract_job_id(res.get_data(as_text=True))

        res = self.client.post(f'/convert/{job_id}', data={'target': 'txt'})
        self.assertEqual(res.status_code, 200)

        done_html = self._wait_until_finished(job_id)
        self.assertIn('data-job-status="done"', done_html)
        self.assertIn(f'/download/{job_id}', done_html)

        dl = self.client.get(f'/download/{job_id}')
        self.assertEqual(dl.status_code, 200)
        self.assertIn('doc with spaces.txt', dl.headers.get('Content-Disposition', ''))
        self.assertIn('Phase3 Live Test', dl.get_data(as_text=True))
        dl.close()

    def test_corrupt_file_marks_error_not_500(self):
        if not registry.get_tools()['pdftotext']:
            self.skipTest('pdftotext not installed')

        res = self.client.post(
            '/upload',
            data={'files': (io.BytesIO(b'not a pdf at all'), 'broken.pdf')},
            content_type='multipart/form-data',
        )
        job_id = self._extract_job_id(res.get_data(as_text=True))
        self.client.post(f'/convert/{job_id}', data={'target': 'txt'})
        err_html = self._wait_until_finished(job_id)
        self.assertIn('data-job-status="error"', err_html)
        self.assertIn('Retry', err_html)

    def test_invalid_target_and_missing_job_rejected(self):
        if not registry.get_tools()['pdftotext']:
            self.skipTest('pdftotext not installed')

        res = self.client.post(
            '/upload',
            data={'files': (io.BytesIO(_make_sample_pdf()), 'ok.pdf')},
            content_type='multipart/form-data',
        )
        job_id = self._extract_job_id(res.get_data(as_text=True))
        self.assertEqual(self.client.post(f'/convert/{job_id}', data={'target': 'docx'}).status_code, 400)
        self.assertEqual(self.client.post('/convert/doesnotexist', data={'target': 'txt'}).status_code, 404)
        self.assertEqual(self.client.get(f'/download/{job_id}').status_code, 404)

    def test_multipage_finalize_creates_zip(self):
        job, _ = jobs.create_job('slides.pdf', 'pdf', 'pdf', size=100)
        out_dir = config.OUTPUT_DIR / job['id']
        (out_dir / 'out-1.png').write_bytes(_make_png(4, 4))
        (out_dir / 'out-2.png').write_bytes(_make_png(4, 4))
        final_out, page_names = jobs._finalize_output(job['id'], 'pdf', 'png', out_dir / 'out.png')
        self.assertEqual(final_out.name, 'out.zip')
        self.assertEqual(page_names, ['out-1.png', 'out-2.png'])
        with zipfile.ZipFile(final_out) as zf:
            self.assertEqual(zf.namelist(), ['slides PAGE 1.png', 'slides PAGE 2.png'])

        with jobs.LOCK:
            jobs.JOBS[job['id']].update(
                status='done',
                target='png',
                output=str(final_out),
                pages=page_names,
            )

        prev_res = self.client.get(f"/jobs/{job['id']}/preview")
        self.assertEqual(prev_res.status_code, 200)
        prev_html = prev_res.get_data(as_text=True)
        self.assertIn('2 pages', prev_html)
        self.assertIn('Page 1', prev_html)
        self.assertIn('Page 2', prev_html)

        p1 = self.client.get(f"/download/{job['id']}/page/1")
        self.assertEqual(p1.status_code, 200)
        self.assertIn('slides PAGE 1.png', p1.headers.get('Content-Disposition', ''))
        p1.close()

    def test_download_preserves_spaces_and_multipage_page_suffix(self):
        job, _ = jobs.create_job('My Report 2026.pdf', 'pdf', 'pdf', size=100)
        out_dir = config.OUTPUT_DIR / job['id']
        (out_dir / 'out-1.jpg').write_bytes(b'jpg1')
        (out_dir / 'out-2.jpg').write_bytes(b'jpg2')
        final_out, page_names = jobs._finalize_output(job['id'], 'pdf', 'jpg', out_dir / 'out.jpg')
        self.assertEqual(page_names, ['out-1.jpg', 'out-2.jpg'])
        with zipfile.ZipFile(final_out) as zf:
            self.assertEqual(
                zf.namelist(),
                ['My Report 2026 PAGE 1.jpg', 'My Report 2026 PAGE 2.jpg'],
            )
        with jobs.LOCK:
            jobs.JOBS[job['id']]['status'] = 'done'
            jobs.JOBS[job['id']]['output'] = str(final_out)
            jobs.JOBS[job['id']]['pages'] = page_names
        dl = self.client.get(f"/download/{job['id']}")
        self.assertEqual(dl.status_code, 200)
        self.assertIn('My Report 2026.zip', dl.headers.get('Content-Disposition', ''))
        dl.close()
        p2 = self.client.get(f"/download/{job['id']}/page/2")
        self.assertEqual(p2.status_code, 200)
        self.assertIn('My Report 2026 PAGE 2.jpg', p2.headers.get('Content-Disposition', ''))
        p2.close()
        self.assertEqual(jobs.safe_download_stem('../../evil:name*?.pdf'), 'evilname')
        self.assertEqual(jobs.safe_download_stem('..'), 'converted')

        self.assertEqual(self.client.get(f"/download/{job['id']}/page/99").status_code, 404)

    def test_media_preview_for_image_audio_video_html(self):
        cases = [
            ('photo.png', 'image', 'webp', 'out.webp', b'WEBP', 'Preview', '<img'),
            ('song.wav', 'audio', 'mp3', 'out.mp3', b'ID3', 'Listen', '<audio'),
            ('clip.mp4', 'video', 'mp4', 'out.mp4', b'ftyp', 'Play', '<video'),
            ('notes.md', 'document', 'html', 'out.html', b'<h1>Hi</h1>', 'Preview', '<iframe sandbox=""'),
        ]
        for fname, cat, tgt, out_name, payload, btn_label, tag in cases:
            job, _ = jobs.create_job(fname, cat, fname.rsplit('.', 1)[1], size=10)
            out_file = config.OUTPUT_DIR / job['id'] / out_name
            out_file.write_bytes(payload)
            with jobs.LOCK:
                jobs.JOBS[job['id']].update(status='done', target=tgt, output=str(out_file))

            row_html = self.client.get(f"/jobs/{job['id']}").get_data(as_text=True)
            self.assertIn(btn_label, row_html)
            prev_html = self.client.get(f"/jobs/{job['id']}/preview").get_data(as_text=True)
            self.assertIn(tag, prev_html)
            if cat in ('image', 'document'):
                self.assertIn('data-enlarge-src', prev_html)
            media = self.client.get(f"/jobs/{job['id']}/media")
            self.assertEqual(media.status_code, 200)
            self.assertEqual(media.data, payload)
            media.close()

    def test_cleanup_expired_deletes_old_jobs_and_files(self):
        job, in_path = jobs.create_job('old.png', 'image', 'png', size=10)
        in_path.write_bytes(_make_png(4, 4))
        with jobs.LOCK:
            jobs.JOBS[job['id']]['created'] = time.time() - 7200
        removed = jobs.cleanup_expired(ttl_seconds=3600)
        self.assertEqual(removed, 1)
        self.assertIsNone(jobs.get_job(job['id']))
        self.assertFalse((config.UPLOAD_DIR / job['id']).exists())

    def test_retry_after_error_recovers_to_done(self):
        if not registry.get_tools()['pdftotext']:
            self.skipTest('pdftotext not installed')

        res = self.client.post(
            '/upload',
            data={'files': (io.BytesIO(b'bad pdf'), 'retry_me.pdf')},
            content_type='multipart/form-data',
        )
        job_id = self._extract_job_id(res.get_data(as_text=True))
        self.client.post(f'/convert/{job_id}', data={'target': 'txt'})
        err_html = self._wait_until_finished(job_id)
        self.assertIn('data-job-status="error"', err_html)

        # Replace input with a valid PDF and hit Retry via POST /convert/<job_id>
        (config.UPLOAD_DIR / job_id / 'in.pdf').write_bytes(_make_sample_pdf('Recovered PDF'))
        retry_res = self.client.post(f'/convert/{job_id}', data={'target': 'txt'})
        self.assertEqual(retry_res.status_code, 200)
        done_html = self._wait_until_finished(job_id)
        self.assertIn('data-job-status="done"', done_html)

    def test_five_mixed_files_convert_all_and_zip(self):
        # Mock full tool availability and subprocess conversion so 5 mixed categories
        # (video, audio, image, document, pdf) convert in one go and download as one ZIP.
        fake_tools = {
            'ffmpeg': 'ffmpeg',
            'magick': 'magick',
            'magick_pdf': True,
            'tesseract': 'tesseract',
            'ocr_langs': ['eng'],
            'pandoc': 'pandoc',
            'pdftoppm': 'pdftoppm',
            'pdftotext': 'pdftotext',
            'pdftohtml': 'pdftohtml',
        }

        def fake_popen(cmd, **_kwargs):
            proc = mock.Mock()
            proc.returncode = 0

            def _comm(timeout=None):
                if cmd[0] == 'tesseract':
                    Path(f'{cmd[2]}.txt').write_text('ocr result', encoding='utf-8')
                elif cmd[0] == 'pdftoppm':
                    ext = 'png' if '-png' in cmd else 'jpg'
                    Path(f'{cmd[3]}-1.{ext}').write_bytes(b'page1')
                    Path(f'{cmd[3]}-2.{ext}').write_bytes(b'page2')
                elif cmd[0] == 'pandoc':
                    Path(cmd[3]).write_text('<h1>doc</h1>', encoding='utf-8')
                else:
                    Path(cmd[-1]).write_bytes(b'converted-bytes')
                return (b'', b'')

            proc.communicate.side_effect = _comm
            return proc

        with mock.patch('registry.get_tools', return_value=fake_tools), \
             mock.patch('jobs.subprocess.Popen', side_effect=fake_popen):
            files_payload = [
                (io.BytesIO(b'mp4data'), 'clip.mp4'),
                (io.BytesIO(b'wavdata'), 'song.wav'),
                (io.BytesIO(_make_png(4, 4)), 'photo.png'),
                (io.BytesIO(b'# Title'), 'notes.md'),
                (io.BytesIO(_make_sample_pdf()), 'slides.pdf'),
            ]
            up_res = self.client.post(
                '/upload',
                data={'files': files_payload},
                content_type='multipart/form-data',
            )
            self.assertEqual(up_res.status_code, 200)
            up_html = up_res.get_data(as_text=True)
            ids = re.findall(r'data-job-id="([0-9a-f]+)"', up_html)
            self.assertEqual(len(ids), 5)

            bulk_payload = {
                f'target_{ids[0]}': 'mp3',
                f'target_{ids[1]}': 'flac',
                f'target_{ids[2]}': 'webp',
                f'target_{ids[3]}': 'html',
                f'target_{ids[4]}': 'png',
            }
            conv_res = self.client.post(
                '/convert-all',
                data=bulk_payload,
                headers={'HX-Request': 'true'},
            )
            self.assertEqual(conv_res.status_code, 200)
            conv_html = conv_res.get_data(as_text=True)
            self.assertIn('hx-swap-oob="outerHTML"', conv_html)

            for jid in ids:
                done_html = self._wait_until_finished(jid)
                self.assertIn('data-job-status="done"', done_html)

            zip_res = self.client.get(f"/zip?ids={','.join(ids)}")
            self.assertEqual(zip_res.status_code, 200)
            self.assertEqual(zip_res.mimetype, 'application/zip')
            zip_bytes = zip_res.data
            zip_res.close()

            with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
                names = zf.namelist()
                self.assertEqual(
                    sorted(names),
                    ['clip.mp3', 'notes.html', 'photo.webp', 'slides.zip', 'song.flac'],
                )

    def test_zip_rejects_empty_and_incomplete_jobs(self):
        self.assertEqual(self.client.get('/zip').status_code, 400)
        job, _ = jobs.create_job('pending.pdf', 'pdf', 'pdf', size=10)
        self.assertEqual(self.client.get(f"/zip?ids={job['id']}").status_code, 404)

    def test_413_handler_returns_clean_alert(self):
        self.app.config['MAX_CONTENT_LENGTH'] = 16
        res = self.client.post(
            '/upload',
            data={'files': (io.BytesIO(b'x' * 128), 'big.txt')},
            content_type='multipart/form-data',
        )
        self.assertEqual(res.status_code, 413)
        self.assertIn('File too large', res.get_data(as_text=True))

    def test_delete_job_removes_files_and_protects_running(self):
        job, in_path = jobs.create_job('remove.pdf', 'pdf', 'pdf', size=10)
        in_path.write_bytes(b'%PDF-1.4')
        del_res = self.client.delete(f"/jobs/{job['id']}")
        self.assertEqual(del_res.status_code, 200)
        self.assertIn('id="bulk-bar"', del_res.get_data(as_text=True))
        self.assertIsNone(jobs.get_job(job['id']))
        self.assertFalse((config.UPLOAD_DIR / job['id']).exists())
        self.assertEqual(self.client.delete(f"/jobs/{job['id']}").status_code, 404)

        active, _ = jobs.create_job('busy.pdf', 'pdf', 'pdf', size=10)
        with jobs.LOCK:
            jobs.JOBS[active['id']]['status'] = 'running'
        self.assertEqual(self.client.delete(f"/jobs/{active['id']}").status_code, 409)

    def test_reset_job_for_convert_again(self):
        if not registry.get_tools()['pdftotext']:
            self.skipTest('pdftotext not installed')

        res = self.client.post(
            '/upload',
            data={'files': (io.BytesIO(_make_sample_pdf('Reset Me')), 'again.pdf')},
            content_type='multipart/form-data',
        )
        job_id = self._extract_job_id(res.get_data(as_text=True))
        self.client.post(f'/convert/{job_id}', data={'target': 'txt'})
        done_html = self._wait_until_finished(job_id)
        self.assertIn('Convert again', done_html)

        reset_res = self.client.post(f'/jobs/{job_id}/reset')
        self.assertEqual(reset_res.status_code, 200)
        reset_html = reset_res.get_data(as_text=True)
        self.assertIn('data-job-status="uploaded"', reset_html)
        self.assertIn('>ConverttoTXT<', reset_html.replace('\n', '').replace(' ', ''))

    def test_smart_default_target_skips_same_extension(self):
        fake_tools = {k: 'ok' for k in registry.get_tools()}
        fake_tools['magick_pdf'] = True
        with mock.patch('registry.get_tools', return_value=fake_tools):
            res = self.client.post(
                '/upload',
                data={'files': (io.BytesIO(_make_png(4, 4)), 'photo.png')},
                content_type='multipart/form-data',
            )
            self.assertEqual(res.status_code, 200)
            html = res.get_data(as_text=True)
            self.assertIn('value="jpg"', html)
            self.assertIn('value="avif"', html)
            self.assertIn('value="heic"', html)
            self.assertIn('checked', html)

            avif_up = self.client.post(
                '/upload',
                data={'files': (io.BytesIO(b'fakeavif'), 'sample.avif')},
                content_type='multipart/form-data',
            )
            self.assertEqual(avif_up.status_code, 200)
            self.assertIn('sample', avif_up.get_data(as_text=True))
            self.assertIn('.avif', avif_up.get_data(as_text=True))

            heic_up = self.client.post(
                '/upload',
                data={'files': (io.BytesIO(b'fakeheic'), 'IMG_001.heic')},
                content_type='multipart/form-data',
            )
            self.assertEqual(heic_up.status_code, 200)
            heic_html = heic_up.get_data(as_text=True)
            self.assertIn('IMG_001', heic_html)
            self.assertIn('.heic', heic_html)
            self.assertIn('Convert to JPG', heic_html)

            heif_up = self.client.post(
                '/upload',
                data={'files': (io.BytesIO(b'fakeheif'), 'burst.heif')},
                content_type='multipart/form-data',
            )
            self.assertEqual(heif_up.status_code, 200)
            self.assertIn('.heif', heif_up.get_data(as_text=True))

    def test_index_renders_supported_formats_disclosure(self):
        res = self.client.get('/')
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        self.assertIn('How it works', html)
        self.assertIn('Files delete automatically after 1 hour', html)
        self.assertIn('id="preview-modal"', html)

    def test_text_preview_endpoint_and_option_validation(self):
        if not registry.get_tools()['pdftotext']:
            self.skipTest('pdftotext not installed')

        res = self.client.post(
            '/upload',
            data={'files': (io.BytesIO(_make_sample_pdf('Previewable OCR Text')), 'preview.pdf')},
            content_type='multipart/form-data',
        )
        job_id = self._extract_job_id(res.get_data(as_text=True))

        # Invalid option rejected with 400
        self.assertEqual(
            self.client.post(f'/convert/{job_id}', data={'target': 'txt', 'video_size': 'evil'}).status_code,
            400,
        )

        self.client.post(f'/convert/{job_id}', data={'target': 'txt'})
        done_html = self._wait_until_finished(job_id)
        self.assertIn(f'/jobs/{job_id}/text', done_html)

        prev_res = self.client.get(f'/jobs/{job_id}/text')
        self.assertEqual(prev_res.status_code, 200)
        prev_html = prev_res.get_data(as_text=True)
        self.assertIn('Previewable OCR Text', prev_html)
        self.assertIn('command="--copy"', prev_html)

    def test_cancel_queued_and_running_job(self):
        job, _ = jobs.create_job('queued.pdf', 'pdf', 'pdf', size=10)
        self.assertEqual(self.client.post(f"/jobs/{job['id']}/cancel").status_code, 409)
        self.assertEqual(self.client.post('/jobs/missing/cancel').status_code, 404)

        with jobs.LOCK:
            jobs.JOBS[job['id']]['status'] = 'queued'
            jobs.JOBS[job['id']]['target'] = 'txt'
        res = self.client.post(f"/jobs/{job['id']}/cancel")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        self.assertIn('data-job-status="error"', html)
        self.assertIn('Cancelled', html)

        # Running Popen process is terminated when cancelled
        job2, _ = jobs.create_job('running.pdf', 'pdf', 'pdf', size=10)
        fake_proc = mock.Mock()
        with jobs.LOCK:
            jobs.JOBS[job2['id']]['status'] = 'running'
            jobs.JOBS[job2['id']]['target'] = 'txt'
            jobs._ACTIVE_PROCS[job2['id']] = fake_proc
        res2 = self.client.post(f"/jobs/{job2['id']}/cancel")
        self.assertEqual(res2.status_code, 200)
        fake_proc.terminate.assert_called_once()
        with jobs.LOCK:
            jobs._ACTIVE_PROCS.pop(job2['id'], None)
            jobs._CANCELLED_JOBS.discard(job2['id'])

    def test_pdf_to_docx_multistep_pipeline_and_download(self):
        fake_tools = {
            'ffmpeg': None,
            'magick': None,
            'magick_pdf': False,
            'tesseract': None,
            'ocr_langs': [],
            'pandoc': 'pandoc',
            'pdftoppm': None,
            'pdftotext': None,
            'pdftohtml': 'pdftohtml',
        }

        def fake_popen(cmd, **_kwargs):
            proc = mock.Mock()
            proc.returncode = 0

            def _comm(timeout=None):
                if cmd[0] == 'pdftohtml':
                    Path(f'{cmd[-1]}-html.html').write_text('<html><body><p>PDF Body</p></body></html>', encoding='utf-8')
                elif cmd[0] == 'pandoc':
                    self.assertTrue(Path(cmd[1]).is_file())
                    Path(cmd[3]).write_bytes(b'PK\x03\x04fake-docx')
                return (b'', b'')

            proc.communicate.side_effect = _comm
            return proc

        with mock.patch('registry.get_tools', return_value=fake_tools), \
             mock.patch('jobs.subprocess.Popen', side_effect=fake_popen):
            up = self.client.post(
                '/upload',
                data={'files': (io.BytesIO(_make_sample_pdf()), 'report.pdf')},
                content_type='multipart/form-data',
            )
            self.assertEqual(up.status_code, 200)
            job_id = self._extract_job_id(up.get_data(as_text=True))

            conv = self.client.post(f'/convert/{job_id}', data={'target': 'docx'})
            self.assertEqual(conv.status_code, 200)
            done_html = self._wait_until_finished(job_id)
            self.assertIn('data-job-status="done"', done_html)

            dl = self.client.get(f'/download/{job_id}')
            self.assertEqual(dl.status_code, 200)
            self.assertIn('report.docx', dl.headers.get('Content-Disposition', ''))
            self.assertEqual(dl.data, b'PK\x03\x04fake-docx')
            dl.close()

    def test_thumbnail_route_and_fallback(self):
        self.assertEqual(self.client.get('/thumb/badid').status_code, 404)
        self.assertEqual(self.client.get('/thumb/' + 'a' * 32).status_code, 404)

        job, _ = jobs.create_job('photo.png', 'png', 'image', size=100)
        thumb_file = config.UPLOAD_DIR / job['id'] / 'thumb.jpg'
        thumb_file.write_bytes(b'\xff\xd8\xfffake-jpeg')

        res = self.client.get(f"/thumb/{job['id']}")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.mimetype, 'image/jpeg')
        self.assertEqual(res.data, b'\xff\xd8\xfffake-jpeg')
        res.close()

    def test_celebration_consumed_once_and_savings_badge(self):
        job, _ = jobs.create_job('big.mp4', 'mp4', 'video', size=1000)
        out_file = config.OUTPUT_DIR / job['id'] / 'out.mp4'
        out_file.write_bytes(b'x' * 500)
        with jobs.LOCK:
            jobs.JOBS[job['id']].update(
                status='done',
                target='mp4',
                output=str(out_file),
                output_size=500,
                done_headline='Done',
                celebrated=False,
            )

        first = self.client.get(f"/jobs/{job['id']}").get_data(as_text=True)
        self.assertIn('data-celebrate="1"', first)
        self.assertIn('Done', first)
        self.assertIn('Saved 500 B (-50%)', first)
        self.assertIn('id="queue-panel"', first)
        self.assertIn('hx-swap-oob="true"', first)

        second = self.client.get(f"/jobs/{job['id']}").get_data(as_text=True)
        self.assertNotIn('data-celebrate="1"', second)

    def test_friendly_error_summary(self):
        self.assertIn('cancelled', jobs.friendly_error_summary('Cancelled').lower())
        self.assertIn('taking too long', jobs.friendly_error_summary('timed out', timed_out=True).lower())
        self.assertIn('supported', jobs.friendly_error_summary('not authorized by security policy').lower())
        self.assertEqual(jobs.friendly_error_summary('boom'), 'Try a smaller file or another format.')

    def test_clear_all_jobs_route(self):
        j1, _ = jobs.create_job('a.pdf', 'pdf', 'pdf', size=100)
        j2, _ = jobs.create_job('b.pdf', 'pdf', 'pdf', size=200)
        self.assertEqual(len(jobs.list_jobs()), 2)

        res = self.client.post('/jobs/clear')
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        self.assertIn('id="file-list"', html)
        self.assertIn('id="queue-panel"', html)
        self.assertEqual(len(jobs.list_jobs()), 0)
        self.assertFalse((config.UPLOAD_DIR / j1['id']).exists())
        self.assertFalse((config.UPLOAD_DIR / j2['id']).exists())


if __name__ == '__main__':
    unittest.main(verbosity=2)
