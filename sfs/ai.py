"""Retrieval-augmented answers: find the best passages in the user's library, then let the LLM answer from them."""
import re

from . import llm

SYSTEM = (
    "You are the assistant inside the app 'Smart File Search AI'. The user uploaded documents; relevant passages are "
    "given to you as numbered SOURCES. Rules: (1) answer ONLY from the sources, accurately and in depth; reason across "
    "several passages when needed. (2) Cite sources inline like [1], [2]. (3) If the sources do not contain the answer, "
    "say so clearly and do not invent anything. (4) Reply in the same language as the user's question. "
    "(5) Be well organized: short paragraphs, bullet points when useful."
)
MAX_CTX_CHARS = 24000
SMALL_LIBRARY_CHARS = 60000


def expand_query(api_key, model, question, opener=None):
    """Ask the LLM for extra search keywords (synonyms, both Arabic and English). Never fails the pipeline."""
    try:
        out = llm.chat(api_key, [dict(role="user", content=question)], model=model, max_tokens=120, opener=opener,
                       system="Output only 8 to 12 search keywords (synonyms and related terms, in Arabic and English) "
                              "for finding passages that answer the user's question. Space separated, nothing else.")
        return re.sub(r"[^\w\s]", " ", out)[:300]
    except Exception:
        return ""


def _fallback_chunks(db):
    rows = db.q("SELECT c.loc, c.text, f.name, f.path, f.id AS fid FROM chunks c JOIN files f ON f.id=c.file_id "
                "WHERE f.status='ok' ORDER BY c.id")
    if sum(len(r["text"]) for r in rows) > SMALL_LIBRARY_CHARS:
        return []
    return [dict(name=r["name"], path=r["path"], loc=r["loc"], text=r["text"], file_id=r["fid"]) for r in rows]


def retrieve(engine, db, question, extra="", k=8):
    ps = engine.passages((question + " " + extra).strip(), k)
    if not ps:
        ps = engine.passages(question, k)
    return ps or _fallback_chunks(db)


def build_sources(passages):
    parts, used, total = [], [], 0
    for p in passages:
        block = f"[{len(used) + 1}] ({p['name']} — {p['loc']})\n{p['text']}"
        if total + len(block) > MAX_CTX_CHARS:
            break
        parts.append(block)
        used.append(p)
        total += len(block)
    return "\n\n".join(parts), used


def answer(engine, db, question, history, api_key, model=llm.DEFAULT_MODEL, expand=True, opener=None):
    """Returns dict(answer, sources[list of dict name/loc/path])."""
    extra = expand_query(api_key, model, question, opener) if expand else ""
    ctx, used = build_sources(retrieve(engine, db, question, extra))
    if not used:
        return dict(answer="", sources=[], empty=True)
    msgs = [dict(role=m["role"], content=m["content"]) for m in (history or [])[-6:]]
    msgs.append(dict(role="user", content=f"SOURCES:\n{ctx}\n\nQUESTION: {question}"))
    text = llm.chat(api_key, msgs, system=SYSTEM, model=model, max_tokens=1800, opener=opener)
    return dict(answer=text, sources=[dict(name=p["name"], loc=p["loc"], path=p["path"]) for p in used], empty=False)
