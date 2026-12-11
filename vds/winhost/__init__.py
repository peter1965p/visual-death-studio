"""Windows-Host für WPF unter Linux: führt WPF-Projekte über Wine aus – schlank und nur bei Bedarf.

Nichts läuft im Leerlauf. Erst wenn ein WPF-Projekt gestartet wird (F5), legt das Modul (einmalig) einen eigenen Wine-Prefix an,
veröffentlicht die App selbstständig (win-x64, mit eingebauter .NET-Runtime – im Prefix muss nichts installiert werden), startet sie
und beendet den Wine-Server wieder, sobald die App geschlossen ist. Der Prefix liegt unter ~/.cache/vds/winhost und berührt ein
vorhandenes ~/.wine nicht."""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from . import fonts

ROOT = Path(os.environ.get("VDS_WINHOST_DIR") or Path.home() / ".cache" / "vds" / "winhost")
PREFIX = ROOT / "prefix"
APPS = ROOT / "apps"

INSTALL_HINTS = {
    "pacman": "sudo pacman -S --needed wine wine-mono dotnet-sdk-8.0 dotnet-runtime-8.0 dotnet-targeting-pack-8.0",
    "apt": "sudo apt install wine64 dotnet-sdk-8.0",
    "dnf": "sudo dnf install wine dotnet-sdk-8.0",
    "zypper": "sudo zypper install wine dotnet-sdk-8.0",
}


def say(msg: str):
    """Meldung sofort ausgeben (nicht gepuffert) und in host.log mitschreiben."""
    print(msg, flush=True)
    try:
        ROOT.mkdir(parents=True, exist_ok=True)
        with (ROOT / "host.log").open("a", encoding="utf-8") as f:
            f.write(msg + "\n")
    except OSError:
        pass


def wine_version() -> str:
    try:
        return subprocess.run(["wine", "--version"], capture_output=True, text=True, timeout=20).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def env() -> dict:
    """Umgebung für alle Wine-Aufrufe: eigener Prefix, 64 Bit, keine Menüeinträge, kein Mono/Gecko-Dialog."""
    e = dict(os.environ)
    e.update(WINEPREFIX=str(PREFIX), WINEARCH="win64", WINEDEBUG="-all", WINEDLLOVERRIDES="mshtml=;winemenubuilder.exe=d",
             DOTNET_CLI_TELEMETRY_OPTOUT="1", MSBuildEnableWorkloadResolver="false")
    return e


def package_manager() -> str:
    return next((m for m in INSTALL_HINTS if shutil.which(m)), "")


def install_hint() -> str:
    return INSTALL_HINTS.get(package_manager(), "wine und das .NET-8-SDK über den Paketmanager installieren")


def prefix_ready() -> bool:
    return (PREFIX / "system.reg").is_file() and (PREFIX / "drive_c" / "windows").is_dir()


def missing() -> list:
    """Was fehlt, damit WPF-Projekte unter Linux laufen (leer = alles da)."""
    out = []
    if not shutil.which("wine"):
        out.append("wine")
    if not shutil.which("dotnet"):
        out.append("dotnet (SDK 8 oder neuer)")
    return out


def status() -> dict:
    return {"wine": shutil.which("wine") or "", "dotnet": shutil.which("dotnet") or "", "prefix": str(PREFIX), "prefix_bereit": prefix_ready(),
            "laeuft": bool(processes()), "speicher_mb": memory_mb(), "fehlt": missing()}


STAMP = ".vds-winhost"
FONT_KEY = r"HKEY_LOCAL_MACHINE\Software\Microsoft\Windows NT\CurrentVersion\Fonts"


def fonts_dir() -> Path:
    return PREFIX / "drive_c" / "windows" / "Fonts"


def register_fonts(log=say) -> bool:
    """Trägt die Schriften aus C:\\Windows\\Fonts in die Registry des Prefix ein (einmalig, per .reg-Datei).
    Nur so sieht WPF sie – es liest die Windows-Schriftenliste aus der Registry, nicht den Ordner."""
    files = sorted(p for p in fonts_dir().glob("*.ttf") if not p.is_symlink())
    marker = fonts_dir() / ".registriert"
    digest = "\n".join(p.name for p in files)
    if not files or (marker.is_file() and marker.read_text() == digest):
        return True
    lines = ["Windows Registry Editor Version 5.00", "", f"[{FONT_KEY}]"]
    for p in files:
        family, _, style = p.stem.partition("-")
        label = {"Regular": "", "Bold": " Bold", "Italic": " Italic", "BoldItalic": " Bold Italic"}.get(style, f" {style}")
        shown = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", family) if " " not in family else family
        lines.append(f'"{shown}{label} (TrueType)"="C:\\\\windows\\\\Fonts\\\\{p.name}"')
    reg = ROOT / "fonts.reg"
    reg.write_text("\n".join(lines) + "\n", encoding="utf-8")
    r = subprocess.run(["wine", "regedit", "/S", str(reg)], env=env(), capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        log("Schriften ließen sich nicht in die Registry eintragen:\n" + (r.stderr or r.stdout)[-400:])
        return False
    marker.write_text(digest)
    return True


def link_fonts() -> int:
    """WPF bricht unter Wine hart ab, sobald ein Text eine nicht vorhandene Schriftfamilie verlangt (z. B. Verdana in der Wochentagszeile
    des Kalenders). Legt die üblichen Windows-Familiennamen (Arial, Segoe UI, Verdana, Calibri, Consolas …) als umbenannte Kopien vorhandener
    Linux-Schriften an. Rückgabe: Anzahl neuer Dateien."""
    return fonts.install_aliases(fonts_dir())


def setup(log=say) -> bool:
    """Legt den Prefix an und richtet ihn ein (idempotent, repariert Halbfertiges, zieht nach einem Wine-Wechsel nach)."""
    miss = missing()
    if miss:
        log(f"Es fehlt: {', '.join(miss)}. Installieren mit:  {install_hint()}")
        return False
    version = wine_version()
    stamp = PREFIX / STAMP
    if PREFIX.exists() and not prefix_ready():
        log("Der Wine-Prefix ist unvollständig und wird neu angelegt …")
        stop()
        shutil.rmtree(PREFIX, ignore_errors=True)
    fresh = not prefix_ready()
    if fresh or (stamp.is_file() and stamp.read_text().strip() != version):
        log(f"Wine-Prefix wird {'angelegt' if fresh else 'auf ' + version + ' aktualisiert'}: {PREFIX} (einmalig, etwa 20 Sekunden) …")
        PREFIX.mkdir(parents=True, exist_ok=True)
        try:
            r = subprocess.run(["wineboot", "-u"], env=env(), capture_output=True, text=True, timeout=300)
        except subprocess.TimeoutExpired:
            stop()
            log("wineboot hat nach 5 Minuten nicht geantwortet (Abbruch). Mit „python -m vds.winhost reset“ lässt sich der Prefix neu anlegen.")
            return False
        if not prefix_ready():
            log("Der Wine-Prefix konnte nicht angelegt werden:\n" + (r.stderr or r.stdout)[-600:])
            return False
    stamp.write_text(version + "\n")
    n = link_fonts()
    if n:
        log(f"{n} Windows-Schriftnamen im Prefix angelegt.")
    if not register_fonts(log):
        return False
    stop()
    return True


def reset(log=say) -> bool:
    """Prefix löschen und neu anlegen (wenn etwas im Prefix kaputt ist). Veröffentlichte Apps bleiben erhalten."""
    stop()
    shutil.rmtree(PREFIX, ignore_errors=True)
    log("Wine-Prefix gelöscht.")
    return setup(log)


def project_file(path) -> Path | None:
    """Die .csproj zu einem Ordner oder einer Projektdatei (nur wenn es ein Windows-Desktop-Projekt ist)."""
    p = Path(path)
    cands = [p] if p.is_file() else sorted(p.glob("*.csproj")) + sorted(p.glob("*/*.csproj"))
    return next((c for c in cands if c.suffix == ".csproj"), None)


def is_wpf(csproj: Path) -> bool:
    try:
        return "<UseWPF>true</UseWPF>" in csproj.read_text(encoding="utf-8", errors="replace").replace(" ", "")
    except OSError:
        return False


def publish(csproj: Path, log=say) -> Path:
    """dotnet publish (win-x64, selbstständig). Der Ordner bleibt je Projekt erhalten, damit folgende Starts schnell sind."""
    out = APPS / re.sub(r"\W", "_", csproj.parent.resolve().as_posix())
    log(f"Veröffentliche {csproj.name} (win-x64) …")
    try:
        r = subprocess.run(["dotnet", "publish", str(csproj), "-c", "Release", "-r", "win-x64", "--self-contained", "true", "-nologo", "-v", "q", "-o", str(out)],
                           env=env(), capture_output=True, text=True, timeout=900)
    except subprocess.TimeoutExpired:
        raise RuntimeError("dotnet publish hat nach 15 Minuten nicht geantwortet (Netzwerk für das erste Laden der Runtime-Pakete?).")
    if r.returncode != 0:
        raise RuntimeError("dotnet publish ist fehlgeschlagen:\n" + (r.stdout + r.stderr)[-3000:])
    return out


def exe_of(out: Path, csproj: Path) -> Path:
    m = re.search(r"<AssemblyName>\s*([^<\s]+)\s*</AssemblyName>", csproj.read_text(encoding="utf-8", errors="replace"))
    exe = out / f"{m.group(1) if m else csproj.stem}.exe"
    if not exe.is_file():
        raise RuntimeError(f"Die veröffentlichte Anwendung {exe.name} wurde nicht gefunden.")
    return exe


def processes() -> list:
    """PIDs aller Prozesse, die zu unserem Prefix gehören (Wine-Server und gestartete Apps)."""
    mine = f"WINEPREFIX={PREFIX}".encode()
    out = []
    for d in Path("/proc").iterdir():
        if d.name.isdigit():
            try:
                if mine in (d / "environ").read_bytes().split(b"\0"):
                    out.append(int(d.name))
            except OSError:
                continue
    return out


def memory_mb() -> int:
    total = 0
    for pid in processes():
        try:
            for line in (Path("/proc") / str(pid) / "status").read_text().splitlines():
                if line.startswith("VmRSS:"):
                    total += int(line.split()[1])
        except (OSError, ValueError):
            continue
    return total // 1024


def stop():
    """Beendet nur den Wine-Server dieses Prefix (und damit alle Apps darin) und gibt den Arbeitsspeicher frei."""
    if shutil.which("wineserver") and PREFIX.is_dir():
        subprocess.run(["wineserver", "-k"], env=env(), capture_output=True)


def run(path, log=say) -> int:
    """Startet ein WPF-Projekt: Prefix bei Bedarf einrichten, veröffentlichen, unter Wine laufen lassen, danach aufräumen. Rückgabe: Exitcode der App."""
    proj = project_file(path)
    if not proj:
        log("Keine .csproj gefunden.")
        return 2
    if not is_wpf(proj):
        log(f"{proj.name} ist kein WPF-Projekt.")
        return 2
    try:
        if not setup(log):
            return 3
        try:
            exe = exe_of(publish(proj, log), proj)
        except RuntimeError as e:
            log(str(e))
            return 4
        log(f"Starte {exe.name} unter Wine …")
        return subprocess.run(["wine", str(exe)], env=env(), cwd=str(proj.parent)).returncode
    except KeyboardInterrupt:
        log("Abgebrochen.")
        return 130
    finally:
        stop()
        log("Windows-Host beendet, Arbeitsspeicher freigegeben.")


def run_command(csproj: Path) -> str:
    """Start-Befehl für F5 (Aufgaben-Erkennung): läuft aus jedem Ordner, das Modul wird nur dann geladen."""
    script = Path(__file__).resolve().with_name("__main__.py")
    return f'"{sys.executable}" "{script}" run "{csproj}"'
