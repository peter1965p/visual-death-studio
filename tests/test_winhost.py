"""Windows-Host für WPF unter Linux: Umgebung, Prefix-Einrichtung (ohne echtes Wine), Start-Befehl in der Projekterkennung, Aufräumen."""
import sys
from pathlib import Path

import pytest

from vds import winhost
from vds.projects.detect import analyze
from vds.projects import templates

WPF_CSPROJ = '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><OutputType>WinExe</OutputType><TargetFramework>net8.0-windows</TargetFramework><UseWPF>true</UseWPF></PropertyGroup></Project>'


def make_ttf(family: str) -> bytes:
    """Kleinste gültige Verzeichnisstruktur einer TrueType-Datei: eine name-Tabelle und eine Dummy-Tabelle."""
    import struct
    from vds.winhost import fonts
    name = fonts._build_name({0: "Copyright", 1: family, 2: "Regular", 4: family, 6: family.replace(" ", ""), 16: family})
    dummy = b"GLYF-DUMMY"
    head = struct.pack(">4sHHHH", b"\0\1\0\0", 2, 32, 1, 0)
    off_name = 12 + 32
    off_dummy = off_name + len(name) + (-len(name) % 4)
    d = head + struct.pack(">4sIII", b"glyf", 0, off_dummy, len(dummy)) + struct.pack(">4sIII", b"name", 0, off_name, len(name))
    return d + name + b"\0" * (-len(name) % 4) + dummy


@pytest.fixture(autouse=True)
def isolated_prefix(tmp_path, monkeypatch):
    root = tmp_path / "winhost"
    monkeypatch.setattr(winhost, "ROOT", root)
    monkeypatch.setattr(winhost, "PREFIX", root / "prefix")
    monkeypatch.setattr(winhost, "APPS", root / "apps")
    return root


def test_env_uses_own_prefix_and_suppresses_dialogs():
    e = winhost.env()
    assert e["WINEPREFIX"] == str(winhost.PREFIX) and e["WINEARCH"] == "win64" and e["WINEDEBUG"] == "-all"
    assert "mshtml=" in e["WINEDLLOVERRIDES"] and "winemenubuilder.exe=d" in e["WINEDLLOVERRIDES"]
    assert str(Path.home() / ".wine") not in e["WINEPREFIX"]                      # ein vorhandenes ~/.wine bleibt unberührt


def test_nothing_runs_when_idle(isolated_prefix):
    st = winhost.status()
    assert st["laeuft"] is False and st["speicher_mb"] == 0 and st["prefix_bereit"] is False


def test_setup_reports_missing_tools_with_install_hint(monkeypatch):
    monkeypatch.setattr(winhost.shutil, "which", lambda n: None)
    log = []
    assert winhost.setup(log.append) is False
    assert "wine" in log[0] and "dotnet" in log[0] and "Installieren" in log[0]
    assert winhost.missing() == ["wine", "dotnet (SDK 8 oder neuer)"]


def test_font_aliases_are_created_once_and_registered(tmp_path, monkeypatch):
    src = tmp_path / "fonts"
    src.mkdir()
    for n in ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans-Oblique.ttf", "DejaVuSans-BoldOblique.ttf"):
        (src / n).write_bytes(make_ttf("DejaVu Sans"))
    monkeypatch.setattr(winhost.fonts, "DIRS", (str(src),))
    made = winhost.link_fonts()
    assert made > 0 and (winhost.fonts_dir() / "Verdana-Regular.ttf").is_file() and (winhost.fonts_dir() / "SegoeUI-BoldItalic.ttf").is_file()
    assert winhost.link_fonts() == 0                                              # zweiter Lauf legt nichts neu an
    calls = []
    monkeypatch.setattr(winhost.subprocess, "run", lambda cmd, **kw: calls.append(cmd) or type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})())
    assert winhost.register_fonts() and calls and calls[0][:3] == ["wine", "regedit", "/S"]
    reg = (winhost.ROOT / "fonts.reg").read_text()
    assert '"Verdana (TrueType)"="C:\\\\windows\\\\Fonts\\\\Verdana-Regular.ttf"' in reg and '"Segoe UI Bold Italic (TrueType)"' in reg
    calls.clear()
    assert winhost.register_fonts() and not calls                                 # unverändert: nichts erneut eintragen


def test_rename_rewrites_family_and_style_names(tmp_path):
    from vds.winhost import fonts
    src, dst = tmp_path / "a.ttf", tmp_path / "b.ttf"
    src.write_bytes(make_ttf("Original Sans"))
    fonts.rename(src, dst, "Verdana", "Bold Italic")
    data = dst.read_bytes()
    import struct
    n = struct.unpack(">H", data[4:6])[0]
    tables = {data[12 + 16 * i: 16 + 16 * i]: struct.unpack(">II", data[20 + 16 * i: 28 + 16 * i]) for i in range(n)}
    off, ln = tables[b"name"]
    names = fonts._name_strings(data[off: off + ln])
    assert names[1] == "Verdana" and names[2] == "Bold Italic" and names[4] == "Verdana Bold Italic" and names[6] == "Verdana-BoldItalic" and 16 not in names
    assert b"GLYF-DUMMY" in data                                                   # übrige Tabellen bleiben unverändert erhalten
    with pytest.raises(ValueError):
        (tmp_path / "x.ttf").write_bytes(b"kein Font")
        fonts.rename(tmp_path / "x.ttf", tmp_path / "y.ttf", "A", "Regular")


def test_run_rejects_non_wpf_and_missing_projects(tmp_path):
    log = []
    assert winhost.run(tmp_path, log.append) == 2 and "Keine .csproj" in log[0]
    (tmp_path / "Console.csproj").write_text('<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><OutputType>Exe</OutputType></PropertyGroup></Project>')
    log.clear()
    assert winhost.run(tmp_path, log.append) == 2 and "kein WPF-Projekt" in log[0]


def test_wpf_project_gets_windows_host_start_target_on_linux(tmp_path):
    (tmp_path / "App.csproj").write_text(WPF_CSPROJ)
    info = analyze(tmp_path)
    run = [t for t in info.targets if "Windows-Host" in t.name]
    assert len(run) == 1 and " run " in run[0].cmd and "dotnet run" not in " ".join(t.cmd for t in info.targets if t.kind == "run")
    assert str((tmp_path / "App.csproj").resolve()) in run[0].cmd and sys.executable in run[0].cmd and run[0].primary


def test_wpf_template_is_detected_as_wpf(tmp_path):
    root, _, _ = templates.create_project(templates.BY_ID["cs-wpf"], "MeineApp", tmp_path, {"git": False, "readme": False})
    assert winhost.is_wpf(winhost.project_file(root))
    assert any("Windows-Host" in t.name for t in analyze(root).targets)


def test_incomplete_prefix_is_rebuilt_and_version_stamp_written(monkeypatch):
    calls = []
    monkeypatch.setattr(winhost, "missing", lambda: [])
    monkeypatch.setattr(winhost, "wine_version", lambda: "wine-99")
    monkeypatch.setattr(winhost, "stop", lambda: calls.append("stop"))
    monkeypatch.setattr(winhost, "link_fonts", lambda: 0)

    def fake_wineboot(cmd, **kw):
        assert cmd == ["wineboot", "-u"]
        (winhost.PREFIX / "drive_c" / "windows").mkdir(parents=True, exist_ok=True)
        (winhost.PREFIX / "system.reg").write_text("x")
        calls.append("wineboot")
        return type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()
    monkeypatch.setattr(winhost.subprocess, "run", fake_wineboot)
    winhost.PREFIX.mkdir(parents=True)
    (winhost.PREFIX / "kaputt.txt").write_text("halb fertig")                       # Prefix ohne system.reg = unvollständig
    log = []
    assert winhost.setup(log.append) is True
    assert not (winhost.PREFIX / "kaputt.txt").exists() and "wineboot" in calls and (winhost.PREFIX / winhost.STAMP).read_text().strip() == "wine-99"
    assert any("unvollständig" in m for m in log)
    calls.clear()
    assert winhost.setup(log.append) is True and "wineboot" not in calls            # zweiter Aufruf ändert nichts
    monkeypatch.setattr(winhost, "wine_version", lambda: "wine-100")
    assert winhost.setup(log.append) is True and "wineboot" in calls                # neue Wine-Version: Prefix wird aktualisiert


def test_run_handles_ctrl_c_and_always_stops_the_server(tmp_path, monkeypatch):
    (tmp_path / "App.csproj").write_text(WPF_CSPROJ)
    stopped = []
    monkeypatch.setattr(winhost, "setup", lambda log: (_ for _ in ()).throw(KeyboardInterrupt()))
    monkeypatch.setattr(winhost, "stop", lambda: stopped.append(1))
    log = []
    assert winhost.run(tmp_path, log.append) == 130
    assert stopped and "Abgebrochen." in log and "Arbeitsspeicher freigegeben" in log[-1]
