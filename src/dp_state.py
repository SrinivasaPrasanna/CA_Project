import sqlite3, time
from typing import Optional, Tuple, Dict

SCHEMA = """
CREATE TABLE IF NOT EXISTS urls (
  url TEXT PRIMARY KEY,
  etag TEXT,
  last_modified TEXT,
  content_hash TEXT,
  buyer_hint TEXT,
  sector_hint TEXT,
  last_seen_utc INTEGER,
  last_success_utc INTEGER
);
"""

class State:
    def __init__(self, path: str):
        self.path = path
        self.conn = sqlite3.connect(path)
        self.conn.execute(SCHEMA)
        self.conn.commit()

    def get(self, url: str) -> Optional[Tuple]:
        cur = self.conn.execute("SELECT url, etag, last_modified, content_hash, buyer_hint, sector_hint, last_seen_utc, last_success_utc FROM urls WHERE url=?", (url,))
        return cur.fetchone()

    def upsert_meta(self, url: str, etag: str=None, last_modified: str=None, buyer_hint: str=None, sector_hint: str=None):
        row = self.get(url)
        if row:
            self.conn.execute("UPDATE urls SET etag=COALESCE(?,etag), last_modified=COALESCE(?,last_modified), buyer_hint=COALESCE(?,buyer_hint), sector_hint=COALESCE(?,sector_hint), last_seen_utc=? WHERE url=?",
                              (etag, last_modified, buyer_hint, sector_hint, int(time.time()), url))
        else:
            self.conn.execute("INSERT INTO urls(url, etag, last_modified, content_hash, buyer_hint, sector_hint, last_seen_utc, last_success_utc) VALUES (?,?,?,?,?,?,?,?)",
                              (url, etag, last_modified, None, buyer_hint, sector_hint, int(time.time()), None))
        self.conn.commit()

    def update_after_success(self, url: str, content_hash: str, headers: Dict[str,str]):
        etag = headers.get("ETag") or headers.get("etag")
        last_modified = headers.get("Last-Modified") or headers.get("last-modified")
        self.conn.execute("UPDATE urls SET content_hash=?, etag=COALESCE(?, etag), last_modified=COALESCE(?, last_modified), last_success_utc=? WHERE url=?",
                          (content_hash, etag, last_modified, int(time.time()), url))
        self.conn.commit()
