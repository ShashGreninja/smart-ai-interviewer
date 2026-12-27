"""Service 8c: the final report. Rule-based, no model.

Verdicts combine the repository with the conversation, and lean towards Inconclusive:
a false accusation of a genuine author costs more than a missed cheater.

  Author        the candidate explained the project's own code correctly, at level 2 or
                more, in enough turns (author_min_good_turns), with no answer that
                conflicts with the code or with another answer, and answered at least
                one question about the history correctly (author_min_history_answers):
                the final code alone cannot answer it, so reading or prompting an AI on
                the code is not enough. A project whose history has no removed part or
                fix to ask about stays Inconclusive. Its candidate is asked for the order
                of the changes (timeline), which is reported for the interviewer to weigh
                but never decides: a persona that saw only the final code got it right once
  Not Author    the repository raised ownership doubts (flags or contradicted claims)
                AND the candidate failed to explain the code in enough turns
                (not_author_min_bad_turns) AND at least one answer stated something the
                code or history contradicts (not_author_min_conflicts; vague or empty
                answers alone are never enough) AND explained none of it correctly
                Answers the judge was unsure about (judge_min_confidence) count towards
                neither verdict, except that an unsure correct answer still blocks Not Author.
  Inconclusive  everything else, including every project without a repository

Skill levels are the highest level credited in that area, with the answers and code
that earned it. Job fit per requirement comes from the answers to questions about that
requirement; when there were none, from the project that shows the requirement in its
code, limited by how well the candidate explained that project (job_fit_indirect).
"""

from .. import heuristics
from ..evidence import clean
from .followup import confident
from .questions import best_for_requirement

SKILLS = ("ownership", "understanding", "design_reasoning")
OWNERSHIP_FLAGS = ("bulk_commit", "short_history", "other_authors", "claim_by_others", "dates")


def _good(t, sure=True):
    """A correct explanation of the code at level 2+. sure=False also takes answers the judge was unsure
    about: those never make Author, but they still stand in the way of Not Author."""
    return (t["verdict"] == "correct" and t["credited"] >= 2 and t.get("matches_code") != "no"
            and not (sure and t["item"].get("timeline"))  # an order is no explanation of the code
            and t.get("grounded") is not False and (confident(t) or not sure))


def _history_turn(t):
    """A question about the history: the final code alone cannot answer it.

    Its follow-ups do not count. The model words them, so they can ask for something the final code shows or
    hand over part of the old line. In the persona rounds they decided four Author verdicts, two for authors
    and two for people who had only seen the final code."""
    return t["item"].get("kind", "").startswith("history:")


def _bad(t):
    if t["item"]["area"] == "job_fit":
        return False  # not knowing a job skill says nothing about who wrote the project
    if t["source"] != "model" and t["verdict"] != "no_answer":
        return False  # the rule-based fallback only means "could not judge"; it never counts against the candidate
    if t.get("grounded") is False and t["verdict"] != "wrong":
        return False  # the model credited it; only the specific-terms rule held the credit back
    if t["item"].get("conflict") and t["verdict"] != "wrong":
        return False  # a weak explanation of a resume line says nothing about who wrote the code
    if not confident(t):
        return False  # the judge said it was close to guessing: not evidence against the candidate
    return (t["contradicts"] is not None or (t["verdict"] == "wrong" and t["matches_code"] == "no")
            or t["verdict"] in ("vague", "no_answer", "off_topic"))


def project_verdict(j, turns):
    on = [t for t in turns if t["item"]["project"] == j["name"]]
    good = [t for t in on if _good(t)]
    bad = [t for t in on if _bad(t)]
    conflict = [t for t in on if t["contradicts"] is not None or (t["verdict"] == "wrong" and t["matches_code"] == "no")]
    shown_wrong = [t for t in conflict if _bad(t)]  # a model judgement, never the rule-based fallback
    doubts = [f for f in j["flags"] if f["kind"] in OWNERSHIP_FLAGS]
    doubts_ev = [e for f in doubts for e in f["evidence"][:1]]
    contradicted = [c for c in j["claims"] if c["status"] == "contradicted"]
    need_good = heuristics.value("author_min_good_turns")
    need_bad = heuristics.value("not_author_min_bad_turns")
    need_conflict = heuristics.value("not_author_min_conflicts")
    used = []
    if j["repo"] is None:
        return "Inconclusive", clean([e for t in on for e in t["evidence"][:1]]), used, (
            "no repository, so the code could not be checked")
    used.append(heuristics.entry("author_min_good_turns", len(good),
                                 "enough code explained correctly" if len(good) >= need_good else "not enough code explained correctly",
                                 j["name"]))
    used.append(heuristics.entry("not_author_min_bad_turns", len(bad),
                                 "repeatedly unable to explain the code" if len(bad) >= need_bad else "not repeatedly unable to explain the code",
                                 j["name"]))
    used.append(heuristics.entry("not_author_min_conflicts", len(shown_wrong),
                                 "answers the repository shows wrong" if len(shown_wrong) >= need_conflict
                                 else "no answer the repository shows wrong", j["name"]))
    history_good = [t for t in good if _history_turn(t)]
    used.append(heuristics.entry("author_min_history_answers", len(history_good),
                                 "a history question answered correctly" if history_good
                                 else ("no history question answered correctly" if j.get("history_questions")
                                       else "the history has no moment to ask about"), j["name"]))
    history_ok = len(history_good) >= heuristics.value("author_min_history_answers")
    # The order of the changes is reported, but it can be worked out from the final code, so it proves nothing alone.
    ordered = [t for t in on if t["item"].get("timeline") and t["verdict"] == "correct"]
    asked_order = [t for t in on if t["item"].get("timeline")]
    if asked_order:
        used.append(heuristics.entry("timeline_max_swaps", asked_order[-1]["reason"],
                                     "the order of the changes was recalled, which supports authorship but does not prove it" if ordered
                                     else "the order was not recalled, which counts against nobody", j["name"]))
    owner_good = [t for t in good if t["item"]["area"] == "ownership"]
    if doubts:
        used.append(heuristics.entry("author_min_ownership_answers_if_doubts", len(owner_good),
                                     "the ownership doubt was answered" if owner_good
                                     else "the ownership doubt was not answered well", j["name"]))
    owner_ok = not doubts or len(owner_good) >= heuristics.value("author_min_ownership_answers_if_doubts")
    if len(good) >= need_good and not conflict and history_ok and owner_ok:
        ev = [e for t in good for e in t["evidence"][:2]] + [j["history"]["evidence"]["last"]]
        return "Author", clean(ev), used, "%d answer(s) explained its code correctly at level 2 or more%s" % (
            len(good), ", including what changed in its history" if history_good else "")
    any_good = [t for t in on if _good(t, sure=False)]
    if (doubts or contradicted) and len(bad) >= need_bad and len(shown_wrong) >= need_conflict and not any_good:
        ev = [e for t in bad for e in t["evidence"][:2]] + doubts_ev + [e for c in contradicted for e in c["evidence"][:1]]
        why = "the repository raised doubts (%s) and %d answer(s) could not explain the code" % (
            ", ".join(sorted(set([f["kind"].replace("_", " ") for f in doubts] + (["contradicted claims"] if contradicted else [])))),
            len(bad))
        return "Not Author", clean(ev), used, why
    ev = [e for t in on for e in t["evidence"][:1]] + doubts_ev
    if not on:
        why = "not discussed in the interview"
    elif conflict:
        why = "answers conflict with the code or with each other, but not enough for a verdict"
    elif len(good) >= need_good and not history_ok and asked_order and not ordered:
        why = ("%d answer(s) explained the final code correctly, but the order of the changes was not recalled, and "
               "answers about the final code alone could come from reading it" % len(good))
    elif len(good) >= need_good and not history_ok and ordered:
        why = ("%d answer(s) explained the final code correctly and the order of the changes was recalled, which points "
               "to the author; but an order can be worked out from the code, so it is not proof" % len(good))
    elif len(good) >= need_good and not history_ok and not j.get("history_questions"):
        why = ("%d answer(s) explained the final code correctly, but its history has no change to ask about, and "
               "answers about the final code alone could come from reading it" % len(good))
    elif len(good) >= need_good and not history_ok:
        why = ("%d answer(s) explained the final code correctly, but none explained what changed in its history, "
               "which someone who only read the final code could not" % len(good))
    elif len(good) >= need_good and not owner_ok:
        why = ("%d answer(s) explained the code correctly, but none answered the doubt the repository raised (%s)"
               % (len(good), ", ".join(sorted(set(f["kind"].replace("_", " ") for f in doubts)))))
    else:
        why = "%d good and %d weak answer(s): not enough either way" % (len(good), len(bad))
    return "Inconclusive", clean(ev), used, why


def skill(turns, area):
    judged = [t for t in turns if t["item"]["area"] == area]
    if not judged:
        return {"level": None, "evidence": []}, "not asked"
    best = max(t["credited"] for t in judged)
    if best == 0:
        return {"level": None, "evidence": clean([e for t in judged for e in t["evidence"][:1]])}, (
            "asked %d time(s), level 1 not reached" % len(judged))
    top = [t for t in judged if t["credited"] == best]
    return {"level": best, "evidence": clean([e for t in top for e in t["evidence"]])}, "level %d" % best


def job_fit(reqs, judgements, turns, store):
    out, used = [], []
    for i, r in enumerate(reqs):
        jd_ev = store.jd_quote(r["line"])
        direct = [t for t in turns if t["item"].get("req") == i]
        level, ev, how = None, [], "not covered"
        if direct:
            best = max(t["credited"] for t in direct)
            if best:
                level = best
                ev = [e for t in direct if t["credited"] == best for e in t["evidence"]]
                how = "asked"
            else:
                how = "asked, level 1 not reached"
        else:
            project, score = best_for_requirement(judgements, i)
            if project is not None and score >= heuristics.value("job_fit_indirect"):
                shown = [t for t in turns if t["item"]["project"] == project["name"]
                         and t["item"]["area"] in ("understanding", "design_reasoning") and t["credited"]]
                if shown:
                    best = max(shown, key=lambda t: (t["credited"], -t["turn"]))
                    level = min(score, best["credited"])
                    ev = best["evidence"][:2]
                    how = "from %s (score %d of 3)" % (project["name"], score)
                    used.append(heuristics.entry("job_fit_indirect", score,
                                                 "requirement shown in the code of a project the candidate explained",
                                                 r["text"][:60]))
        out.append({"requirement": r["text"], "level": level, "evidence": clean([jd_ev] + ev),
                    "priority": r["priority"], "how": how})
    return out, used


def build(judgements, turns, reqs, store):
    projects, used = [], []
    why_by_project = {}
    for j in judgements:
        verdict, ev, h, why = project_verdict(j, turns)
        used += j["heuristics"] + h
        why_by_project[j["name"]] = (verdict, why)
        projects.append({"name": j["name"], "repo": j["repo"], "verdict": verdict, "evidence": ev, "why": why})

    verdicts = [p["verdict"] for p in projects]
    if "Not Author" in verdicts:
        verdict = "Not Author"
        overall_ev = [e for p in projects if p["verdict"] == "Not Author" for e in p["evidence"]]
    elif "Author" in verdicts:
        verdict = "Author"
        overall_ev = [e for p in projects if p["verdict"] == "Author" for e in p["evidence"]]
    else:
        verdict = "Inconclusive"
        overall_ev = [e for p in projects for e in p["evidence"][:1]]

    skills, skill_text = {}, []
    for area in SKILLS:
        skills[area], text = skill(turns, area)
        skill_text.append("%s %s" % (area.replace("_", " "), text))
    fit, fit_used = job_fit(reqs, judgements, turns, store)
    used += fit_used

    downgraded = sum(1 for t in turns if t.get("grounded") is False)
    if turns:
        used.append(heuristics.entry("specific_terms_min", downgraded,
                                     "answers that named nothing specific to the code got part credit at most and count for no verdict",
                                     "number of such answers"))
    templates = sum(1 for t in turns if t.get("template"))
    if templates:
        used.append(heuristics.entry("template_answer", templates,
                                     "placeholder or template answers were not credited", "number of such answers"))
    unsure = sum(1 for t in turns if not confident(t))
    if unsure:
        used.append(heuristics.entry("judge_min_confidence", unsure,
                                     "answers the judge was unsure about did not count towards an authorship verdict",
                                     "number of such answers"))
    injected = [t["turn"] for t in turns if t["injection"]]

    parts = ["Verdict %s." % verdict]
    parts.append(" ".join("%s: %s (%s)." % (n, v, w) for n, (v, w) in why_by_project.items()))
    parts.append("Skills: %s." % "; ".join(skill_text))
    shown = [f for f in fit if f["level"]]
    parts.append("Job fit: %d of %d requirement(s) with a level." % (len(shown), len(fit)))
    if injected:
        parts.append("Answers in turn(s) %s contained text aimed at the evaluator; it was ignored." % ", ".join(map(str, injected)))
    if not turns:
        parts.append("No questions were answered, so no skill could be assessed.")

    rank_features = {
        "verdict": verdict,
        "project_verdicts": dict((v, verdicts.count(v)) for v in ("Author", "Not Author", "Inconclusive")),
        "skills": dict((a, skills[a]["level"]) for a in SKILLS),
        "job_fit": [{"requirement": f["requirement"], "priority": f["priority"], "level": f["level"]} for f in fit],
        "turns": len(turns),
        "conflicts": sum(1 for t in turns if t["contradicts"] is not None
                         or (t["verdict"] == "wrong" and t["matches_code"] == "no")),
        "undecided_projects": [p["name"] for p in projects if p["verdict"] == "Inconclusive" and p["repo"]],
        "code_fit": code_fit(judgements, reqs),
    }
    return {
        "verdict": verdict,
        "evidence": clean(overall_ev),
        "summary": " ".join(p for p in parts if p),
        "projects": projects,
        "skills": skills,
        "job_fit": [{"requirement": f["requirement"], "level": f["level"], "evidence": f["evidence"], "how": f["how"]}
                    for f in fit],
        "heuristics": _dedupe(used),
        "rank_features": rank_features,
    }


def code_fit(judgements, reqs):
    """0-1: how well the best project's code shows each requirement (relevance scores), must-haves
    weighing twice. Used by the ranking only to break ties between equal interview scores."""
    weights = {"must": 2.0, "nice": 1.0}
    total = got = 0.0
    for i, r in enumerate(reqs):
        w = weights[r["priority"]]
        total += 3 * w
        got += best_for_requirement(judgements, i)[1] * w
    return round(got / total, 4) if total else 0.0


def _dedupe(entries):
    seen, out = set(), []
    for e in entries:
        key = (e["name"], str(e["raw_value"]))
        if key not in seen:
            seen.add(key)
            out.append(e)
    return out
