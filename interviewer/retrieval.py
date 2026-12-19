"""Code chunks and a small deterministic BM25 search over them.

Files on main are cut into fixed windows of lines. Each chunk gets a short id
("c12"). Prompts show chunks with their ids and line numbers; a model answers by
naming ids, and the caller turns an id back into a code evidence object. So a
model can point at code but can never invent a path or a line range.
"""

import math
import os
import re

CHUNK_LINES = 30
MAX_FILE_LINES = 3000
SKIP_FILES = re.compile(
    r"(^|/)(package-lock\.json|yarn\.lock|pnpm-lock\.yaml|poetry\.lock|Cargo\.lock|go\.sum)$"
    r"|\.min\.(js|css)$|\.(png|jpe?g|gif|ico|svg|pdf|zip|gz|jar|class|o|so|exe|woff2?|ttf|map)$",
    re.IGNORECASE,
)
DOC_FILES = re.compile(r"(^|/)readme[^/]*$|\.(md|rst|txt)$|(^|/)docs?/|(^|/)LICENSE", re.IGNORECASE)
_TOKEN = re.compile(r"[A-Za-z][a-z]+|[A-Z]+(?![a-z])|\d+")
STOP = set("""a an the and or of to in on for with by from as at is are was be it its this that these those
into using use used only so than then not no can each per my our we i you they their your which when what how
added built wrote made implemented designed found fixed""".split())


def tokens(text):
    return [t.lower() for t in _TOKEN.findall(text) if t.lower() not in STOP and len(t) > 1]


class CodeIndex(object):
    def __init__(self, repo, files, store):
        self.repo = repo
        self.chunks = []
        for path in files:
            if SKIP_FILES.search(path):
                continue
            lines = store.file_lines(repo, path)
            if not lines:
                continue
            lines = lines[:MAX_FILE_LINES]
            for start in range(0, len(lines), CHUNK_LINES):
                part = lines[start:start + CHUNK_LINES]
                if not any(l.strip() for l in part):
                    continue
                self.chunks.append({
                    "id": "%s#%d" % (repo, len(self.chunks) + 1),
                    "path": path, "start": start + 1, "end": start + len(part),
                    "text": "\n".join(part), "doc": bool(DOC_FILES.search(path)),
                    "tokens": tokens(path.replace("/", " ") + " " + "\n".join(part)),
                })
        self._df = {}
        for c in self.chunks:
            for t in set(c["tokens"]):
                self._df[t] = self._df.get(t, 0) + 1
        self._avg = (sum(len(c["tokens"]) for c in self.chunks) / float(len(self.chunks))) if self.chunks else 1.0

    def by_id(self, chunk_id):
        for c in self.chunks:
            if c["id"] == chunk_id:
                return c
        return None

    def search(self, query, k=4, include_docs=False):
        """Top k chunks for a query (BM25, k1=1.2, b=0.75); ties broken by chunk order."""
        q = set(tokens(query))
        n = float(len(self.chunks)) or 1.0
        scored = []
        for order, c in enumerate(self.chunks):
            if c["doc"] and not include_docs:
                continue
            tf = {}
            for t in c["tokens"]:
                if t in q:
                    tf[t] = tf.get(t, 0) + 1
            if not tf:
                continue
            score = 0.0
            length = len(c["tokens"])
            for t, f in tf.items():
                idf = math.log(1 + (n - self._df[t] + 0.5) / (self._df[t] + 0.5))
                score += idf * f * 2.2 / (f + 1.2 * (0.25 + 0.75 * length / self._avg))
            scored.append((-score, order, c))
        scored.sort(key=lambda x: (x[0], x[1]))
        return [c for _s, _o, c in scored[:k]]

    def overview_chunks(self, k=8):
        """Chunks that best show what the code is: the opening window of the largest source files."""
        firsts = {}
        sizes = {}
        for c in self.chunks:
            if c["doc"]:
                continue
            sizes[c["path"]] = max(sizes.get(c["path"], 0), c["end"])
            if c["start"] == 1:
                firsts[c["path"]] = c
        test = re.compile(r"(^|/)tests?/|test_|_test\.|\.test\.|Test\.", re.IGNORECASE)
        paths = sorted(firsts, key=lambda p: (bool(test.search(p)), -sizes[p], p))
        return [firsts[p] for p in paths[:k]]


def render(chunks, max_chars=2400):
    """Chunks as prompt text with ids and line numbers. Each chunk is cut to max_chars."""
    out = []
    for c in chunks:
        body = []
        for i, line in enumerate(c["text"].split("\n"), c["start"]):
            body.append("%4d| %s" % (i, line[:200]))
        text = "\n".join(body)[:max_chars]
        out.append("[%s] %s lines %d-%d\n%s" % (c["id"], c["path"], c["start"], c["end"], text))
    return "\n\n".join(out)


def tree(files, limit=80):
    shown = files[:limit]
    more = len(files) - len(shown)
    return "\n".join(shown) + ("\n... and %d more file(s)" % more if more > 0 else "")


def ext_of(path):
    return os.path.splitext(path)[1].lower()
