"""Search for candidates and verify each one from their repository's public history.

The checks mirror what the interviewer does with a resume project, on public data only:

  sole work     share of commits by the repository owner's own account
  history       days between the first and last commit (a project built in one sitting is a doubt)
  steady work   distinct days with commits
  tests         test files present in the tree
  match         which concrete requirement terms the repository shows (language, file types, names)

Every threshold is declared in CHECKS with what it measures and why. Up to
repos_per_person repositories are checked for each person, because one project says little about
anybody. A candidate is listed with the evidence for each check (commit and file URLs) so a recruiter
can open and confirm it, and with a first interview question from their own history: the interviewer's
idea (ask about what the final code no longer shows) applied to the people the search found.
This finds people worth inviting to an interview; it never decides about them.
"""

import datetime
import re

from ..services import history
from .github import RateLimited, Unreachable

CHECKS = {
    "owner_share_min": {"value": 0.7, "why": "A repository mostly committed by its owner's account is their own work; "
                                             "below 70% it is shared work and says less about this person."},
    "span_days_min": {"value": 7, "why": "Real projects grow over more than a week; a shorter history is a doubt, as "
                                         "in the interviewer's own repository check."},
    "active_days_min": {"value": 4, "why": "Work spread over several days rather than one upload."},
    "repos_per_person": {"value": 3, "why": "One repository can be a course template or a one-off; three show whether "
                                            "the way of working repeats."},
    "max_candidates": {"value": 5, "why": "Keeps the unauthenticated run inside GitHub's 60 requests an hour: at most 9 "
                                          "reads a person (their repository list, 2 per repository, 2 commits for the "
                                          "question)."},
}

# file extensions that show a language in the tree
_EXT = {"python": (".py",), "java": (".java",), "javascript": (".js", ".jsx", ".mjs"), "typescript": (".ts", ".tsx"),
        "golang": (".go",), "rust": (".rs",), "c++": (".cpp", ".cc", ".hpp", ".cxx"), "cpp": (".cpp", ".cc", ".hpp"),
        "c#": (".cs",), "csharp": (".cs",), "kotlin": (".kt",), "swift": (".swift",), "ruby": (".rb",),
        "php": (".php",), "scala": (".scala",), "sql": (".sql",), "bash": (".sh",), "shell": (".sh",),
        "html": (".html",), "css": (".css",), "docker": ("dockerfile",), "csv": (".csv",), "json": (".json",)}
_LANG_QUERY = {"python": "Python", "java": "Java", "javascript": "JavaScript", "typescript": "TypeScript",
               "golang": "Go", "rust": "Rust", "c++": "C++", "cpp": "C++", "c#": "C#", "csharp": "C#",
               "kotlin": "Kotlin", "swift": "Swift", "ruby": "Ruby", "php": "PHP", "scala": "Scala"}
_TEST = re.compile(r"(^|/)(tests?|spec|__tests__)/|(^|/)test_[^/]+$|_test\.\w+$|\.(test|spec)\.\w+$", re.I)


def queries(check_result, limit=3):
    """GitHub search queries from the must-haves: one per main language, with the other terms as keywords."""
    langs, words = [], []
    for req in check_result["must"]:
        for t in req["terms"]:
            if t in _LANG_QUERY and _LANG_QUERY[t] not in langs:
                langs.append(_LANG_QUERY[t])
            elif t not in _LANG_QUERY and t not in words and " " not in t and len(t) > 2:
                words.append(t)
    base = "fork:false stars:>=1 pushed:>%s" % (datetime.date.today() - datetime.timedelta(days=730)).isoformat()
    out = []
    for lang in langs or [None]:
        q = " ".join(words[:2] + (["language:%s" % lang] if lang else []) + [base])
        out.append(q)
    return out[:limit]


def _days(dates):
    ds = sorted(set(d[:10] for d in dates if d))
    if not ds:
        return 0, 0
    first, last = datetime.date.fromisoformat(ds[0]), datetime.date.fromisoformat(ds[-1])
    return (last - first).days, len(ds)


def verify_repo(gh, repo, check_result):
    """Checks for one repository: {"checks": {...}, "matched": [...], "evidence": [...], "passed": n}."""
    commits = gh.commits(repo["full_name"])
    paths = gh.tree(repo["full_name"], repo["default_branch"])
    owner = repo["owner"]
    own = [c for c in commits if c["login"] == owner]
    share = len(own) / float(len(commits)) if commits else 0.0
    span, active = _days([c["date"] for c in own])
    if len(commits) >= 100 and own and repo.get("created_at"):
        # only the latest commits were read, so the first one is unknown: count from the repository's creation
        span = max(span, _days([repo["created_at"]] + [c["date"] for c in own])[0])
    tests = [p for p in paths if _TEST.search(p)]
    low_paths = [p.lower() for p in paths]
    matched = []
    for req in check_result["must"] + check_result["nice"]:
        for t in req["terms"]:
            exts = _EXT.get(t)
            shown = (any(p.endswith(exts) or p.split("/")[-1] == exts[0] for p in low_paths) if exts
                     else any(t.replace(" ", "_") in p or t.replace(" ", "-") in p for p in low_paths)
                     or t in (repo["description"] or "").lower() or t in [x.lower() for x in repo["topics"]])
            if shown and t not in matched:
                matched.append(t)
    checks = {
        "owner_share": {"value": round(share, 2), "ok": share >= CHECKS["owner_share_min"]["value"]},
        "span_days": {"value": span, "ok": span >= CHECKS["span_days_min"]["value"]},
        "active_days": {"value": active, "ok": active >= CHECKS["active_days_min"]["value"]},
        "tests": {"value": len(tests), "ok": bool(tests)},
    }
    base = repo["url"]
    evidence = []
    if own:
        evidence.append({"what": "first own commit", "url": "%s/commit/%s" % (base, own[-1]["sha"]),
                         "date": own[-1]["date"]})
        evidence.append({"what": "latest own commit", "url": "%s/commit/%s" % (base, own[0]["sha"]),
                         "date": own[0]["date"]})
    if tests:
        evidence.append({"what": "test file", "url": "%s/blob/%s/%s" % (base, repo["default_branch"], tests[0])})
    note = "Only the latest %d commits were read." % len(commits) if len(commits) >= 100 else None
    return {"repository": base, "full_name": repo["full_name"], "language": repo["language"], "own": own,
            "checks": checks, "matched": matched, "evidence": evidence,
            "passed": sum(1 for c in checks.values() if c["ok"]), "note": note}


_FIX = re.compile(r"\b(fix\w*|bugs?|wrong|crash\w*|slow|leak\w*|race|broken)\b", re.I)
_TELLING = re.compile(r"\b(remov\w*|drop\w*|replac\w*|instead|rewr\w*|refactor\w*|switch\w*|avoid\w*|handl\w*)\b", re.I)
_DULL = re.compile(r"\b(icons?|logo|colou?rs?|day[ -]?\d+|readme|typo|licen[cs]e|lint\w*|format\w*|bump\w*|merge|version|"
                   r"releas\w*|v?\d+\.\d+\.\d+|changelog|docs?)\b", re.I)


def _said(text, limit=120):
    """Text from a repository, safe to show in one line of Markdown."""
    text = " ".join(str(text).split()).replace("`", "'").replace("|", "/").replace("<", "(").replace(">", ")")
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "..."


def first_question(gh, project, tries=2):
    """A question about one of the person's own changes that their final code does not answer, or None."""
    own = [c for c in project["own"][:-1] if not _DULL.search(c["subject"])]  # not the first commit
    # stable sort: the newest fix first, then other changes of mind, then the rest
    own.sort(key=lambda c: 0 if _FIX.search(c["subject"]) else (1 if _TELLING.search(c["subject"]) else 2))
    fallback = None
    for c in own[:tries]:
        url = "%s/commit/%s" % (project["repository"], c["sha"])
        name = project["full_name"].split("/")[-1]
        code = [(path, patch) for path, patch in sorted(gh.patch(project["full_name"], c["sha"]).items())
                if history._CODE_FILE.search(path) and not history._TEST_PATH.search(path)]
        for path, patch in code:
            ops = [("@", l) if l.startswith("@@") else (l[:1], l[1:]) for l in patch.split("\n") if l[:1] in "@+-" and l]
            added = set(history.definition(t) for op, t in ops if op == "+")
            gone = [d for d in (history.definition(t) for op, t in ops if op == "-") if d and d not in added
                    and not history._PLAIN_NAME.match(d)]
            if gone:
                return {"question": "Commit %s took `%s` out of %s in %s. What did it do, and why did you remove it?"
                                    % (c["sha"][:7], _said(gone[0]), _said(path), name), "url": url}
            for old, new in history._hunks(ops):
                if len(old) == len(new) == 1 and not history._DULL_LINE.search(old[0] + " " + new[0]) \
                        and not history._COMMENT_LINE.match(new[0]) and history._change_score(old[0], new[0]) > 1:
                    fallback = fallback or {
                        "question": "Commit %s changed one line of %s in %s; it now reads `%s`. What did it do before, "
                                    "and why did you change it?" % (c["sha"][:7], _said(path), name, _said(new[0])),
                        "url": url}
        if code and fallback is None:
            ask = ("What was going wrong before it, and how did you find the cause?" if _FIX.search(c["subject"]) else
                   "What was there before that change, and what made you change it?")
            fallback = {"question": "Commit %s in %s says \"%s\". %s" % (c["sha"][:7], name, _said(c["subject"], 90), ask),
                        "url": url}
    return fallback


def verify_person(gh, repo, check_result):
    """One person: the repository the search found and up to two more of their own that fit the job."""
    projects = [verify_repo(gh, repo, check_result)]
    wanted = set(_LANG_QUERY[t] for r in check_result["must"] for t in r["terms"] if t in _LANG_QUERY)
    more = [r for r in gh.user_repositories(repo["owner"])
            if not r["fork"] and r["full_name"] != repo["full_name"] and (not wanted or r["language"] in wanted)]
    skipped = []
    for r in more[:CHECKS["repos_per_person"]["value"] - 1]:
        try:
            projects.append(verify_repo(gh, r, check_result))
        except Unreachable as e:
            skipped.append({"repository": r["url"], "why": str(e)[:120]})
    projects.sort(key=lambda p: (-p["passed"], -len(p["matched"]), p["repository"]))  # their strongest first
    best = projects[0]
    try:
        question = first_question(gh, best)
    except (RateLimited, Unreachable):
        question = None
    matched = []
    for p in projects:
        matched += [t for t in p["matched"] if t not in matched]
    for p in projects:
        del p["own"]
    return {"login": repo["owner"], "profile": "https://github.com/" + repo["owner"], "repository": best["repository"],
            "language": best["language"], "checks": best["checks"], "evidence": best["evidence"], "note": best["note"],
            "passed": best["passed"], "matched": matched, "projects": projects,
            "solid": sum(1 for p in projects if p["passed"] >= 3), "question": question}, skipped


def source(jd_text, gh, max_candidates=None):
    """The whole pipeline. Returns {"ok", "reason", "requirements", "queries", "candidates", "stopped"}."""
    from .jd_check import check
    result = check(jd_text)
    out = {"ok": result["ok"], "reason": result["reason"], "requirements": result, "queries": [], "candidates": [],
           "skipped": [], "stopped": None}
    if not result["ok"]:
        return out
    limit = max_candidates or CHECKS["max_candidates"]["value"]
    out["queries"] = queries(result)
    seen, found = set(), []
    try:
        for q in out["queries"]:
            for repo in gh.search_repositories(q):
                if repo["fork"] or repo["owner"] in seen or repo.get("owner_type", "User") != "User":
                    continue  # one entry per person; organisations are not candidates
                seen.add(repo["owner"])
                found.append(repo)
        for repo in found[:limit]:
            try:
                person, skipped = verify_person(gh, repo, result)
            except Unreachable as e:
                out["skipped"].append({"repository": repo["url"], "why": str(e)[:120]})
                continue
            out["skipped"] += skipped
            out["candidates"].append(person)
    except (RateLimited, Unreachable) as e:  # the search itself failed, or the quota ran out
        out["stopped"] = str(e)
    total_terms = sum(len(r["terms"]) for r in result["must"]) or 1
    for c in out["candidates"]:
        c["score"] = round(c["passed"] / 4.0 * 0.6 + min(1.0, len(c["matched"]) / float(total_terms)) * 0.4, 3)
    out["candidates"].sort(key=lambda c: (-c["score"], c["login"]))
    return out


def markdown(result):
    """A short human-readable summary of source()."""
    lines = ["**%s**" % result["reason"]]
    if not result["ok"]:
        return "\n".join(lines)
    req = result["requirements"]
    lines.append("Must-have: " + "; ".join(r["text"] for r in req["must"]))
    if req["nice"]:
        lines.append("Nice-to-have: " + "; ".join(r["text"] for r in req["nice"]))
    lines.append("Searches: " + " | ".join("`%s`" % q for q in result["queries"]))
    lines.append("")
    lines.append("| # | Account | Strongest repository | Score | Own commits | History (days) | Active days | Tests | "
                 "Repositories checked | Shows |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|")
    for i, c in enumerate(result["candidates"], 1):
        k = c["checks"]
        mark = lambda x: ("%s" % x["value"]) + ("" if x["ok"] else " (low)")  # noqa: E731
        lines.append("| %d | [%s](%s) | %s | %.2f | %s | %s | %s | %s | %d, %d pass 3+ checks | %s |" % (
            i, c["login"], c["profile"], c["repository"], c["score"], mark(k["owner_share"]), mark(k["span_days"]),
            mark(k["active_days"]), mark(k["tests"]), len(c["projects"]), c["solid"], ", ".join(c["matched"]) or "-"))
    asked = [(c["login"], c["question"]) for c in result["candidates"] if c.get("question")]
    if asked:
        lines += ["", "**A first question to ask, from their own history**", ""]
        lines += ["- %s: %s ([commit](%s))" % (login, q["question"], q["url"]) for login, q in asked]
        without = [c["login"] for c in result["candidates"] if not c.get("question")]
        if without:
            lines += ["", "No commit worth asking about among the ones read: %s." % ", ".join(without)]
    for s in result.get("skipped") or []:
        lines.append("")
        lines.append("Skipped %s: %s" % (s["repository"], s["why"]))
    if result["stopped"]:
        lines.append("")
        lines.append("Stopped early: " + result["stopped"])
    return "\n".join(lines)
