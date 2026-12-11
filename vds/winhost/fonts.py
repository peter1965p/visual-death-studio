"""Schriften für den Windows-Host. WPF bricht unter Wine hart ab (FailFast), sobald ein Text eine Schriftfamilie verlangt, die es nicht gibt –
etwa Verdana in der Wochentagszeile des Kalenders oder Arial, Segoe UI, Calibri, Consolas. Deshalb legt der Host passend benannte Kopien
vorhandener Linux-Schriften im Prefix an (Liberation Sans als „Arial“, DejaVu Sans als „Verdana“ usw.). Die Kopien liegen nur im Prefix."""
import struct
from pathlib import Path

DIRS = ("/usr/share/fonts/TTF", "/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/dejavu", "/usr/share/fonts/liberation",
        "/usr/share/fonts/truetype/liberation", "/usr/share/fonts/liberation-fonts", "/usr/share/fonts/carlito", "/usr/share/fonts/truetype/crosextra",
        "/usr/share/fonts/noto")
STYLES = ("Regular", "Bold", "Italic", "Bold Italic")


def _liberation(base):
    return {"Regular": f"{base}-Regular.ttf", "Bold": f"{base}-Bold.ttf", "Italic": f"{base}-Italic.ttf", "Bold Italic": f"{base}-BoldItalic.ttf"}


def _dejavu(base, slant):
    return {"Regular": f"{base}.ttf", "Bold": f"{base}-Bold.ttf", "Italic": f"{base}-{slant}.ttf", "Bold Italic": f"{base}-Bold{slant}.ttf"}


SOURCES = {"sans": _liberation("LiberationSans"), "serif": _liberation("LiberationSerif"), "mono": _liberation("LiberationMono"),
           "dejavu": _dejavu("DejaVuSans", "Oblique"), "dejavu-serif": _dejavu("DejaVuSerif", "Italic"),
           "dejavu-mono": _dejavu("DejaVuSansMono", "Oblique"), "carlito": _liberation("Carlito")}
# Windows-Familienname -> Quelle (die erste vorhandene Quelle der Liste gewinnt)
ALIASES = {"Arial": ("sans",), "Microsoft Sans Serif": ("sans",), "Times New Roman": ("serif",), "Courier New": ("mono",),
           "Segoe UI": ("dejavu",), "Segoe UI Symbol": ("dejavu",), "Verdana": ("dejavu",), "Trebuchet MS": ("dejavu",),
           "Calibri": ("carlito", "dejavu"), "Consolas": ("dejavu-mono",), "Lucida Console": ("dejavu-mono",),
           "Georgia": ("dejavu-serif",), "Cambria": ("dejavu-serif",)}


def find(name: str, dirs=None) -> Path | None:
    for d in dirs or DIRS:
        p = Path(d) / name
        if p.is_file():
            return p
    return None


def _checksum(data: bytes) -> int:
    data += b"\0" * (-len(data) % 4)
    return sum(struct.unpack(f">{len(data) // 4}I", data)) & 0xFFFFFFFF


def _name_strings(table: bytes) -> dict:
    """nameID -> Text (Windows-Einträge bevorzugt) aus einer 'name'-Tabelle."""
    _, count, offset = struct.unpack(">HHH", table[:6])
    out = {}
    for i in range(count):
        plat, enc, lang, nid, length, off = struct.unpack(">HHHHHH", table[6 + 12 * i: 18 + 12 * i])
        raw = table[offset + off: offset + off + length]
        if plat == 3:
            out[nid] = raw.decode("utf-16-be", "replace")
        elif nid not in out and plat == 1:
            out[nid] = raw.decode("mac-roman", "replace")
    return out


def _build_name(strings: dict) -> bytes:
    recs, blob = [], b""
    for nid in sorted(strings):
        raw = strings[nid].encode("utf-16-be")
        recs.append(struct.pack(">HHHHHH", 3, 1, 0x409, nid, len(raw), len(blob)))
        blob += raw
    return struct.pack(">HHH", 0, len(recs), 6 + 12 * len(recs)) + b"".join(recs) + blob


def rename(src: Path, dst: Path, family: str, style: str):
    """Kopiert eine TrueType-Datei (.ttf, keine Sammlung) und setzt Familien-, Voll- und PostScript-Namen neu."""
    data = src.read_bytes()
    tag, n = struct.unpack(">4sH", data[:6])
    if tag not in (b"\0\1\0\0", b"true", b"OTTO"):
        raise ValueError(f"{src.name} ist keine einzelne TrueType/OpenType-Datei")
    entries = []
    for i in range(n):
        t, cs, off, ln = struct.unpack(">4sIII", data[12 + 16 * i: 28 + 16 * i])
        entries.append([t, cs, off, ln])
    old = next((e for e in entries if e[0] == b"name"), None)
    if old is None:
        raise ValueError(f"{src.name} hat keine name-Tabelle")
    old_strings = _name_strings(data[old[2]: old[2] + old[3]])
    new_strings = {k: v for k, v in old_strings.items() if k in (0, 13, 14)}
    new_strings.update({1: family, 2: style, 4: f"{family} {style}".replace(" Regular", ""), 6: family.replace(" ", "") + "-" + style.replace(" ", "")})
    name = _build_name(new_strings)
    body = bytearray(data)
    while len(body) % 4:
        body += b"\0"
    old[2], old[3], old[1] = len(body), len(name), _checksum(name)
    body += name
    for i, (t, cs, off, ln) in enumerate(entries):
        body[12 + 16 * i: 28 + 16 * i] = struct.pack(">4sIII", t, cs, off, ln)
    dst.write_bytes(bytes(body))


def install_aliases(target: Path, dirs=None) -> int:
    """Legt die Windows-Familiennamen im Zielordner an (nur fehlende). Rückgabe: Anzahl neu angelegter Dateien."""
    target.mkdir(parents=True, exist_ok=True)
    made = 0
    for family, sources in ALIASES.items():
        for key in sources:
            files = {s: find(SOURCES[key][s], dirs) for s in STYLES}
            if not files["Regular"]:
                continue
            for style, src in files.items():
                out = target / f"{family.replace(' ', '')}-{style.replace(' ', '')}.ttf"
                if src and not out.exists():
                    try:
                        rename(src, out, family, style)
                        made += 1
                    except (OSError, ValueError, struct.error):
                        out.unlink(missing_ok=True)
            break
    return made
