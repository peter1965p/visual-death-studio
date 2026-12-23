"""Name und Icon der Anwendung an einer Stelle."""
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

APP_NAME = "Visual Death Studio"
SETTINGS_ORG = SETTINGS_APP = "VisualDeathStudio"
DESKTOP_ID = "visual-death-studio"
ICON_SVG = Path(__file__).parent / "assets" / "icon.svg"
ICON_SVG_KLEIN = Path(__file__).parent / "assets" / "icon-klein.svg"   # vereinfachte Fassung für kleine Größen (ab 48 px abwärts)
KLEIN_BIS = 48


def app_icon() -> QIcon:
    """Icon in mehreren Größen aus dem SVG gerendert (scharf auf Titelleiste, Taskleiste und Dock)."""
    icon = QIcon()
    for size in (16, 22, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(render_icon(size))
    return icon


def render_icon(size: int) -> QPixmap:
    """Symbol in einer Größe rendern; bis 48 px die vereinfachte Fassung, darüber die volle."""
    renderer = QSvgRenderer(str(ICON_SVG_KLEIN if size <= KLEIN_BIS else ICON_SVG))
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    renderer.render(p, QRectF(0, 0, size, size))
    p.end()
    return pm


def _data_home() -> Path:
    import os
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")


def desktop_entry_path() -> Path:
    return _data_home() / "applications" / f"{DESKTOP_ID}.desktop"


def desktop_entry_exists() -> bool:
    """Ohne passende .desktop-Datei lehnt das Desktop-Portal die Anmeldung der App-ID ab (Warnung beim Start)."""
    return desktop_entry_path().exists() or Path(f"/usr/share/applications/{DESKTOP_ID}.desktop").exists()


def _quote(arg: str) -> str:
    """Argument für die Exec-Zeile einer .desktop-Datei (Leerzeichen und Sonderzeichen in Anführungszeichen)."""
    if not any(ch in arg for ch in ' \t"\'\\><~|&;$*?#()`'):
        return arg
    return '"' + arg.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$").replace("`", "\\`") + '"'


def install_desktop_entry() -> Path:
    """Legt Starter und Icon im Benutzerverzeichnis an (~/.local/share), damit die App im Anwendungsmenü erscheint."""
    import shutil
    import sys

    from PySide6.QtGui import QGuiApplication
    _app = QGuiApplication.instance() or QGuiApplication([])   # QPixmap braucht eine Anwendung (--install-desktop läuft vor dem Start der Oberfläche)
    root = Path(__file__).resolve().parent.parent
    icon_dir = _data_home() / "icons" / "hicolor" / "scalable" / "apps"
    icon_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ICON_SVG, icon_dir / f"{DESKTOP_ID}.svg")
    for size in (16, 22, 24, 32, 48, 64):                 # kleine Größen als PNG der vereinfachten Fassung (sonst skaliert KDE das feine SVG)
        pfad = _data_home() / "icons" / "hicolor" / f"{size}x{size}" / "apps"
        pfad.mkdir(parents=True, exist_ok=True)
        render_icon(size).save(str(pfad / f"{DESKTOP_ID}.png"), "PNG")
    entry = desktop_entry_path()
    entry.parent.mkdir(parents=True, exist_ok=True)
    entry.write_text(
        "[Desktop Entry]\nType=Application\n"
        f"Name={APP_NAME}\nComment=IDE mit Formular-Designer, Paket-Manager und Claude-Anbindung\n"
        f"Exec={_quote(sys.executable)} {_quote(str(root / 'run.py'))}\nPath={root}\nIcon={DESKTOP_ID}\n"
        f"Terminal=false\nCategories=Development;IDE;\nStartupWMClass={DESKTOP_ID}\n", encoding="utf-8")
    return entry
