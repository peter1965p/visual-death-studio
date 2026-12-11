"""Windows-Host für WPF unter Linux: Umgebung, Prefix-Einrichtung (ohne echtes Wine), Start-Befehl in der Projekterkennung, Aufräumen."""
import sys
from pathlib import Path

import pytest

from vds import winhost
from vds.projects.detect import analyze
from vds.projects import templates

WPF_CSPROJ = '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><OutputType>WinExe</OutputType><TargetFramework>net8.0-windows</TargetFramework><UseWPF>true</UseWPF></PropertyGroup></Project>'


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


def test_link_fonts_is_idempotent(tmp_path, monkeypatch):
    fonts = tmp_path / "fonts"
    fonts.mkdir()
    for n in ("DejaVuSans.ttf", "LiberationSans-Regular.ttf", "Other.ttf"):
        (fonts / n).write_bytes(b"x")
    monkeypatch.setattr(winhost, "FONT_DIRS", (str(fonts),))
    assert winhost.link_fonts() == 2
    assert winhost.link_fonts() == 0
    target = winhost.PREFIX / "drive_c" / "windows" / "Fonts"
    assert sorted(p.name for p in target.iterdir()) == ["DejaVuSans.ttf", "LiberationSans-Regular.ttf"]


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
