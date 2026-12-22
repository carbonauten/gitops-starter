"""LibreOffice in elphen: online status (Collabora) + official desktop downloads + blank ODF docs."""

from __future__ import annotations

import io
import zipfile
from datetime import datetime, timezone
from typing import Any, Literal
from xml.sax.saxutils import escape

from .config import Settings, get_settings
from .wopi_service import collabora_configured

DocKind = Literal["writer", "calc", "impress"]

# Pinned stable release; bump via LIBREOFFICE_DOWNLOAD_VERSION when Document Foundation ships newer.
DEFAULT_LO_VERSION = "26.8.3"
MIRROR = "https://download.documentfoundation.org/libreoffice/stable"


def libreoffice_version(settings: Settings | None = None) -> str:
    settings = settings or get_settings()
    return (settings.libreoffice_download_version or DEFAULT_LO_VERSION).strip() or DEFAULT_LO_VERSION


def desktop_downloads(settings: Settings | None = None) -> list[dict[str, str]]:
    """Official Document Foundation installers for Windows / macOS / Linux."""
    version = libreoffice_version(settings)
    base = f"{MIRROR}/{version}"
    return [
        {
            "id": "windows-x64",
            "platform": "Windows",
            "arch": "x86_64",
            "label": "Windows (64-bit, MSI)",
            "filename": f"LibreOffice_{version}_Win_x86-64.msi",
            "url": f"{base}/win/x86_64/LibreOffice_{version}_Win_x86-64.msi",
            "kind": "installer",
        },
        {
            "id": "macos-apple-silicon",
            "platform": "macOS",
            "arch": "aarch64",
            "label": "macOS (Apple Silicon)",
            "filename": f"LibreOffice_{version}_MacOS_aarch64.dmg",
            "url": f"{base}/mac/aarch64/LibreOffice_{version}_MacOS_aarch64.dmg",
            "kind": "installer",
        },
        {
            "id": "macos-intel",
            "platform": "macOS",
            "arch": "x86_64",
            "label": "macOS (Intel)",
            "filename": f"LibreOffice_{version}_MacOS_x86-64.dmg",
            "url": f"{base}/mac/x86_64/LibreOffice_{version}_MacOS_x86-64.dmg",
            "kind": "installer",
        },
        {
            "id": "linux-deb-x64",
            "platform": "Linux",
            "arch": "x86_64",
            "label": "Linux (deb, 64-bit)",
            "filename": f"LibreOffice_{version}_Linux_x86-64_deb.tar.gz",
            "url": f"{base}/deb/x86_64/LibreOffice_{version}_Linux_x86-64_deb.tar.gz",
            "kind": "installer",
        },
        {
            "id": "linux-rpm-x64",
            "platform": "Linux",
            "arch": "x86_64",
            "label": "Linux (rpm, 64-bit)",
            "filename": f"LibreOffice_{version}_Linux_x86-64_rpm.tar.gz",
            "url": f"{base}/rpm/x86_64/LibreOffice_{version}_Linux_x86-64_rpm.tar.gz",
            "kind": "installer",
        },
        {
            "id": "portal",
            "platform": "All",
            "arch": "",
            "label": "Alle Versionen (Document Foundation)",
            "filename": "",
            "url": "https://www.libreoffice.org/download/download-libreoffice/",
            "kind": "portal",
        },
    ]


def libreoffice_status(settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    online = collabora_configured(settings)
    return {
        "online_editing_available": online,
        "collabora_configured": online,
        "engine": "collabora" if online else None,
        "download_version": libreoffice_version(settings),
        "downloads": desktop_downloads(settings),
        "apps": [
            {"id": "writer", "name": "Writer", "extension": ".odt", "mime": "application/vnd.oasis.opendocument.text"},
            {"id": "calc", "name": "Calc", "extension": ".ods", "mime": "application/vnd.oasis.opendocument.spreadsheet"},
            {
                "id": "impress",
                "name": "Impress",
                "extension": ".odp",
                "mime": "application/vnd.oasis.opendocument.presentation",
            },
        ],
        "templates": {kind: list(templates.keys()) for kind, templates in TEMPLATES.items()},
    }


# Starter content per (kind, template id). "blank" (None) keeps the previous
# minimal-empty-document behaviour. "{title}" in a string is replaced with the
# document's own title at creation time.
TEMPLATES: dict[DocKind, dict[str, Any]] = {
    "writer": {
        "blank": None,
        "letter": [
            ("h", "{title}"),
            ("p", "Datum: "),
            ("p", ""),
            ("p", "Sehr geehrte Damen und Herren,"),
            ("p", ""),
            ("p", ""),
            ("p", ""),
            ("p", "Mit freundlichen Grüßen"),
        ],
        "meeting_notes": [
            ("h", "{title}"),
            ("h", "Teilnehmer"),
            ("p", ""),
            ("h", "Agenda"),
            ("p", ""),
            ("h", "Notizen"),
            ("p", ""),
            ("h", "Nächste Schritte"),
            ("p", ""),
        ],
    },
    "calc": {
        "blank": None,
        "budget": [
            ["Position", "Betrag", "Datum"],
            ["", "", ""],
            ["", "", ""],
            ["", "", ""],
        ],
        "project_tracker": [
            ["Aufgabe", "Verantwortlich", "Status", "Frist"],
            ["", "", "", ""],
            ["", "", "", ""],
            ["", "", "", ""],
        ],
    },
    "impress": {
        "blank": None,
        "pitch": [
            {"title": "{title}", "bullets": ["Untertitel / Autor"]},
            {"title": "Agenda", "bullets": ["Problem", "Lösung", "Markt", "Nächste Schritte"]},
        ],
        "status_update": [
            {"title": "{title}", "bullets": []},
            {"title": "Status", "bullets": ["Erledigt", "In Arbeit", "Blockiert"]},
        ],
    },
}


def _odf_package(mimetype: str, files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        # First entry must be uncompressed "mimetype" per ODF spec.
        zf.writestr("mimetype", mimetype, compress_type=zipfile.ZIP_STORED)
        for name, content in files.items():
            zf.writestr(name, content, compress_type=zipfile.ZIP_DEFLATED)
    return buffer.getvalue()


def _manifest(entries: list[tuple[str, str]]) -> str:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.3">',
    ]
    for path, media in entries:
        lines.append(f' <manifest:file-entry manifest:full-path="{escape(path)}" manifest:media-type="{escape(media)}"/>')
    lines.append("</manifest:manifest>")
    return "\n".join(lines)


def _meta(title: str) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    safe = escape(title or "Untitled")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-meta xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:meta="urn:oasis:names:tc:opendocument:xmlns:meta:1.0"
 xmlns:dc="http://purl.org/dc/elements/1.1/" office:version="1.3">
 <office:meta>
  <dc:title>{safe}</dc:title>
  <meta:generator>elphen</meta:generator>
  <meta:creation-date>{now}</meta:creation-date>
 </office:meta>
</office:document-meta>
"""


def _render(text: str, *, title: str) -> str:
    return text.format(title=title) if "{title}" in text else text


def _writer_body(spec: list[tuple[str, str]] | None, *, title: str) -> str:
    if not spec:
        return "<text:p/>"
    parts = []
    for style, text in spec:
        safe = escape(_render(text, title=title))
        if style == "h":
            parts.append(f'<text:h text:style-name="Heading1" text:outline-level="1">{safe}</text:h>')
        else:
            parts.append(f"<text:p>{safe}</text:p>" if safe else "<text:p/>")
    return "".join(parts)


def _calc_body(spec: list[list[str]] | None) -> str:
    if not spec:
        return "<table:table-column/><table:table-row><table:table-cell><text:p/></table:table-cell></table:table-row>"
    columns = f'<table:table-column table:number-columns-repeated="{len(spec[0])}"/>'
    rows = []
    for row_index, row in enumerate(spec):
        cells = []
        for cell in row:
            style_attr = ' text:style-name="Heading1"' if row_index == 0 else ""
            cells.append(f'<table:table-cell office:value-type="string"><text:p{style_attr}>{escape(cell)}</text:p></table:table-cell>')
        rows.append(f"<table:table-row>{''.join(cells)}</table:table-row>")
    return columns + "".join(rows)


def _impress_body(spec: list[dict[str, Any]] | None, *, title: str) -> str:
    if not spec:
        return (
            '<draw:page draw:name="page1">'
            '<draw:frame svg:width="16cm" svg:height="2cm" svg:x="2cm" svg:y="1cm">'
            "<draw:text-box><text:p/></draw:text-box></draw:frame></draw:page>"
        )
    pages = []
    for index, slide in enumerate(spec, start=1):
        safe_title = escape(_render(slide.get("title", ""), title=title))
        bullets = "".join(f"<text:p>{escape(b)}</text:p>" for b in slide.get("bullets", [])) or "<text:p/>"
        pages.append(
            f'<draw:page draw:name="page{index}">'
            f'<draw:frame svg:width="22cm" svg:height="3cm" svg:x="2cm" svg:y="1cm">'
            f'<draw:text-box><text:p text:style-name="Heading1">{safe_title}</text:p></draw:text-box></draw:frame>'
            f'<draw:frame svg:width="22cm" svg:height="10cm" svg:x="2cm" svg:y="4.5cm">'
            f"<draw:text-box>{bullets}</draw:text-box></draw:frame></draw:page>"
        )
    return "".join(pages)


def _styles_xml() -> str:
    # Minimal bold/larger-font "Heading1" paragraph style, shared by every
    # kind, so template headings/titles read as distinct from body text even
    # though this isn't a full ODF style sheet.
    return """<?xml version="1.0" encoding="UTF-8"?>
<office:document-styles xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0"
 xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" office:version="1.3">
 <office:styles>
  <style:style style:name="Heading1" style:family="paragraph">
   <style:text-properties fo:font-weight="bold" fo:font-size="16pt"/>
  </style:style>
 </office:styles>
 <office:automatic-styles/><office:master-styles/>
</office:document-styles>
"""


def build_blank_odf(kind: DocKind, *, title: str, template: str = "blank") -> tuple[bytes, str, str]:
    """Return (bytes, filename_ext, content_type) for a new LibreOffice document.

    template picks starter content from TEMPLATES; "blank" (or an unknown id)
    falls back to the original minimal-empty-document behaviour.
    """
    safe_title = (title or "Untitled").strip() or "Untitled"
    spec = TEMPLATES.get(kind, {}).get(template)

    if kind == "writer":
        mimetype = "application/vnd.oasis.opendocument.text"
        ext = ".odt"
        body = _writer_body(spec, title=safe_title)
        content = f"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" office:version="1.3">
 <office:body><office:text>{body}</office:text></office:body>
</office:document-content>
"""
    elif kind == "calc":
        mimetype = "application/vnd.oasis.opendocument.spreadsheet"
        ext = ".ods"
        body = _calc_body(spec)
        content = f"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"
 xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" office:version="1.3">
 <office:body><office:spreadsheet>
  <table:table table:name="Sheet1">
   {body}
  </table:table>
 </office:spreadsheet></office:body>
</office:document-content>
"""
    else:
        mimetype = "application/vnd.oasis.opendocument.presentation"
        ext = ".odp"
        body = _impress_body(spec, title=safe_title)
        content = f"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
 xmlns:presentation="urn:oasis:names:tc:opendocument:xmlns:presentation:1.0"
 xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0"
 xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" office:version="1.3">
 <office:body><office:presentation>
  {body}
 </office:presentation></office:body>
</office:document-content>
"""

    payload = _odf_package(
        mimetype,
        {
            "content.xml": content,
            "styles.xml": _styles_xml(),
            "meta.xml": _meta(safe_title),
            "META-INF/manifest.xml": _manifest(
                [
                    ("/", mimetype),
                    ("content.xml", "text/xml"),
                    ("styles.xml", "text/xml"),
                    ("meta.xml", "text/xml"),
                ]
            ),
        },
    )
    return payload, ext, mimetype
