"""Surgical .ini/.cfg/.json reading and writing: only changed values are touched."""
import json
import re
import shutil

KEYS = {
    "Resolution width": ["ResolutionSizeX", "ResolutionX", "ScreenWidth", "Width", "r_width"],
    "Resolution height": ["ResolutionSizeY", "ResolutionY", "ScreenHeight", "Height", "r_height"],
    "VSync": ["bUseVSync", "VSync", "VerticalSync", "r_vsync", "mat_vsync"],
    "Frame rate limit": ["FrameRateLimit", "MaxFPS", "FPSLimit", "fps_max", "com_maxfps"],
    "DLSS": ["DLSS", "DLSSEnabled", "bEnableDLSS", "DLSSMode"],
    "FSR": ["FSR", "FSREnabled", "bEnableFSR", "FSRMode"],
    "Shadow quality": ["sg.ShadowQuality", "ShadowQuality"],
    "Texture quality": ["sg.TextureQuality", "TextureQuality"],
}


def _load(path):
    with open(path, "rb") as f:
        raw = f.read()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        enc = "utf-16"
    elif raw[:3] == b"\xef\xbb\xbf":
        enc = "utf-8-sig"
    else:
        enc = "utf-8"
    try:
        return raw.decode(enc), enc
    except UnicodeDecodeError:
        return raw.decode("cp1252"), "cp1252"


def _pattern(key):
    return re.compile(
        rf'^([ \t]*(?:seta?[ \t]+)?{re.escape(key)}(?:[ \t]*=[ \t]*|[ \t]+)"?)([^"\r\n]*)', re.I | re.M)


def _walk(node):
    items = node.items() if isinstance(node, dict) else enumerate(node) if isinstance(node, list) else []
    for k, v in items:
        if isinstance(v, (dict, list)):
            yield from _walk(v)
        elif isinstance(node, dict):
            yield node, k


def read_value(path, key):
    text, _ = _load(path)
    if str(path).lower().endswith(".json"):
        for node, k in _walk(json.loads(text)):
            if k.lower() == key.lower():
                return node[k] if isinstance(node[k], str) else json.dumps(node[k])
        return None
    m = _pattern(key).search(text)
    return m.group(2).strip() if m else None


def read_settings(path):
    """{label: (actual key, value)} for every common setting present."""
    found = {}
    for label, names in KEYS.items():
        for name in names:
            value = read_value(path, name)
            if value is not None:
                found[label] = (name, value)
                break
    return found


def write_values(path, changes):
    """Write {key: string}. Returns keys not found. Keeps a .bak of the previous file."""
    text, enc = _load(path)
    missing = []
    if str(path).lower().endswith(".json"):
        data = json.loads(text)
        for key, value in changes.items():
            hits = [(n, k) for n, k in _walk(data) if k.lower() == key.lower()]
            for node, k in hits:
                new = value
                if not isinstance(node[k], str):
                    try:
                        new = json.loads(value.lower() if value.lower() in ("true", "false") else value)
                    except ValueError:
                        pass
                node[k] = new
            if not hits:
                missing.append(key)
        output = json.dumps(data, indent=2, ensure_ascii=False)
    else:
        output = text
        for key, value in changes.items():
            output, count = _pattern(key).subn(lambda m: m.group(1) + value, output)
            if not count:
                missing.append(key)
    if output != text:
        shutil.copy2(path, str(path) + ".bak")
        with open(path, "w", encoding=enc, newline="") as f:
            f.write(output)
    return missing
