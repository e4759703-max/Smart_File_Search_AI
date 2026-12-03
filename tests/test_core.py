import io, os, shutil, socket, sys, tempfile, threading, tracemalloc, unittest, zipfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sfs.database import DB
from sfs.indexing import Indexer
from sfs.search_engine import SearchEngine
from sfs.ask_files import ask, summarize, compare, textrank
from sfs.extraction import ocr_langs
from sfs.text_processing import normalize

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def docx(path, paras):
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paras)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", f'<?xml version="1.0"?><w:document {W}><w:body>{body}</w:body></w:document>')


def xlsx(path, rows):
    M = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    ss = "".join(f"<si><t>{c}</t></si>" for r in rows for c in r)
    i, xr = 0, ""
    for n, r in enumerate(rows, 1):
        cs = ""
        for _ in r:
            cs += f'<c t="s"><v>{i}</v></c>'
            i += 1
        xr += f'<row r="{n}">{cs}</row>'
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/sharedStrings.xml", f"<sst {M}>{ss}</sst>")
        z.writestr("xl/worksheets/sheet1.xml", f"<worksheet {M}><sheetData>{xr}</sheetData></worksheet>")


def pptx(path, texts):
    A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
    with zipfile.ZipFile(path, "w") as z:
        for n, t in enumerate(texts, 1):
            z.writestr(f"ppt/slides/slide{n}.xml", f"<p {A}><a:t>{t}</a:t></p>")


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        w = lambda n, t: open(os.path.join(self.d, n), "w", encoding="utf-8").write(t)
        w("python_notes.txt", "Python is a programming language. Python code uses indentation. Python scripts automate tasks.")
        w("database_guide.md", "SQLite is an embedded database. A database stores tables and rows. Index your database.")
        w("calculator.py", "def add(a, b):\n    return a + b  # calculator addition\n")
        w("عربي.txt", "مشروع الترجمة يحتوي على ملفات الآلة الحاسبة وبرمجة التطبيقات.\nقواعد البيانات مهمة جداً.")
        w("page.html", "<html><script>var x=1</script><body><p>Video conversion tutorial</p></body></html>")
        w("data.csv", "name,city\nAhmed,Cairo\nSara,Alexandria\n")
        w("cfg.json", '{"service": "translation-engine"}')
        docx(os.path.join(self.d, "report.docx"), ["Quarterly budget report", "Revenue increased in March"])
        xlsx(os.path.join(self.d, "sales.xlsx"), [["Product", "Laptop"], ["Region", "Hurghada"]])
        pptx(os.path.join(self.d, "deck.pptx"), ["Marketing strategy slide", "Customer retention plan"])
        with zipfile.ZipFile(os.path.join(self.d, "bundle.zip"), "w") as z:
            z.writestr("inner.txt", "Zeppelin airship secret inside archive")
            z.writestr("../evil.txt", "should be ignored traversal")
        open(os.path.join(self.d, "broken.docx"), "wb").write(b"not a zip")
        self.db = DB(":memory:")
        self.ix = Indexer(self.db)
        self.stats = self.ix.index_folder(self.d)
        self.se = SearchEngine(self.db)

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def names(self, q, **k):
        return [r["name"] for r in self.se.search(q, record=False, **k)]


class T(Base):
    def test_english(self): self.assertEqual(self.names("python programming")[0], "python_notes.txt")
    def test_arabic_variants(self):
        self.assertIn("عربي.txt", self.names("الأَلَة الحاسبة"))
        self.assertIn("عربي.txt", self.names("أين ملف مشروع الترجمة؟"))
    def test_normalize_keeps_original(self):
        s = "آلة"; normalize(s); self.assertEqual(s, "آلة"); self.assertEqual(normalize("آلة"), "اله")
    def test_filename(self): self.assertIn("calculator.py", self.names("calculator"))
    def test_docx(self): self.assertIn("report.docx", self.names("quarterly budget"))
    def test_xlsx(self): self.assertIn("sales.xlsx", self.names("hurghada"))
    def test_pptx(self): self.assertIn("deck.pptx", self.names("retention plan"))
    def test_zip_and_traversal(self):
        self.assertIn("bundle.zip", self.names("zeppelin airship"))
        self.assertEqual(self.names("traversal"), [])
    def test_html_script_ignored(self):
        self.assertIn("page.html", self.names("video conversion")); self.assertNotIn("page.html", self.names("var"))
    def test_csv_json(self):
        self.assertIn("data.csv", self.names("alexandria")); self.assertIn("cfg.json", self.names("translation engine"))
    def test_fuzzy_content(self): self.assertIn("database_guide.md", self.names("databse"))
    def test_fuzzy_filename(self): self.assertIn("calculator.py", self.names("calculater"))
    def test_ranking_more_occurrences(self):
        r = self.se.search("python", record=False); self.assertEqual(r[0]["name"], "python_notes.txt")
        self.assertTrue(0 < r[0]["score"] <= 100)
    def test_ext_hint_and_filter(self):
        self.assertTrue(all(n.endswith(".docx") for n in self.names("budget", ext="docx")))
        self.assertIn("report.docx", self.names("word budget"))
    def test_sorts(self):
        n = self.names("python database", sort="name"); self.assertEqual(n, sorted(n, key=str.lower))
    def test_no_fts_fallback(self):
        self.db.fts = False; self.se = SearchEngine(self.db)
        self.assertIn("python_notes.txt", self.names("python"))
    def test_fts_tables_present(self):
        self.assertTrue(self.db.fts); self.assertGreater(self.db.q("SELECT COUNT(*) FROM chunks_fts")[0][0], 0)
    def test_corrupt_file_recorded(self):
        self.assertEqual(self.stats["failed"], 1)
        self.assertEqual(self.db.file_by_path(os.path.join(self.d, "broken.docx"))["status"], "failed")
    def test_incremental_update_and_delete(self):
        p = os.path.join(self.d, "python_notes.txt")
        self.assertEqual(self.ix.index_folder(self.d)["done"], 0)
        open(p, "w").write("Now about kubernetes clusters only"); os.utime(p, (1, 1))
        self.assertEqual(self.ix.index_folder(self.d)["done"], 1)
        self.assertIn("python_notes.txt", self.names("kubernetes")); self.assertNotIn("python_notes.txt", self.names("indentation"))
        os.remove(p); self.assertEqual(self.ix.index_folder(self.d)["removed"], 1)
        self.assertEqual(self.names("kubernetes"), [])
    def test_resume(self):
        db = DB(":memory:"); ix = Indexer(db); ev = threading.Event()
        cnt = []
        def prog(i, n, p, st):
            cnt.append(i); ev.set() if i == 3 else None
        s1 = ix.index_folder(self.d, progress=prog, stop=ev); self.assertTrue(s1["stopped"])
        s2 = ix.index_folder(self.d); self.assertGreaterEqual(s2["skipped"], 3)
        self.assertEqual(db.stats()["files"] + db.stats()["failed"], s2["total"])
    def test_offline(self):
        real = socket.socket
        def boom(*a, **k): raise AssertionError("network used")
        socket.socket = boom
        try: self.assertTrue(self.names("python"))
        finally: socket.socket = real
    def test_memory(self):
        tracemalloc.start(); self.se.search("python database", record=False)
        peak = tracemalloc.get_traced_memory()[1]; tracemalloc.stop(); self.assertLess(peak, 100 * 1024 * 1024)
    def test_history_favorites(self):
        self.se.search("python"); self.assertEqual(self.db.history()[0], "python")
        fid = self.se.search("python", record=False)[0]["id"]; self.db.toggle_favorite(fid)
        self.assertEqual(len(self.se.favorites()), 1)
    def test_ask_summary_compare(self):
        a = ask(self.se, "what is database?"); self.assertTrue(a and "database" in " ".join(a[0]["sentences"]).lower())
        fid = self.db.file_by_path(os.path.join(self.d, "database_guide.md"))["id"]
        self.assertTrue(summarize(self.db, fid, 2))
        other = self.db.file_by_path(os.path.join(self.d, "python_notes.txt"))["id"]
        self.assertIn("similarity", compare(self.db, fid, other))
        self.assertEqual(len(textrank(". ".join(f"Sentence number {i} about topic" for i in range(20)), 3)), 3)
    def test_wipe(self):
        self.db.wipe(); self.assertEqual(self.names("python"), [])
    @unittest.skipUnless(__import__("importlib").util.find_spec("pypdf"), "pypdf not installed")
    def test_pdf_missing_text_layer_is_reported(self):
        from pypdf import PdfWriter
        p = os.path.join(self.d, "blank.pdf"); w = PdfWriter(); w.add_blank_page(100, 100); w.write(p)
        self.ix.index_file(p); self.assertEqual(self.db.file_by_path(p)["status"], "failed")
    @unittest.skipUnless(ocr_langs(), "Tesseract ara/eng not installed")
    def test_ocr(self):
        from PIL import Image, ImageDraw
        im = Image.new("RGB", (600, 200), "white"); ImageDraw.Draw(im).text((20, 80), "INVOICE 2026", fill="black")
        p = os.path.join(self.d, "scan.png"); im.save(p); self.ix.index_file(p)
        self.assertIn("scan.png", self.names("invoice"))


if __name__ == "__main__":
    unittest.main()
