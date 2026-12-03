"""Ask My Files: extractive only. Shows sentences that really exist in the files; never invents answers."""
import math

from .text_processing import best_sentences, sentences, terms


def ask(engine, question, k=5):
    out = []
    for p in engine.passages(question, k):
        out.append(dict(name=p["name"], path=p["path"], loc=p["loc"], file_id=p["file_id"],
                        sentences=best_sentences(p["text"], p["terms"], n=2, width=300)))
    return out


def textrank(text, n=5, iters=20):
    sents = sentences(text)[:80]
    if len(sents) <= n:
        return sents
    ws = [set(terms(s)) for s in sents]
    sim = [[0.0] * len(sents) for _ in sents]
    for i in range(len(sents)):
        for j in range(len(sents)):
            if i != j and len(ws[i]) > 1 and len(ws[j]) > 1:
                sim[i][j] = len(ws[i] & ws[j]) / (math.log(len(ws[i]) + 1) + math.log(len(ws[j]) + 1))
    sc = [1.0] * len(sents)
    for _ in range(iters):
        sc = [0.15 + 0.85 * sum(sim[j][i] / (sum(sim[j]) or 1) * sc[j] for j in range(len(sents)))
              for i in range(len(sents))]
    top = sorted(sorted(range(len(sents)), key=lambda i: sc[i], reverse=True)[:n])
    return [sents[i] for i in top]


def file_text(db, file_id):
    return "\n".join(r[0] for r in db.q("SELECT text FROM chunks WHERE file_id=? ORDER BY id", (file_id,)))


def summarize(db, file_id, n=5):
    return textrank(file_text(db, file_id), n)


def compare(db, a, b, top=10):
    from collections import Counter
    ca, cb = (Counter(terms(file_text(db, x))) for x in (a, b))
    sa, sb = set(ca), set(cb)
    return dict(similarity=len(sa & sb) / max(len(sa | sb), 1),
                shared=[w for w, _ in (ca + cb).most_common() if w in sa & sb][:top],
                only_a=[w for w, _ in ca.most_common() if w not in sb][:top],
                only_b=[w for w, _ in cb.most_common() if w not in sa][:top])
