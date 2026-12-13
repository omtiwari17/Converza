from __future__ import annotations

import tools

ACTIONS: dict[str, dict] = {
    'convert': {'label': 'Convert', 'tab': 'CONVERT', 'categories': {'video', 'audio', 'image', 'document', 'pdf'}},
    'compress': {'label': 'Compress', 'tab': 'COMPRESS', 'categories': {'image', 'pdf', 'video', 'audio'}},
    'resize': {'label': 'Resize', 'tab': 'RESIZE', 'categories': {'image'}},
    'rotate': {'label': 'Rotate', 'tab': 'ROTATE', 'categories': {'image'}},
    'strip': {'label': 'Remove metadata', 'tab': 'CLEAN', 'categories': {'image', 'video'}},
    'trim': {'label': 'Trim', 'tab': 'TRIM', 'categories': {'video', 'audio'}},
    'mute': {'label': 'Remove audio', 'tab': 'MUTE', 'categories': {'video'}},
    'pages': {'label': 'Pages', 'tab': 'PAGES', 'categories': {'pdf'}},
    'pdfimages': {'label': 'Extract images', 'tab': 'IMAGES', 'categories': {'pdf'}},
    'ocr': {'label': 'Scan to text', 'tab': 'SCAN', 'categories': {'pdf', 'image'}},
}

MULTI_ACTIONS = {'merge_pdf', 'images_to_pdf'}

ACTION_ORDER: dict[str, list[str]] = {
    'pdf': ['convert', 'compress', 'pages', 'pdfimages', 'ocr'],
    'image': ['convert', 'compress', 'resize', 'rotate', 'strip', 'ocr'],
    'video': ['convert', 'compress', 'trim', 'mute', 'strip'],
    'audio': ['convert', 'compress', 'trim'],
    'document': ['convert'],
}

COMPRESS_HINTS: dict[str, str] = {
    'light': 'Light: high quality, modest reduction',
    'balanced': 'Balanced: good quality, about 40 to 70% smaller',
    'strong': 'Strong: smallest file, lower resolution or quality',
}

QUICK_TOOLS: list[dict[str, str]] = [
    {'id': 'compress_pdf', 'label': 'Compress PDF', 'category': 'pdf', 'action': 'compress', 'accept': '.pdf', 'multi': '0'},
    {'id': 'compress_image', 'label': 'Compress image', 'category': 'image', 'action': 'compress', 'accept': 'image/*,.heic,.heif', 'multi': '0'},
    {'id': 'merge_pdf', 'label': 'Merge PDFs', 'category': 'pdf', 'action': 'merge_pdf', 'accept': '.pdf', 'multi': '1'},
    {'id': 'images_to_pdf', 'label': 'Images to PDF', 'category': 'image', 'action': 'images_to_pdf', 'accept': 'image/*,.heic,.heif', 'multi': '1'},
    {'id': 'split_pdf', 'label': 'Split PDF', 'category': 'pdf', 'action': 'pages', 'accept': '.pdf', 'multi': '0'},
    {'id': 'trim_video', 'label': 'Trim video', 'category': 'video', 'action': 'trim', 'accept': 'video/*', 'multi': '0'},
]


def is_action_available(category: str, action: str) -> bool:
    import registry
    spec = ACTIONS.get(action)
    if not spec or category not in spec['categories']:
        return False
    t = registry.get_tools()
    if action == 'convert':
        return bool(registry.available_targets(category))
    if action == 'compress':
        return {
            'image': bool(t.get('magick')),
            'pdf': bool(t.get('gs')),
            'video': bool(t.get('ffmpeg')),
            'audio': bool(t.get('ffmpeg')),
        }.get(category, False)
    if action in ('resize', 'rotate'):
        return bool(t.get('magick'))
    if action == 'strip':
        return bool(t.get('magick')) if category == 'image' else bool(t.get('ffmpeg'))
    if action in ('trim', 'mute'):
        return bool(t.get('ffmpeg'))
    if action == 'pages':
        return bool(t.get('pdfseparate')) and bool(t.get('pdfunite'))
    if action == 'pdfimages':
        return bool(t.get('pdfimages'))
    if action == 'ocr':
        if category == 'image':
            return bool(t.get('tesseract'))
        return bool(t.get('pdftoppm')) and bool(t.get('tesseract'))
    return False


def available_actions(category: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for key in ACTION_ORDER.get(category, ['convert']):
        if is_action_available(category, key):
            out.append({
                'id': key,
                'short': ACTIONS[key]['tab'],
                'label': ACTIONS[key]['label'],
            })
    return out


def is_multi_available(kind: str) -> bool:
    import registry
    t = registry.get_tools()
    if kind == 'merge_pdf':
        return bool(t.get('pdfunite'))
    if kind == 'images_to_pdf':
        return bool(t.get('magick')) and bool(t.get('magick_pdf'))
    return False


def action_button_label(action: str, category: str, target_lbl: str = '') -> str:
    if action == 'convert':
        return f'Convert to {target_lbl}' if target_lbl else 'Convert'
    if action == 'compress':
        cat_txt = 'PDF' if category == 'pdf' else category
        return f'Compress {cat_txt}'
    if action == 'resize':
        return 'Resize image'
    if action == 'rotate':
        return 'Rotate image'
    if action == 'strip':
        return 'Remove metadata'
    if action == 'trim':
        return f'Trim {category}'
    if action == 'mute':
        return 'Remove audio'
    if action == 'pages':
        return 'Extract pages'
    if action == 'pdfimages':
        return 'Extract images'
    if action == 'ocr':
        return 'Scan to text'
    return ACTIONS.get(action, {}).get('label', 'Run')


def next_stronger_compress(opts: dict, category: str) -> dict | None:
    """Return the next stronger compress option dict, or None when already maxed."""
    tkb = opts.get('target_kb')
    if tkb:
        nxt = max(20, int(tkb) // 2)
        return {'preset': 'strong', 'target_kb': nxt} if nxt < int(tkb) else None
    cur = opts.get('preset', 'balanced')
    if cur == 'light':
        return {'preset': 'balanced', 'target_kb': None}
    if cur == 'balanced':
        return {'preset': 'strong', 'target_kb': None}
    if cur == 'strong' and category in ('image', 'pdf'):
        return {'preset': 'strong', 'target_kb': 200}
    return None


def _parse_int(raw: str | None, lo: int, hi: int, name: str) -> int:
    val_str = str(raw or '').strip()
    if not val_str.isdigit():
        raise ValueError(f'Invalid {name}')
    val = int(val_str)
    if val < lo or val > hi:
        raise ValueError(f'{name} must be between {lo} and {hi}')
    return val


def validate_action(category: str, action: str, form_data: dict, *, meta: dict | None = None) -> dict:
    """Validate an action and its form parameters against strict whitelists."""
    import registry

    if action not in ACTIONS or category not in ACTIONS[action]['categories']:
        raise ValueError('Invalid action')
    if not is_action_available(category, action):
        raise ValueError('Action is not available on this device')

    meta = meta or {}

    if action == 'convert':
        target = str(form_data.get('target') or '').strip()
        if not registry.is_target_available(category, target):
            raise ValueError('Invalid target')
        conv_opts = registry.validate_options({
            'video_height': form_data.get('video_size', form_data.get('video_height', '')),
            'video_quality': form_data.get('video_quality', ''),
            'audio_bitrate': form_data.get('audio_bitrate', ''),
            'image_quality': form_data.get('image_quality', ''),
            'image_width': form_data.get('image_width', ''),
            'ocr_lang': form_data.get('ocr_lang', ''),
        })
        return {'target': target, 'conv_opts': conv_opts}

    if action == 'compress':
        raw_kb = str(form_data.get('target_kb') or '').strip()
        preset = str(form_data.get('preset') or 'balanced').strip().lower()
        if preset not in ('light', 'balanced', 'strong'):
            raise ValueError('Invalid compression preset')
        if raw_kb:
            if category not in ('image', 'pdf'):
                raise ValueError('Target size is only supported for images and PDFs')
            return {'preset': preset, 'target_kb': _parse_int(raw_kb, 20, 20000, 'target_kb')}
        return {'preset': preset, 'target_kb': None}

    if action == 'resize':
        raw_w = str(form_data.get('width') or '').strip()
        raw_p = str(form_data.get('percent') or '').strip()
        if raw_w and raw_p:
            raise ValueError('Specify width or percent, not both')
        if raw_w:
            return {'width': _parse_int(raw_w, 16, 8000, 'width'), 'percent': None}
        if raw_p:
            return {'width': None, 'percent': _parse_int(raw_p, 5, 400, 'percent')}
        raise ValueError('Enter width or percent')

    if action == 'rotate':
        deg = _parse_int(form_data.get('deg'), 90, 270, 'deg')
        if deg not in (90, 180, 270):
            raise ValueError('Rotation must be 90, 180, or 270')
        return {'deg': deg}

    if action == 'pages':
        mode = str(form_data.get('pages_mode') or 'extract').strip().lower()
        if mode not in ('extract', 'split'):
            raise ValueError('Invalid pages mode')
        if mode == 'split':
            return {'pages_mode': 'split', 'pages': ''}
        spec = str(form_data.get('pages') or '').strip()
        try:
            tools.parse_pages(spec, meta.get('pages'))
        except tools.ToolError as e:
            raise ValueError(str(e))
        return {'pages_mode': 'extract', 'pages': spec}

    if action == 'trim':
        start = str(form_data.get('start') or '').strip()
        end = str(form_data.get('end') or '').strip()
        if not (tools.TIME_RE.match(start) and tools.TIME_RE.match(end)):
            raise ValueError('Enter a valid start and end time, end after start.')
        if tools.to_seconds(end) <= tools.to_seconds(start):
            raise ValueError('Enter a valid start and end time, end after start.')
        precise = str(form_data.get('precise') or '').lower() in ('1', 'true', 'on', 'yes')
        return {'start': start, 'end': end, 'precise': precise}

    if action == 'ocr':
        lang = str(form_data.get('ocr_lang') or '').strip()
        validated = registry.validate_options({'ocr_lang': lang})
        return {'ocr_lang': validated.get('ocr_lang', 'eng')}

    return {}


def action_tools_catalog() -> list[dict]:
    """Structured list of tools by category for the Info drawer."""
    import registry
    rows = []
    for cat in ('pdf', 'image', 'video', 'audio'):
        items = [
            f"{ACTIONS[key]['label']} ({'ready' if is_action_available(cat, key) else 'missing tool'})"
            for key in ACTION_ORDER[cat]
            if key != 'convert'
        ]
        if cat == 'pdf':
            items.append(f"Merge PDFs ({'ready' if is_multi_available('merge_pdf') else 'missing tool'})")
        elif cat == 'image':
            items.append(f"Images to PDF ({'ready' if is_multi_available('images_to_pdf') else 'missing tool'})")
        rows.append({'category': cat, 'items': items, 'convert': registry.available_targets(cat)})
    return rows
