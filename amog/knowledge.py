"""The knowledge folder: search by keywords and by meaning, and AMOG's own notes."""

import re
import sqlite3
from datetime import date

import requests

from amog import config, patterns, research, storage


def read_document(path):
    """The text of a PDF, Word (.docx) or plain-text file; raises an error if it can't be read."""
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        from pypdf import PdfReader

        return "\n\n".join(page.extract_text() or "" for page in PdfReader(path).pages)
    if suffix == ".docx":
        import docx

        blocks = []
        for block in docx.Document(path).iter_inner_content():  # paragraphs and tables, in page order
            if hasattr(block, "rows"):
                blocks += [" | ".join(cell.text.strip() for cell in row.cells) for row in block.rows]
            else:
                blocks.append(block.text)
        return "\n".join(blocks)
    data = path.read_bytes()
    if b"\0" in data[:8192]:  # .doc, .xlsx, .pptx, images...: binary, would reach the model as garbage
        raise ValueError("this file type isn't supported. Use a PDF, a Word .docx or a text file")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")  # older Windows text files


def knowledge_chunks(text, size=1200):
    """Split text into pieces of about `size` characters, at paragraph breaks where possible."""
    chunks, current = [], ""
    for block in re.split(r"\n\s*\n", text):
        para = block
        if len(current) + len(para) > size:
            chunks.append(current)
            current = ""
        while len(para) > size:  # one huge paragraph, e.g. a cleaned web page
            cut = para.rfind(" ", 0, size) + 1 or size
            chunks.append(para[:cut])
            para = para[cut:]
        current += para + "\n\n"
    chunks.append(current)
    return [c.strip() for c in chunks if c.strip()]


def embed(texts):
    """Vectors for the texts, or None if the model isn't there; keyword search still works without it."""
    try:
        r = requests.post(
            config.EMBED_URL,
            timeout=120,
            json={"model": config.EMBED_MODEL, "input": texts, "options": {"num_gpu": 0}, "keep_alive": "30m"},
        )
        r.raise_for_status()
        return r.json()["embeddings"]
    except (requests.RequestException, KeyError, ValueError):
        return None


def embed_new_chunks(db):
    """Add vectors for chunks that have none, including ones indexed before the model was installed."""
    import numpy as np

    while True:
        rows = db.execute(
            "SELECT rowid, path, text FROM chunks WHERE rowid NOT IN (SELECT chunk FROM vectors) LIMIT 32"
        ).fetchall()
        if not rows:
            return
        vectors = embed([f"search_document: {path}\n{text}" for _, path, text in rows])
        if not vectors:
            return
        db.executemany(
            "INSERT INTO vectors (chunk, vec) VALUES (?, ?)",
            [(row[0], np.asarray(v, dtype=np.float32).tobytes()) for row, v in zip(rows, vectors, strict=False)],
        )
        db.commit()


def meaning_matches(db, query, limit):
    """[(closeness 0 to 1, chunk id), ...] closest first; empty if the model isn't there."""
    import numpy as np

    vector = embed([f"search_query: {query}"])
    rows = db.execute("SELECT chunk, vec FROM vectors").fetchall()
    if not vector or not rows:
        return []
    question = np.asarray(vector[0], dtype=np.float32)
    matrix = np.stack([np.frombuffer(vec, dtype=np.float32) for _, vec in rows])
    scores = matrix @ question / (np.linalg.norm(matrix, axis=1) * np.linalg.norm(question) + 1e-9)
    best = np.argsort(-scores)[:limit]
    return [(float(scores[i]), rows[i][0]) for i in best]


def sync_knowledge(db):
    """Bring the search index up to date with the knowledge folder; only new or changed files are read."""
    files = {
        p.relative_to(storage.paths.knowledge_dir).as_posix(): p
        for p in storage.paths.knowledge_dir.rglob("*")
        if p.is_file()
    }
    known = dict(db.execute("SELECT path, stamp FROM files"))
    for name in known.keys() - files.keys():
        db.execute("DELETE FROM vectors WHERE chunk IN (SELECT rowid FROM chunks WHERE path = ?)", (name,))
        db.execute("DELETE FROM chunks WHERE path = ?", (name,))
        db.execute("DELETE FROM files WHERE path = ?", (name,))
    for name, path in files.items():
        info = path.stat()
        stamp = f"{info.st_mtime_ns}:{info.st_size}"
        if known.get(name) == stamp:
            continue
        print(f"bot> Reading {name} into my knowledge...")
        try:
            text = read_document(path)
            if path.suffix.lower() in (".html", ".htm"):
                text = research.clean_html(research.strip_scripts(text))
        except Exception as e:  # unsupported, damaged, password-protected: remember it, so we only say this once
            print(f"bot> Skipping {name}: {e}")
            text = ""
        db.execute("DELETE FROM vectors WHERE chunk IN (SELECT rowid FROM chunks WHERE path = ?)", (name,))
        db.execute("DELETE FROM chunks WHERE path = ?", (name,))
        db.executemany("INSERT INTO chunks (path, text) VALUES (?, ?)", [(name, c) for c in knowledge_chunks(text)])
        db.execute("INSERT OR REPLACE INTO files (path, stamp) VALUES (?, ?)", (name, stamp))
        db.commit()  # file by file, so an interrupted first run keeps what it has read
    db.commit()
    embed_new_chunks(db)
    return len(files)


def open_knowledge():
    storage.paths.knowledge_dir.mkdir(exist_ok=True)
    db = sqlite3.connect(storage.paths.knowledge_index)
    old = db.execute("SELECT sql FROM sqlite_master WHERE name = 'chunks'").fetchone()
    if old and "UNINDEXED" in old[0]:  # an index from before file names were searchable: rebuild it from the folder
        db.executescript("DROP TABLE chunks; DROP TABLE files;")
    db.execute("CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, stamp TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS vectors (chunk INTEGER PRIMARY KEY, vec BLOB)")
    # The path is searched too, so "my budget" finds budget.csv.
    db.execute(
        "CREATE VIRTUAL TABLE IF NOT EXISTS chunks USING fts5(path, text, tokenize='porter unicode61 "
        "remove_diacritics 2')"
    )
    return db


def search_knowledge(query, limit=5, meaning_only=False):
    """The best matching [(file name, excerpt), ...] from the knowledge folder, by keywords and by meaning."""
    words = re.findall(r"\w+", query)
    if not words:
        return []
    try:
        db = open_knowledge()
        try:
            sync_knowledge(db)
            enough = config.MEANING_MATCH_UNASKED if meaning_only else config.MEANING_MATCH_SEARCH
            close = [chunk for score, chunk in meaning_matches(db, query, limit) if score >= enough]
            exact = []
            if not meaning_only:
                # Quoted words joined by OR: raw text would trip over FTS operators like - or AND.
                match = " OR ".join(f'"{w}"' for w in words)
                exact = [
                    row[0]
                    for row in db.execute(
                        "SELECT rowid FROM chunks WHERE chunks MATCH ? ORDER BY rank LIMIT ?", (match, limit)
                    )
                ]
            # Reciprocal rank fusion: a chunk near the top of either list, or both, comes first.
            ranked = {}
            for found in (exact, close):
                for position, chunk in enumerate(found):
                    ranked[chunk] = ranked.get(chunk, 0) + 1 / (60 + position)
            ids = sorted(ranked, key=ranked.get, reverse=True)[:limit]
            rows = [db.execute("SELECT path, text FROM chunks WHERE rowid = ?", (chunk,)).fetchone() for chunk in ids]
            return [tuple(row) for row in rows if row]
        finally:
            db.close()
    except sqlite3.Error as e:  # a damaged index mustn't break the chat; deleting the file rebuilds it
        print(
            f"bot> My knowledge index has a problem ({e}). Delete {storage.paths.knowledge_index.name} to rebuild it."
        )
        return []


def relevant_knowledge(text):
    """Excerpts sharing at least two uncommon words with a message; the model doesn't always think to look."""
    words = {w for w in re.findall(r"\w{5,}", text.lower()) if w not in patterns.COMMON_WORDS}
    hits = search_knowledge(" ".join(words), limit=3) if len(words) >= 2 else []
    # w[:5] as a rough stem, so "generators" still counts for "generator".
    good = [(file, t) for file, t in hits if sum(w[:5] in f"{file} {t}".lower() for w in words) >= 2]
    return "\n\n".join(
        f"[{file}]\n{t}"
        for file, t in good + [h for h in search_knowledge(text, 3, meaning_only=True) if h not in good]
    )


def knowledge_files(limit=40):
    """A short description of what's in the folder, so the model knows when it's worth looking there."""
    names = sorted(
        p.relative_to(storage.paths.knowledge_dir).as_posix()
        for p in storage.paths.knowledge_dir.rglob("*")
        if p.is_file()
    )
    more = f" and {len(names) - limit} more" if len(names) > limit else ""
    return ", ".join(names[:limit]) + more


def save_note(title, content):
    """Add to a note in knowledge/notes, never overwriting what is there. Returns the note's file name."""
    # The prefix also keeps Windows' reserved names (con, nul...) out, and the slug keeps paths out of the folder.
    slug = re.sub(r"[^\w-]+", "-", title.lower()).strip("-")[:60] or "untitled"
    notes = storage.paths.knowledge_dir / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    path = notes / f"note-{slug}.md"
    with path.open("a", encoding="utf-8") as f:
        f.write(f"# {title}\n\nSaved by AMOG on {date.today()}\n\n{content.strip()}\n\n")
    return path.name
