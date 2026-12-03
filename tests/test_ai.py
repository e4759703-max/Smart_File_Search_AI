import json
import os
import tempfile
import unittest
import urllib.error

from sfs import ai, library, llm
from sfs.database import DB
from sfs.indexing import Indexer
from sfs.search_engine import SearchEngine


def fake(text="answer [1]", store=None):
    def op(req):
        if store is not None:
            store.append(json.loads(req.data))
        return json.dumps({"content": [{"type": "text", "text": text}]}).encode()
    return op


class AITests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.db = DB(os.path.join(self.d, "i.db"))
        self.ix, self.eng = Indexer(self.db), SearchEngine(self.db)
        self.lib = os.path.join(self.d, "lib")

    def test_llm_needs_key(self):
        with self.assertRaises(llm.LLMError):
            llm.chat("", [dict(role="user", content="x")])

    def test_llm_parses_reply_and_sends_headers(self):
        seen = []
        out = llm.chat("k", [dict(role="user", content="hi")], opener=lambda r: (seen.append(r), fake("hello")(r))[1])
        self.assertEqual(out, "hello")
        self.assertEqual(seen[0].get_header("X-api-key"), "k")

    def test_llm_network_error(self):
        def boom(_):
            raise urllib.error.URLError("down")
        with self.assertRaises(llm.LLMError):
            llm.chat("k", [dict(role="user", content="hi")], opener=boom)

    def test_library_text_and_file(self):
        p, st = library.add_text(self.db, self.ix, self.lib, "My note", "Cats sleep a lot.")
        self.assertEqual(st, "done")
        src = os.path.join(self.d, "a.txt")
        open(src, "w").write("Dogs bark loudly.")
        library.add_file(self.db, self.ix, self.lib, src)
        self.assertEqual(len(library.docs(self.db, self.lib)), 2)
        library.remove(self.db, library.docs(self.db, self.lib)[0]["id"])
        self.assertEqual(len(library.docs(self.db, self.lib)), 1)

    def test_answer_uses_sources(self):
        library.add_text(self.db, self.ix, self.lib, "py", "Python lists are mutable sequences.")
        calls = []
        r = ai.answer(self.eng, self.db, "are python lists mutable?", [], "k", opener=fake(store=calls))
        self.assertFalse(r["empty"])
        self.assertEqual(r["sources"][0]["name"], "py.txt")
        self.assertIn("mutable sequences", calls[-1]["messages"][-1]["content"])

    def test_small_library_fallback_and_empty(self):
        r = ai.answer(self.eng, self.db, "anything", [], "k", expand=False, opener=fake())
        self.assertTrue(r["empty"])
        library.add_text(self.db, self.ix, self.lib, "doc", "Completely unrelated words here.")
        r = ai.answer(self.eng, self.db, "zzzz qqqq", [], "k", expand=False, opener=fake())
        self.assertFalse(r["empty"])


if __name__ == "__main__":
    unittest.main()
