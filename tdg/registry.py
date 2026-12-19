"""SQLite record of every passport number already issued, so later runs never reuse one."""
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


class Registry:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute("""CREATE TABLE IF NOT EXISTS passports (
            passport_no TEXT PRIMARY KEY, created_at TEXT NOT NULL, seed INTEGER, trip TEXT)""")

    def used(self) -> set[str]:
        return {row[0] for row in self.db.execute("SELECT passport_no FROM passports")}

    def add(self, numbers, seed: int, trip: str):
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self.db:
            self.db.executemany("INSERT OR IGNORE INTO passports VALUES (?, ?, ?, ?)",
                                [(n, now, seed, trip) for n in numbers])

    def close(self):
        self.db.close()
