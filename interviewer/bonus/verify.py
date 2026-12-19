"""Search for candidates and verify each one from their repository's public history.

The checks mirror what the interviewer does with a resume project, on public data only:

  sole work     share of commits by the repository owner's own account
  history       days between the first and last commit (a project built in one sitting is a doubt)
  steady work   distinct days with commits
  tests         test files present in the tree
  match         which concrete requirement terms the repository shows (language, file types, names)

Every threshold is declared in CHECKS with what it measures and why. A candidate is listed
with the evidence for each check (commit and file URLs) so a recruiter can open and confirm it.
This finds people worth inviting to an interview; it never decides about them.
"""

import datetime
import re

from .github import RateLimited, Unreachable

CHECKS = {
    "owner_share_min": {"value": 0.7, "why": "A repository mostly committed by its owner's account is their own work; "
                                             "below 70% it is shared work and says less about this person."},
    "span_days_min": {"value": 7, "why": "Real projects grow over more than a week; a shorter history is a doubt, as "
                                         "in the interviewer's own repository check."},
    "active_days_min": {"value": 4, "why": "Work spread over several days rather than one upload."},
    "max_candidates": {"value": 8, "why": "Keeps the unauthenticated run inside GitHub's 60 requests an hour "
                                          "(3 reads per candidate plus the searches)."},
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
    return {"checks": checks, "matched": matched, "evidence": evidence,
            "passed": sum(1 for c in checks.values() if c["ok"]), "note": note}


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
                    continue  # one repository per person, the most recently updated; organisations are not candidates
                seen.add(repo["owner"])
                found.append(repo)
        for repo in found[:limit]:
            try:
                v = verify_repo(gh, repo, result)
            except Unreachable as e:
                out["skipped"].append({"repository": repo["url"], "why": str(e)[:120]})
                continue
            out["candidates"].append({"login": repo["owner"], "profile": "https://github.com/" + repo["owner"],
                                      "repository": repo["url"], "language": repo["language"], **v})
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
    lines.append("| # | Account | Repository | Score | Own commits | History (days) | Active days | Tests | Shows |")
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for i, c in enumerate(result["candidates"], 1):
        k = c["checks"]
        mark = lambda x: ("%s" % x["value"]) + ("" if x["ok"] else " (low)")  # noqa: E731
        lines.append("| %d | [%s](%s) | %s | %.2f | %s | %s | %s | %s | %s |" % (
            i, c["login"], c["profile"], c["repository"], c["score"], mark(k["owner_share"]), mark(k["span_days"]),
            mark(k["active_days"]), mark(k["tests"]), ", ".join(c["matched"]) or "-"))
    for s in result.get("skipped") or []:
        lines.append("")
        lines.append("Skipped %s: %s" % (s["repository"], s["why"]))
    if result["stopped"]:
        lines.append("")
        lines.append("Stopped early: " + result["stopped"])
    return "\n".join(lines)
