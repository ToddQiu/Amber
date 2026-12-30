"""ReportLab markup for local font fallback and source links."""
from html import escape

from .evidence_scope import public_link


def _font_markup(value, fonts, unsupported):
    value = "暂无" if value is None or value == "" else str(value)
    face = fonts[0][0]
    parts, current, buffer = [], face, []
    for char in value.replace("\r\n", "\n").replace("\r", "\n"):
        if char == "\n":
            name = current
        else:
            name = next((name for name, cmap in fonts if ord(char) in cmap), None)
            if name is None:
                if char.isspace():
                    char, name = " ", face
                else:
                    unsupported.add(ord(char))
                    char, name = f"[U+{ord(char):04X}]", face
        if name != current:
            parts.append(f'<font name="{current}">{escape("".join(buffer)).replace(chr(10), "<br/>")}</font>')
            buffer, current = [], name
        buffer.append(char)
    parts.append(f'<font name="{current}">{escape("".join(buffer)).replace(chr(10), "<br/>")}</font>')
    return "".join(parts)


def _linked(markup, url):
    safe = public_link(url)
    return f'<link href="{escape(safe, quote=True)}" color="#285bb3">{markup}</link>' if safe else markup
