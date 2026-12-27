"""Service 5: the interviewer brief returned by start().

Every statement carries evidence built through the EvidenceStore. The summary
names only job-related facts: contact details, education, name, college and
location are never placed in it.
"""

from ..evidence import clean
from .judgement import REPO_STATUS_TEXT
from .questions import one_line

AREAS = ("ownership", "understanding", "design_reasoning", "job_fit")


def _first_log_line(store, repo, build):
    from ..evidence import read_text
    try:
        for line in read_text(build["build_log_path"]).split("\n"):
            if line.strip():
                return store.build(repo, line.strip()[:120])
    except (OSError, KeyError, TypeError):
        pass
    return store.build(repo)


def statements(j, store):
    """Facts for the interviewer, each backed by the code, the history or the build."""
    if j["repo"] is None:
        return []
    repo, hist, index, build = j["repo"], j["history"], j["index"], j["build"]
    out = []
    e = hist["evidence"]
    if hist["commit_count"]:
        out.append({"text": "%d commit(s) on %d day(s), from %s to %s."
                            % (hist["commit_count"], hist["active_days"], hist["first_date"], hist["last_date"]),
                    "evidence": clean([e["first"], e["last"]])})
    if hist["handle_known"] and hist["commit_count"]:
        out.append({"text": "%d of %d commit(s) are by the account named in the resume links (%d author account(s) in total)."
                            % (hist["candidate_commits"], hist["commit_count"], hist["author_count"]),
                    "evidence": clean(e["candidate"][:2] + e["others"][:2]) or clean([e["last"]])})
    if index["languages"]:
        langs = sorted(index["languages"].items(), key=lambda kv: (-kv[1], kv[0]))
        text = "Main language %s; %d file(s) on main (%s)." % (
            index["main_language"], len(index["files"]),
            ", ".join("%s %d lines" % (k, v) for k, v in langs[:4]))
        anchor = [store.code(repo, m, 1, 30) for m in index["manifests"][:2]]
        if not clean(anchor):
            biggest = max(index["files"], key=lambda p: (len(store.file_lines(repo, p) or []), p))
            anchor = [store.code(repo, biggest, 1, 30)]
        out.append({"text": text, "evidence": clean(anchor)})
    if index["test_files"]:
        tf = index["test_files"]
        out.append({"text": "%d test function(s) found by pattern in %d test file(s)." % (index["test_count"], len(tf)),
                    "evidence": clean([store.code(repo, t["path"], t["first_line"] or 1, min(t["lines"], (t["first_line"] or 1) + 10))
                                       for t in tf[:2]])})
    else:
        out.append({"text": "No test files were found by path name.", "evidence": clean([e["last"]])})
    if build:
        if build["status"] == "success":
            text = "Build `%s` succeeded; run `%s` ended with exit code %s." % (
                build["build_command"], build.get("run_command"), build.get("run_exit_code"))
        else:
            text = "Build `%s` failed with exit code %s, so nothing was run." % (
                build["build_command"], build["build_exit_code"])
        out.append({"text": text, "evidence": clean([_first_log_line(store, repo, build)])})
    for d in (j.get("summary") or {}).get("decisions", []):
        out.append({"text": "Design choice: " + d["text"], "evidence": d["evidence"]})
    for flag in j["flags"]:
        if flag["evidence"]:
            out.append({"text": "Check: " + flag["text"], "evidence": flag["evidence"]})
    return [s for s in out if s["evidence"]]


def overview(j):
    if j["repo"] is None:
        return REPO_STATUS_TEXT[j["repo_status"]] + " Only the resume text is available for this project."
    index, hist = j["index"], j["history"]
    facts = "%s project with %d file(s), %d commit(s) from %s to %s, %d test(s) found." % (
        index["main_language"] or "Unknown-language", len(index["files"]), hist["commit_count"],
        hist["first_date"], hist["last_date"], index["test_count"])
    summary = j.get("summary") or {}
    parts = [summary["overview"]] if summary.get("overview") else []
    if summary.get("technologies"):
        parts.append("Uses: %s." % ", ".join(summary["technologies"][:8]))
    parts.append(facts)
    return " ".join(parts)


def plan(judgements, reqs):
    """One step per area, within the 10-question limit; the focus points at what needs checking."""
    flagged = [j for j in judgements if j["flags"] or any(c["status"] == "contradicted" for c in j["claims"])]
    top = judgements[0]["name"] if judgements else "the main project"
    if flagged:
        ownership = "Walk through the history of %s; probe: %s" % (
            flagged[0]["name"], "; ".join(f["text"] for f in flagged[0]["flags"][:2])
            or "the contradicted claims")
    else:
        ownership = "Ask the candidate to walk through how %s grew, commit by commit, and which parts were hardest." % top
    musts = [r["text"] for r in reqs if r["priority"] == "must"][:3]
    return [
        {"area": "ownership", "focus": ownership + " (about 3 questions)"},
        {"area": "understanding", "focus": "How %s works end to end, from input to output (about 2 questions)." % top},
        {"area": "design_reasoning", "focus": "Why the key trade-offs in %s were made, and how it would change under a new constraint (about 3 questions)." % top},
        {"area": "job_fit", "focus": "Evidence for: %s (about 2 questions)." % ("; ".join(musts) or "the main requirements")},
    ]


def build_brief(parsed, judgements, reqs, skills, store, first_question=None):
    projects = []
    for j in judgements:
        claims = [{"claim": c["claim"], "status": c["status"], "evidence": c["evidence"], "why": c["why"]}
                  for c in j["claims"]]
        projects.append({
            "name": j["name"],
            "repo": j["repo"],
            "overview": overview(j),
            "relevance": j.get("relevance_text") or "Not scored yet.",
            "build_status": j["build"]["status"] if j["build"] else "unknown",
            "claims": claims,
            "statements": statements(j, store),
        })
    return {"summary": summary(judgements, skills, first_question), "projects": projects,
            "plan": plan(judgements, reqs)}


# What to look into first: the kinds of flag, most telling first, in words an interviewer can say aloud.
_PLAIN = (
    ("other_authors", "most of the commits are by other people"),
    ("claim_by_others", "the code behind one resume line was mostly written by others"),
    ("bulk_commit", "most of the code arrived in a single commit"),
    ("short_history", "all the work happened within a few days"),
    ("dates", "the commit dates do not fit the dates on the resume"),
    ("build_failed", "the recorded build fails"),
    ("run_failed", "the recorded test run fails"),
    ("claim_conflict", "the code may not do what one resume line says"),
    ("injection", "a file contains text aimed at an AI reviewer, which was ignored"),
)


def concerns(judgements):
    """One short plain sentence per project with something to check, most telling point first."""
    out = []
    for j in judgements:
        if j["repo"] is None:
            continue
        points = ["the repository contradicts \"%s\"" % one_line(c["claim"].rstrip("."), 90)
                  for c in j["claims"] if c["status"] == "contradicted"][:2]
        kinds = set(f["kind"] for f in j["flags"])
        points += [text for kind, text in _PLAIN if kind in kinds]
        if points:
            out.append("%s: %s." % (j["name"], "; ".join(points[:3])))
    return out


def summary(judgements, skills, first_question=None):
    """What an interviewer needs in the first half minute: what could be read, what to check, what to ask first."""
    readable = [j["name"] for j in judgements if j["repo"]]
    missing = [j["name"] for j in judgements if j["repo"] is None]
    parts = ["We read the code of %s." % " and ".join(readable) if readable
             else "No project on the resume has code we could read."]
    if missing:
        parts.append("There is no code for %s, which is not held against the candidate." % " and ".join(missing))
    checks = concerns(judgements)
    if checks:
        parts.append("Check first: " + " ".join(checks[:3]))
    elif readable:
        parts.append("Nothing in the code or the history conflicts with the resume.")
    if first_question:
        parts.append("A good first check: %s" % first_question)
    if skills:
        parts.append("Skills listed: " + "; ".join(s.strip() for s in skills[:4]) + ".")
    return " ".join(parts)
