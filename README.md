# Smart File Search AI 2.0

Upload PDFs, documents or pasted text, then ask questions. The app finds the best passages locally (SQLite FTS5 + BM25 + TF-IDF),
then an online LLM (Anthropic API) answers from those passages and shows numbered sources. Arabic and English UI.

## Run on desktop
`pip install -r requirements.txt` then `python main.py`. Open **Settings**, paste your Anthropic API key, then **Library** → upload / paste, then ask in **Assistant**.

## Publish + build the APK
1. Create a NEW GitHub token (repo scope). Never share it in chat.
2. `GH_USER=you GH_TOKEN=xxxx ./push.sh`
3. GitHub → Actions → *Build Android APK* (30–60 min first time). The APK is attached to the **latest** release and to the run artifacts.

## Notes
- Your question and the retrieved passages are sent to the Anthropic API; nothing else leaves the device. The key is stored only in the app database.
- Scanned (image-only) PDFs have no text layer and are not supported. Old `.doc`/`.xls` are not supported.
- The UI and APK build were not run on a device in this environment; the engine and AI pipeline are covered by `python -m unittest discover -s tests`.
- Arabic text inside Kivy input boxes may show disconnected letters (Kivy limitation).
