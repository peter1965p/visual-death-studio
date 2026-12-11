"""Aufruf:  python -m vds.winhost setup | status | run <Ordner oder .csproj> | stop | reset"""
import json
import sys
from pathlib import Path

if __package__ in (None, ""):                         # direkt als Datei gestartet (Start-Befehl in der IDE)
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from vds.winhost import reset, run, setup, status, stop
else:
    from . import reset, run, setup, status, stop


def main(argv: list) -> int:
    cmd = argv[0] if argv else "status"
    if cmd == "setup":
        return 0 if setup() else 1
    if cmd == "status":
        print(json.dumps(status(), indent=2, ensure_ascii=False))
        return 0
    if cmd == "run" and len(argv) > 1:
        return run(argv[1])
    if cmd == "reset":
        return 0 if reset() else 1
    if cmd == "stop":
        stop()
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
