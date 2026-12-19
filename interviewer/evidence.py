"""Evidence objects that are checked before they leave the system.

Models never write citations. Services build evidence through an EvidenceStore,
which only returns an object when it resolves against the real source in the same
way the harness checks it; otherwise it returns None and the caller drops it.
"""

import re

from . import gitrepo

_SPACE_RUN = re.compile(r"[ \t\r\n]+")
_COMMIT = re.compile(r"[0-9a-f]{7,40}")


def normalize(text):
    """Same normalisation as the harness: runs of spaces, tabs and line breaks become one space."""
    return _SPACE_RUN.sub(" ", text).strip(" ")


def read_text(path):
    with open(path, "rb") as handle:
        return handle.read().decode("utf-8", "replace")


class EvidenceStore(object):
    def __init__(self, resume_text, jd_text, repos, build_results):
        self.resume = normalize(resume_text)
        self.jd = normalize(jd_text)
        self.repo_paths = dict((r["name"], r["path"]) for r in repos)
        self.builds = {}
        for result in build_results:
            texts = []
            for key in ("build_log_path", "run_output_path"):
                if result.get(key):
                    try:
                        texts.append(normalize(read_text(result[key])))
                    except OSError:
                        pass
            self.builds[result["repo"]] = texts
        self.answers = {}
        self._lines = {}
        self._commits = {}

    # ---- sources -------------------------------------------------------
    def file_lines(self, repo, path):
        key = (repo, path)
        if key not in self._lines:
            try:
                data = gitrepo.blob(self.repo_paths[repo], path)
                self._lines[key] = None if gitrepo.is_binary(data) else gitrepo.lines_of(data)
            except (KeyError, RuntimeError):
                self._lines[key] = None
        return self._lines[key]

    def commit_ids(self, repo):
        if repo not in self._commits:
            try:
                out = gitrepo.git(self.repo_paths[repo], "rev-list", "main").decode("ascii")
                self._commits[repo] = set(out.split())
            except (KeyError, RuntimeError):
                self._commits[repo] = set()
        return self._commits[repo]

    def add_answer(self, turn, text):
        self.answers[turn] = text

    # ---- builders: each returns a valid evidence dict or None ----------
    def code(self, repo, path, start, end):
        lines = self.file_lines(repo, path)
        if not lines:
            return None
        start = max(1, int(start))
        end = min(len(lines), int(end))
        if end < start:
            return None
        return {"type": "code", "repo": repo, "path": path, "start_line": start, "end_line": end}

    def commit(self, repo, sha):
        if not isinstance(sha, str) or not _COMMIT.fullmatch(sha):
            return None
        if not any(c.startswith(sha) for c in self.commit_ids(repo)):
            return None
        return {"type": "commit", "repo": repo, "commit": sha}

    def build(self, repo, quote=None):
        if repo not in self.builds:
            return None
        if quote is None:
            return {"type": "build", "repo": repo}
        q = normalize(quote)
        if q and any(q in text for text in self.builds[repo]):
            return {"type": "build", "repo": repo, "quote": quote}
        return None

    def resume_quote(self, quote):
        q = normalize(quote)
        return {"type": "resume", "quote": quote} if q and q in self.resume else None

    def jd_quote(self, quote):
        q = normalize(quote)
        return {"type": "job_description", "quote": quote} if q and q in self.jd else None

    def answer(self, turn, quote):
        q = normalize(quote)
        text = self.answers.get(turn)
        if not q or text is None or q not in normalize(text):
            return None
        return {"type": "answer", "turn": turn, "quote": quote}


def clean(items):
    """Drop unresolved (None) evidence and exact duplicates, keeping order."""
    seen = set()
    out = []
    for item in items:
        if item is None:
            continue
        key = tuple(sorted(item.items()))
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out
