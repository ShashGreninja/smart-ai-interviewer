"""History moments: what the git history shows that the final code no longer does.

Someone who only reads the final code, or asks an AI about it, cannot see what was there
before. The author lived through it. So the strongest ownership questions point at moments
in the history (rule-based, no model):

  removed   a function or class that existed in an earlier version of a file and is gone from main,
            with no other definition put in its place and its code not moved elsewhere
  changed   a one-line fix: a single line replaced in a small commit, after the file existed

Neither is asked about when a comment or README on main tells the story itself ("the first version
kept one big list"): then someone who only has the final code can answer too.

Only commits by the candidate's own account count when the account is known (otherwise
all commits). Each moment carries what a correct answer can be checked against: the commit
subject and the lines before and after. Commit subjects and code lines are candidate-
controlled text; they are only ever shown to the judge as data.
"""

import hashlib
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


def _final_lines(store, repo, files):
    """Every code line on main without its indentation, to see whether removed code only moved."""
    return set(line.strip() for path in files if _CODE_FILE.search(path) for line in store.file_lines(repo, path) or [])


def _body(removed_lines, name):
    """The lines of a removed definition below its first line, up to the next definition."""
    out, inside = [], False
    for line in removed_lines:
        d = definition(line)
        if d:
            inside = d == name
        elif inside and len(line.strip()) > 8:
            out.append(line.strip())
    return out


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


# Comments and READMEs that tell the project's own past: "the first version kept one big list".
_PAST = re.compile(r"\b(?:(?:first|earlier|old|older|previous|original) (?:versions?|code|design)|used to|originally|"
                   r"previously|before (?:this|that)|at first|no longer|any ?more|(?:was|were|got) (?:replaced|removed))\b", re.I)
_PROSE_FILE = re.compile(r"\.(md|txt|rst)$", re.I)
_PASSAGE_LINES = 6
_FILLER = frozenset("instead with from into this that when each make have only also than then them they".split())


def _words(text):
    """Lower-case words of code or prose, names split at _ and capitals, plural s dropped."""
    parts = re.findall(r"[A-Z]?[a-z]{2,}|[A-Z]{2,}", text)
    return set(w.lower()[:-1] if len(w) > 4 and w.lower().endswith("s") else w.lower() for w in parts)


def _told_passages(store, repo, files):
    """The word sets of every passage on main that talks about how the project used to be."""
    out = []
    for path in files:
        if not (_CODE_FILE.search(path) or _PROSE_FILE.search(path)):
            continue
        lines = store.file_lines(repo, path) or []
        for n, line in enumerate(lines):
            if _PAST.search(line):
                out.append(_words("\n".join(lines[max(0, n - 1):n + _PASSAGE_LINES])))
    return out


def _told(passages, words, least):
    """True when one such passage names enough of what is gone: then reading the final code is enough to answer."""
    need = min(least, len(words))
    return bool(words) and any(len(words & p) >= need for p in passages)


def _subject_told(passages, subject):
    """The passage tells what this commit did, so its reason can be read there as well."""
    words = set(w for w in _words(subject) if len(w) > 3 and w not in _FILLER)
    return len(words) >= 3 and _told(passages, words, 3)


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
    present = set(j["index"]["files"] if j.get("index") else [])
    told = _told_passages(store, repo, sorted(present))
    on_main = _final_lines(store, repo, present)

    defined, removed, changed, seen_files, replaced = {}, {}, [], set(), set()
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
            for old_lines, new_lines in _hunks(ops):
                # A new definition in the very same place: a rename or rewrite, and the final code shows what
                # the old part became ("read_json" is now "read_note"), so its past can be guessed.
                for name in filter(None, map(definition, old_lines)):
                    body = _body(old_lines, name)
                    moved = sum(1 for t in body if t in on_main)
                    if any(definition(t) for t in new_lines) or (body and 2 * moved >= len(body)):
                        replaced.add((sha, name))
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
                gone = _words(old) - _words(new)
                if score and not _visible_in_final(store, repo, path, old, new) and not (len(gone) > 1 and _told(told, gone, 2)) \
                        and not _subject_told(told, c["subject"]):
                    changed.append({"kind": "changed", "sha": sha, "subject": c["subject"], "path": path,
                                    "old": old, "new": new, "score": score, "minor": _minor(old, new),
                                    "timestamp": c["timestamp"],
                                    "line": _final_line(store, repo, path, new)})
    out = []
    for name, (sha, path) in sorted(removed.items(), key=lambda kv: (by_sha[kv[1][0]]["timestamp"], kv[0])):
        c = by_sha[sha]
        if mine(c) and not name.lower().startswith("test") and not name.endswith("Test") \
                and not _TEST_PATH.search(path) and not _PLAIN_NAME.match(name) \
                and path in present and (sha, name) not in replaced \
                and not re.search(r"\b%s\b" % re.escape(name), "\n".join(store.file_lines(repo, path) or [])) \
                and not _told(told, _words(name), 9) \
                and not _subject_told(told, c["subject"]):
            # (when the whole file went away its parts mostly moved, and the final code shows where to)
            out.append({"kind": "removed", "sha": sha, "subject": c["subject"], "path": path, "name": name,
                        "added_in": defined[name][0], "timestamp": c["timestamp"]})
    # one-line fixes: most telling first, then the newest; the line still on main is preferred
    changed.sort(key=lambda m: (m["minor"], -m["score"], m["line"] is None, -m["timestamp"], m["path"]))
    return out[:2] + changed[:2]


def question_items(j, store, priority):
    """Backlog items for the best history moments of one project (at most one of each kind)."""
    items, kinds = [], set()
    if "moments" not in j:
        j["moments"] = moments(j, store)
    for m in j["moments"]:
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


# ---- the timeline question -------------------------------------------------

LETTERS = "ABCDEFG"
# Subjects that say when they happened, say nothing, or are addressed to a reviewer.
_TIMED_SUBJECT = re.compile(r"^(?:start|begin)|\b(readme|license|gitignore|initial|first|second|last|final(?:ly)?|"
                            r"again|version|release|typo|merge|wip|v?\d+\.\d+|v\d+|day \d+|week \d+)\b", re.I)


def swaps(order, truth):
    """Pairs of letters that stand the other way round in `order` than in `truth` (Kendall tau distance)."""
    pos = dict((c, n) for n, c in enumerate(order))
    return sum(1 for i in range(len(truth)) for k in range(i + 1, len(truth)) if pos[truth[i]] > pos[truth[k]])


def parse_order(text, truth):
    """The order an answer gives, as a string of letters, or None when it does not name each letter once.
    A lone "A" or "a" may be the article, so letters written next to each other are looked for first."""
    n, wanted = len(truth), sorted(truth)
    for word in re.findall(r"\b[A-Za-z]{%d}\b" % n, text):
        if sorted(word.upper()) == wanted and (word.isupper() or word.islower()):
            return word.upper()
    letter = r"[\(\"'`]?([%s])[\)\"'`]?" % (truth + truth.lower())
    gap = r"(?:\s*(?:,|;|>|->|\u2192|-|\.|then|and|and then|next|,\s*then|,\s*and|,\s*and then|,\s*next|before)\s*|\s+)"
    run = re.search(r"(?<![A-Za-z0-9'])" + gap.join([letter] * n) + r"(?![A-Za-z0-9'])", text)
    if run and sorted("".join(run.groups()).upper()) == wanted:
        return "".join(run.groups()).upper()
    seen = []
    for c in re.findall(r"(?<![A-Za-z0-9'])([%s])(?![A-Za-z0-9'])" % truth, text):
        if c not in seen:
            seen.append(c)
    return "".join(seen) if sorted(seen) == wanted else None


def timeline(j, store):
    """The timeline question of one project, or None: five of the candidate's own changes from five
    different days, to be put in order. Used only when the history has no removed part or one-line fix.

    What it can show is limited: chance alone rarely passes (timeline_max_swaps), but the subjects and the final
    code can give the order away. So it is a sign for the interviewer and never decides a verdict (report.py)."""
    from .judgement import INJECTION, _author_key
    from .questions import PERSONAL
    size = heuristics.value("timeline_changes")
    if not j["repo"] or not j.get("commits"):
        return None
    handles = set(j.get("handles") or [])
    days = {}
    for c in j["commits"]:
        subject = " ".join(c["subject"].split())
        if c["merge"] or not c["files"] or (handles and _author_key(c["author_email"]) not in handles):
            continue
        if not any(_CODE_FILE.search(f) and not _TEST_PATH.search(f) for f in c["files"]):
            continue
        if not 10 <= len(subject) <= 90 or _TIMED_SUBJECT.search(subject) or INJECTION.search(subject) \
                or PERSONAL.search(subject) or subject in [d["subject"] for d in days.values()]:
            continue
        days.setdefault(c["date"], dict(c, subject=subject))
    picked = [days[d] for d in sorted(days)]
    if len(picked) < size:
        return None
    picked = [picked[int(round(n * (len(picked) - 1) / float(size - 1)))] for n in range(size)]
    letters = LETTERS[:size]
    pairs = size * (size - 1) // 2
    limit = heuristics.value("timeline_max_swaps")
    shown = truth = None
    for salt in range(200):  # a fixed shuffle; reading the letters forwards or backwards must not pass
        shown = sorted(picked, key=lambda c: hashlib.sha1(("%d %s" % (salt, c["sha"])).encode("ascii")).hexdigest())
        truth = "".join(letters[shown.index(c)] for c in picked)
        if limit + 2 <= swaps(letters, truth) <= pairs - limit - 2:
            break
    else:
        return None
    return {"truth": truth, "subjects": [c["subject"] for c in shown],
            "evidence": [store.commit(j["repo"], c["sha"][:12]) for c in shown]}


def timeline_item(j, t, priority):
    """The backlog item for a timeline question. The evidence is listed in the shown order, not the real one."""
    n = len(t["truth"])
    return {"area": "ownership", "level": 2, "project": j["name"], "repo": j["repo"], "kind": "timeline",
            "priority": priority, "limit": 700, "timeline": t["truth"], "evidence": t["evidence"],
            "question": "Put these %d changes to %s in the order you made them, and answer with the letters, oldest "
                        "first: %s." % (n, j["name"], "; ".join(
                            "%s) %s" % (l, s.rstrip(".;")) for l, s in zip(LETTERS, t["subjects"]))),
            "reason": "The final code does not say what came first. The AI model on this system could not order them "
                      "from the code." if t.get("tried") else
                      "The final code does not say what came first; the person who built it lived through it."}


def timeline_request(j, t, code_index):
    """Can the model order the changes from the final code alone? Then so can anyone who asks one."""
    from .. import prompts, retrieval
    chunks = code_index.overview_chunks(6)
    user = prompts.TIMELINE.format(
        count=len(t["truth"]),
        changes=prompts.data("\n".join("%s) %s" % (l, s) for l, s in zip(LETTERS, t["subjects"])), "CHANGES"),
        chunks=prompts.data(retrieval.render(chunks, max_chars=1600), "CODE"))
    return {"system": prompts.SYSTEM, "user": user, "max_tokens": 200}


def model_can_order(text, t):
    from ..llm import parse_json
    order = str((parse_json(text) or {}).get("order") or "")
    order = parse_order(order, t["truth"])
    return order is not None and swaps(order, t["truth"]) <= heuristics.value("timeline_max_swaps")


def diff_chunk(item):
    """The history moment behind a question, as an excerpt the judge sees next to the code."""
    if not item.get("diff"):
        return None
    lines = item["diff"].split("\n")
    return {"id": "%s#diff" % item.get("repo"), "path": "git show", "start": 1, "end": len(lines),
            "text": item["diff"], "doc": False}
