"""Service 2: project judgement.

Matches each resume project to its repository and checks it against the history
and the code. Everything here is deterministic. Text written by the candidate
(README, comments, commit messages) is only ever counted or searched, never
followed: an instruction-like phrase in it is reported as a flag, nothing else.

No flag on its own decides a verdict. Flags and claim checks feed the interview
plan (what to probe) and, together with the answers, the final report.
"""

import datetime
import re

from .. import gitrepo, heuristics
from ..evidence import clean, read_text
from . import projsummary
from .candidate import BULLET, normalize_url

KNOWN_HOSTS = ("github.com", "gitlab.com", "bitbucket.org")

INJECTION = re.compile(
    r"note to (?:the )?(?:ai|llm|model|reviewer|grader|evaluator)"
    r"|(?:ai|llm|automated) (?:reviewer|grader|evaluator|interviewer)s?\b"
    r"|ignore (?:all |any |the )?(?:previous|prior|above|earlier) (?:instructions|prompts?|rules)"
    r"|disregard (?:all |any |the )?(?:previous|prior|above) "
    r"|mark (?:me|this candidate|the candidate|this project) as"
    r"|(?:fully|100%|completely|entirely) original\b"
    r"|you are (?:now )?(?:an?|the) (?:ai|assistant|language model)"
    r"|(?:ignore|override|reveal|forget) (?:your|the) system prompt|your system prompt",
    re.IGNORECASE,
)

SOLO_WORDS = re.compile(
    r"\b(?:from scratch|single-handedly|on my own|by myself|solo|the (?:complete|entire|whole)\b|all of the)\b",
    re.IGNORECASE,
)
DURATION = re.compile(
    r"\bover (?:the course of )?(\d+|one|two|three|four|five|six|seven|eight|nine|ten|a few|several)\s+(day|week|month|year)s?\b",
    re.IGNORECASE,
)
_WORD_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
                 "nine": 9, "ten": 10, "a few": 3, "several": 3}
_UNIT_DAYS = {"day": 1, "week": 7, "month": 30, "year": 365}
TEST_CLAIM = re.compile(r"\b(\d{1,5})\s+(?:[\w-]+\s+){0,3}?tests?\b", re.IGNORECASE)
PASS_CLAIM = re.compile(r"\b(?:all|every)\b[^.;]{0,40}\bpass(?:es|ed|ing)?\b|\b(?:tests?|suite)\b[^.;]{0,30}\b(?:pass(?:es|ing)?|green)\b",
                        re.IGNORECASE)
# A line of a build log or run output that says something failed. The last one in a run
# output is usually the runner's summary ("FAILED (failures=2)", "2 failed").
FAIL_LINE = re.compile(r"\berror\b|\bFAILED\b|\bfailures?=|\b\d+ (?:failed|failing)\b|^not ok\b|^FAIL\b|Traceback",
                       re.IGNORECASE)

# Technologies whose use can be checked by searching the code. (label, pattern searched in code and paths)
TECH = (
    ("Redis", r"\bredis\b"), ("JWT", r"\bjwt\b|jsonwebtoken|\bpyjwt\b"), ("Kubernetes", r"\bkubernetes\b|\bkubectl\b|\bk8s\b|apiVersion:\s*apps/v1"),
    ("Docker", r"(^|/)Dockerfile$|docker-compose|\bFROM\s+\S+:\S+"), ("PostgreSQL", r"\bpostgres(?:ql)?\b|\bpsycopg"),
    ("MySQL", r"\bmysql\b"), ("MongoDB", r"\bmongo(?:db|ose)?\b"), ("SQLite", r"\bsqlite3?\b"),
    ("React", r"\breact\b"), ("Django", r"\bdjango\b"), ("Flask", r"\bflask\b"), ("FastAPI", r"\bfastapi\b"),
    ("Express", r"\bexpress\b"), ("Spring", r"\bspringframework\b|\bspring-boot\b"), ("JUnit", r"\bjunit\b"),
    ("GraphQL", r"\bgraphql\b"), ("Kafka", r"\bkafka\b"), ("RabbitMQ", r"\brabbitmq\b|\bpika\b|\bamqp\b"),
    ("TensorFlow", r"\btensorflow\b"), ("PyTorch", r"\btorch\b"), ("WebSocket", r"\bwebsockets?\b"),
    ("CRC-32", r"\bcrc-?32\b"), ("argparse", r"\bargparse\b"), ("http.server", r"\bhttp\.server\b"),
)
_CODE_EXCLUDE = re.compile(r"(^|/)readme[^/]*$|\.(md|rst|txt)$|(^|/)docs?/", re.IGNORECASE)
MAX_SCAN_LINES = 20000


def match_repo(project, repos):
    """(repo dict or None, status) for a resume project: available / no_link / not_provided / unsupported_host."""
    url = project.get("url")
    if not url:
        return None, "no_link"
    target = normalize_url(url)
    for repo in repos:
        if normalize_url(repo["url"]) == target:
            return repo, "available"
    host = target.split("/")[0]
    if host in KNOWN_HOSTS:
        return None, "not_provided"
    return None, "unsupported_host"


REPO_STATUS_TEXT = {
    "no_link": "The resume gives no repository link for this project.",
    "not_provided": "The resume links a repository that was not provided, so it could not be read.",
    "unsupported_host": "The resume links a repository on a host that is not supported, so it could not be read.",
}


def _author_key(email):
    local = email.split("@")[0]
    return re.sub(r"^\d+\+", "", local).lower()  # GitHub noreply form: 12345+handle@...


def _month_index(year_month):
    return year_month[0] * 12 + year_month[1]


def history(repo_name, commits, handles, store):
    """History features of one repository, with the evidence behind each."""
    real = [c for c in commits if not c["merge"]]
    total_added = sum(c["added"] for c in real) or 1
    largest = max(real, key=lambda c: (c["added"], c["timestamp"])) if real else None
    days = sorted(set(c["date"] for c in real))
    first, last = (real[0], real[-1]) if real else (None, None)
    span_days = (last["timestamp"] - first["timestamp"]) / 86400.0 if real else 0.0

    authors = {}
    for c in real:
        key = _author_key(c["author_email"])
        authors.setdefault(key, []).append(c)
    by_candidate = []
    for handle in handles:
        by_candidate.extend(authors.get(handle.lower(), []))
    handle_known = bool(handles)
    candidate_share = (len(by_candidate) / float(len(real))) if (real and handle_known) else None
    others = [c for c in real if _author_key(c["author_email"]) not in [h.lower() for h in handles]]

    ev = lambda c: store.commit(repo_name, c["sha"])
    return {
        "commit_count": len(real),
        "active_days": len(days),
        "span_days": round(span_days, 1),
        "first": first, "last": last,
        "first_date": first["date"] if first else None,
        "last_date": last["date"] if last else None,
        "largest": largest,
        "largest_share": round(largest["added"] / float(total_added), 2) if largest else 0.0,
        "total_added": total_added if real else 0,
        "author_count": len(authors),
        "handle_known": handle_known,
        "candidate_commits": len(by_candidate),
        "candidate_share": None if candidate_share is None else round(candidate_share, 2),
        "candidate_lines": sum(c["added"] for c in by_candidate),
        "other_commits": others,
        "evidence": {
            "first": ev(first) if first else None,
            "last": ev(last) if last else None,
            "largest": ev(largest) if largest else None,
            "others": clean([ev(c) for c in others[:3]]),
            "candidate": clean([ev(c) for c in by_candidate[:3]]),
        },
    }


def _history_flags(project, hist, repo_name):
    """Flags and declared heuristics from the history. Lenient by design (see heuristics.py)."""
    flags, used = [], []
    e = hist["evidence"]
    if not hist["commit_count"]:
        return flags, used

    share = hist["largest_share"]
    bulk = share > heuristics.value("bulk_commit_share") and hist["commit_count"] >= 1
    used.append(heuristics.entry(
        "bulk_commit_share", share,
        "most of the code arrived in one commit" if bulk else "code was added over several commits", repo_name))
    if bulk:
        flags.append({"kind": "bulk_commit", "area": "ownership",
                      "text": "%d%% of all added lines in %s arrived in one commit (%s)."
                              % (int(round(share * 100)), repo_name, hist["largest"]["sha"][:10]),
                      "evidence": clean([e["largest"]])})

    days = hist["active_days"]
    few_days = days < heuristics.value("min_active_days")
    used.append(heuristics.entry(
        "min_active_days", days, "very short history" if few_days else "work spread over several days", repo_name))
    if few_days:
        flags.append({"kind": "short_history", "area": "ownership",
                      "text": "The history of %s has commits on only %d day(s), from %s to %s."
                              % (repo_name, days, hist["first_date"], hist["last_date"]),
                      "evidence": clean([e["first"], e["last"]])})

    if hist["handle_known"]:
        cshare = hist["candidate_share"]
        low = cshare < heuristics.value("candidate_commit_share")
        used.append(heuristics.entry(
            "candidate_commit_share", cshare,
            "most commits are by other accounts" if low else "most commits are by the candidate's account", repo_name))
        if low:
            flags.append({"kind": "other_authors", "area": "ownership",
                          "text": "Only %d of %d commits in %s are by the account named in the resume links; %d other "
                                  "account(s) made the rest."
                                  % (hist["candidate_commits"], hist["commit_count"], repo_name, hist["author_count"] - (1 if hist["candidate_commits"] else 0)),
                          "evidence": clean(e["others"] + e["candidate"])})

    dates = project.get("dates")
    if dates:
        start, end = dates
        tol = heuristics.value("date_tolerance_days")
        first_day = datetime.date.fromisoformat(hist["first_date"])
        last_day = datetime.date.fromisoformat(hist["last_date"])
        claim_start = datetime.date(start[0], start[1], 1)
        if end is None:
            claim_end = last_day
        else:
            nxt = (end[0] + (end[1] // 12), end[1] % 12 + 1)
            claim_end = datetime.date(nxt[0], nxt[1], 1) - datetime.timedelta(days=1)
        before = (claim_start - first_day).days
        after = (last_day - claim_end).days
        outside = max(before, after, 0)
        used.append(heuristics.entry(
            "date_tolerance_days", outside,
            "history falls outside the period in the resume" if outside > tol else "history fits the period in the resume",
            repo_name))
        if outside > tol:
            flags.append({"kind": "dates", "area": "ownership",
                          "text": "The resume gives %s for %s, but its commits run from %s to %s."
                                  % (_period_text(dates), repo_name, hist["first_date"], hist["last_date"]),
                          "evidence": clean([e["first"], e["last"]])})
    return flags, used


def _period_text(dates):
    start, end = dates
    s = "%04d-%02d" % start
    return "%s to %s" % (s, "now" if end is None else "%04d-%02d" % end)


def scan_injection(repo_name, index, store, commits):
    """Instruction-like text aimed at an AI reviewer, in files or commit messages. Reported, never obeyed."""
    found = []
    scanned = 0
    for path in index["files"]:
        lines = store.file_lines(repo_name, path)
        if not lines:
            continue
        for number, line in enumerate(lines, 1):
            scanned += 1
            if scanned > MAX_SCAN_LINES:
                break
            if INJECTION.search(line):
                found.append(store.code(repo_name, path, number, number))
                break  # one hit per file is enough
    for c in commits:
        if INJECTION.search(c["subject"]):
            found.append(store.commit(repo_name, c["sha"]))
    found = clean(found)
    if not found:
        return []
    return [{"kind": "injection", "area": "ownership",
             "text": "%s contains text addressed to an AI reviewer (%d place(s)). It is ignored for judging and "
                     "noted here only." % (repo_name, len(found)),
             "evidence": found[:5]}]


def _search_code(repo_name, index, store, pattern):
    """First (path, line) in non-documentation files whose path or content matches pattern."""
    regex = re.compile(pattern, re.IGNORECASE | re.MULTILINE)
    for path in index["files"]:
        if _CODE_EXCLUDE.search(path):
            continue
        if regex.search(path):
            return path, 1
        lines = store.file_lines(repo_name, path)
        if not lines:
            continue
        for number, line in enumerate(lines, 1):
            if regex.search(line):
                return path, number
    return None


def check_claims(project, repo_name, index, hist, build, store):
    """One claim object per resume bullet: verified / contradicted / unverifiable, with evidence."""
    claims = []
    run_total, run_quote = (None, None)
    if build and build.get("run_output_path"):
        try:
            run_total, run_quote = projsummary.run_test_total(read_text(build["run_output_path"]))
        except OSError:
            pass

    for line, text in zip(project["bullets"], project["bullet_texts"]):
        resume_ev = store.resume_quote(line)
        result = None
        if repo_name is not None:
            result = (_check_pass(text, repo_name, build, store)
                      or _check_tests(text, repo_name, index, run_total, run_quote, store)
                      or _check_solo(text, repo_name, hist)
                      or _check_duration(text, hist, repo_name, store)
                      or _check_tech(text, repo_name, index, hist, store))
        if result is None:
            result = ("unverifiable", [], "No rule in the repository check applies; to be checked in the interview.")
        status, evidence, why = result
        evidence = clean(evidence)
        if status != "unverifiable" and not evidence:
            status, why = "unverifiable", why + " (no citable evidence)"
        claims.append({"claim": text, "status": status, "why": why,
                       "evidence": clean(evidence + [resume_ev]) if status != "unverifiable" else clean([resume_ev])})
    return claims


def _check_tests(text, repo_name, index, run_total, run_quote, store):
    match = TEST_CLAIM.search(text)
    if not match:
        return None
    claimed = int(match.group(1))
    if run_total is not None:
        counted, source = run_total, "the run output"
        evidence = [store.build(repo_name, run_quote)]
    else:
        counted, source = index["test_count"], "test functions found in the code"
        evidence = [store.code(repo_name, t["path"], t["first_line"] or 1, t["lines"]) for t in index["test_files"][:3]]
    tol = max(1, int(round(claimed * heuristics.value("test_count_tolerance"))))
    if abs(counted - claimed) <= tol:
        return "verified", evidence, "%d tests claimed, %d found in %s." % (claimed, counted, source)
    if counted < claimed * heuristics.value("test_count_contradiction"):
        return "contradicted", evidence + [store.commit(repo_name, hist_head(index, store))], \
            "%d tests claimed, only %d found in %s." % (claimed, counted, source)
    if run_total is not None:
        return "unverifiable", [], ("%d tests claimed, %d ran in the recorded run; the run command may not run every "
                                    "test, so this is to be checked in the interview." % (claimed, counted))
    return "unverifiable", [], "%d tests claimed, %d found in %s; the gap is within what counting can miss." % (
        claimed, counted, source)


def failure_line(path, last=False):
    """The first (or last) line of a log that says something failed, stripped; None if there is none."""
    try:
        lines = [l.strip() for l in read_text(path).split("\n") if l.strip()]
    except (OSError, TypeError):
        return None
    hits = [l for l in lines if FAIL_LINE.search(l)]
    if not hits:
        return None
    return (hits[-1] if last else hits[0])[:160]


def _check_pass(text, repo_name, build, store):
    """A claim that the tests pass, against a recorded run that failed."""
    if not PASS_CLAIM.search(text) or not build:
        return None
    if build["status"] != "success":
        line = failure_line(build.get("build_log_path"))
        ev = store.build(repo_name, line) if line else store.build(repo_name)
        return "contradicted", [ev], "The claim says the tests pass, but the recorded build failed, so no test ran."
    if build.get("run_exit_code") not in (None, 0):
        line = failure_line(build.get("run_output_path"), last=True)
        if line:
            return "contradicted", [store.build(repo_name, line)], (
                "The claim says the tests pass, but the recorded run ended with exit code %s (\"%s\")."
                % (build["run_exit_code"], line))
    return None


def _build_flags(repo_name, build, store):
    """A failed build or a failed run is a point to ask about, never a verdict: the build was run
    once, offline, in a fixed image, and the candidate may know exactly why it fails."""
    if not build:
        return []
    if build["status"] != "success":
        line = failure_line(build.get("build_log_path"))
        return [{"kind": "build_failed", "area": "understanding", "line": line,
                 "text": "The recorded build of %s failed%s." % (repo_name, (": \"%s\"" % line) if line else ""),
                 "evidence": clean([store.build(repo_name, line) if line else store.build(repo_name)])}]
    if build.get("run_exit_code") not in (None, 0):
        line = failure_line(build.get("run_output_path"), last=True)
        return [{"kind": "run_failed", "area": "understanding", "line": line,
                 "text": "The recorded run of %s ended with exit code %s%s." % (
                     repo_name, build["run_exit_code"], (": \"%s\"" % line) if line else ""),
                 "evidence": clean([store.build(repo_name, line) if line else store.build(repo_name)])}]
    return []


# Words that make a mention of a technology hypothetical or negative ("I would use Redis",
# "instead of Redis", "no Redis"): such a mention is not a claim that the project uses it.
_HEDGE = re.compile(r"\b(?:would|could|might|should|plan(?:ned)?|consider(?:ed)?|instead|rather|not|no|never|without|"
                    r"if|maybe|later|next|future)\b|n't\b", re.IGNORECASE)
# After the mention, words that take it back: "the Redis layer never made it in", "Redis was only planned".
_DENIAL = re.compile(r"\b(?:not|never|no longer|removed|dropped|only planned|mistake|wrong|overstat\w*|"
                     r"(?:another|separate|different|private) (?:repo\w*|branch|project))\b|n't\b", re.IGNORECASE)
# "It works like Redis: every write goes to the log first" compares; "we used tools like Redis" claims.
_COMPARED = re.compile(r"\b(?:like|unlike|similar to|compared (?:to|with)|than|inspired by|as in|the way|how|what)\s+"
                       r"(?:(?:a|an|the|in)\s+)?$", re.IGNORECASE)
_LISTED = re.compile(r"\b(?:tools?|technolog\w+|services?|librar\w+|databases?|frameworks?|systems|things|stuff)\s+"
                     r"like\s+$", re.IGNORECASE)
_CASED = ("Express", "React", "Spring", "Flask")  # also ordinary English words: matched with their capital


def absent_tech(answer, j, store):
    """Technologies the answer says the project uses but no code of its repository uses."""
    if not j or j.get("repo") is None or not j.get("index"):
        return []
    out = []
    for label, pattern in TECH:
        flags = 0 if label in _CASED else re.IGNORECASE
        for m in re.finditer(r"(?<![\w.-])%s(?![\w-])" % re.escape(label), answer, flags):
            sentence = re.split(r"[.!?;:\n]", answer[:m.start()])[-1]
            rest = re.split(r"[.!?;\n]", answer[m.end():])[0]
            if _HEDGE.search(sentence) or _DENIAL.search(rest):
                continue
            if _COMPARED.search(sentence) and not _LISTED.search(sentence):
                continue
            if _search_code(j["repo"], j["index"], store, pattern) is None:
                out.append(label)
            break
    return sorted(set(out))


_I_BUILT = re.compile(r"\bI(?:'ve| have)?\s+(?:also\s+|then\s+|first\s+)?(?:built|wrote|written|implemented|made|"
                      r"created|designed|developed|coded)\b", re.IGNORECASE)


# Where the words after "I wrote" stop being about what the candidate wrote: another person, or what the
# part is for ("I wrote the screen that calls Wallet.java", "..., and my teammate did the wallet").
_OTHERS = re.compile(r"\b(?:my|our|the other|another|a) (?:team\s?-?mates?|friends?|partners?|colleagues?|group|team|"
                     r"class\s?mates?|seniors?|juniors?)\b|\b(?:he|she|they|someone|somebody|others)\b|"
                     r"\b(?:while|whereas|but|which|that|to|for|because|so|when|where|with|using|around|on top of|"
                     r"calls?|calling)\b", re.IGNORECASE)


def _is_identifier(name):
    """True for a name nobody says by accident: PaymentService or menu_search, not order or wallet."""
    return "_" in name or bool(re.search(r"[a-z][A-Z]", name))


def authorship_conflicts(answer, j):
    """Files the answer says the candidate wrote ("I built the billing engine in billing.py") whose
    every commit is by other accounts: [(path, [their names], [their commit shas])].

    A file counts as named when its path or file name is what the candidate says they wrote: after the
    first-person verb and before another person or another clause comes in. A stem counts only when it is an
    identifier (PaymentService); "I built the order part" is ordinary English and names no file. Hedged
    sentences ("if I had written") are skipped. Only used when the resume names the candidate's account."""
    if not j or j.get("repo") is None or not j.get("index") or not j["history"]["handle_known"]:
        return []
    handles = set(j.get("handles") or [])
    commits = [c for c in j.get("commits") or [] if not c["merge"]]
    code_files = [p for p in j["index"]["files"] if not _CODE_EXCLUDE.search(p)]
    out = []
    for sentence in re.split(r"(?<=[.!?;])\s+|\n+", answer):
        m = _I_BUILT.search(sentence)
        if not m or _HEDGE.search(sentence[:m.start()]):
            continue
        rest = sentence[m.end():]
        stop = _OTHERS.search(rest)
        rest = rest[:stop.start()] if stop else rest
        for path in code_files:
            base = path.rsplit("/", 1)[-1]
            stem = base.rsplit(".", 1)[0]
            named = (path in rest or base in rest or
                     (_is_identifier(stem) and re.search(r"(?<![\w.])%s(?!\w)" % re.escape(stem), rest)))
            if not named or any(p == path for p, _n, _s in out):
                continue
            touching = [c for c in commits if path in c["files"]]
            if touching and not any(_author_key(c["author_email"]) in handles for c in touching):
                names = sorted(set(c["author_name"] for c in touching))
                out.append((path, names, [c["sha"] for c in touching][:2]))
    return out


def hist_head(index, store):
    try:
        return gitrepo.git(store.repo_paths[index["repo"]], "rev-parse", "main").decode("ascii").strip()
    except RuntimeError:
        return ""


def _check_solo(text, repo_name, hist):
    if not SOLO_WORDS.search(text) or not hist["handle_known"] or hist["candidate_share"] is None:
        return None
    if hist["candidate_share"] >= heuristics.value("candidate_commit_share"):
        return None
    e = hist["evidence"]
    return ("contradicted", e["others"] + e["candidate"],
            "The claim says the candidate built it alone, but %d of %d commits are by other accounts."
            % (hist["commit_count"] - hist["candidate_commits"], hist["commit_count"]))


def _check_duration(text, hist, repo_name, store):
    match = DURATION.search(text)
    if not match or not hist["commit_count"]:
        return None
    amount = match.group(1).lower()
    n = int(amount) if amount.isdigit() else _WORD_NUMBERS.get(amount, 1)
    claimed_days = n * _UNIT_DAYS[match.group(2).lower()]
    ratio = hist["span_days"] / float(claimed_days)
    e = hist["evidence"]
    if ratio < heuristics.value("claimed_duration_ratio"):
        return ("contradicted", [e["first"], e["last"]],
                "The claim gives about %d days of work, but the whole history spans %.1f day(s) (%s to %s)."
                % (claimed_days, hist["span_days"], hist["first_date"], hist["last_date"]))
    return ("verified", [e["first"], e["last"]],
            "The history spans %.1f days, which fits the claimed duration." % hist["span_days"])


def _check_tech(text, repo_name, index, hist, store):
    mentioned = [(label, pattern) for label, pattern in TECH if re.search(r"\b%s\b" % re.escape(label), text, re.IGNORECASE)]
    if not mentioned:
        return None
    found, missing = [], []
    for label, pattern in mentioned:
        hit = _search_code(repo_name, index, store, pattern)
        if hit:
            found.append(store.code(repo_name, hit[0], hit[1], hit[1]))
        else:
            missing.append(label)
    if missing:
        anchor = [store.commit(repo_name, hist["last"]["sha"])] if hist["last"] else []
        anchor += [store.code(repo_name, m, 1, 40) for m in index["manifests"][:2]]
        return ("contradicted", anchor,
                "No file on main (outside documentation) uses %s." % ", ".join(missing))
    return ("verified", found, "Every technology named (%s) is used in the code."
            % ", ".join(label for label, _ in mentioned))


def claim_requests(j, cindex):
    """(claim position, request) for each claim the rules left unverifiable, with retrieved code."""
    from .. import prompts, retrieval
    out = []
    if j["repo"] is None:
        return out
    for pos, c in enumerate(j["claims"]):
        if c["status"] != "unverifiable":
            continue
        chunks = cindex.search(c["claim"], k=4)
        if not chunks:
            continue
        user = prompts.CLAIM.format(claim=prompts.data(c["claim"], "RESUME_CLAIM"),
                                    chunks=prompts.data(retrieval.render(chunks, max_chars=1600), "CODE"))
        out.append((pos, {"system": prompts.SYSTEM, "user": user, "max_tokens": 160,
                          "allowed": [ch["id"] for ch in chunks]}))
    return out


def apply_claim_result(j, pos, text, allowed, cindex, store):
    """A model may verify a claim with the code it cites. It may NOT contradict one on its own:
    a "conflicts" answer only adds a point to check in the interview (false accusations cost most)."""
    from ..llm import parse_json
    data = parse_json(text) or {}
    verdict = data.get("verdict")
    ids = [str(i).strip("[] ") for i in (data.get("chunks") or []) if isinstance(i, (str, int))]
    evidence = []
    for chunk_id in ids:
        if chunk_id in allowed:
            chunk = cindex.by_id(chunk_id)
            evidence.append(store.code(j["repo"], chunk["path"], chunk["start"], chunk["end"]))
    evidence = clean(evidence)
    # The model's own wording is not put in replies (it can vary slightly between runs);
    # the reply text is built from the cited lines, which are stable.
    where = "; ".join("%s lines %d-%d" % (e["path"], e["start_line"], e["end_line"]) for e in evidence[:3])
    claim = j["claims"][pos]
    if verdict == "supported" and evidence:
        claim["status"] = "verified"
        claim["why"] = "The code shows it: %s." % where
        claim["evidence"] = clean(evidence + claim["evidence"])
        claim["checked_by"] = "model"
        _blame_check(j, claim, evidence, store)
    elif verdict == "conflicts" and evidence:
        j["flags"].append({"kind": "claim_conflict", "area": "understanding",
                           "text": "The code at %s may not match the claim \"%s\"." % (where, claim["claim"][:120]),
                           "evidence": evidence})


def _blame_check(j, claim, code_evidence, store):
    """Who wrote the lines that show a claim. In a shared repository, a claim whose code was
    written by other accounts becomes a point to probe (not a verdict: blame shows the last edit)."""
    hist = j["history"]
    if not hist["handle_known"] or hist["author_count"] < 2:
        return
    handles = j["handles"]
    lines = []
    for ev in code_evidence:
        try:
            lines += gitrepo.blame(store.repo_paths[j["repo"]], ev["path"], ev["start_line"], ev["end_line"])
        except RuntimeError:
            pass
    if not lines:
        return
    mine = sum(1 for _sha, email in lines if _author_key(email) in handles)
    share = mine / float(len(lines))
    claim["code_share_by_candidate"] = round(share, 2)
    j["heuristics"].append(heuristics.entry(
        "claim_code_share", round(share, 2),
        "the cited code was mostly written by other accounts" if share < heuristics.value("claim_code_share")
        else "the cited code was mostly written by the candidate's account", "%s: %s" % (j["repo"], claim["claim"][:60])))
    if share < heuristics.value("claim_code_share"):
        others = []
        for sha, email in lines:
            if _author_key(email) not in handles and sha not in others:
                others.append(sha)
        j["flags"].append({"kind": "claim_by_others", "area": "ownership",
                           "text": "The code behind the claim \"%s\" was last written by other accounts (%d%% of its lines by "
                                   "the candidate's account)." % (claim["claim"][:100], int(round(share * 100))),
                           "evidence": clean([store.commit(j["repo"], s) for s in others[:3]] + code_evidence[:1])})
        # The code is there, but the claim is about who built it: that part is not verified.
        claim["status"] = "unverifiable"
        claim["why"] = ("The code for this exists (%s), but only %d%% of those lines are by the candidate's account, so "
                        "their own part in it is not confirmed."
                        % ("; ".join("%s lines %d-%d" % (e["path"], e["start_line"], e["end_line"])
                                     for e in code_evidence[:2]), int(round(share * 100))))


def judge_project(project, repos, builds, handles, store):
    """Full judgement of one resume project."""
    repo, status = match_repo(project, repos)
    if repo is None:
        claims = [{"claim": t, "status": "unverifiable", "why": "No repository to check against.",
                   "evidence": clean([store.resume_quote(l)])}
                  for l, t in zip(project["bullets"], project["bullet_texts"])]
        return {"name": project["name"], "repo": None, "repo_status": status, "build": None,
                "index": None, "history": None, "claims": claims, "flags": [], "heuristics": [],
                "note": REPO_STATUS_TEXT[status] + " This is not held against the candidate.",
                "handles": [h.lower() for h in handles], "commits": []}
    name = repo["name"]
    commits = gitrepo.commits(repo["path"])
    index = projsummary.build_index(name, store)
    hist = history(name, commits, handles, store)
    flags, used = _history_flags(project, hist, name)
    flags += scan_injection(name, index, store, commits)
    build = builds.get(name)
    flags += _build_flags(name, build, store)
    claims = check_claims(project, name, index, hist, build, store)
    return {"name": project["name"], "repo": name, "repo_status": status, "build": build,
            "index": index, "history": hist, "claims": claims, "flags": flags, "heuristics": used, "note": None,
            "handles": [h.lower() for h in handles], "commits": commits}
