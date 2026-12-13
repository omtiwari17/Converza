import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import create_app
import actions
import config
import jobs
import registry
import tools


class ToolsAndActionsTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp())
        self.orig_up = config.UPLOAD_DIR
        self.orig_out = config.OUTPUT_DIR
        self.orig_jobs_up = jobs.UPLOAD_DIR
        self.orig_jobs_out = jobs.OUTPUT_DIR
        import app as app_mod
        self.orig_app_up = app_mod.UPLOAD_DIR
        self.orig_app_out = app_mod.OUTPUT_DIR

        config.UPLOAD_DIR = self.tmp_dir / 'uploads'
        config.OUTPUT_DIR = self.tmp_dir / 'outputs'
        jobs.UPLOAD_DIR = config.UPLOAD_DIR
        jobs.OUTPUT_DIR = config.OUTPUT_DIR
        app_mod.UPLOAD_DIR = config.UPLOAD_DIR
        app_mod.OUTPUT_DIR = config.OUTPUT_DIR

        with jobs.LOCK:
            jobs.JOBS.clear()
        self.app = create_app(start_cleanup=False, clean_on_start=False)
        self.client = self.app.test_client()

    def tearDown(self):
        import app as app_mod
        import shutil
        with jobs.LOCK:
            jobs.JOBS.clear()
        config.UPLOAD_DIR = self.orig_up
        config.OUTPUT_DIR = self.orig_out
        jobs.UPLOAD_DIR = self.orig_jobs_up
        jobs.OUTPUT_DIR = self.orig_jobs_out
        app_mod.UPLOAD_DIR = self.orig_app_up
        app_mod.OUTPUT_DIR = self.orig_app_out
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_keep_smaller_preserves_original_when_not_smaller(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'in.pdf'
            out = Path(tmp) / 'out.pdf'
            src.write_bytes(b'A' * 100)
            out.write_bytes(b'B' * 150)
            res_p, note = tools.keep_smaller(src, out)
            self.assertEqual(res_p, out)
            self.assertEqual(out.read_bytes(), b'A' * 100)
            self.assertIn('Already optimized', note)

            out2 = Path(tmp) / 'out2.pdf'
            out2.write_bytes(b'C' * 40)
            res_p2, note2 = tools.keep_smaller(src, out2)
            self.assertEqual(res_p2, out2)
            self.assertEqual(out2.read_bytes(), b'C' * 40)
            self.assertEqual(note2, '')

    def test_image_to_target_binary_search_finds_quality_under_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'photo.png'
            out = Path(tmp) / 'out.jpg'
            src.write_bytes(b'raw' * 2000)

            def fake_encode(magick, s, o, scale, q):
                Path(o).write_bytes(b'x' * (q * 10))

            with mock.patch('tools._find_magick', return_value='/usr/bin/magick'), \
                 mock.patch('tools._encode_jpg_at', side_effect=fake_encode):
                res_p, note = tools.image_to_target(src, out, target_bytes=500)
            self.assertEqual(res_p, out)
            self.assertLessEqual(out.stat().st_size, 500)
            self.assertIn('quality 50', note)

    def test_compress_pdf_preset_and_target_kb_and_missing_gs(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'big.pdf'
            out_dir = Path(tmp) / 'out'
            out_dir.mkdir()
            src.write_bytes(b'P' * 1000)

            fake_tools = {k: None for k in registry.get_tools()}
            with mock.patch('registry.get_tools', return_value=fake_tools):
                self.assertFalse(actions.is_action_available('pdf', 'compress'))
                with self.assertRaises(tools.ToolError):
                    tools.gs_pdf(src, out_dir / 'out.pdf', '/ebook')

            fake_tools['gs'] = '/usr/bin/gs'
            with mock.patch('registry.get_tools', return_value=fake_tools):
                self.assertTrue(actions.is_action_available('pdf', 'compress'))

                def fake_sh(cmd, timeout=900):
                    out_arg = next(a for a in cmd if a.startswith('-sOutputFile=')).split('=', 1)[1]
                    Path(out_arg).write_bytes(b'S' * (250 if '60' in str(cmd) else 800))

                with mock.patch('tools.sh', side_effect=fake_sh):
                    res_p, _ = tools.compress_pdf(src, out_dir, {'preset': 'balanced', 'target_kb': 1})
                self.assertTrue(res_p.is_file())
                self.assertLessEqual(res_p.stat().st_size, 1024)

    def test_parse_pages_and_extract_split(self):
        self.assertEqual(tools.parse_pages('2-4,7', 8), [2, 3, 4, 7])
        for bad in ('0-3', '9-2', 'abc', '1-10', ''):
            with self.assertRaises(tools.ToolError):
                tools.parse_pages(bad, 8)

        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'doc.pdf'
            src.write_bytes(b'%PDF-1.4')
            out_dir = Path(tmp) / 'out'
            out_dir.mkdir()

            def fake_sh(cmd, timeout=900):
                if 'pdfseparate' in cmd[0]:
                    pat = Path(cmd[-1])
                    for n in range(1, 5):
                        pat.with_name(pat.name.replace('%d', str(n))).write_bytes(b'p')
                elif 'pdfunite' in cmd[0]:
                    Path(cmd[-1]).write_bytes(b'merged')

            fake_tools = {k: None for k in registry.get_tools()}
            fake_tools.update({'pdfseparate': 'pdfseparate', 'pdfunite': 'pdfunite', 'pdfinfo': 'pdfinfo'})
            with mock.patch('registry.get_tools', return_value=fake_tools), \
                 mock.patch('tools.sh', side_effect=fake_sh):
                p_out, note = tools.extract_pages(src, out_dir, '1-2,4', 4)
                self.assertEqual(p_out.read_bytes(), b'merged')
                self.assertEqual(note, '3 pages')

                z_out, z_note = tools.split_all_pages(src, out_dir)
                self.assertEqual(z_note, 'One PDF per page')
                with zipfile.ZipFile(z_out) as zf:
                    self.assertEqual(len(zf.namelist()), 4)

    def test_trim_strip_mute_resize_rotate_validations_and_cmds(self):
        seen_cmds = []

        def fake_sh(cmd, timeout=900):
            seen_cmds.append(cmd)
            Path(cmd[-1]).write_bytes(b'ok')

        fake_tools = {k: 'ok' for k in registry.get_tools()}
        fake_tools['magick_pdf'] = True
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch('registry.get_tools', return_value=fake_tools), \
             mock.patch('tools.sh', side_effect=fake_sh):
            src = Path(tmp) / 'in.mp4'
            src.write_bytes(b'vid')
            out_dir = Path(tmp) / 'out'
            out_dir.mkdir()

            out_trim, _ = tools.trim_media(src, out_dir, 'mp4', '0:10', '0:20', False)
            self.assertTrue(out_trim.is_file())
            self.assertIn('-c', seen_cmds[-1])

            with self.assertRaises(tools.ToolError):
                tools.trim_media(src, out_dir, 'mp4', '0:20', '0:10', False)

            tools.strip_metadata(src, out_dir, 'png', 'image')
            self.assertIn('-strip', seen_cmds[-1])

            tools.strip_metadata(src, out_dir, 'mp4', 'video')
            self.assertIn('-map_metadata', seen_cmds[-1])

            tools.mute_video(src, out_dir, 'mp4')
            self.assertIn('-an', seen_cmds[-1])

            tools.resize_image(src, out_dir, 'jpg', width=800)
            self.assertIn('800x', seen_cmds[-1])

            tools.rotate_image(src, out_dir, 'jpg', 90)
            self.assertIn('90', seen_cmds[-1])
            with self.assertRaises(tools.ToolError):
                tools.rotate_image(src, out_dir, 'jpg', 45)

    def test_action_validation_rejects_invalid_inputs_with_400(self):
        fake_tools = {k: 'ok' for k in registry.get_tools()}
        fake_tools['magick_pdf'] = True
        with mock.patch('registry.get_tools', return_value=fake_tools):
            j_img, _ = jobs.create_job('pic.jpg', 'image', 'jpg', size=500)
            j_pdf, _ = jobs.create_job('doc.pdf', 'pdf', 'pdf', size=500)
            jobs.set_details(j_pdf['id'], '8 pages', {'pages': 8})

            for bad_data in (
                {'action': 'bogus'},
                {'action': 'mute'},  # invalid for image
                {'action': 'compress', 'preset': 'extreme'},
                {'action': 'compress', 'target_kb': '10'},  # below 20
                {'action': 'compress', 'target_kb': 'abc'},
                {'action': 'resize', 'width': '9000'},
                {'action': 'rotate', 'deg': '45'},
            ):
                res = self.client.post(f"/run/{j_img['id']}", data=bad_data)
                self.assertEqual(res.status_code, 400, msg=f'Expected 400 for {bad_data}')

            for bad_pages in ('0-3', '9-2', 'abc', '1-9'):
                res = self.client.post(f"/run/{j_pdf['id']}", data={'action': 'pages', 'pages_mode': 'extract', 'pages': bad_pages})
                self.assertEqual(res.status_code, 400, msg=f'Expected 400 for {bad_pages}')

            # Panel GET returns tool panel and rejects bogus action
            p_res = self.client.get(f"/panel/{j_pdf['id']}?action=compress")
            self.assertEqual(p_res.status_code, 200)
            self.assertIn('Compress PDF', p_res.get_data(as_text=True))
            self.assertEqual(self.client.get(f"/panel/{j_pdf['id']}?action=mute").status_code, 400)

    def test_combine_merge_pdfs_and_images_to_pdf_order(self):
        fake_tools = {k: 'ok' for k in registry.get_tools()}
        fake_tools['magick_pdf'] = True

        j1, p1 = jobs.create_job('first.pdf', 'pdf', 'pdf', size=100)
        j2, p2 = jobs.create_job('second.pdf', 'pdf', 'pdf', size=100)
        p1.write_bytes(b'%PDF-1')
        p2.write_bytes(b'%PDF-2')

        seen_paths = []

        def fake_merge(paths, out_dir):
            seen_paths.extend(paths)
            out = out_dir / 'out.pdf'
            out.write_bytes(b'%PDF-combined')
            return out, '5 pages'

        with mock.patch('registry.get_tools', return_value=fake_tools), \
             mock.patch('tools.merge_pdfs', side_effect=fake_merge):
            res = self.client.post('/combine', data={'kind': 'merge_pdf', 'ids': f"{j2['id']},{j1['id']}"})
            self.assertEqual(res.status_code, 200)
            html = res.get_data(as_text=True)
            self.assertIn('second merged.pdf', html)
            self.assertIn('data-job-status="done"', html)
            self.assertEqual(seen_paths, [p2.resolve(), p1.resolve()])

    def test_missing_gs_hides_compress_pdf_and_shows_missing_in_info(self):
        fake_tools = {k: None for k in registry.get_tools()}
        fake_tools['pdftotext'] = '/usr/bin/pdftotext'
        with mock.patch('registry.get_tools', return_value=fake_tools):
            info_html = self.client.get('/info').get_data(as_text=True)
            self.assertIn('Ghostscript (PDF compression)', info_html)
            self.assertIn('Missing', info_html)

            j_pdf, _ = jobs.create_job('test.pdf', 'pdf', 'pdf', size=100)
            res = self.client.get(f"/jobs/{j_pdf['id']}").get_data(as_text=True)
            self.assertNotIn('data-action-btn="compress"', res)

    def test_cancel_running_tool_job_terminates_process_and_updates_card_immediately(self):
        import threading
        started = threading.Event()
        release = threading.Event()
        fake_proc = mock.Mock()
        fake_proc.returncode = -15

        def _comm(timeout=None):
            started.set()
            release.wait(timeout=3)
            return (b'', b'')

        def _term():
            release.set()

        fake_proc.communicate.side_effect = _comm
        fake_proc.terminate.side_effect = _term

        fake_tools = {k: 'ok' for k in registry.get_tools()}
        j, _ = jobs.create_job('scan.pdf', 'pdf', 'pdf', size=100)
        with mock.patch('registry.get_tools', return_value=fake_tools), \
             mock.patch('tools.subprocess.Popen', return_value=fake_proc):
            jobs.submit(j['id'], lambda: tools.sh(['tesseract', 'in.png', 'out']), action='ocr', target='txt')
            self.assertTrue(started.wait(timeout=2))

            res = self.client.post(f"/jobs/{j['id']}/cancel")
            self.assertEqual(res.status_code, 200)
            html = res.get_data(as_text=True)
            self.assertIn('data-job-status="error"', html)
            self.assertIn('Conversion was cancelled.', html)
            fake_proc.terminate.assert_called_once()

    def test_heic_compress_and_ocr_handling(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'photo.heic'
            out_dir = Path(tmp) / 'out'
            out_dir.mkdir()
            src.write_bytes(b'H' * 1000)

            seen_cmds = []

            def fake_sh(cmd, timeout=900):
                seen_cmds.append(list(cmd))
                out_arg = cmd[-1]
                Path(out_arg).write_bytes(b'S' * 400)

            fake_tools = {k: 'ok' for k in registry.get_tools()}
            fake_tools['magick'] = '/usr/bin/magick'
            fake_tools['magick_heic'] = True
            with mock.patch('registry.get_tools', return_value=fake_tools), \
                 mock.patch('tools.sh', side_effect=fake_sh):
                res_p, _ = tools.compress_image(src, out_dir, 'heic', {'preset': 'balanced'})
                self.assertEqual(res_p.name, 'out.heic')
                self.assertIn('-quality', seen_cmds[-1])

            fake_tools['magick_heic'] = False
            with mock.patch('registry.get_tools', return_value=fake_tools), \
                 mock.patch('tools.sh', side_effect=fake_sh):
                res_fb, _ = tools.compress_image(src, out_dir, 'heic', {'preset': 'balanced'})
                self.assertEqual(res_fb.name, 'out.jpg')
                res_rsz, _ = tools.resize_image(src, out_dir, 'heic', width=800)
                self.assertEqual(res_rsz.name, 'out.jpg')

            ocr_cmds = []

            def fake_ocr_sh(cmd, timeout=900):
                ocr_cmds.append(list(cmd))
                if cmd[0] == '/usr/bin/magick':
                    Path(cmd[-1]).write_bytes(b'PNG')
                else:
                    Path(f'{cmd[2]}.txt').write_text('hello heic', encoding='utf-8')

            fake_tools['tesseract'] = '/usr/bin/tesseract'
            with mock.patch('registry.get_tools', return_value=fake_tools), \
                 mock.patch('tools.sh', side_effect=fake_ocr_sh):
                ocr_out, _ = tools.ocr_to_text(src, out_dir, 'image', lang='eng')
                self.assertEqual(ocr_out.read_text(encoding='utf-8'), 'hello heic')
                self.assertEqual(len(ocr_cmds), 2)
                self.assertEqual(ocr_cmds[0][0], '/usr/bin/magick')
                self.assertEqual(ocr_cmds[1][0], '/usr/bin/tesseract')
                self.assertFalse((out_dir / 'ocr_stage.png').exists())


if __name__ == '__main__':
    unittest.main(verbosity=2)
