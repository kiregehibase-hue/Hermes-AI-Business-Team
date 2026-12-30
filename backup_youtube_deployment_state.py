"""Create a consistent, non-overwriting backup of the local workflow database."""
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

db = Path(__file__).resolve().parent / "state" / "tasks.db"
stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
backup = db.with_name("tasks.before-youtube-deployment-" + stamp + ".db")
with backup.open("xb"):
    pass
with sqlite3.connect(db.as_uri() + "?mode=ro", uri=True) as source:
    with sqlite3.connect(backup) as destination:
        source.backup(destination)
        if destination.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("Backup integrity check failed.")
print("Verified database backup:", backup)
