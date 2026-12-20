"""Service 4: project relevance to the job description.

Scored only from what the repository shows (the code summary and computed facts),
never from resume wording or personal details, so a longer or more polished resume
cannot raise it. Projects without a repository are not scored and go last.
"""

from .. import prompts
from ..llm import parse_json
from ..retrieval import tokens

WEIGHTS = {"must": 2, "nice": 1}


def project_text(j, summary):
    index, hist = j["index"], j["history"]
    parts = []
    if summary.get("overview"):
        parts.append("Overview: " + summary["overview"])
    if summary.get("technologies"):
        parts.append("Technologies used in the code: " + ", ".join(summary["technologies"]))
    for d in summary.get("decisions", []):
        parts.append("Design choice: " + d["text"])
    parts.append("Languages: " + ", ".join(sorted(index["languages"])))
    parts.append("Test functions: %d; commits: %d; files: %d" % (index["test_count"], hist["commit_count"], len(index["files"])))
    return "\n".join(parts)


def request(j, summary, reqs):
    numbered = "\n".join("R%d (%s): %s" % (i, r["priority"], r["text"]) for i, r in enumerate(reqs, 1))
    user = prompts.RELEVANCE.format(project=prompts.data(project_text(j, summary), "PROJECT_FACTS"), requirements=numbered)
    return {"system": prompts.SYSTEM, "user": user, "max_tokens": 60 + 45 * len(reqs)}


def parse(text, j, summary, reqs):
    """[{"req": index, "score": 0-3, "why": str}] for every requirement; keyword fallback if the model gave nothing."""
    data = parse_json(text) or {}
    got = {}
    for item in data.get("scores") or []:
        if not isinstance(item, dict):
            continue
        ref = str(item.get("req", "")).strip().upper().lstrip("R")
        if not ref.isdigit() or not 1 <= int(ref) <= len(reqs):
            continue
        try:
            score = max(0, min(3, int(item.get("score", 0))))
        except (TypeError, ValueError):
            continue
        why = item.get("why") if isinstance(item.get("why"), str) else ""
        got[int(ref) - 1] = {"req": int(ref) - 1, "score": score, "why": " ".join(why.split())[:200], "source": "model"}
    if len(got) < len(reqs):
        fallback = keyword_scores(j, summary, reqs)
        for i in range(len(reqs)):
            got.setdefault(i, fallback[i])
    return [got[i] for i in range(len(reqs))]


def keyword_scores(j, summary, reqs):
    """Deterministic fallback: shared words between a requirement and the project facts."""
    facts = set(tokens(project_text(j, summary) + " " + " ".join(j["index"]["files"])))
    out = []
    for i, r in enumerate(reqs):
        shared = sorted(set(tokens(r["text"])) & facts)
        score = 0 if len(shared) < 2 else (1 if len(shared) < 4 else 2)
        out.append({"req": i, "score": score, "why": "shared terms: %s" % ", ".join(shared[:5]) if shared else "no shared terms",
                    "source": "keywords"})
    return out


def overall(scores, reqs):
    total = sum(WEIGHTS[r["priority"]] * 3 for r in reqs) or 1
    return round(sum(WEIGHTS[reqs[s["req"]]["priority"]] * s["score"] for s in scores) / float(total), 2)


def short(req_text):
    head = req_text.split(":")[0].strip()
    return head if 0 < len(head) <= 40 else req_text[:40].rstrip() + "..."


def describe(scores, reqs, value):
    strong = [s for s in scores if s["score"] >= 2]
    weak = [s for s in scores if s["score"] == 0 and reqs[s["req"]]["priority"] == "must"]
    parts = ["Relevance %.2f of 1." % value]
    if strong:
        parts.append("Shows: " + ", ".join("%s (%d/3)" % (short(reqs[s["req"]]["text"]), s["score"])
                                         for s in strong[:5]) + ".")
    if weak:
        parts.append("Not shown (must-have): " + ", ".join(short(reqs[s["req"]]["text"]) for s in weak[:4]) + ".")
    return " ".join(parts)
