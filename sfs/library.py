"""The user's library: uploaded files and pasted text live in one app folder that is indexed like any other folder."""
import os
import re
import shutil
import time


def safe_name(s, default="note"):
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", (s or "").strip())[:60].strip(". ")
    return s or default


def unique_path(folder, name):
    base, ext = os.path.splitext(name)
    p, i = os.path.join(folder, name), 1
    while os.path.exists(p):
        p = os.path.join(folder, f"{base}_{i}{ext}")
        i += 1
    return p


def ensure(db, lib_dir):
    os.makedirs(lib_dir, exist_ok=True)
    db.add_folder(lib_dir)


def add_text(db, indexer, lib_dir, title, text):
    ensure(db, lib_dir)
    path = unique_path(lib_dir, safe_name(title, time.strftime("note_%Y%m%d_%H%M%S")) + ".txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path, indexer.index_file(path, force=True)


def add_file(db, indexer, lib_dir, src):
    ensure(db, lib_dir)
    dst = unique_path(lib_dir, safe_name(os.path.basename(src), "file"))
    shutil.copyfile(src, dst)
    return dst, indexer.index_file(dst, force=True)


def docs(db, lib_dir):
    return db.q("SELECT id,name,path,ext,size,status,error FROM files WHERE path LIKE ? ORDER BY indexed_at DESC",
                (lib_dir.rstrip(os.sep) + os.sep + "%",))


def remove(db, fid):
    r = db.q("SELECT path FROM files WHERE id=?", (fid,))
    db.delete_file(fid)
    if r and os.path.exists(r[0][0]):
        try:
            os.remove(r[0][0])
        except OSError:
            pass
