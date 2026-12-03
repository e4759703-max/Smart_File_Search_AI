"""SQLite storage (+FTS5 when the SQLite build has it; automatic fallback otherwise)."""
import os
import sqlite3
import threading
import time

BASE = """
CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL, name TEXT, ext TEXT,
 size INTEGER, mtime REAL, ctime REAL, sha256 TEXT, status TEXT DEFAULT 'pending', error TEXT,
 indexed_at REAL, favorite INTEGER DEFAULT 0, dup_of INTEGER, last_opened REAL);
CREATE TABLE IF NOT EXISTS chunks(id INTEGER PRIMARY KEY, file_id INTEGER NOT NULL, loc TEXT, text TEXT,
 norm TEXT, ntok INTEGER);
CREATE INDEX IF NOT EXISTS ix_chunks_file ON chunks(file_id);
CREATE TABLE IF NOT EXISTS folders(path TEXT PRIMARY KEY, watched INTEGER DEFAULT 1, exclude_dirs TEXT DEFAULT '',
 exclude_exts TEXT DEFAULT '', max_mb INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY, q TEXT, ts REAL);
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
"""
FTS = """
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(norm, tokenize='unicode61');
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_vocab USING fts5vocab(chunks_fts,'row');
"""


class DB:
    def __init__(self, path=":memory:"):
        self.path = path
        self.con = sqlite3.connect(path, check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.ver = 0
        try:
            self.con.execute("PRAGMA journal_mode=WAL")
        except sqlite3.Error:
            pass
        self.con.executescript(BASE)
        try:
            self.con.executescript(FTS)
            self.fts = True
        except sqlite3.OperationalError:
            self.fts = False

    def q(self, sql, args=()):
        with self.lock:
            return self.con.execute(sql, args).fetchall()

    def x(self, sql, args=()):
        with self.lock:
            cur = self.con.execute(sql, args)
            self.con.commit()
            return cur

    def file_by_path(self, path):
        r = self.q("SELECT * FROM files WHERE path=?", (path,))
        return r[0] if r else None

    def upsert_file(self, path, name, ext, size, mtime, ctime, sha):
        with self.lock:
            self.con.execute(
                "INSERT INTO files(path,name,ext,size,mtime,ctime,sha256,status,indexed_at) VALUES(?,?,?,?,?,?,?,'pending',?)"
                " ON CONFLICT(path) DO UPDATE SET name=excluded.name,ext=excluded.ext,size=excluded.size,"
                "mtime=excluded.mtime,ctime=excluded.ctime,sha256=excluded.sha256,status='pending',indexed_at=excluded.indexed_at",
                (path, name, ext, size, mtime, ctime, sha, time.time()))
            self.con.commit()
            return self.con.execute("SELECT id FROM files WHERE path=?", (path,)).fetchone()[0]

    def set_status(self, fid, status, error=None):
        self.x("UPDATE files SET status=?, error=? WHERE id=?", (status, error, fid))

    def _del_chunks(self, fid):
        if self.fts:
            self.con.execute("DELETE FROM chunks_fts WHERE rowid IN (SELECT id FROM chunks WHERE file_id=?)", (fid,))
        self.con.execute("DELETE FROM chunks WHERE file_id=?", (fid,))

    def replace_chunks(self, fid, rows):
        with self.lock:
            self._del_chunks(fid)
            for loc, text, norm, ntok in rows:
                cur = self.con.execute("INSERT INTO chunks(file_id,loc,text,norm,ntok) VALUES(?,?,?,?,?)",
                                       (fid, loc, text, norm, ntok))
                if self.fts:
                    self.con.execute("INSERT INTO chunks_fts(rowid,norm) VALUES(?,?)", (cur.lastrowid, norm))
            self.con.commit()
            self.ver += 1

    def delete_file(self, fid):
        with self.lock:
            self._del_chunks(fid)
            self.con.execute("DELETE FROM files WHERE id=?", (fid,))
            self.con.commit()
            self.ver += 1

    def files_under(self, root):
        root = root.rstrip(os.sep)
        return self.q("SELECT id,path FROM files WHERE path LIKE ?", (root + os.sep + "%",))

    def toggle_favorite(self, fid):
        self.x("UPDATE files SET favorite=1-favorite WHERE id=?", (fid,))
        return self.q("SELECT favorite FROM files WHERE id=?", (fid,))[0][0]

    def add_folder(self, path):
        self.x("INSERT OR IGNORE INTO folders(path) VALUES(?)", (path,))

    def folders(self):
        return self.q("SELECT * FROM folders ORDER BY path")

    def remove_folder(self, path):
        for r in self.files_under(path):
            self.delete_file(r["id"])
        self.x("DELETE FROM folders WHERE path=?", (path,))

    def add_history(self, qtext):
        self.x("INSERT INTO history(q,ts) VALUES(?,?)", (qtext, time.time()))

    def history(self, n=30):
        return [r[0] for r in self.q("SELECT q FROM history GROUP BY q ORDER BY MAX(ts) DESC LIMIT ?", (n,))]

    def get(self, k, default=None):
        r = self.q("SELECT v FROM settings WHERE k=?", (k,))
        return r[0][0] if r else default

    def set(self, k, v):
        self.x("INSERT INTO settings(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, str(v)))

    def stats(self):
        size = 0
        if self.path != ":memory:":
            size = sum(os.path.getsize(self.path + s) for s in ("", "-wal") if os.path.exists(self.path + s))
        c = lambda s: self.q(s)[0][0]
        return dict(files=c("SELECT COUNT(*) FROM files WHERE status='ok'"),
                    failed=c("SELECT COUNT(*) FROM files WHERE status='failed'"),
                    folders=c("SELECT COUNT(*) FROM folders"), db_bytes=size)

    def wipe(self):
        with self.lock:
            for t in ("chunks", "files", "folders", "history"):
                self.con.execute(f"DELETE FROM {t}")
            if self.fts:
                self.con.execute("DELETE FROM chunks_fts")
            self.con.commit()
            self.ver += 1
            self.con.execute("VACUUM")
