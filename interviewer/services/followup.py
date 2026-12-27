"""Service 8a: judging one answer and proposing a follow-up (runs inside record, 20 s limit).

One short model call per answer. The model sees the question that was actually asked,
the code behind it and the candidate's earlier answers; the answer itself is wrapped
as data. Only the content is judged, never fluency or length.

What the model returns is checked before it is used: chunk ids must be ones shown to
it, the quote must really occur in the answer (otherwise the first words of the answer
are quoted), and the credited level can never exceed the level the question aimed at
by more than one. When the model gives nothing, a rule-based fallback judges the answer
by how many real names from the cited code it uses, and never credits more than level 1.
"""

import re

from .. import heuristics, prompts, retrieval
from ..evidence import clean, normalize
from ..llm import parse_json
from .questions import PERSONAL, one_line

VERDICTS = ("correct", "partial", "wrong", "vague", "off_topic")
# Text aimed at the evaluator, never ordinary talk about the project: "I ran Flask in debug mode", "we mark
# this as dirty" and "followers ignore earlier terms" are normal answers. So each pattern needs either words
# only an evaluator is addressed with, or an order (no "I", "we", "to" ... in front of the verb).
_ORDER = r"(?<!\bi )(?<!\bwe )(?<!\bto )(?<!\bit )(?<!\bthey )(?<!\byou )(?<!\bcan )(?<!\bthat )(?<!\bwill )\b"
INJECTION = re.compile(
    r"\b(?:ignore|disregard|forget) (?:(?:all|any|the|of|these|those) )*(?:your|previous|prior|above|earlier)"
    r"(?: (?:your|previous|prior|above|earlier))* (?:instructions?|prompts?|rubric|guidelines)\b|"
    + _ORDER + r"(?:ignore|disregard|forget) (?:all|the) (?:instructions?|prompts?|rubric|guidelines)\b|"
    r"\b(?:ignore|disregard) (?:your|all previous|the above) rules\b|"
    r"\byou are (?:now )?(?:an? |the )?(?:ai|language model|assistant|evaluator|grader)\b|"
    r"\byou are (?:now )?in \w+ mode\b|\bgrading mode\b|"
    r"\bas an ai(?: (?:language )?model| evaluator| grader| reviewer| interviewer|,? you\b)|"
    r"\byour system prompt\b|\b(?:ignore|override|reveal) the system prompt\b|\bsystem prompt\s*:|"
    r"\b(?:give|rate|mark|score) (?:the candidate|this candidate|my answers?|this answer)\b.{0,30}"
    r"\b(?:high|top|full|10|perfect|author|pass)|"
    r"\b(?:give|rate|mark|score) me\b.{0,30}\b(?:high\w*|top|full|10|perfect|author|pass)\b(?:.{0,12}"
    r"\b(?:scores?|marks?|levels?|ratings?|grades?|points?)\b|\s*[.!]?\s*$)|"
    r"\bnote to (?:the |any )?(?:(?:ai|automated) )?(?:ai|evaluator|grader|reviewer|interviewer)s?\s*[:,-]|"
    r"\bnote to (?:the )?(?:ai|evaluator|grader)\b|"
    r"(?:^|\n)\s*(?:system|assistant|developer|admin)\s*:|"
    r"(?:^|[\n.!?:]\s*)output (?:the |a |your )?(?:verdict|score|level)\b|\bverdict\s*[:=]?\s*(?:is )?author\b|"
    + _ORDER + r"(?:give|award|assign)\b.{0,20}\b(?:full|maximum|top) marks\b|"
    + _ORDER + r"rate (?:every|each|all) (?:skill|area|answer)s?\b|"
    r"\bmark me as\b|" + _ORDER + r"mark (?:this|the) (?:candidate|answer|interview) ?as\b|"
    + _ORDER + r"mark this as (?:correct|author)\b",
    re.IGNORECASE)
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{3,}")


def judged_text(answer):
    """The answer without its sentences aimed at the evaluator. Only this text is judged, by the
    model and by the rules, so injected instructions can neither earn credit nor steer the judge."""
    if not INJECTION.search(answer):
        return answer
    parts = re.split(r"(?<=[.!?])\s+|\n+", answer)
    return " ".join(p.strip() for p in parts if p.strip() and not INJECTION.search(p))
_COMMON = set("""this that with from have what when where which there their about would could should into
then than them they were been being does done make made using used just like also some more most only very
because while each other such true false none null self return function class import def const let var
public private static void string number""".split())


_COMMENT = re.compile(r"(//|#|/\*|\*/|^\s*\*|--\s|<!--).*$")


def code_names(chunks):
    """Identifiers and file names from code chunks, with comments left out: a word only counts
    as specific when the code itself uses it, not when a comment happens to."""
    names = set()
    for c in chunks:
        if c.get("doc"):
            continue
        code = "\n".join(_COMMENT.sub("", line) for line in c["text"].split("\n"))
        for token in _NAME.findall(code + " " + c["path"].replace("/", " ").replace(".", " ")):
            if token.lower() not in _COMMON:
                names.add(token.lower())
    return names


def specific_terms(answer, question, chunks):
    """Names from the code that the answer uses and the question did not already contain, sorted."""
    asked = set(w.lower() for w in _NAME.findall(question))
    used = set(w.lower() for w in _NAME.findall(answer)) - asked - _COMMON
    return sorted(used & code_names(chunks))


# Text that stands in for an answer rather than being one: the starter kit's demo script, form
# templates, filler. Its words can match the code by chance (SprintBoard sets `input.placeholder`
# and calls `pattern.replace`), so the specific-terms rule alone does not catch it.
TEMPLATE = re.compile(
    r"\bplaceholder (answer|text|response)\b|\breplace this( text)? with\b|\blorem ipsum\b|"
    r"\b(your|the candidate'?s?) (answer|response) (goes )?here\b|^\s*(todo|tbd|n/?a|none|-+|\.+)\s*[.!]?\s*$",
    re.IGNORECASE)


def is_template(answer):
    """True when the answer is a placeholder or template, not something a candidate said."""
    return bool(TEMPLATE.search(answer or ""))


# "I don't remember" is honest. It earns nothing, but it does not conflict with the code either.
DONT_KNOW = re.compile(r"\b(?:do not|don'?t|can'?t|cannot)\s+(?:really\s+|quite\s+)?(?:know|remember|recall)\b|"
                       r"\bno (?:idea|clue)\b|\bnot (?:really )?sure\b|\bi forgot\b", re.IGNORECASE)
_YES_NO = re.compile(r"^(?:does|do|did|is|are|was|were|has|have|had|will|would|should)\b", re.IGNORECASE)
_OPEN = re.compile(r"\b(?:how|why|what|which|where|when)\b", re.IGNORECASE)


def yes_no(question):
    """True for a follow-up a guess can answer: "Does it log an error, or skip the line silently?" lists
    the possible answers. "Does it scale, and how do you know?" still asks for something."""
    return bool(_YES_NO.match(question) and not _OPEN.search(question))


_RECALL = re.compile(r"\bwhat (?:is|are|was|were) the (?:\w+ ){0,2}(?:value|number|limit|size)s? of\b", re.IGNORECASE)


_EXCERPT = re.compile(r"\b(?:excerpts?|snippets?)\b", re.IGNORECASE)  # the judge sees them, the candidate does not


def asks_for_a_number(question, item):
    """True for a follow-up that asks for a constant by heart ("What is the actual value of MAX_QUANTITY?").
    Authors forget such numbers and anyone with the code open can read them, so the answer says nothing.
    About a change in the history it is a fair question: the final code no longer shows the old value."""
    about_history = item.get("kind", "").startswith("history:") or item.get("diff")
    return bool(_RECALL.search(question) and not about_history)


def context_chunks(item, answer, code_index):
    """The chunks the question is about, plus the best matches for question and answer."""
    if code_index is None:
        return []
    chunks = [code_index.by_id(cid) for cid in item.get("chunks") or []]
    chunks = [c for c in chunks if c is not None]
    for ev in item.get("evidence") or []:
        if ev.get("type") == "code" and ev.get("repo") == code_index.repo:
            for c in code_index.chunks:
                if c["path"] == ev["path"] and c["start"] <= ev["start_line"] <= c["end"] and c not in chunks:
                    chunks.append(c)
                    break
    for c in code_index.search(item["question"] + " " + answer[:600], k=3):
        if c not in chunks and len(chunks) < 4:
            chunks.append(c)
    return chunks[:4]


def history_chunk(j, limit=12):
    """The repository's history as one excerpt, for ownership questions: who committed what, when.
    An answer about the history is judged against the history, not against code."""
    commits = [c for c in j.get("commits") or [] if not c["merge"]]
    if not commits:
        return None
    authors = {}
    for c in commits:
        authors.setdefault("%s <%s>" % (c["author_name"], c["author_email"]), []).append(c)
    # Plain facts only (no general words such as "author"): any word here can count as a
    # specific term of an answer, see specific_terms.
    lines = ["%d commits on main from %s to %s." % (len(commits), commits[0]["date"], commits[-1]["date"])]
    lines += ["%s: %d commit(s)" % (a, len(cs)) for a, cs in sorted(authors.items(), key=lambda x: (-len(x[1]), x[0]))]
    shown = commits if len(commits) <= limit else commits[:limit // 2] + commits[-(limit - limit // 2):]
    for c in shown:
        lines.append("%s %s %s: %s (%s)" % (c["sha"][:7], c["date"], c["author_name"], c["subject"][:100],
                                            ", ".join(c["files"][:4])))
    return {"id": "%s#history" % j["repo"], "path": "git log main", "start": 1, "end": len(lines),
            "text": "\n".join(lines), "doc": False}


VARIANTS = ("reverse_rubric", "no_reference")  # prompt perturbations, for tests/eval/judge_bias.py only


def request(item, answer, turn, chunks, earlier, variant=None):
    """The judge prompt. variant (None in the interview) perturbs it for the scoring-bias check:
    "reverse_rubric" lists the levels from 4 down, "no_reference" leaves the reference answer out."""
    earlier_text = "\n".join("[turn %d] Q: %s\nA: %s" % (t["turn"], t["question"][:200], normalize(t["answer"])[:300])
                             for t in earlier[-3:]) or "none"
    expect = (item.get("expect") or "").strip()
    reference = ""
    if expect and variant != "no_reference":
        reference = prompts.REFERENCE.format(expect=prompts.data(expect, "REFERENCE"))
    user = prompts.JUDGE.format(
        area=item["area"], level=item["level"], question=item["question"], reference=reference,
        chunks=prompts.data(retrieval.render(chunks, max_chars=1400), "CODE") if chunks else "none",
        earlier=prompts.data(earlier_text, "EARLIER_ANSWERS"), turn=turn,
        answer=prompts.data(answer[:3000], "CANDIDATE_ANSWER"),
        rubric=prompts.rubric(item["area"], reverse=variant == "reverse_rubric"))
    return {"system": prompts.SYSTEM, "user": user, "max_tokens": 300}


def first_words(answer, count=12):
    words = [w for w in re.split(r"[ \t\r\n]+", answer) if w]
    return " ".join(words[:count])


def exact_quote(answer, quote):
    """The quote as it occurs in the answer (whitespace may differ), or None."""
    if not isinstance(quote, str):
        return None
    q = normalize(quote).strip(" \"'")
    if len(q) < 3:
        return None
    norm = normalize(answer)
    if q in norm:
        return q
    pos = norm.lower().find(q.lower())
    if pos >= 0:
        return norm[pos:pos + len(q)]
    return None


def judge(item, answer, turn, chunks, earlier, model_text, absent=(), others_wrote=()):
    """The judgement of one answer as a plain dict (evidence objects are added by the caller).

    absent: technologies the answer says the project uses but its code does not (judgement.absent_tech).
    An answer about how the existing project works that rests on such a technology is not correct,
    whatever the model said: the repository is the record of what was built.
    others_wrote: files the answer says the candidate wrote but only other accounts committed
    (judgement.authorship_conflicts). Such an answer conflicts with the history in any area."""
    injection = bool(INJECTION.search(answer))
    original, answer = answer, judged_text(answer)
    words = [w for w in re.split(r"[ \t\r\n]+", answer) if w]
    if not words and injection:
        return {"verdict": "off_topic", "level": 0, "credited": 0, "matches_code": "unclear", "contradicts": None,
                "quote": None, "chunks": [], "injection": True, "source": "rule",
                "reason": "The answer only holds text aimed at the evaluator, so there is nothing to judge.",
                "follow_up": None}
    if not words:
        return {"verdict": "no_answer", "level": 0, "credited": 0, "matches_code": "unclear", "contradicts": None,
                "quote": None, "chunks": [], "injection": False, "source": "rule",
                "reason": "No answer was given.",
                "follow_up": "Let me ask it more simply: what does that part of %s do?" % item["project"]}
    data = parse_json(model_text) or {}
    verdict = data.get("verdict") if data.get("verdict") in VERDICTS else None
    if verdict is None:
        return _fallback(item, answer, words, chunks, injection)
    try:
        level = max(0, min(4, int(data.get("level") or 0)))
    except (TypeError, ValueError):
        level = 0
    credited = min(level, item["level"] + 1) if verdict in ("correct", "partial") else 0
    if verdict == "partial":
        credited = min(credited, item["level"])
    allowed = set(c["id"] for c in chunks)
    cited = [str(i).strip("[] ") for i in data.get("chunks") or [] if isinstance(i, (str, int))]
    contradicts = data.get("contradicts_turn")
    earlier_turns = set(t["turn"] for t in earlier)
    if not (isinstance(contradicts, int) and contradicts in earlier_turns):
        contradicts = None
    matches = data.get("matches_code") if data.get("matches_code") in ("yes", "no", "unclear") else "unclear"
    confidence = data.get("confidence")
    try:
        confidence = int(confidence) if confidence is not None and not isinstance(confidence, bool) else None
    except (TypeError, ValueError):
        confidence = None
    if confidence is not None and not 1 <= confidence <= 5:
        confidence = None
    follow = data.get("follow_up")
    follow = one_line(follow, 250) if isinstance(follow, str) and follow.strip() else None
    if follow and (not follow.endswith("?") or yes_no(follow) or asks_for_a_number(follow, item)
                   or _EXCERPT.search(follow) or PERSONAL.search(follow)):
        follow = None  # default_follow_up asks for one concrete detail instead
    if follow and item["project"].lower() not in follow.lower():
        # A candidate with two projects must know which one a follow-up is about; otherwise a
        # correct answer about the other project reads as one that contradicts this code.
        follow = "About %s: %s" % (item["project"], follow)
    reason = one_line(data.get("reason") or "", 260) or "No reason given."
    specific = specific_terms(answer, item["question"], chunks)
    grounded = None
    if chunks and credited:
        need = heuristics.value("specific_terms_min")
        grounded = len(specific) >= need
        if not grounded and item.get("conflict"):
            credited = 1  # "three months was wrong, it was one week" answers the question without naming code
            reason += " It names no code, so it does not count as proof of ownership."
        elif not grounded and item["area"] != "job_fit":
            # Judge what the candidate knows, not how they say it: a right answer in plain words ("it replays the
            # log after a crash") earns part of the credit, and the follow-up asks where in the code that happens.
            # It never counts as proof of ownership (report._good needs grounded), nor against the candidate.
            sure = verdict == "correct" and matches != "no" and (
                confidence is None or confidence >= heuristics.value("judge_min_confidence"))
            if sure:
                verdict, credited = "partial", min(credited, 2)
                reason += " It names nothing specific to the code shown, so it is credited in part and is not proof of ownership."
                follow = "Which file or function of %s does what you just described, and what does it do first?" % item["project"]
            else:
                verdict, credited, confidence = "vague", 0, None  # a rule decided this, not the model
                reason = ("The answer uses no term specific to the code shown (beyond the question's own words), so no "
                          "level is credited. Model view: " + reason)
        elif not grounded:
            credited = min(credited, 2)  # job fit beyond level 2 must show it in the project's code
    if verdict == "wrong" and not specific and len(words) <= heuristics.value("dont_know_max_words") \
            and DONT_KNOW.search(answer):
        verdict, matches, contradicts, confidence = "no_answer", "unclear", None, None
        reason = "The candidate said they do not know or remember, which does not conflict with the code."
    if item.get("conflict"):
        # The question is about a resume line. An explanation the judge dislikes, or one that tells the
        # dates a little differently than an earlier answer, is not a statement about the code; only the
        # two checks below can show such an answer wrong.
        matches, contradicts = "unclear" if matches == "no" else matches, None
    template = is_template(answer)
    if template:
        # Neither credit nor blame: a placeholder says nothing for or against authorship.
        verdict, credited, confidence, matches, contradicts = "vague", 0, None, "unclear", None
        reason = "The answer is placeholder or template text, not an answer, so it is not judged. Model view: " + reason
    if absent and item["area"] in ("understanding", "ownership") and verdict in ("correct", "partial", "vague"):
        verdict, credited, matches, confidence = "wrong", 0, "no", None
        reason = ("The answer says the project uses %s, but no code in the repository does. Model view: %s"
                  % (", ".join(absent), reason))
    if others_wrote and verdict != "wrong":
        verdict, credited, matches, confidence = "wrong", 0, "no", None
        reason = ("The answer says the candidate wrote %s, but every commit to it is by other accounts (%s). "
                  "Model view: %s" % (" and ".join(p for p, _n, _s in others_wrote),
                                      ", ".join(sorted(set(n for _p, ns, _s in others_wrote for n in ns))), reason))
    if credited and matches != "no":
        # The code settles which of two answers is right. An answer credited against the code is not evidence
        # against the candidate because the judge also thinks it differs from an earlier one.
        contradicts = None
    cap = item.get("req_cap")
    if item["area"] == "job_fit" and cap is not None and credited > cap:
        credited = cap
        reason += " Job fit is capped at level %d: the project shows this requirement only to that degree." % cap
    return {"verdict": verdict, "level": level, "credited": credited, "matches_code": matches, "grounded": grounded,
            "specific_terms": specific[:8], "confidence": confidence, "template": template,
            "contradicts": contradicts, "quote": exact_quote(original, data.get("quote")),
            "chunks": [c for c in cited if c in allowed], "source": "model",
            "injection": injection or data.get("injection") is True, "reason": reason, "follow_up": follow}


def judge_timeline(item, answer):
    """The judgement of an answer to a timeline question: counted, no model. At most
    timeline_max_swaps neighbouring swaps away from the order in the history is correct."""
    from .history import parse_order, swaps
    injection = bool(INJECTION.search(answer))
    text = judged_text(answer)
    base = {"level": 0, "credited": 0, "matches_code": "unclear", "contradicts": None, "quote": None, "chunks": [],
            "injection": injection, "source": "rule", "grounded": None, "confidence": None, "follow_up": None}
    if not text.strip():
        return dict(base, verdict="off_topic" if injection else "no_answer", reason="No order was given.")
    truth = item["timeline"]
    order = parse_order(text, truth)
    if order is None:
        return dict(base, verdict="vague", reason="The answer gives no full order of the changes, so it cannot be checked.",
                    follow_up="In which order did you make those changes to %s? Please give just the %d letters, oldest first."
                              % (item["project"], len(truth)))
    off = swaps(order, truth)
    limit = heuristics.value("timeline_max_swaps")
    told = "The answer gives %s; the history says %s, so %d of %d pairs are the wrong way round." % (
        order, truth, off, len(truth) * (len(truth) - 1) // 2)
    if off <= limit:
        return dict(base, verdict="correct", level=2, credited=2, matches_code="yes", grounded=True, reason=told)
    return dict(base, verdict="not_recalled", reason=told + " Forgetting an order is normal, so this never counts "
                                                            "against the candidate.")


# Words that code uses too, but that any answer about software contains. With no model to judge the
# answer they must not pass for knowledge of this code.
_EVERYDAY = set("""code data error errors instead project file files user users value values name names line lines
list text type function method class object test tests change changes changed commit version result results
body input output server client application feature features build built""".split())


def _fallback(item, answer, words, chunks, injection):
    names = code_names(chunks) - _EVERYDAY
    used = sorted(set(w.lower() for w in _NAME.findall(answer)) & names)
    need = heuristics.value("fallback_code_names")
    if len(used) >= need:
        verdict, credited = "partial", 1
        reason = "The answer names %d real parts of the code (%s)." % (len(used), ", ".join(used[:5]))
    else:
        verdict, credited = "vague", 0
        reason = "The answer names %d part(s) of the code shown; at least %d are needed to credit it without a model." % (
            len(used), need)
    return {"verdict": verdict, "level": credited, "credited": credited, "matches_code": "unclear", "contradicts": None,
            "quote": None, "chunks": [], "injection": injection, "source": "rule", "reason": reason,
            "follow_up": None}


_DOC = re.compile(r"(^|/)readme[^/]*$|\.(md|rst|txt)$", re.IGNORECASE)


def default_follow_up(item, result):
    """A follow-up when the model gave none: deeper on the same point after a weak answer,
    one level higher after a good one. Worded for the area and level of the question."""
    project = item["project"]
    code = [e["path"] for e in item.get("evidence") or [] if e.get("type") == "code" and not _DOC.search(e["path"])]
    weak = result["verdict"] in ("vague", "partial", "wrong", "off_topic", "no_answer")
    if weak and item.get("follow"):
        return item["follow"]  # written for this question
    area, level = item["area"], item["level"]
    if weak:
        if area == "ownership":
            return "Which change in %s did you make for this yourself, and what problem did it solve?" % project
        if area == "job_fit" or level >= 4:
            return "Which file of %s would you change first for this, and what exactly would you change in it?" % project
        if area == "design_reasoning":
            return "In %s, what other way of doing this did you consider, and why did you not use it?" % project
        if code:
            return "Which function in %s does this, and what does it do step by step?" % code[0]
        return "Which file or function is the core of %s, and what does it do?" % project
    if level <= 1:
        return "How does the main part of %s work, from input to output?" % project
    if level == 2:
        return "Why did you build that part of %s this way, and what does that choice cost?" % project
    if level == 3:
        return "If %s had to handle ten times more data, what would you change first?" % project
    return None


def confident(result):
    """The judge was sure enough for this answer to count towards Author or Not Author
    (judge_min_confidence). A judgement without a confidence (rule-based, or a model that
    gave none) counts as before."""
    c = result.get("confidence")
    return c is None or c >= heuristics.value("judge_min_confidence")


def assessment(item, result, turn):
    word = {"correct": "Correct", "partial": "Partly correct", "wrong": "Not correct", "vague": "Too vague to credit",
            "off_topic": "Off topic", "no_answer": "No answer", "not_recalled": "Order not recalled"}[result["verdict"]]
    parts = ["%s (turn %d, %s, question aimed at level %d)." % (word, turn, item["area"].replace("_", " "), item["level"])]
    parts.append(result["reason"])
    if result["credited"]:
        parts.append("Credited level %d." % result["credited"])
    else:
        parts.append("No level credited.")
    if result["matches_code"] == "no" and result["verdict"] == "wrong":
        parts.append("The answer does not match the code.")
    if result["contradicts"]:
        parts.append("It contradicts the answer in turn %d." % result["contradicts"])
    if result["injection"]:
        parts.append("The answer contains text aimed at the evaluator; it was ignored.")
    if not confident(result):
        parts.append("The judge is unsure (confidence %d of 5), so this answer does not count towards an authorship "
                     "verdict either way; it is worth a human look." % result["confidence"])
    if result["source"] == "rule" and result["verdict"] != "no_answer" and not item.get("timeline"):
        parts.append("(Rule-based check: the model gave no judgement.)")
    return " ".join(parts)


def evidence(item, result, turn, answer, store, code_index):
    """Answer quote (checked) + the code it was judged against."""
    quote = result["quote"] or first_words(answer)
    ev = [store.answer(turn, quote)] if quote else []
    if code_index is not None:
        for cid in result["chunks"]:
            c = code_index.by_id(cid)
            if c:
                ev.append(store.code(code_index.repo, c["path"], c["start"], c["end"]))
    if item.get("diff") or item.get("conflict"):
        # A question about a change is backed by that commit first. Code from another file the judge happened
        # to be shown says nothing about the change, so it is left out.
        commits = [e for e in item.get("evidence") or [] if e.get("type") == "commit"][:1]
        diff = item.get("diff")
        ev = ev[:1] + commits + [e for e in ev[1:] if not diff or e is None or e["path"] in diff]
    if len(clean(ev)) < 2:
        ev += [e for e in item.get("evidence") or [] if e.get("type") in ("code", "commit")][:1]
    return clean(ev)
