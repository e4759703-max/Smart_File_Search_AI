"""Smart File Search AI 2.0 - Kivy UI (Android + desktop). Logic lives in the `sfs` package."""
import os
import subprocess
import sys
import threading
import time

from kivy.app import App
from kivy.clock import Clock
from kivy.core.text import LabelBase
from kivy.core.window import Window
from kivy.graphics import Color, RoundedRectangle
from kivy.metrics import dp, sp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.filechooser import FileChooserListView
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.progressbar import ProgressBar
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput
from kivy.utils import get_color_from_hex as hx, platform

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sfs import ai, library, llm
from sfs.ask_files import summarize
from sfs.database import DB
from sfs.indexing import MODES, Indexer, Monitor
from sfs.search_engine import SearchEngine

HERE = os.path.dirname(os.path.abspath(__file__))
_f, _b = os.path.join(HERE, "assets", "DejaVuSans.ttf"), os.path.join(HERE, "assets", "DejaVuSans-Bold.ttf")
if os.path.exists(_f):  # bundled font has Arabic glyphs
    LabelBase.register(name="Roboto", fn_regular=_f, fn_bold=_b)
try:
    import arabic_reshaper
    from bidi.algorithm import get_display
except Exception:
    arabic_reshaper = None


def sh(s):
    s = str(s)
    if arabic_reshaper and any("\u0600" <= c <= "\u06ff" for c in s):
        return "\n".join(get_display(arabic_reshaper.reshape(l)) for l in s.split("\n"))
    return s


S = {
    "en": dict(chat="Assistant", search="Search", library="Library", settings="Settings",
               hello="Ask anything about your documents. I answer from your files and show the sources.",
               askph="Ask a question…", send="Send", thinking="Thinking…", sources="Sources",
               nokey="Add your API key first: Settings → AI.", noinfo="I couldn't find anything relevant in your library. "
               "Upload a document or paste text in Library, then ask again.", err="Error", clear="New chat",
               ph="Search your files…", smart="Search", fav="Favorites", recent="Recent", open="Open", loc="Location",
               det="Details", add="Add folder", upd="Update all", rebuild="Rebuild", stop="Stop", rm="Remove",
               re="Reindex", upload="Upload file", paste="Paste text", delete="Delete", save="Save",
               title_ph="Title", text_ph="Paste or type text…", theme="Dark / light", lang="العربية",
               mode="Performance mode", wipe="Delete all data", monitor="Auto-monitor folders", on="on", off="off",
               summ="Summarize", none="No results", extl="Extension", nosup="Not supported on this platform",
               sel="Select", cancel="Cancel", yes="Yes, delete", idle="Idle", files_n="Files", fail_n="Failed",
               fold_n="Folders", db_n="Size", ai="AI", key="API key", model="Model", saved="Saved ✓",
               docs="Your documents", empty_lib="No documents yet. Upload a PDF, a file, or paste text.",
               added="Added", failed="Failed", folders="Folders"),
    "ar": dict(chat="المساعد", search="بحث", library="مكتبتي", settings="الإعدادات",
               hello="اسألني أي سؤال عن مستنداتك. أجاوب من ملفاتك وأعرض لك المصادر.",
               askph="اكتب سؤالك…", send="إرسال", thinking="جاري التفكير…", sources="المصادر",
               nokey="أضف مفتاح الـ API أولاً: الإعدادات ← الذكاء الاصطناعي.",
               noinfo="لم أجد شيئاً مناسباً في مكتبتك. ارفع مستنداً أو الصق نصاً من «مكتبتي» ثم اسأل مرة أخرى.",
               err="خطأ", clear="محادثة جديدة", ph="ابحث في ملفاتك…", smart="بحث", fav="المفضلة", recent="الأخيرة",
               open="فتح", loc="الموقع", det="تفاصيل", add="إضافة مجلد", upd="تحديث الكل", rebuild="إعادة بناء",
               stop="إيقاف", rm="حذف", re="إعادة فهرسة", upload="رفع ملف", paste="لصق نص", delete="حذف",
               save="حفظ", title_ph="العنوان", text_ph="الصق النص أو اكتبه…", theme="داكن / فاتح", lang="English",
               mode="وضع الأداء", wipe="حذف كل البيانات", monitor="مراقبة المجلدات تلقائياً", on="مفعّل", off="متوقف",
               summ="تلخيص", none="لا توجد نتائج", extl="الامتداد", nosup="غير مدعوم على هذه المنصة", sel="اختيار",
               cancel="إلغاء", yes="نعم، احذف", idle="خامل", files_n="الملفات", fail_n="الفاشلة", fold_n="المجلدات",
               db_n="الحجم", ai="الذكاء الاصطناعي", key="مفتاح API", model="النموذج", saved="تم الحفظ ✓",
               docs="مستنداتك", empty_lib="لا توجد مستندات بعد. ارفع PDF أو ملفاً أو الصق نصاً.",
               added="تمت الإضافة", failed="فشل", folders="المجلدات"),
}
DARK = dict(bg="#0b1220", card="#141d33", card2="#1c2744", text="#eef2ff", muted="#8f9bb8", acc="#6c5ce7",
            acc_dn="#5546c9", acc2="#22d3ee", inp="#1c2744", bub="#6c5ce7")
LIGHT = dict(bg="#eef1f9", card="#ffffff", card2="#e6e9f5", text="#101730", muted="#5d6785", acc="#5b46f0",
             acc_dn="#4635cc", acc2="#0891b2", inp="#e3e7f4", bub="#5b46f0")
R = 16  # corner radius (dp) used everywhere
GAP = 12


def human(n):
    n = float(n or 0)
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024
    return f"{n:.1f} TB"


class RBtn(Button):
    """Button with rounded corners and a pressed colour."""

    def __init__(self, bg, down, radius=R, **kw):
        kw.update(background_normal="", background_down="", background_color=(0, 0, 0, 0), bold=True)
        super().__init__(**kw)
        self._n, self._d, self._r = hx(bg), hx(down), dp(radius)
        self._cur = self._n
        self.bind(pos=self._draw, size=self._draw, on_press=self._press, on_release=self._release)
        self._draw()

    def _draw(self, *_):
        self.canvas.before.clear()
        with self.canvas.before:
            Color(*self._cur)
            RoundedRectangle(pos=self.pos, size=self.size, radius=[self._r])

    def _press(self, *_):
        self._cur = self._d
        self._draw()

    def _release(self, *_):
        self._cur = self._n
        self._draw()


class RInput(TextInput):
    """Text field with rounded background."""

    def __init__(self, bg, radius=R, **kw):
        kw.update(background_normal="", background_active="", background_color=(0, 0, 0, 0))
        super().__init__(**kw)
        self._bgc, self._r = hx(bg), dp(radius)
        self.bind(pos=self._draw, size=self._draw)
        self._draw()

    def _draw(self, *_):
        self.canvas.before.clear()
        with self.canvas.before:
            Color(*self._bgc)
            RoundedRectangle(pos=self.pos, size=self.size, radius=[self._r])


class SmartApp(App):
    title = "Smart File Search AI"
    icon = "assets/icon.png"

    def build(self):
        d = self.user_data_dir if platform == "android" else os.path.join(os.path.expanduser("~"), ".smart_file_search")
        os.makedirs(d, exist_ok=True)
        self.lib_dir = os.path.join(d, "library")
        self.db = DB(os.path.join(d, "index.db"))
        self.indexer = Indexer(self.db, self.db.get("mode", "balanced"))
        self.engine = SearchEngine(self.db)
        self.lang, self.dark = self.db.get("lang", "en"), self.db.get("dark", "1") == "1"
        self.stop_ev, self.busy, self.results, self.page = threading.Event(), False, [], "chat"
        self.pb = self.status = None
        self.msgs, self.thinking, self.monitor = [], False, None
        if self.db.get("monitor", "0") == "1":
            self.set_monitor(True)
        library.ensure(self.db, self.lib_dir)
        self.root_box = BoxLayout(orientation="vertical", padding=[dp(10), dp(10), dp(10), dp(6)], spacing=dp(GAP))
        self.render()
        return self.root_box

    def on_start(self):
        if platform == "android":
            try:
                from android.permissions import Permission, request_permissions
                request_permissions([Permission.READ_EXTERNAL_STORAGE, Permission.WRITE_EXTERNAL_STORAGE])
                from jnius import autoclass
                if not autoclass("android.os.Environment").isExternalStorageManager():
                    Intent, Settings, Uri = (autoclass(n) for n in
                                             ("android.content.Intent", "android.provider.Settings", "android.net.Uri"))
                    act = autoclass("org.kivy.android.PythonActivity").mActivity
                    act.startActivity(Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION,
                                             Uri.parse("package:" + act.getPackageName())))
            except Exception:
                pass

    # ---------- helpers ----------
    @property
    def ar(self):
        return self.lang == "ar"

    @property
    def c(self):
        return DARK if self.dark else LIGHT

    def T(self, k):
        return S[self.lang][k]

    def lab(self, text, size=14, color=None, bold=False):
        l = Label(text=sh(text), font_size=sp(size), color=hx(color or self.c["text"]), bold=bold, size_hint_y=None,
                  halign="right" if self.ar else "left", valign="top", markup=False)
        l.bind(width=lambda w, v: setattr(w, "text_size", (v, None)),
               texture_size=lambda w, v: setattr(w, "height", v[1] + dp(4)))
        return l

    def btn(self, text, cb, w=None, accent=True, h=46):
        text = text if text[:1] in "★☆" else sh(text)
        b = RBtn(self.c["acc"] if accent else self.c["card2"], self.c["acc_dn"] if accent else self.c["inp"],
                 text=text, size_hint_y=None, height=dp(h), color=hx("#ffffff" if accent else self.c["text"]),
                 font_size=sp(14))
        if w:
            b.size_hint_x, b.width = None, dp(w)
        b.bind(on_release=lambda *_: cb())
        return b

    def card(self, bg=None):
        b = BoxLayout(orientation="vertical", size_hint_y=None, padding=dp(14), spacing=dp(8))
        b.bind(minimum_height=b.setter("height"))
        col = bg or self.c["card"]

        def draw(*_):
            b.canvas.before.clear()
            with b.canvas.before:
                Color(*hx(col))
                RoundedRectangle(pos=b.pos, size=b.size, radius=[dp(R)])
        b.bind(pos=draw, size=draw)
        return b

    def row(self, *ws, h=46):
        r = BoxLayout(size_hint_y=None, height=dp(h), spacing=dp(8))
        for w in (reversed(ws) if self.ar else ws):
            r.add_widget(w)
        return r

    def inp(self, hint, cb=None, h=52, multiline=False, password=False, text=""):
        ti = RInput(self.c["inp"], hint_text=sh(hint), text=text, multiline=multiline, password=password,
                    size_hint_y=None, height=dp(h), font_size=sp(16), foreground_color=hx(self.c["text"]),
                    hint_text_color=hx(self.c["muted"]), cursor_color=hx(self.c["acc2"]),
                    padding=[dp(16), dp(15), dp(16), dp(10)], halign="right" if self.ar else "left")
        if cb:
            ti.bind(on_text_validate=lambda *_: cb())
        return ti

    def scroll(self):
        sv = ScrollView(bar_width=dp(3))
        box = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(GAP), padding=[0, dp(4)])
        box.bind(minimum_height=box.setter("height"))
        sv.add_widget(box)
        return sv, box

    def popup(self, title, content, h=0.7):
        p = Popup(title=sh(title), content=content, size_hint=(0.94, h), separator_color=hx(self.c["acc"]),
                  background="", background_color=hx(self.c["card"]), title_color=hx(self.c["text"]))
        p.open()
        return p

    def ui(self, fn):
        Clock.schedule_once(lambda dt: fn())

    def header(self, text, sub=None):
        self.body.add_widget(self.lab(text, 24, self.c["text"], True))
        if sub:
            self.body.add_widget(self.lab(sub, 12, self.c["muted"]))

    # ---------- layout ----------
    def render(self):
        Window.clearcolor = hx(self.c["bg"])
        self.root_box.clear_widgets()
        self.body = BoxLayout(orientation="vertical", spacing=dp(GAP))
        self.root_box.add_widget(self.body)
        nav = BoxLayout(size_hint_y=None, height=dp(52), spacing=dp(8))
        items = [("chat", "chat"), ("search", "search"), ("library", "library"), ("settings", "settings")]
        for key, lab in (reversed(items) if self.ar else items):
            nav.add_widget(self.btn(S[self.lang][lab], lambda k=key: self.show(k), accent=(key == self.page), h=52))
        self.root_box.add_widget(nav)
        self.show(self.page)

    def show(self, page):
        self.page, self.pb, self.status = page, None, None
        self.body.clear_widgets()
        getattr(self, "page_" + page)()

    # ---------- AI chat ----------
    def page_chat(self):
        self.header("Smart File Search AI")
        sv, self.abox = self.scroll()
        self.body.add_widget(sv)
        self.aq = self.inp(self.T("askph"), self.do_ask)
        self.body.add_widget(self.row(self.btn(self.T("clear"), self.new_chat, w=110, accent=False, h=52), self.aq,
                                      self.btn(self.T("send"), self.do_ask, w=90, h=52), h=52))
        self.render_chat()

    def new_chat(self):
        self.msgs = []
        self.render_chat()

    def render_chat(self):
        if self.page != "chat":
            return
        self.abox.clear_widgets()
        if not self.msgs:
            c = self.card(self.c["card"])
            c.add_widget(self.lab(self.T("hello"), 15, self.c["muted"]))
            self.abox.add_widget(c)
        for m in self.msgs:
            user = m["role"] == "user"
            c = self.card(self.c["bub"] if user else self.c["card"])
            c.add_widget(self.lab(m["content"], 15, "#ffffff" if user else (self.c["muted"] if m.get("err") else None)))
            if m.get("sources"):
                seen = []
                for i, s in enumerate(m["sources"], 1):
                    tag = f'[{i}] {s["name"]} · {s["loc"]}'
                    seen.append(tag)
                c.add_widget(self.lab(self.T("sources") + ":\n" + "\n".join(seen), 11, self.c["acc2"]))
            self.abox.add_widget(c)
        if self.thinking:
            c = self.card()
            c.add_widget(self.lab(self.T("thinking"), 14, self.c["muted"]))
            self.abox.add_widget(c)
        Clock.schedule_once(lambda dt: setattr(self.abox.parent, "scroll_y", 0), 0.1)

    def do_ask(self):
        q = self.aq.text.strip()
        if not q or self.thinking:
            return
        self.aq.text = ""
        key, model = self.db.get("api_key", ""), self.db.get("model", llm.DEFAULT_MODEL)
        hist = []
        for i, m in enumerate(self.msgs):  # only complete user->assistant pairs go back to the model
            if m["role"] == "assistant" and not m.get("err") and i and self.msgs[i - 1]["role"] == "user":
                hist += [dict(role="user", content=self.msgs[i - 1]["content"]), dict(role="assistant", content=m["content"])]
        self.msgs.append(dict(role="user", content=q))
        if not key:
            self.msgs.append(dict(role="assistant", content=self.T("nokey"), err=True))
            return self.render_chat()
        self.thinking = True
        self.render_chat()

        def work():
            try:
                r = ai.answer(self.engine, self.db, q, hist, key, model)
                msg = (dict(role="assistant", content=self.T("noinfo"), err=True) if r["empty"]
                       else dict(role="assistant", content=r["answer"], sources=r["sources"]))
            except Exception as e:
                msg = dict(role="assistant", content=f'{self.T("err")}: {e}', err=True)
            self.ui(lambda: self._answered(msg))
        threading.Thread(target=work, daemon=True).start()

    def _answered(self, msg):
        self.thinking = False
        self.msgs.append(msg)
        self.render_chat()

    # ---------- search ----------
    def page_search(self):
        st = self.db.stats()
        self.header(self.T("search"), f'{self.T("files_n")}: {st["files"]}  •  {self.T("db_n")}: {human(st["db_bytes"])}')
        self.q = self.inp(self.T("ph"), self.do_search)
        self.sort = Spinner(text="relevance", values=("relevance", "name", "date", "size"), size_hint_y=None,
                            height=dp(46), background_normal="", background_color=hx(self.c["card2"]),
                            color=hx(self.c["text"]))
        self.ext = self.inp(self.T("extl"), self.do_search, h=46)
        self.body.add_widget(self.q)
        self.body.add_widget(self.row(self.btn(self.T("smart"), self.do_search),
                                      self.btn(self.T("fav"), self.show_fav, accent=False),
                                      self.btn(self.T("recent"), self.show_recent, accent=False)))
        self.body.add_widget(self.row(self.sort, self.ext))
        sv, self.rbox = self.scroll()
        self.body.add_widget(sv)
        self.fill(self.results)

    def do_search(self):
        q = self.q.text.strip()
        if q:
            args = dict(sort=self.sort.text, ext=self.ext.text.strip() or None)
            threading.Thread(target=lambda: self._searched(self.engine.search(q, **args)), daemon=True).start()

    def _searched(self, res):
        self.results = res
        self.ui(lambda: self.page == "search" and self.fill(res))

    def show_fav(self):
        self.results = self.engine.favorites()
        self.fill(self.results)

    def show_recent(self):
        self.results = self.engine.recent()
        self.fill(self.results)

    def fill(self, res):
        self.rbox.clear_widgets()
        if not res:
            self.rbox.add_widget(self.lab(self.T("none"), 14, self.c["muted"]))
        for r in res:
            c = self.card()
            c.add_widget(self.lab(r["name"], 16, None, True))
            c.add_widget(self.lab(r["path"], 11, self.c["muted"]))
            meta = f'.{r["ext"]} • {human(r["size"])} • {time.strftime("%Y-%m-%d", time.localtime(r["mtime"] or 0))}'
            if "score" in r:
                meta += f' • {r["score"]:.0f}%' + (f' • {r["loc"]}' if r.get("loc") else "")
            c.add_widget(self.lab(meta, 11, self.c["acc2"]))
            if r.get("snippet"):
                c.add_widget(self.lab(r["snippet"], 13))
            star = self.btn("★" if r.get("favorite") else "☆", lambda r=r: self.fav_toggle(r), w=52, accent=False)
            c.add_widget(self.row(self.btn(self.T("open"), lambda p=r["path"]: self.open_path(p), accent=False),
                                  star, self.btn(self.T("det"), lambda r=r: self.details(r))))
            self.rbox.add_widget(c)

    def fav_toggle(self, r):
        r["favorite"] = bool(self.db.toggle_favorite(r["id"]))
        self.fill(self.results)

    def open_path(self, p):
        try:
            if platform == "android":
                raise OSError("android")
            if sys.platform.startswith("win"):
                os.startfile(p)
            else:
                subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", p])
        except Exception:
            self.popup(self.T("loc"), self.lab(f'{self.T("nosup")}\n\n{p}', 13), 0.4)

    def details(self, r):
        f = self.db.q("SELECT * FROM files WHERE id=?", (r["id"],))[0]
        box = BoxLayout(orientation="vertical", spacing=dp(GAP), padding=dp(6))
        sv, inner = self.scroll()
        inner.add_widget(self.lab(f'{f["path"]}\n{human(f["size"])} • .{f["ext"]}\nstatus: {f["status"]}'
                                  + (f'\nerror: {f["error"]}' if f["error"] else ""), 13))
        out = self.lab("", 13)
        inner.add_widget(out)
        box.add_widget(sv)

        def summ():
            s = summarize(self.db, r["id"], 5)
            out.text = sh("\n• ".join([""] + s)) if s else sh(self.T("none"))
        box.add_widget(self.btn(self.T("summ"), summ))
        self.popup(r["name"], box)

    # ---------- library ----------
    def page_library(self):
        st = self.db.stats()
        self.header(self.T("library"), f'{self.T("files_n")}: {st["files"]}  •  {self.T("fail_n")}: {st["failed"]}')
        self.body.add_widget(self.row(self.btn(self.T("upload"), self.pick_file), self.btn(self.T("paste"), self.paste_text)))
        self.body.add_widget(self.row(self.btn(self.T("add"), self.pick_folder, accent=False),
                                      self.btn(self.T("upd"), lambda: self.run_index(False), accent=False),
                                      self.btn(self.T("stop"), self.stop_ev.set, accent=False)))
        self.pb = ProgressBar(max=100, size_hint_y=None, height=dp(8))
        self.status = self.lab(self.T("idle"), 12, self.c["muted"])
        self.body.add_widget(self.pb)
        self.body.add_widget(self.status)
        sv, box = self.scroll()
        self.body.add_widget(sv)
        docs = library.docs(self.db, self.lib_dir)
        box.add_widget(self.lab(self.T("docs"), 16, self.c["text"], True))
        if not docs:
            box.add_widget(self.lab(self.T("empty_lib"), 13, self.c["muted"]))
        for d in docs:
            c = self.card()
            c.add_widget(self.lab(d["name"], 15, None, True))
            c.add_widget(self.lab(f'.{d["ext"]} • {human(d["size"])} • {d["status"]}' + (f' • {d["error"]}' if d["error"] else ""),
                                  11, self.c["acc2"] if d["status"] == "ok" else self.c["muted"]))
            c.add_widget(self.btn(self.T("delete"), lambda i=d["id"]: self.del_doc(i), accent=False, h=40))
            box.add_widget(c)
        extra = [f for f in self.db.folders() if f["path"] != self.lib_dir]
        if extra:
            box.add_widget(self.lab(self.T("folders"), 16, self.c["text"], True))
        for f in extra:
            c = self.card()
            c.add_widget(self.lab(f["path"], 13))
            c.add_widget(self.row(self.btn(self.T("re"), lambda p=f["path"]: self.run_index(True, [p]), accent=False, h=40),
                                  self.btn(self.T("rm"), lambda p=f["path"]: self.rm_folder(p), accent=False, h=40), h=40))
            box.add_widget(c)

    def del_doc(self, fid):
        library.remove(self.db, fid)
        self.show("library")

    def _start_dir(self):
        start = "/storage/emulated/0" if platform == "android" else os.path.expanduser("~")
        return start if os.path.isdir(start) else "/"

    def pick_file(self):
        fc = FileChooserListView(path=self._start_dir(), dirselect=False)
        box = BoxLayout(orientation="vertical", spacing=dp(GAP), padding=dp(6))
        box.add_widget(fc)
        p = self.popup(self.T("upload"), box, 0.92)

        def ok():
            if not fc.selection or not os.path.isfile(fc.selection[0]):
                return
            src = fc.selection[0]
            p.dismiss()
            self._job(lambda: library.add_file(self.db, self.indexer, self.lib_dir, src), os.path.basename(src))
        box.add_widget(self.row(self.btn(self.T("sel"), ok), self.btn(self.T("cancel"), p.dismiss, accent=False)))

    def paste_text(self):
        box = BoxLayout(orientation="vertical", spacing=dp(GAP), padding=dp(6))
        title = self.inp(self.T("title_ph"), h=48)
        body = self.inp(self.T("text_ph"), multiline=True, h=200)
        body.size_hint_y = 1
        box.add_widget(title)
        box.add_widget(body)
        p = self.popup(self.T("paste"), box, 0.85)

        def ok():
            txt = body.text.strip()
            if not txt:
                return
            p.dismiss()
            self._job(lambda: library.add_text(self.db, self.indexer, self.lib_dir, title.text, txt), title.text or "text")
        box.add_widget(self.row(self.btn(self.T("save"), ok), self.btn(self.T("cancel"), p.dismiss, accent=False)))

    def _job(self, fn, label):
        """Run one add/index job in the background and report the result in the status line."""
        def set_status(t):
            self.ui(lambda: self.status is not None and setattr(self.status, "text", sh(t)))
        set_status(f"… {label}")

        def work():
            try:
                _, res = fn()
                set_status(f'{self.T("added") if res != "failed" else self.T("failed")}: {label}')
            except Exception as e:
                set_status(f'{self.T("failed")}: {label} ({e})')
            self.ui(lambda: self.page == "library" and self.show("library"))
        threading.Thread(target=work, daemon=True).start()

    def pick_folder(self):
        fc = FileChooserListView(path=self._start_dir(), dirselect=True)
        box = BoxLayout(orientation="vertical", spacing=dp(GAP), padding=dp(6))
        box.add_widget(fc)
        p = self.popup(self.T("add"), box, 0.92)

        def ok():
            path = fc.selection[0] if fc.selection and os.path.isdir(fc.selection[0]) else fc.path
            self.db.add_folder(path)
            p.dismiss()
            self.show("library")
            self.run_index(False, [path])
        box.add_widget(self.row(self.btn(self.T("sel"), ok), self.btn(self.T("cancel"), p.dismiss, accent=False)))

    def rm_folder(self, p):
        self.db.remove_folder(p)
        self.show("library")

    def run_index(self, force, folders=None):
        if self.busy:
            return
        folders = folders or [f["path"] for f in self.db.folders()]
        self.busy = True
        self.stop_ev.clear()

        def prog(i, n, path, st):
            def u():
                if self.pb is not None:
                    self.pb.value = 100.0 * i / max(n, 1)
                    self.status.text = sh(f'{i}/{n}  ✓{st["done"]}  ↷{st["skipped"]}  ✗{st["failed"]}  {os.path.basename(path)}')
            self.ui(u)

        def work():
            for f in folders:
                if os.path.isdir(f):
                    self.indexer.index_folder(f, progress=prog, stop=self.stop_ev, force=force)
            self.busy = False
            self.ui(lambda: self.page == "library" and self.show("library"))
        threading.Thread(target=work, daemon=True).start()

    # ---------- settings ----------
    def page_settings(self):
        self.header(self.T("settings"))
        sv, box = self.scroll()
        self.body.add_widget(sv)
        box.add_widget(self.lab(self.T("ai"), 16, self.c["acc2"], True))
        key = self.inp(self.T("key"), password=True, text=self.db.get("api_key", ""))
        model = self.inp(self.T("model"), text=self.db.get("model", llm.DEFAULT_MODEL))
        box.add_widget(key)
        box.add_widget(model)

        def save():
            self.db.set("api_key", key.text.strip())
            self.db.set("model", model.text.strip() or llm.DEFAULT_MODEL)
            saved.text = sh(self.T("saved"))
        box.add_widget(self.btn(self.T("save"), save))
        saved = self.lab("", 12, self.c["acc2"])
        box.add_widget(saved)
        box.add_widget(self.lab("console.anthropic.com", 11, self.c["muted"]))
        box.add_widget(self.row(self.btn(self.T("theme"), self.toggle_theme, accent=False),
                                self.btn(self.T("lang"), self.toggle_lang, accent=False)))
        box.add_widget(self.lab(self.T("mode"), 13, self.c["muted"]))
        sp_ = Spinner(text=self.indexer.mode, values=tuple(MODES), size_hint_y=None, height=dp(46), background_normal="",
                      background_color=hx(self.c["card2"]), color=hx(self.c["text"]))
        sp_.bind(text=lambda _, v: (setattr(self.indexer, "mode", v), self.db.set("mode", v)))
        box.add_widget(sp_)
        on = self.monitor is not None
        box.add_widget(self.btn(f'{self.T("monitor")}: {self.T("on" if on else "off")}',
                                lambda: (self.set_monitor(not on), self.show("settings")), accent=False))
        box.add_widget(self.btn(self.T("wipe"), self.confirm_wipe, accent=False))
        box.add_widget(self.lab("Smart File Search AI 2.0.0", 12, self.c["muted"]))

    def toggle_theme(self):
        self.dark = not self.dark
        self.db.set("dark", "1" if self.dark else "0")
        self.render()

    def toggle_lang(self):
        self.lang = "en" if self.ar else "ar"
        self.db.set("lang", self.lang)
        self.render()

    def set_monitor(self, on):
        if on and not self.monitor:
            self.monitor = Monitor(self.db, self.indexer, 60)
            self.monitor.start()
        elif not on and self.monitor:
            self.monitor.stop()
            self.monitor = None
        self.db.set("monitor", "1" if on else "0")

    def confirm_wipe(self):
        box = BoxLayout(orientation="vertical", spacing=dp(GAP), padding=dp(8))
        p = self.popup(self.T("wipe"), box, 0.3)

        def go():
            self.db.wipe()
            library.ensure(self.db, self.lib_dir)
            self.results = []
            p.dismiss()
            self.show("settings")
        box.add_widget(self.btn(self.T("yes"), go))
        box.add_widget(self.btn(self.T("cancel"), p.dismiss, accent=False))

    def on_stop(self):
        self.stop_ev.set()
        if self.monitor:
            self.monitor.stop()


if __name__ == "__main__":
    SmartApp().run()
