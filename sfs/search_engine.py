"""Hybrid search: FTS5 + BM25 + TF-IDF similarity + fuzzy names + metadata, fused with RRF.
Statistical keyword/similarity search only - it does NOT understand meaning like an LLM."""
import difflib
import math
import time
from collections import Counter

from .text_processing import best_sentences, match, normalize, terms, tokenize

try:  # optional, faster fuzzy matching
    from rapidfuzz import fuzz, process
except Exception:  # pragma: no cover
    fuzz = process = None

_H = {"pdf": ["pdf"], "word": ["docx", "doc"], "docx": ["docx"], "excel": ["xlsx", "xls", "csv"],
      "xlsx": ["xlsx"], "csv": ["csv"], "powerpoint": ["pptx"], "pptx": ["pptx"], "python": ["py"],
      "بايثون": ["py"], "جافا": ["java"], "javascript": ["js"], "html": ["html"], "sql": ["sql"],
      "اكسل": ["xlsx", "csv"], "وورد": ["docx"], "صور": ["png", "jpg", "jpeg", "webp", "tiff"],
      "صوره": ["png", "jpg", "jpeg", "webp", "tiff"], "image": ["png", "jpg", "jpeg", "webp", "tiff"]}
EXT_HINTS = {normalize(k): v for k, v in _H.items()}
FORMAT_WORDS = {normalize(w) for w in ("pdf", "word", "docx", "excel", "xlsx", "csv", "powerpoint", "pptx",
                                         "اكسل", "وورد", "صور", "صوره", "image")}
RRF_K = 60


def _ratio(a, b):
    return fuzz.ratio(a, b) if fuzz else difflib.SequenceMatcher(None, a, b).ratio() * 100


class SearchEngine:
    def __init__(self, db):
        self.db = db
        self._vocab, self._vver, self._df, self._dver = None, -1, {}, -1

    # ---------- statistics ----------
    def _stats(self):
        r = self.db.q("SELECT COUNT(*), AVG(ntok) FROM chunks")[0]
        return max(r[0], 1), max(r[1] or 1, 1)

    def _vocab_terms(self):
        if self._vocab is None or self._vver != self.db.ver:
            if self.db.fts:
                self._vocab = [r[0] for r in self.db.q("SELECT term FROM chunks_vocab")]
            else:
                s = set()
                for r in self.db.q("SELECT norm FROM chunks"):
                    s.update(r[0].split())
                self._vocab = list(s)
            self._vver = self.db.ver
        return self._vocab

    def _dfc(self, t):
        if self._dver != self.db.ver:
            self._df, self._dver = {}, self.db.ver
        if t not in self._df:
            if self.db.fts:
                if len(t) >= 3:
                    v = self.db.q("SELECT COALESCE(SUM(doc),0) FROM chunks_vocab WHERE term GLOB ?", (t + "*",))
                else:
                    v = self.db.q("SELECT COALESCE(SUM(doc),0) FROM chunks_vocab WHERE term=?", (t,))
            else:
                v = self.db.q("SELECT COUNT(*) FROM chunks WHERE norm LIKE ?", (f"%{t}%",))
            self._df[t] = v[0][0]
        return self._df[t]

    def idf(self, t, N):
        df = min(self._dfc(t), N)
        return math.log(1 + (N - df + 0.5) / (df + 0.5))

    # ---------- query handling ----------
    def _qterms(self, query, drop, fuzzy):
        qt = [t for t in terms(query) if t not in drop] or terms(query)
        out = list(dict.fromkeys(qt))
        if fuzzy:
            for t in list(out):
                if len(t) >= 4 and self._dfc(t) == 0:
                    vocab = self._vocab_terms()
                    if process:
                        near = [m[0] for m in process.extract(t, vocab, scorer=fuzz.ratio, score_cutoff=78, limit=3)]
                    else:
                        cand = [v for v in vocab if v[:1] == t[:1] and abs(len(v) - len(t)) <= 2]
                        near = difflib.get_close_matches(t, cand, 3, 0.78)
                    out += [n for n in near if n not in out]
        return out

    def _candidates(self, qt, limit=300):
        if self.db.fts:
            m = " OR ".join(f'"{t}"*' if len(t) >= 3 else f'"{t}"' for t in qt)
            try:
                return self.db.q(
                    "SELECT c.id,c.file_id,c.loc,c.text,c.norm,c.ntok FROM chunks_fts JOIN chunks c ON c.id=chunks_fts.rowid"
                    " WHERE chunks_fts MATCH ? ORDER BY bm25(chunks_fts) LIMIT ?", (m, limit))
            except Exception:
                return []
        w = " OR ".join("norm LIKE ?" for _ in qt)
        return self.db.q(f"SELECT id,file_id,loc,text,norm,ntok FROM chunks WHERE {w} LIMIT ?",
                         [f"%{t}%" for t in qt] + [limit * 4])

    def score_chunks(self, qt):
        """Returns [(bm25, tfidf, row)] in FTS order."""
        rows = self._candidates(qt)
        N, avg = self._stats()
        idf = {t: self.idf(t, N) for t in qt}
        qn = math.sqrt(sum(v * v for v in idf.values())) or 1.0
        out = []
        for r in rows:
            words = r["norm"].split()
            c, dl = Counter(words), max(len(words), 1)
            bm = tf_ = 0.0
            for t in qt:
                tf = sum(n for w, n in c.items() if match(w, t))
                if tf:
                    bm += idf[t] * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * dl / avg))
                    tf_ += (1 + math.log(tf)) * idf[t] ** 2
            out.append((bm, tf_ / (qn * math.sqrt(dl)), r))
        return out

    def passages(self, query, limit=5):
        qt = self._qterms(query, set(), True)
        sc = [s for s in self.score_chunks(qt) if s[0] > 0]
        sc.sort(key=lambda s: s[0], reverse=True)
        res, seen = [], {}
        for bm, _, r in sc:
            if seen.get(r["file_id"], 0) >= 2:
                continue
            seen[r["file_id"]] = seen.get(r["file_id"], 0) + 1
            f = self.db.q("SELECT name,path FROM files WHERE id=?", (r["file_id"],))[0]
            res.append(dict(file_id=r["file_id"], name=f["name"], path=f["path"], loc=r["loc"],
                            text=r["text"], score=bm, terms=qt))
            if len(res) >= limit:
                break
        return res

    def _name_lists(self, qt, hints):
        fz, meta = [], []
        for r in self.db.q("SELECT id,name,ext FROM files"):
            nt = terms(r["name"].rsplit(".", 1)[0])
            if not nt:
                continue
            hit = sum(1 for t in qt if any(match(w, t) for w in nt))
            if hints and r["ext"] in hints:
                hit += 0.5
            if hit:
                meta.append((hit, r["id"]))
            if qt:
                s = sum(max(_ratio(t, w) for w in nt if abs(len(w) - len(t)) <= 3 or True) for t in qt) / len(qt)
                if s >= 78:
                    fz.append((s, r["id"]))
        return ([i for _, i in sorted(fz, reverse=True)], [i for _, i in sorted(meta, reverse=True)])

    # ---------- main API ----------
    def search(self, query, limit=30, ext=None, folder=None, since=None, sort="relevance", fuzzy=True,
               favorites_only=False, record=True):
        if not query.strip():
            return []
        toks = tokenize(query)
        hints = [e for t in toks for e in EXT_HINTS.get(t, [])]
        qt = self._qterms(query, {t for t in toks if t in FORMAT_WORDS}, fuzzy)
        sc = self.score_chunks(qt) if qt else []

        def order(key):
            seen, out = set(), []
            for s in sorted(sc, key=key, reverse=True):
                fid = s[2]["file_id"]
                if fid not in seen:
                    seen.add(fid)
                    out.append(fid)
            return out

        fts_l = list(dict.fromkeys(s[2]["file_id"] for s in sc))
        fz_l, meta_l = self._name_lists(qt, hints) if fuzzy or hints else ([], [])
        lists = [l for l in (fts_l, order(lambda s: s[0]), order(lambda s: s[1]), fz_l, meta_l) if l]
        rrf = Counter()
        for l in lists:
            for rank, fid in enumerate(l, 1):
                rrf[fid] += 1.0 / (RRF_K + rank)
        if not rrf:
            return []
        best = {}
        for bm, _, r in sorted(sc, key=lambda s: s[0], reverse=True):
            best.setdefault(r["file_id"], r)
        ids = list(rrf)
        info = {r["id"]: r for r in self.db.q(
            f"SELECT * FROM files WHERE id IN ({','.join('?' * len(ids))})", ids)}
        top = len(lists) / (RRF_K + 1)
        res = []
        for fid, sc_ in rrf.items():
            f = info.get(fid)
            if not f or (ext and f["ext"] != ext.lower().lstrip(".")) or (folder and not f["path"].startswith(folder)) \
                    or (since and (f["mtime"] or 0) < since) or (favorites_only and not f["favorite"]):
                continue
            b = best.get(fid)
            res.append(dict(id=fid, name=f["name"], path=f["path"], ext=f["ext"], size=f["size"], mtime=f["mtime"],
                            favorite=bool(f["favorite"]), score=min(100.0, sc_ / top * 100),
                            loc=b["loc"] if b else "",
                            snippet=best_sentences(b["text"], qt)[0] if b else ""))
        keyf = {"name": (lambda r: r["name"].lower(), False), "date": (lambda r: r["mtime"] or 0, True),
                "size": (lambda r: r["size"] or 0, True)}.get(sort, (lambda r: r["score"], True))
        res.sort(key=keyf[0], reverse=keyf[1])
        if record:
            self.db.add_history(query)
        return res[:limit]

    def recent(self, n=20):
        return [dict(r) for r in self.db.q(
            "SELECT id,name,path,ext,size,mtime,favorite FROM files WHERE status='ok' ORDER BY mtime DESC LIMIT ?", (n,))]

    def favorites(self):
        return [dict(r) for r in self.db.q(
            "SELECT id,name,path,ext,size,mtime,favorite FROM files WHERE favorite=1 ORDER BY name")]
