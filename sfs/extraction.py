"""Text extraction. Works on file-like objects; ZIP members are read in memory only."""
import html
import io
import re
import zipfile
from html.parser import HTMLParser
from xml.etree import ElementTree as ET


class Unsupported(Exception):
    pass


MAX_MEMBER = 30 * 1024 * 1024
MAX_TOTAL = 150 * 1024 * 1024
TEXT_EXTS = set("""txt md rst log csv tsv json xml yaml yml ini cfg toml py java js ts tsx jsx c h cpp hpp cc cs css
php sql sh bat go rs rb kt swift lua r tex srt vtt""".split())
IMG_EXTS = {"png", "jpg", "jpeg", "webp", "tiff", "tif"}


def _decode(b):
    if b[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return b.decode("utf-16", "replace")
    for enc in ("utf-8-sig", "cp1256"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            pass
    return b.decode("latin-1", "replace")


def _blocks(text, size=900):
    out, buf, start, n = [], [], 1, 0
    for i, line in enumerate(text.splitlines(), 1):
        if not buf:
            start = i
        buf.append(line)
        n += len(line) + 1
        if n >= size:
            out.append((f"L{start}", "\n".join(buf)))
            buf, n = [], 0
    if buf:
        out.append((f"L{start}", "\n".join(buf)))
    return out


def _text(f):
    return _blocks(_decode(f.read(MAX_MEMBER)))


class _Strip(HTMLParser):
    def __init__(self):
        super().__init__()
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, a):
        self.skip += tag in ("script", "style")
        if tag in ("p", "div", "br", "li", "tr", "h1", "h2", "h3"):
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.skip:
            self.skip -= 1

    def handle_data(self, d):
        if not self.skip:
            self.out.append(d)


def _html(f):
    p = _Strip()
    p.feed(_decode(f.read(MAX_MEMBER)))
    return _blocks("".join(p.out))


def _xml(f):
    return _blocks(html.unescape(re.sub(r"<[^>]+>", " ", _decode(f.read(MAX_MEMBER)))))


def _rtf(f):
    t = _decode(f.read(MAX_MEMBER))
    t = re.sub(r"\\'([0-9a-f]{2})", lambda m: bytes.fromhex(m.group(1)).decode("cp1256", "replace"), t)
    t = re.sub(r"\\u(-?\d+)\??", lambda m: chr(int(m.group(1)) % 65536), t)
    t = re.sub(r"\\[a-z]+-?\d* ?|[{}]", "", t)
    return _blocks(t)


def _zread(z, name):
    if z.getinfo(name).file_size > MAX_MEMBER:
        raise Unsupported("member too large")
    return z.read(name)


def _docx(f):
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    with zipfile.ZipFile(f) as z:
        root = ET.fromstring(_zread(z, "word/document.xml"))
    out = []
    for i, p in enumerate(root.iter(ns + "p"), 1):
        t = "".join(x.text or "" for x in p.iter(ns + "t"))
        if t.strip():
            out.append((f"¶{i}", t))
    return out


def _xlsx(f):
    M = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    out, shared = [], []
    with zipfile.ZipFile(f) as z:
        names = z.namelist()
        if "xl/sharedStrings.xml" in names:
            for si in ET.fromstring(_zread(z, "xl/sharedStrings.xml")).iter(M + "si"):
                shared.append("".join(t.text or "" for t in si.iter(M + "t")))
        for n in sorted(x for x in names if x.startswith("xl/worksheets/sheet") and x.endswith(".xml")):
            sheet = n.split("/")[-1][:-4]
            for row in ET.fromstring(_zread(z, n)).iter(M + "row"):
                vals = []
                for c in row.iter(M + "c"):
                    v = c.find(M + "v")
                    if c.get("t") == "s" and v is not None:
                        vals.append(shared[int(v.text)])
                    elif c.get("t") == "inlineStr":
                        vals.append("".join(t.text or "" for t in c.iter(M + "t")))
                    elif v is not None and v.text:
                        vals.append(v.text)
                if vals:
                    out.append((f"{sheet}!r{row.get('r')}", " | ".join(vals)))
    return out


def _pptx(f):
    A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    out = []
    with zipfile.ZipFile(f) as z:
        slides = [n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)]
        for n in sorted(slides, key=lambda s: int(re.findall(r"\d+", s)[0])):
            t = " ".join(x.text or "" for x in ET.fromstring(_zread(z, n)).iter(A + "t"))
            if t.strip():
                out.append((f"slide {re.findall(r'[0-9]+', n)[0]}", t))
    return out


def _pdf(f):
    try:
        from pypdf import PdfReader
    except ImportError:
        raise Unsupported("pypdf is not installed")
    out = []
    for i, p in enumerate(PdfReader(f).pages, 1):
        t = p.extract_text() or ""
        if t.strip():
            out.append((f"p.{i}", t))
    if not out:
        raise Unsupported("PDF has no text layer (scanned PDF OCR is not supported)")
    return out


def ocr_langs():
    """Subset of {'ara','eng'} that Tesseract really has installed (never claims more)."""
    try:
        import pytesseract
        return set(pytesseract.get_languages()) & {"ara", "eng"}
    except Exception:
        return set()


def _image(f):
    langs = ocr_langs()
    if not langs:
        raise Unsupported("Tesseract OCR with ara/eng is not available")
    import pytesseract
    from PIL import Image, ImageOps
    im = ImageOps.autocontrast(Image.open(f).convert("L"))
    if min(im.size) < 800:
        im = im.resize((im.width * 2, im.height * 2))
    return [("ocr", pytesseract.image_to_string(im, lang="+".join(sorted(langs))))]


def _zip(f):
    out, total = [], 0
    with zipfile.ZipFile(f) as z:
        for info in z.infolist()[:2000]:
            name = info.filename
            if info.is_dir() or name.startswith("/") or ".." in name.split("/"):
                continue  # zip-slip guard; nothing is ever written to disk anyway
            ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
            if ext == "zip" or ext not in SUPPORTED:
                continue
            if info.file_size > MAX_MEMBER or total + info.file_size > MAX_TOTAL:
                continue
            total += info.file_size
            try:
                for loc, t in extract(io.BytesIO(z.read(info)), ext):
                    out.append((f"{name}:{loc}", t))
            except Exception:
                continue
    return out


HANDLERS = {"html": _html, "htm": _html, "xml": _xml, "rtf": _rtf, "docx": _docx, "xlsx": _xlsx,
            "pptx": _pptx, "pdf": _pdf, "zip": _zip}
for _e in TEXT_EXTS - {"xml"}:
    HANDLERS[_e] = _text
for _e in IMG_EXTS:
    HANDLERS[_e] = _image
SUPPORTED = set(HANDLERS)


def extract(f, ext):
    h = HANDLERS.get(ext.lower())
    if not h:
        raise Unsupported(f"unsupported type: {ext}")
    return h(f)


def _pieces(s, size):
    return [s[i:i + size] for i in range(0, len(s), size)]


def chunk(segments, size=900):
    out = []
    for loc, text in segments:
        text = text.replace("\x00", " ").strip()
        if not text:
            continue
        if len(text) <= size:
            out.append((loc, text))
            continue
        buf = ""
        for s in re.split(r"(?<=[.!?؟۔\n])\s+", text):
            for piece in (_pieces(s, size) if len(s) > size else [s]):
                if buf and len(buf) + len(piece) + 1 > size:
                    out.append((loc, buf.strip()))
                    buf = ""
                buf += piece + " "
        if buf.strip():
            out.append((loc, buf.strip()))
    return out
