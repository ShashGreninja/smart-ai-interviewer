"""Service 6: the question backlog, built once in start().

Two sources, merged into one list of question items:

  templates  always available: an opener, questions on the flags the history raised,
             on the resume claims, on the design choices the summary found, and on
             the job requirements. Every template question points at real evidence.
  model      one batched call in start(): code-grounded questions per project, each tied
             to a code excerpt and carrying what a correct answer must mention.

Item fields: id, area, level (1-4), project, repo, question (one line), reason,
evidence, chunks (code index ids), expect (or None), req (requirement index or None),
priority (higher first) and kind.
"""

import re

from ..evidence import clean

AREAS = ("ownership", "understanding", "design_reasoning", "job_fit")
# Whole words only, and family or college only as the candidate's own: "agent", "a font family" and a
# project called School Portal are about the work.
PERSONAL = re.compile(r"\b(age|gender|married|marital|religio\w*|nationality|ethnic\w*|pregnan\w*|disabilit\w*|"
                      r"how old are you|where are you from|(?:your|which|what) (?:own )?(?:family|wife|husband|spouse|"
                      r"parents|children|health|caste|birthday|college|university|school))\b", re.IGNORECASE)


def one_line(text, limit=300):
    """Text on one line; a longer one ends at a whole word."""
    text = " ".join(str(text).split())
    if len(text) <= limit:
        return text
    cut = text[:limit - 2]
    return (cut.rsplit(" ", 1)[0] if " " in cut else cut).rstrip(" ,;:") + "..."


_THIRD_PERSON = re.compile(r"\bthe (?:developer|author|programmer|candidate)(?:'s|s')?(?= |\b)", re.IGNORECASE)


def _to_you(question):
    """The candidate is asked directly: "why did the developer choose" -> "why did you choose"."""
    return _THIRD_PERSON.sub(lambda m: "your" if m.group(0).lower().endswith(("'s", "s'")) else "you", question)


def _short(text, limit=110):
    text = one_line(text)
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "..."


def _requirement(text, limit=110):
    """A job requirement short enough to say aloud: a long one ("SQL: you can write ...") is named by its
    label, because cutting its sentence short leaves something nobody would say."""
    text = one_line(text)
    label = text.split(":", 1)[0]
    if len(text) > limit and len(label) <= 40:
        text = label
    return _short(text, limit).rstrip(".") + "."


class Backlog(object):
    def __init__(self):
        self.items = []

    def add(self, **item):
        q = one_line(item["question"], item.pop("limit", 300))
        if not q or PERSONAL.search(q) or any(i["question"] == q for i in self.items):
            return None
        item["question"] = q
        item["reason"] = one_line(item["reason"], 200)
        item.setdefault("timeline", None)   # the right order of letters, for a timeline question
        item.setdefault("chunks", [])
        item.setdefault("expect", None)
        item.setdefault("req", None)
        item.setdefault("claim", None)
        item.setdefault("conflict", False)  # the resume and the repository disagree on this point
        item.setdefault("follow", None)     # the follow-up to use when the judge gives none
        item["evidence"] = clean(item.get("evidence") or [])
        item["id"] = len(self.items) + 1
        self.items.append(item)
        return item


# ---- templates ------------------------------------------------------------

def _opener(b, j, store, code_index, priority):
    readme = j["index"]["readme"] if j["index"] else None
    ev = [j["history"]["evidence"]["first"]]
    if readme:
        ev.append(store.code(j["repo"], readme, 1, 15))
    elif code_index and code_index.overview_chunks(1):
        c = code_index.overview_chunks(1)[0]
        ev.append(store.code(j["repo"], c["path"], c["start"], c["end"]))
    overview = (j.get("summary") or {}).get("overview")
    first = ((j.get("history") or {}).get("first") or {}).get("subject")
    expect = " ".join(x for x in (
        ("What the project does, from its code: %s" % overview) if overview else "",
        ("The first commit was: \"%s\"." % first[:120]) if first else "") if x) or None
    b.add(area="understanding", level=1, project=j["name"], repo=j["repo"], kind="opener", priority=priority,
          question="In a few sentences, what does %s do, and which part of it did you build first?" % j["name"],
          reason="Opening question: level 1 is what the project does; the first part built is an ownership check.",
          evidence=ev, expect=expect)


def _flag_questions(b, j, priority):
    hist = j["history"]
    asked = set(_conflict(c, j)[0] for c in j["claims"] if c["status"] == "contradicted")
    for flag in j["flags"]:
        kind = flag["kind"]
        if (kind == "short_history" and "duration" in asked) or (kind == "other_authors" and "solo" in asked):
            continue  # the question on the contradicted claim asks the same thing
        if kind == "bulk_commit" and hist["largest"]:
            q = ("Most of %s arrived in one commit (%s). How did the code come together before that commit, "
                 "and why was it committed at once?" % (j["name"], hist["largest"]["sha"][:7]))
        elif kind == "short_history":
            q = ("The history of %s covers only %d day(s). Where was the project developed before that, and what "
                 "did the first working version look like?" % (j["name"], hist["active_days"]))
        elif kind == "other_authors":
            q = ("Several accounts committed to %s. Which parts did you write yourself, and which did others write?"
                 % j["name"])
        elif kind == "dates":
            q = ("The commits of %s run from %s to %s. How does that match the period on your resume?"
                 % (j["name"], hist["first_date"], hist["last_date"]))
        elif kind == "claim_by_others":
            q = ("The code behind one of your resume claims for %s was last edited by other accounts. Walk me "
                 "through that part: what did you write in it, and what changed after you?" % j["name"])
        elif kind == "claim_conflict":
            q = ("The code of %s may not do what one resume line says. %s How does it actually work?"
                 % (j["name"], _short(flag["text"], 160)))
        elif kind == "build_failed":
            q = ("The recorded build of %s failed%s. What causes that, and how would you fix it?"
                 % (j["name"], (" with \"%s\"" % _short(flag["line"], 100)) if flag.get("line") else ""))
        elif kind == "run_failed":
            q = ("The recorded test run of %s ended%s. Which tests fail, and why?"
                 % (j["name"], (" with \"%s\"" % _short(flag["line"], 100)) if flag.get("line") else " with an error"))
        else:  # injection text is reported in the notes, not asked about
            continue
        b.add(area="ownership" if flag["area"] == "ownership" else "understanding", level=2, project=j["name"],
              repo=j["repo"], kind="flag:" + kind, priority=priority, question=q,
              reason="Probes a point the repository raised: %s" % _short(flag["text"], 150),
              evidence=flag["evidence"])


def _conflict(claim, j):
    """(kind, what the repository shows, question, follow-up) for a claim the repository contradicts."""
    why, hist = claim["why"], j["history"]
    fact = why.split(", but ", 1)[1].rstrip(".") if ", but " in why else why.rstrip(".")
    if why.startswith("The claim says the candidate built it alone"):
        return "solo", fact, "Which parts are yours?", "Which file is entirely your own work, and what does it do?"
    if why.startswith("The claim gives about"):
        if hist["first_date"] == hist["last_date"]:
            fact = "all %d commits are from one day, %s" % (hist["commit_count"], hist["first_date"])
        else:
            fact = "the commits only run from %s to %s" % (hist["first_date"], hist["last_date"])
        return ("duration", fact, "What explains the difference?",
                "What existed before the first commit, and where was it kept?")
    if why.startswith("No file on main"):
        tech = why.rsplit(" uses ", 1)[1].rstrip(".")
        return ("tech", "no code in the repository uses %s" % tech, "What explains the difference?",
                "What should that resume line say instead, going by the code that is there?")
    return "other", fact, "What explains the difference?", "What in the repository supports that line?"


def _conflict_question(b, j, pos, c, priority):
    """The resume and the repository disagree. The candidate is told what the repository shows and gets to explain."""
    _kind, fact, ask, follow = _conflict(c, j)
    b.add(area="ownership", level=2, project=j["name"], repo=j["repo"], kind="claim", claim=pos, priority=priority,
          conflict=True, follow=follow, evidence=c["evidence"],
          question="Your resume says \"%s\" about %s, but %s. %s" % (_short(c["claim"].rstrip(".")), j["name"], fact, ask),
          reason="The resume and the repository disagree, so the candidate gets to explain. %s" % _short(c["why"], 110),
          expect="Repository fact: %s A good answer explains the gap openly or corrects the resume line; admitting that "
                 "the line is wrong, or that the work is somewhere else, is a good answer. Repeating the claim without "
                 "explaining the gap is not." % c["why"])


def _claim_questions(b, j, priority):
    for pos, c in enumerate(j["claims"]):
        claim = _short(c["claim"])
        if c["status"] == "contradicted":
            continue  # asked first, see build_backlog
        if c["status"] == "verified" and any(e["type"] == "code" for e in c["evidence"]):
            code = [e for e in c["evidence"] if e["type"] == "code"][0]
            q = ("Your resume says \"%s\". How does %s implement it, step by step?" % (claim, code["path"]))
            area, level, p, why = "understanding", 2, priority, "The claim is shown in the code; the author should explain how it works."
        elif j["repo"] is not None:
            q = "Your resume says \"%s\". Where in %s does that happen, and how does it work?" % (claim, j["name"])
            area, level, p, why = "understanding", 2, priority - 1, "The repository check could not confirm this claim."
        else:
            q = "Your resume says \"%s\" about %s. How did you build that part?" % (claim, j["name"])
            area, level, p, why = "understanding", 2, priority - 2, "There is no repository for this project, so only the interview can check it."
        expect = ("The repository check found this claim %s: %s" % (c["status"], _short(c.get("why") or "", 200))
                  if j["repo"] is not None else None)
        b.add(area=area, level=level, project=j["name"], repo=j["repo"], kind="claim", claim=pos, priority=p,
              question=q, reason=why, evidence=c["evidence"], expect=expect)


def _commit_question(b, j, store, priority):
    """An ownership question about one real commit of the candidate: authors remember why a change was made."""
    from .judgement import _author_key
    commits = [c for c in j.get("commits") or [] if not c["merge"] and c["files"] and c["added"] > 0]
    handles = j.get("handles") or []
    mine = [c for c in commits if _author_key(c["author_email"]) in handles] or commits
    if len(mine) < 3:
        return
    largest = j["history"]["largest"]["sha"] if j["history"]["largest"] else None
    middle = [c for c in mine[1:-1] if c["sha"] != largest] or mine[1:]
    pick = max(middle, key=lambda c: (min(c["added"], 400), c["timestamp"]))
    files = [f for f in pick["files"] if "=>" not in f][:2]
    if not files:
        return
    b.add(area="ownership", level=2, project=j["name"], repo=j["repo"], kind="commit", priority=priority,
          question="Commit %s in %s changed %s. What did that change add or fix, and why was it needed?"
                   % (pick["sha"][:7], j["name"], " and ".join(files)),
          reason="An author can explain why a specific change in the history was made.",
          evidence=[store.commit(j["repo"], pick["sha"][:12])])


def _decision_name(decision, ev, repo, store):
    """The function or class a design choice is about: the one its text names, or the only one in the excerpt."""
    from .history import definition
    lines = (store.file_lines(repo, ev["path"]) or [])[ev["start_line"] - 1:ev["end_line"]]
    names = [n for n in (definition(line) for line in lines) if n]
    said = [n for n in names if re.search(r"(?<!\w)%s(?!\w)" % re.escape(n), decision)]
    return said[0] if said else (names[0] if len(set(names)) == 1 else None)


def _decision_questions(b, j, store, priority):
    for n, d in enumerate((j.get("summary") or {}).get("decisions", [])[:3]):
        ev = d["evidence"][0]
        name = _decision_name(d["text"], ev, j["repo"], store)
        if name:
            q = ("Look at `%s` in %s of %s. Why did you build it this way and not another, and what does that cost?"
                 % (name, ev["path"], j["name"]))
        else:
            q = ("In %s lines %d-%d of %s, why did you choose this approach, and what does it cost?"
                 % (ev["path"], ev["start_line"], ev["end_line"], j["name"]))
        b.add(area="design_reasoning", level=3, project=j["name"], repo=j["repo"], kind="decision",
              priority=priority - n, chunks=[d["chunk"]], expect=d["text"],
              question=q,
              reason="Level 3: a design choice visible in the code. %s" % _short(d["text"], 140),
              evidence=d["evidence"])
    if j["repo"] is not None:
        b.add(area="design_reasoning", level=4, project=j["name"], repo=j["repo"], kind="adapt", priority=priority - 3,
              question="If %s had to handle ten times more data or users, what would break first, and how would you change it?"
                       % j["name"],
              reason="Level 4: adapting the project to a new constraint.",
              evidence=[j["history"]["evidence"]["last"]])


def best_for_requirement(judgements, i):
    """(project judgement, relevance score 0-3) that shows requirement i best; (None, 0) if none."""
    best, best_score = None, -1
    for j in judgements:
        if not j["repo"]:
            continue
        score = dict((s["req"], s["score"]) for s in j.get("relevance_scores") or []).get(i, 0)
        if score > best_score:
            best, best_score = j, score
    return best, max(best_score, 0)


def match_requirement(text, reqs):
    """Index of the requirement sharing the most words with text, or None."""
    from ..retrieval import tokens
    words = set(tokens(text))
    best, overlap = None, 0
    for i, r in enumerate(reqs):
        n = len(words & set(tokens(r["text"])))
        if n > overlap:
            best, overlap = i, n
    return best


# A concrete question for a requirement the project hardly shows, by what the requirement is about (its
# label, when it has one). The wording stays true when the project does have some of it.
_GAPS = (
    (re.compile(r"\b(databases?|sql|schemas?|data model\w*)\b", re.I),
     "Which tables would you give %s if you designed its database today, and how would they connect?"),
    (re.compile(r"\b(secur\w*|authenticat\w*)\b", re.I),
     "What could a stranger misuse in %s, and what would you change to stop them?"),
    (re.compile(r"\b(performan\w*|latency|scal(?:e|ing|ab\w*)|optimi[sz]\w*)\b", re.I),
     "Which part of %s would get slow first, how would you measure it, and what would you change?"),
    (re.compile(r"\b(tests?|tested|testing)\b", re.I),
     "Which part of %s would you test first, what would that test check, and what would it miss?"),
)


def _job_questions(b, judgements, reqs, store, priority):
    musts = [(i, r) for i, r in enumerate(reqs) if r["priority"] == "must"] or list(enumerate(reqs))
    for rank, (i, r) in enumerate(musts[:4]):
        best, best_score = best_for_requirement(judgements, i)
        if best is None:
            best_score = -1
        req = _requirement(r["text"])
        jd_ev = store.jd_quote(r["line"])
        if best is not None and best_score >= 2:
            b.add(area="job_fit", level=3, project=best["name"], repo=best["repo"], kind="job", req=i,
                  req_cap=best_score + 1, priority=priority - rank,
                  question="The job asks for: %s Pick one part of %s that shows it. What did you have to decide there, "
                           "and what did that choice cost?" % (req, best["name"]),
                  reason="Job requirement the project covers (score %d of 3)." % best_score,
                  evidence=[jd_ev, best["history"]["evidence"]["last"]])
        else:
            target = best or (judgements[0] if judgements else None)
            name = target["name"] if target else "your main project"
            ev = [jd_ev] + ([target["history"]["evidence"]["last"]] if target and target["repo"] else [])
            gap = next((q for pattern, q in _GAPS if pattern.search(r["text"].split(":", 1)[0])), None)
            ask = (gap % name) if gap else ("Which part of %s comes closest to this, and what would you add or change so "
                                            "that it fully meets it?" % name)
            b.add(area="job_fit", level=4, project=name, repo=target["repo"] if target else None, kind="job", req=i,
                  req_cap=max(best_score, 0) + 1, priority=priority - rank,
                  question="The job asks for: %s %s" % (req, ask),
                  reason="Job requirement the projects show only loosely (best score %d of 3): tests whether the "
                         "candidate can adapt their work." % max(best_score, 0),
                  evidence=ev)


def build_backlog(judgements, reqs, store, code_indexes, model_items):
    """All question items, templates and model questions together. Order of items is deterministic."""
    b = Backlog()
    with_repo = [j for j in judgements if j["repo"]]
    if with_repo:
        _opener(b, with_repo[0], store, code_indexes.get(with_repo[0]["repo"]), priority=100)
    elif judgements:
        b.add(area="understanding", level=1, project=judgements[0]["name"], repo=None, kind="opener", priority=100,
              question="In a few sentences, what does %s do, and which part of it did you build?" % judgements[0]["name"],
              reason="Opening question; there is no repository, so the interview is the only check.",
              evidence=judgements[0]["claims"][0]["evidence"] if judgements[0]["claims"] else [])
    for n, j in enumerate(with_repo):
        for k, (pos, c) in enumerate((pos, c) for pos, c in enumerate(j["claims"]) if c["status"] == "contradicted"):
            _conflict_question(b, j, pos, c, priority=90 - 5 * n - k)  # the strongest evidence there is: asked first
        _flag_questions(b, j, priority=80 - 5 * n)
    for item in model_items:
        b.add(**item)
    from . import history
    for n, j in enumerate(with_repo):
        moments = history.question_items(j, store, priority=58 - 5 * n)
        j["history_questions"] = len(moments)  # the report asks for one of these answered before Author
        for item in moments:
            b.add(**item)
        if not moments:  # no telling moment in the history: the order of the changes, and one real commit
            if j.get("timeline"):
                b.add(**history.timeline_item(j, j["timeline"], priority=57 - 5 * n))
            _commit_question(b, j, store, priority=55 - 5 * n)
        if n < 2:
            _decision_questions(b, j, store, priority=50 - 5 * n)
    for n, j in enumerate(judgements):
        _claim_questions(b, j, priority=45 - 5 * n)
    for n, j in enumerate(with_repo[1:]):
        _opener(b, j, store, code_indexes.get(j["repo"]), priority=30 - n)
    _job_questions(b, judgements, reqs, store, priority=60)
    return b.items


# ---- model questions ------------------------------------------------------

def points_text(j):
    lines = ["- " + f["text"] for f in j["flags"] if f["kind"] != "injection"]
    lines += ["- resume claim (%s): %s" % (c["status"], c["claim"]) for c in j["claims"]]
    return "\n".join(lines[:12]) or "- none"


def request(j, code_index):
    from .. import prompts, retrieval
    from .projsummary import facts_text
    chunks = code_index.overview_chunks(6)
    for c in j["claims"]:
        for hit in code_index.search(c["claim"], k=1):
            if hit not in chunks and len(chunks) < 9:
                chunks.append(hit)
    user = prompts.QUESTIONS.format(facts=facts_text(j), points=prompts.data(points_text(j), "POINTS"),
                                    chunks=prompts.data(retrieval.render(chunks, max_chars=1300), "CODE"))
    return {"system": prompts.SYSTEM, "user": user, "max_tokens": 900}, [c["id"] for c in chunks]


def parse(text, j, allowed, code_index, store, priority=70):
    """Model output -> backlog items. Anything not tied to an allowed code excerpt is dropped."""
    from ..llm import parse_json
    data = parse_json(text) or {}
    out = []
    for n, q in enumerate((data.get("questions") or [])[:8]):
        if not isinstance(q, dict) or not isinstance(q.get("question"), str):
            continue
        area = q.get("area")
        if area not in ("understanding", "design_reasoning", "ownership"):
            continue
        try:
            level = int(q.get("level"))
        except (TypeError, ValueError):
            continue
        if level < 1 or level > 4:
            continue
        chunk_id = str(q.get("chunk", "")).strip("[] ")
        if chunk_id not in allowed:
            continue
        chunk = code_index.by_id(chunk_id)
        ev = store.code(j["repo"], chunk["path"], chunk["start"], chunk["end"])
        question = _to_you(one_line(q["question"], 260))
        if ev is None or "\n" in question or not question.endswith("?"):
            continue
        expect = one_line(q["expect"], 300) if isinstance(q.get("expect"), str) else None
        out.append({"area": area, "level": level, "project": j["name"], "repo": j["repo"], "kind": "model",
                    "priority": priority - n, "question": question, "chunks": [chunk_id], "expect": expect,
                    "reason": "Level %d question on %s lines %d-%d." % (level, ev["path"], ev["start_line"], ev["end_line"]),
                    "evidence": [ev]})
    return out
