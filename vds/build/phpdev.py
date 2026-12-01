"""PHP beim Entwickeln: geänderte Dateien sofort ausliefern.

Steht in der php.ini des Rechners z. B. opcache.revalidate_freq=180 auch für die Kommandozeile, zeigt der Testserver Änderungen
minutenlang nicht. Für Starts aus der IDE kommt deshalb ein eigener ini-Ordner dazu; die php.ini bleibt unberührt."""
from pathlib import Path

from PySide6.QtCore import QStandardPaths

INI = "opcache.revalidate_freq=0\nopcache.file_update_protection=0\n"
OLD_SCAN = 'PHP_INI_SCAN_DIR=":$PWD/.vds/php"'                    # ersetzt den Ordner der IDE nicht mehr, sondern ergänzt ihn
NEW_SCAN = 'PHP_INI_SCAN_DIR="$PHP_INI_SCAN_DIR:$PWD/.vds/php"'


def ini_dir() -> Path | None:
    d = Path(QStandardPaths.writableLocation(QStandardPaths.AppDataLocation)) / "php-dev"
    try:
        d.mkdir(parents=True, exist_ok=True)
        (d / "99-vds-dev.ini").write_text(INI, encoding="utf-8")
    except OSError:
        return None
    return d


def spring_static(env, cwd: Path):
    """Spring Boot liefert sonst die Kopie unter target/ aus: Änderungen an statischen Seiten erschienen erst nach einem Neubau."""
    src = cwd / "src" / "main" / "resources" / "static"
    key = "SPRING_WEB_RESOURCES_STATIC_LOCATIONS"
    if src.is_dir() and not env.contains(key):
        env.insert(key, f"file:{src}/,classpath:/static/")
        env.insert("SPRING_WEB_RESOURCES_CACHE_PERIOD", "0")


def prepare(env, cmd: list) -> list:
    """Ergänzt die Prozessumgebung und gibt den (ggf. angepassten) Befehl zurück."""
    d = ini_dir()
    if d is None:
        return cmd
    # Leerer erster Eintrag = die üblichen conf.d-Ordner von PHP bleiben erhalten
    env.insert("PHP_INI_SCAN_DIR", f"{env.value('PHP_INI_SCAN_DIR', '')}:{d}")
    return [c.replace(OLD_SCAN, NEW_SCAN) for c in cmd]
