"""Indexing engine: scan, SHA-256 change detection, resumable, stoppable, folder monitor."""
import hashlib
import os
import threading

from .extraction import SUPPORTED, chunk, extract
from .text_processing import terms

MODES = {"low": dict(chunk=600, max_mb=10), "balanced": dict(chunk=900, max_mb=30),
         "performance": dict(chunk=1400, max_mb=100)}


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


class Indexer:
    def __init__(self, db, mode="balanced"):
        self.db, self.mode = db, mode

    def index_file(self, path, max_mb=None, force=False):
        cfg = MODES.get(self.mode, MODES["balanced"])
        max_mb = max_mb or cfg["max_mb"]
        try:
            st = os.stat(path)
        except OSError:
            return "failed"
        row = self.db.file_by_path(path)
        if row and not force and row["size"] == st.st_size and abs(row["mtime"] - st.st_mtime) < 1e-6:
            return "skipped"
        name = os.path.basename(path)
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if st.st_size > max_mb * 1048576:
            fid = self.db.upsert_file(path, name, ext, st.st_size, st.st_mtime, st.st_ctime, None)
            self.db.replace_chunks(fid, [])
            self.db.set_status(fid, "failed", f"larger than {max_mb} MB")
            return "failed"
        try:
            sha = _sha(path)
        except OSError as e:
            return "failed"
        if row and not force and row["sha256"] == sha and row["status"] == "ok":
            self.db.x("UPDATE files SET mtime=?,size=? WHERE id=?", (st.st_mtime, st.st_size, row["id"]))
            return "skipped"
        fid = self.db.upsert_file(path, name, ext, st.st_size, st.st_mtime, st.st_ctime, sha)
        try:
            with open(path, "rb") as f:
                chunks = chunk(extract(f, ext), cfg["chunk"])
            if not chunks:
                raise ValueError("no extractable text")
            rows = []
            for loc, text in chunks:
                t = terms(text)
                rows.append((loc, text, " ".join(t), len(t)))
            self.db.replace_chunks(fid, rows)
            dup = self.db.q("SELECT id FROM files WHERE sha256=? AND id<>? AND status='ok' LIMIT 1", (sha, fid))
            self.db.x("UPDATE files SET dup_of=? WHERE id=?", (dup[0][0] if dup else None, fid))
            self.db.set_status(fid, "ok")
            return "done"
        except Exception as e:  # corrupt / unsupported files never stop the run
            self.db.replace_chunks(fid, [])
            self.db.set_status(fid, "failed", f"{type(e).__name__}: {e}"[:200])
            return "failed"

    def index_folder(self, root, progress=None, stop=None, exclude_dirs=(), exclude_exts=(), max_mb=None, force=False):
        st = dict(total=0, done=0, skipped=0, failed=0, removed=0, stopped=False)
        files = []
        for dp, dn, fn in os.walk(root):
            dn[:] = [d for d in dn if not d.startswith(".") and d not in exclude_dirs]
            for n in fn:
                ext = n.rsplit(".", 1)[-1].lower() if "." in n else ""
                if ext in SUPPORTED and ext not in exclude_exts:
                    files.append(os.path.join(dp, n))
        st["total"] = len(files)
        for i, p in enumerate(files, 1):
            if stop is not None and stop.is_set():
                st["stopped"] = True
                return st  # progress is kept: next run resumes (unchanged files are skipped)
            st[self.index_file(p, max_mb, force)] += 1
            if progress:
                progress(i, len(files), p, st)
        keep = set(files)
        for r in self.db.files_under(root):
            if r["path"] not in keep:
                self.db.delete_file(r["id"])
                st["removed"] += 1
        return st


class Monitor(threading.Thread):
    """Polling watcher (no native deps, works on Android too)."""

    def __init__(self, db, indexer, interval=60):
        super().__init__(daemon=True)
        self.db, self.indexer, self.interval = db, indexer, interval
        self.stop_ev = threading.Event()

    def run(self):
        while not self.stop_ev.wait(self.interval):
            for f in self.db.folders():
                if f["watched"] and os.path.isdir(f["path"]):
                    self.indexer.index_folder(f["path"], stop=self.stop_ev)

    def stop(self):
        self.stop_ev.set()
