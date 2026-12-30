"""SQLite manifest so every stage is resumable and auditable.

Tables
  csv_files(token, path, status, rows_read, rows_kept, started, finished, error)
  tiles(tile_id, n_buildings, raster_status, ee_task_id, ee_state,
        extract_status, n_with_height, error, updated)
"""
from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS csv_files (
  token TEXT PRIMARY KEY, path TEXT, status TEXT, rows_read INTEGER,
  rows_kept INTEGER, started REAL, finished REAL, error TEXT);
CREATE TABLE IF NOT EXISTS tiles (
  tile_id TEXT PRIMARY KEY, n_buildings INTEGER DEFAULT 0,
  raster_status TEXT DEFAULT 'pending', ee_task_id TEXT, ee_state TEXT,
  extract_status TEXT DEFAULT 'pending', n_with_height INTEGER,
  n_unique INTEGER, n_duplicates INTEGER,
  error TEXT, updated REAL);
"""


class Manifest:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.conn() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def conn(self):
        c = sqlite3.connect(self.path, timeout=60)
        try:
            yield c
            c.commit()
        finally:
            c.close()

    # ---- csv files ----
    def csv_status(self, token: str):
        with self.conn() as c:
            r = c.execute("SELECT status FROM csv_files WHERE token=?", (token,)).fetchone()
        return r[0] if r else None

    def csv_start(self, token: str, path: str):
        with self.conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO csv_files(token,path,status,started) VALUES(?,?,?,?)",
                (token, path, "running", time.time()),
            )

    def csv_done(self, token: str, rows_read: int, rows_kept: int):
        with self.conn() as c:
            c.execute(
                "UPDATE csv_files SET status='done', rows_read=?, rows_kept=?, finished=?, error=NULL WHERE token=?",
                (rows_read, rows_kept, time.time(), token),
            )

    def csv_failed(self, token: str, err: str):
        with self.conn() as c:
            c.execute("UPDATE csv_files SET status='failed', error=? WHERE token=?", (err[:2000], token))

    # ---- tiles ----
    def add_tile_counts(self, counts: dict):
        with self.conn() as c:
            for tid, n in counts.items():
                c.execute(
                    "INSERT INTO tiles(tile_id,n_buildings,updated) VALUES(?,?,?) "
                    "ON CONFLICT(tile_id) DO UPDATE SET n_buildings=n_buildings+excluded.n_buildings, updated=excluded.updated",
                    (tid, int(n), time.time()),
                )

    def reset_tile_counts(self):
        with self.conn() as c:
            c.execute("UPDATE tiles SET n_buildings=0")

    def tiles(self, where: str = "1=1", params=()):
        with self.conn() as c:
            c.row_factory = sqlite3.Row
            return [dict(r) for r in c.execute(f"SELECT * FROM tiles WHERE {where} ORDER BY tile_id", params)]

    def set_tile(self, tile_id: str, **fields):
        fields["updated"] = time.time()
        cols = ",".join(f"{k}=?" for k in fields)
        with self.conn() as c:
            c.execute(f"UPDATE tiles SET {cols} WHERE tile_id=?", (*fields.values(), tile_id))

    def summary(self) -> dict:
        with self.conn() as c:
            out = {
                "csv": dict(c.execute("SELECT status, COUNT(*) FROM csv_files GROUP BY status").fetchall()),
                "tiles_total": c.execute("SELECT COUNT(*) FROM tiles WHERE n_buildings>0").fetchone()[0],
                "buildings_total": c.execute("SELECT COALESCE(SUM(n_buildings),0) FROM tiles").fetchone()[0],
                "buildings_unique_extracted": c.execute("SELECT COALESCE(SUM(n_unique),0) FROM tiles").fetchone()[0],
                "duplicates_dropped": c.execute("SELECT COALESCE(SUM(n_duplicates),0) FROM tiles").fetchone()[0],
                "raster": dict(c.execute("SELECT raster_status, COUNT(*) FROM tiles WHERE n_buildings>0 GROUP BY raster_status").fetchall()),
                "extract": dict(c.execute("SELECT extract_status, COUNT(*) FROM tiles WHERE n_buildings>0 GROUP BY extract_status").fetchall()),
            }
        return out
