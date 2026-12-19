"""Service 9: ranking candidates from their final reports only (rank runs in a new process).

Score = job_fit_weight * job fit + (1 - job_fit_weight) * skills, both from 0 to 1:
  job fit  the levels per requirement over 4, must-have requirements weighing twice
           nice-to-haves; a null level counts as 0
  skills   the three skill levels over 4; null counts as 0
Order: Not Author last; among the rest, Author gets a small lift over Inconclusive
(author_bonus) because ownership is confirmed, then the score; equal scores are broken by
how well the projects' code covers the job (code_fit, from the brief's relevance scores),
then by candidate id.
Fluency, answer length, resume length and number of projects are not inputs.
Reports from other systems (without rank_features) are read from their standard fields.
"""

from .. import heuristics
from .jd import requirements

SKILLS = ("ownership", "understanding", "design_reasoning")


def _features(report):
    f = report.get("rank_features")
    if isinstance(f, dict) and "job_fit" in f:
        return f
    skills = report.get("skills") or {}
    return {
        "verdict": report.get("verdict", "Inconclusive"),
        "skills": dict((a, (skills.get(a) or {}).get("level")) for a in SKILLS),
        "job_fit": [{"requirement": j.get("requirement", ""), "priority": None, "level": j.get("level")}
                    for j in report.get("job_fit") or []],
        "undecided_projects": [p.get("name") for p in report.get("projects") or [] if p.get("verdict") == "Inconclusive"],
    }


def score(features, priorities):
    weights = {"must": 2.0, "nice": 1.0}
    total = got = 0.0
    for j in features["job_fit"]:
        w = weights.get(j.get("priority") or priorities.get(j["requirement"], "must"), 2.0)
        total += 4 * w
        got += (j["level"] or 0) * w
    fit = got / total if total else 0.0
    skills = sum((features["skills"].get(a) or 0) for a in SKILLS) / 12.0
    jw = heuristics.value("job_fit_weight")
    return round(jw * fit + (1 - jw) * skills, 4), fit, skills


def rank(jd_text, reports):
    priorities = dict((r["text"], r["priority"]) for r in requirements(jd_text))
    rows = []
    for entry in reports:
        f = _features(entry["report"])
        s, fit, sk = score(f, priorities)
        verdict = f["verdict"]
        lift = heuristics.value("author_bonus") if verdict == "Author" else 0.0
        rows.append((verdict == "Not Author", -round(s + lift, 4), -(f.get("code_fit") or 0.0), entry["candidate"],
                     f, s, fit, sk))
    rows.sort(key=lambda r: r[:4])
    bonus = heuristics.value("author_bonus")

    def place_if_confirmed(row):
        """1-based position this Inconclusive candidate would take with ownership confirmed."""
        key = (False, -round(row[5] + bonus, 4), row[2], row[3])
        return 1 + sum(1 for r in rows if r is not row and r[:4] < key)

    out = []
    for pos, row in enumerate(rows, 1):
        _na, _k, _cf, cand, f, s, fit, sk = row
        levels = ", ".join("%s %s" % (a.replace("_", " "), f["skills"].get(a) or "-") for a in SKILLS)
        musts = [j for j in f["job_fit"] if (j.get("priority") or priorities.get(j["requirement"], "must")) == "must"]
        met = sum(1 for j in musts if (j["level"] or 0) >= 2)
        base = "score %.2f: job fit %.2f (%d of %d must-haves at level 2+), skills %s; code covers the job at %.2f" % (
            s, fit, met, len(musts), levels, f.get("code_fit") or 0.0)
        if f["verdict"] == "Author":
            reason = "#%d Author, ownership confirmed in the interview; %s." % (pos, base)
        elif f["verdict"] == "Not Author":
            reason = "#%d Not Author: the interview and repository contradict the claimed ownership, so placed last; %s." % (pos, base)
        else:
            undecided = ", ".join(f.get("undecided_projects") or []) or "the projects"
            better = place_if_confirmed(row)
            if better < pos:
                where = ("confirmed ownership would move it to #%d, above %s, so a follow-up on ownership decides "
                         "these places" % (better, ", ".join(r[3] for r in rows[better - 1:pos - 1])))
            else:
                where = "confirmed ownership would not change its place, so the uncertainty does not matter here"
            reason = ("#%d Inconclusive, not treated as Not Author: placed on job fit and skills; ownership of %s is "
                      "unconfirmed, and %s; %s." % (pos, undecided, where, base))
        out.append({"candidate": cand, "reason": " ".join(reason.split())})
    return {"ranking": out}
