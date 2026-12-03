"""Arabic/English normalisation and tokenisation. Original text is never modified."""
import re
import unicodedata

_DIAC = re.compile("[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u0640]")
_TOK = re.compile(r"[^\W_]+", re.UNICODE)
_SENT = re.compile(r"(?<=[.!?؟۔\n])\s+")


def normalize(text, teh_marbuta=True):
    text = unicodedata.normalize("NFKC", text or "")
    text = _DIAC.sub("", text)
    text = re.sub("[إأآٱ]", "ا", text)
    text = text.replace("ى", "ي").replace("ئ", "ي").replace("ؤ", "و")
    if teh_marbuta:
        text = text.replace("ة", "ه")
    return re.sub(r"\s+", " ", text).strip().lower()


def tokenize(text):
    return _TOK.findall(normalize(text))


_RAW_STOP = """في من على الى إلى عن ما ماذا هل اين أين ابحث اريد أريد جميع كل التي الذي ملف ملفات الملفات
هذا هذه ذلك او أو و مع انا لي لك التى
the a an of in on to for and or is are where find search me my file files all that which with about contain
contains containing what do i show give""".split()
STOP = {normalize(w) for w in _RAW_STOP}


def stem(t):
    for p in ("وال", "بال", "كال", "فال", "لل", "ال"):
        if t.startswith(p) and len(t) - len(p) >= 3:
            return t[len(p):]
    if len(t) > 3 and t.endswith("s") and not t.endswith("ss") and t.isascii():
        return t[:-1]
    return t


def terms(text, keep_stop=False):
    toks = [t for t in tokenize(text) if len(t) > 1 or t.isdigit()]
    out = [stem(t) for t in toks if keep_stop or t not in STOP]
    if not out and not keep_stop:
        out = [stem(t) for t in toks]
    return out


def match(word, term):
    return word == term or (len(term) >= 3 and word.startswith(term))


def sentences(text):
    return [s.strip() for s in _SENT.split(text) if s.strip()]


def best_sentences(text, qterms, n=1, width=240):
    scored = []
    for i, s in enumerate(sentences(text) or [text]):
        words = set(terms(s, keep_stop=True))
        hits = sum(1 for t in qterms if any(match(w, t) for w in words))
        scored.append((hits, -i, s))
    scored.sort(reverse=True)
    res = [s[:width] + ("…" if len(s) > width else "") for h, _, s in scored[:n] if h > 0]
    return res or [text[:width]]
