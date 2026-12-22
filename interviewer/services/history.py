"""History moments: what the git history shows that the final code no longer does.

Someone who only reads the final code, or asks an AI about it, cannot see what was there
before. The author lived through it. So the strongest ownership questions point at moments
in the history (rule-based, no model):

  removed   a function or class that existed in an earlier version and is gone from main
  changed   a one-line fix: a single line replaced in a small commit, after the file existed

Only commits by the candidate's own account count when the account is known (otherwise
all commits). Each moment carries what a correct answer can be checked against: the commit
subject and the lines before and after. Commit subjects and code lines are candidate-
controlled text; they are only ever shown to the judge as data.
"""

import re

from .. import gitrepo, heuristics

_DEF = re.compile(
    r"^\s*(?:export\s+)?(?:async\s+)?(?:def|function|class|func|fn)\s+([A-Za-z_][A-Za-z0-9_]{2,})"
    r"|^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_][A-Za-z0-9_]{2,})\s*=\s*(?:async\s*)?(?:function\b|\([^)]*\)\s*=>)")
_CODE_FILE = re.compile(r"\.(py|js|mjs|cjs|ts|tsx|jsx|go|rs|java|kt|c|h|cc|cpp|hpp|rb|php|cs|swift|scala|sh)$", re.I)
_COMMENT_LINE = re.compile(r"^\s*(#|//|/\*|\*|--|<!--)")
# lines that change for no reason worth asking about: docstrings, plain strings, version bumps
_DULL_LINE = re.compile(r"^\s*(\"\"\"|'''|[\"'`])|version", re.I)
_TEST_PATH = re.compile(r"(^|/)(tests?|spec|__tests__)/|(^|/)test_[^/]*$|_test\.\w+$|\.(test|spec)\.\w+$", re.I)
_TOKEN = re.compile(r"[A-Za-z_]\w*|\d+(?:\.\d+)?|==|!=|<=|>=|&&|\|\||[<>+\-*/%]")


# Names every project has: asking why one of them went away says nothing about this project.
_PLAIN_NAME = re.compile(r"^(home|main|page|index|handler|default|component|patch|delete|example\w*)$", re.I)
_CHATTER = re.compile(r"\b(console\.|print\s*\(|log(?:ger|ging)?\.|raise\b|throw\b|getenv|process\.env)|"
                      r"^\s*(import|from)\b", re.I)


def definition(line):
    m = _DEF.match(line)
    return (m.group(1) or m.group(2)) if m else None


def _patches(repo_path, max_bytes=2000000):
    """[(sha, {path: [(op, line)]})] oldest first, from one `git log -p -U0` on main."""
    raw = gitrepo.git(repo_path, "log", "main", "--reverse", "-p", "-U0", "--no-color", "--no-renames",
                      "--format=%x1e%H")[:max_bytes].decode("utf-8", "replace")
    out = []
    for chunk in raw.split("\x1e")[1:]:
        sha, _nl, body = chunk.partition("\n")
        files, old, path, in_hunk = {}, None, None, False
        for line in body.split("\n"):
            if line.startswith("diff --git "):
                old, path, in_hunk = None, None, False
            elif not in_hunk and line.startswith("--- "):
                p = line[4:].strip()
                old = p[2:] if p.startswith("a/") else None
            elif not in_hunk and line.startswith("+++ "):
                p = line[4:].strip()
                path = p[2:] if p.startswith("b/") else old  # a deleted file keeps its old path
            elif line.startswith("@@") and path:
                in_hunk = True
                files.setdefault(path, []).append(("@", line))
            elif in_hunk and path and line[:1] in ("+", "-"):
                files[path].append((line[0], line[1:]))
        out.append((sha.strip(), files))
    return out


def _hunks(ops):
    """Split a file's diff lines into hunks of (removed lines, added lines)."""
    hunks, cur = [], ([], [])
    for op, text in ops:
        if op == "@":
            if cur[0] or cur[1]:
                hunks.append(cur)
            cur = ([], [])
        elif op == "-":
            cur[0].append(text)
        elif op == "+":
            cur[1].append(text)
    if cur[0] or cur[1]:
        hunks.append(cur)
    return hunks


def _final_defs(store, repo, files):
    names = set()
    for path in files:
        if not _CODE_FILE.search(path):
            continue
        for line in store.file_lines(repo, path) or []:
            d = definition(line)
            if d:
                names.add(d)
    return names


def _final_line(store, repo, path, text):
    """Line number of `text` in the file on main, or None."""
    want = text.strip()
    for n, line in enumerate(store.file_lines(repo, path) or [], 1):
        if line.strip() == want:
            return n
    return None


def _visible_in_final(store, repo, path, old, new):
    """True when everything the change removed still appears in the file on main, next to what
    stood beside it in the old line.

    A comment such as "with RAFT_SPEED 240 that only works below..." gives the old value away,
    so someone who only has the final code could answer the question. A removed token counts as
    visible only within 3 tokens after the word that came before it in the old line, the name it
    belonged to ("RAFT_SPEED 240", "LIMIT was 10"), not anywhere in the file: a common token such
    as 1 or i appears somewhere in almost every file without telling anything about the old line.
    """
    a, b = _TOKEN.findall(old), _TOKEN.findall(new)
    gone = [n for n, t in enumerate(a) if t not in b]
    if not gone:
        return True
    tokens = _TOKEN.findall("\n".join(store.file_lines(repo, path) or []))
    for n in gone:
        where = [k for k, t in enumerate(tokens) if t == a[n]]
        if not where:
            return False
        if n > 0 and not any(a[n - 1] in tokens[max(0, k - 3):k] for k in where):
            return False
    return True


def _change_score(old, new):
    """How telling a one-line change is: numbers and operators changed count most."""
    a, b = _TOKEN.findall(old), _TOKEN.findall(new)
    diff = [t for t in b if t not in a] + [t for t in a if t not in b]
    if not diff or len(diff) > 8:
        return 0
    if all(t in b for t in a):
        return 0  # the new line only adds to the old one, so the old line can be read off the new

    score = 1
    if any(re.match(r"\d", t) for t in diff):
        score += 2
    if any(t in ("==", "!=", "<=", ">=", "<", ">", "&&", "||", "+", "-") for t in diff):
        score += 2
    return score


def _minor(old, new):
    """A change its author may well have forgotten: message text, logging or an import. Asked about only
    when the history offers nothing better."""
    text = re.compile(r"([\"'`])(?:\\.|(?!\1).)*\1")
    return bool(_CHATTER.search(old + " " + new) or text.sub('""', old) == text.sub('""', new))


def moments(j, store):
    """History moments of one project with a repository, best first. Empty when the history is too thin."""
    from .judgement import _author_key
    repo = j["repo"]
    if not repo or not j.get("commits"):
        return []
    try:
        patches = _patches(store.repo_paths[repo])
    except (KeyError, RuntimeError):
        return []
    by_sha = dict((c["sha"], c) for c in j["commits"])
    handles = set(j.get("handles") or [])
    mine = lambda c: not handles or _author_key(c["author_email"]) in handles  # noqa: E731
    final = _final_defs(store, repo, j["index"]["files"] if j.get("index") else [])
    max_lines = heuristics.value("history_fix_max_lines")

    defined, removed, changed, seen_files = {}, {}, [], set()
    for sha, files in patches:
        c = by_sha.get(sha)
        if c is None or c["merge"]:
            continue
        small = c["added"] + c["deleted"] <= max_lines
        for path, ops in sorted(files.items()):
            if not _CODE_FILE.search(path):
                continue
            existed = path in seen_files
            seen_files.add(path)
            for op, text in ops:
                d = definition(text) if op in ("+", "-") else None
                if d and op == "+":
                    defined.setdefault(d, (sha, path))
                    removed.pop(d, None)
                elif d and op == "-" and d in defined and d not in final:
                    removed[d] = (sha, path)
            if not (existed and small and mine(c)):
                continue
            for old_lines, new_lines in _hunks(ops):
                if len(old_lines) != 1 or len(new_lines) != 1:
                    continue
                old, new = old_lines[0].strip(), new_lines[0].strip()
                if not (8 <= len(new) <= 140 and 8 <= len(old) <= 140) or old == new:
                    continue
                if _COMMENT_LINE.match(new) or _COMMENT_LINE.match(old) or _DULL_LINE.search(old + " " + new):
                    continue
                if _TEST_PATH.search(path):
                    continue
                score = _change_score(old, new)
                if score and not _visible_in_final(store, repo, path, old, new):
                    changed.append({"kind": "changed", "sha": sha, "subject": c["subject"], "path": path,
                                    "old": old, "new": new, "score": score, "minor": _minor(old, new),
                                    "timestamp": c["timestamp"],
                                    "line": _final_line(store, repo, path, new)})
    out = []
    for name, (sha, path) in sorted(removed.items(), key=lambda kv: (by_sha[kv[1][0]]["timestamp"], kv[0])):
        c = by_sha[sha]
        if mine(c) and not name.lower().startswith("test") and not name.endswith("Test") \
                and not _TEST_PATH.search(path) and not _PLAIN_NAME.match(name):
            out.append({"kind": "removed", "sha": sha, "subject": c["subject"], "path": path, "name": name,
                        "added_in": defined[name][0], "timestamp": c["timestamp"]})
    # one-line fixes: most telling first, then the newest; the line still on main is preferred
    changed.sort(key=lambda m: (m["minor"], -m["score"], m["line"] is None, -m["timestamp"], m["path"]))
    return out[:2] + changed[:2]


def question_items(j, store, priority):
    """Backlog items for the best history moments of one project (at most one of each kind)."""
    items, kinds = [], set()
    for m in moments(j, store):
        if m["kind"] in kinds:
            continue
        kinds.add(m["kind"])
        sha7 = m["sha"][:7]
        ev = [store.commit(j["repo"], m["sha"][:12])]
        if m["kind"] == "removed":
            q = ("An earlier version of %s had `%s` in %s, and commit %s removed it. What did it do, and why did you "
                 "take it out?" % (j["name"], m["name"], m["path"], sha7))
            expect = ("History fact: commit %s (subject: \"%s\") removed `%s` from %s; it was added in commit %s. "
                      "A good answer says what `%s` did and why it was dropped, consistent with that commit."
                      % (sha7, m["subject"][:120], m["name"], m["path"], m["added_in"][:7], m["name"]))
            diff = "%s %s\nremoved: %s (from %s)" % (sha7, m["subject"][:120], m["name"], m["path"])
            follow = "What went wrong or got in the way in %s before you removed `%s`?" % (j["name"], m["name"])
            level, why = 3, "Only the author knows why a part that is no longer in the code was removed."
        else:
            # The old line is left out of the question on purpose: shown both lines, anyone can explain
            # the change from the question alone. Only the person who made it remembers what was there.
            q = ("Commit %s changed one line of %s; it now reads `%s`. What did that line do before the change, "
                 "and why did you change it?" % (sha7, m["path"], m["new"]))
            expect = ("History fact: commit %s (subject: \"%s\") replaced `%s` with `%s` in %s. The question shows "
                      "only the new line. A correct answer recalls what the old line did (`%s`) and why it changed. "
                      "An answer that only explains the new line, or guesses in general terms without the old "
                      "behaviour, does not show the history and is at most partly correct."
                      % (sha7, m["subject"][:120], m["old"], m["new"], m["path"], m["old"]))
            diff = "%s %s\n%s\n- %s\n+ %s" % (sha7, m["subject"][:120], m["path"], m["old"], m["new"])
            if m.get("line"):
                ev.append(store.code(j["repo"], m["path"], m["line"], m["line"]))
            follow = "What did you see go wrong in %s that made you change that line of %s?" % (j["name"], m["path"])
            level, why = 2, "The final code shows only the fixed line; the author remembers what it was before."
        items.append({"area": "ownership", "level": level, "project": j["name"], "repo": j["repo"],
                      "kind": "history:" + m["kind"], "priority": priority - len(items), "question": q,
                      "reason": why, "expect": expect, "follow": follow, "diff": diff, "evidence": ev})
    return items


def diff_chunk(item):
    """The history moment behind a question, as an excerpt the judge sees next to the code."""
    if not item.get("diff"):
        return None
    lines = item["diff"].split("\n")
    return {"id": "%s#diff" % item.get("repo"), "path": "git show", "start": 1, "end": len(lines),
            "text": item["diff"], "doc": False}
