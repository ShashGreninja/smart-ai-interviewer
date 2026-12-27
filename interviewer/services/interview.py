"""Service 7: choosing the next question (suggest) and following the interviewer (asked).

Everything here is rule-based and fast; no model call. The selection is deterministic:

1. After a vague, partial, wrong or empty answer, the next question digs into the same
   point once (the judge's follow-up), so a terse author gets a second chance and a
   non-author gets a sharper question.
2. Otherwise an area with no question yet goes first; in AI-only mode next an area whose
   only answer earned nothing (it needs a second try before the interview can end); then
   the area with the most unused budget (plan: ownership 3, understanding 2, design
   reasoning 3, job fit 2); an area whose level is settled (see bounds) comes last. Within
   it, the item closest to the middle of what the answers so far leave open, by priority,
   then by id. A question close to one already asked is never asked again.
3. When the interviewer asks their own question, it is matched to a backlog item or
   classified by keywords, and it counts towards coverage like a suggested question.
4. In AI-only mode the interview ends when every area has a judged answer and enough
   evidence (see heuristics: ai_only_min_turns), and a prepared history question (if any)
   has been asked, or after 10 questions.
5. The first ownership question is a history question when there is one: it asks about
   code that was removed or fixed, which the final code alone cannot answer.
6. When the repository contradicts a resume claim, the candidate is asked about it once every
   area has a question, and an AI-only interview does not end before that: they get to explain.
7. Questions are not left unused while something is open (open_points): a project whose code nobody asked
   about, a history or timeline question still unasked, a failed build, an ownership doubt, fewer than min_must_haves_asked must-have requirements, or an
   understanding of the code that only the opening question has touched. These come before a second
   question on a covered area, and near the end a follow-up gives way to an area or project with no
   question at all.
"""

import re

from .. import heuristics
from ..retrieval import tokens
from .followup import confident
from .questions import AREAS, best_for_requirement, match_requirement, one_line

QUESTION_LIMIT = 10
BUDGET = {"ownership": 3, "understanding": 2, "design_reasoning": 3, "job_fit": 2}
FIRST_LEVEL = {"ownership": 2, "understanding": 1, "design_reasoning": 3, "job_fit": 3}
_LEVEL_WORDS = (
    (4, re.compile(r"\b(what if|if you had to|would you change|how would you|extend|scale|ten times|10x|new constraint|adapt)\b", re.I)),
    (3, re.compile(r"\b(why|trade-?offs?|instead of|alternative|choose|chose|decid)\w*", re.I)),
    (2, re.compile(r"\b(how|walk me through|step by step|explain|what happens)\b", re.I)),
)
_AREA_WORDS = (  # first match wins: a "why" question is design reasoning even when it says "write"
    ("job_fit", re.compile(r"\b(job|role|requirement|production|company|position|experience with|at work)\b", re.I)),
    ("design_reasoning", re.compile(r"\b(why|trade-?off|design|choose|chose|alternative|instead|would you change|scale)\w*", re.I)),
    ("ownership", re.compile(r"\b(commit|history|wrote|write|yourself|who|contribut|team|built first|git|own|"
                             r"anyone else|work(?:ed)? on|your part|alone|helped|by yourself)\w*", re.I)),
)


class Interview(object):
    def __init__(self, items, judgements, reqs, mode):
        self.items = items
        self.judgements = judgements
        self.reqs = reqs
        self.mode = mode
        self.turns = []            # judged turns, see record in the Copilot
        self.used = set()          # item ids asked
        self.follow_ups = {}       # item id -> follow-ups asked on it
        self.pending = None        # the item suggested last
        self.current = None        # the item behind the question actually asked

    # ---- coverage --------------------------------------------------------
    def asked_in(self, area):
        return sum(1 for t in self.turns if t["item"]["area"] == area)

    def best_level(self, area):
        return max([t["credited"] for t in self.turns if t["item"]["area"] == area] or [0])

    def bounds(self, area):
        """What the answers so far say about the candidate's level in an area, as (lowest, highest).

        The lower bound is the best level credited. The upper bound starts at 4 and drops to L-1
        when a model-judged answer to a question aimed at level L did not reach L (an empty answer
        counts too; the rule-based fallback, an answer aimed at the evaluator and an answer the judge
        was unsure about do not). It never falls below the lower bound, so one good answer after a
        bad one restores it. The next question in the area aims at the middle of the gap, the level
        whose answer tells the most (computerised adaptive testing: GENCAT, arXiv 2602.20020; LACAT,
        EMNLP Findings 2024); when the bounds meet, the area is settled."""
        lo, hi = self.best_level(area), 4
        for t in self.turns:
            if t["item"]["area"] != area or t.get("injection"):
                continue
            judged = t.get("source") == "model" or t["verdict"] == "no_answer"
            if t.get("grounded") is False:
                continue  # right in plain words: the specific-terms rule held the level back, not the candidate
            if judged and confident(t) and t["credited"] < t["item"]["level"]:
                hi = min(hi, t["item"]["level"] - 1)
        return lo, max(lo, hi)

    def target_level(self, area):
        if self.asked_in(area) == 0:
            return FIRST_LEVEL[area]
        lo, hi = self.bounds(area)
        return max(1, (lo + 1 + hi) // 2) if lo < hi else hi

    def settled(self, area):
        lo, hi = self.bounds(area)
        return self.asked_in(area) > 0 and lo == hi

    def enough_evidence(self):
        if len(self.turns) < heuristics.value("ai_only_min_turns"):
            return False
        for area in AREAS:
            judged = [t for t in self.turns if t["item"]["area"] == area]
            if not judged:
                return False
            if self.best_level(area) == 0 and len(judged) < 2:
                return False
        if self.history_pending():
            return False  # an author is credited only after a question the final code cannot answer
        if self.conflict_pending() and len(self.turns) < QUESTION_LIMIT:
            return False  # the candidate has not had the chance to explain what the repository contradicts
        if len(self.turns) < QUESTION_LIMIT and (self.near_verdict() or self.open_points()):
            return False  # one more answer could settle a project, or something was never asked
        return True

    # ---- what is still open ------------------------------------------------
    def _left(self):
        """Prepared items not asked yet, without those that say the same as a question already asked."""
        asked = [t["question"] for t in self.turns]
        return [i for i in self.items if i["id"] not in self.used
                and not any(_similar(i["question"], q) >= 0.6 for q in asked)]

    def undiscussed(self):
        """Projects with a repository and a prepared question whose code no question has been about yet
        (putting changes in order says nothing about how the code works)."""
        seen = set(t["item"]["project"] for t in self.turns if not t["item"].get("timeline"))
        return set(i["project"] for i in self._left() if i.get("repo") and i["project"] not in seen)

    def open_points(self):
        """{item id: rank} of the prepared questions that something open still waits for, 0 first:
        0 the history (or timeline) question of a project that had none, 1 a failed build or run,
        2 a project whose code was not discussed (3 when only its opening question is left), 4 an ownership
        doubt, 5 a must-have requirement, 6 how the code works, when only the opening question asked about that."""
        out = {}
        left, seen = self._left(), self.undiscussed()
        past = set(t["item"]["project"] for t in self.turns if _on_history(t["item"]))
        broken = set(t["item"]["project"] for t in self.turns if t["item"].get("kind") in BROKEN)
        doubted = set(t["item"]["project"] for t in self.turns
                      if t["item"].get("conflict") or t["item"].get("kind", "").startswith("flag:"))
        musts = set(t["item"].get("req") for t in self.turns if t["item"].get("req") is not None)
        want_musts = len(musts) < heuristics.value("min_must_haves_asked")
        only_opened = all(t["item"].get("kind") == "opener" or t["item"]["level"] < 2
                          for t in self.turns if t["item"]["area"] == "understanding")
        for i in left:
            if not i.get("repo"):
                continue
            kind, project = i["kind"], i["project"]
            if _on_history(i) and project not in past:
                out[i["id"]] = 0
            elif kind in BROKEN and project not in broken:
                out[i["id"]] = 1
            elif project in seen and i["area"] != "job_fit":
                out[i["id"]] = 3 if kind == "opener" else 2
            elif kind.startswith("flag:") and i["area"] == "ownership" and project not in doubted:
                out[i["id"]] = 4
            elif kind == "job" and want_musts and i.get("req") not in musts:
                out[i["id"]] = 5
            elif i["area"] == "understanding" and only_opened and i["level"] >= 2:
                out[i["id"]] = 6
        return out

    # ---- suggest ---------------------------------------------------------
    def suggest(self):
        n = len(self.turns)
        if n >= QUESTION_LIMIT:
            return None, "The limit of %d questions is reached." % QUESTION_LIMIT
        if self.mode == "ai_only" and self.enough_evidence():
            return None, ("Every area has a judged answer: the evidence is enough to write the report "
                          "after %d question(s)." % n)
        follow = self._follow_up()
        if follow is not None:
            self.pending = follow
            return follow, follow["reason"]
        item = self._next_item()
        if item is None:
            return None, "No prepared question is left for this candidate."
        self.pending = item
        return item, item["reason"] + " " + self.level_note(item)

    def level_note(self, item):
        area = item["area"]
        name = area.replace("_", " ")
        if self.asked_in(area) == 0:
            return "No answer in %s yet; this question aims at level %d." % (name, item["level"])
        lo, hi = self.bounds(area)
        if lo == hi:
            return "The level in %s looks settled at %d; this question aims at level %d." % (name, lo, item["level"])
        return "The level in %s is between %d and %d so far; this question aims at level %d." % (
            name, lo, hi, item["level"])

    def _follow_up(self):
        if not self.turns:
            return None
        last = self.turns[-1]
        item = last["item"]
        root = item.get("root", item["id"])
        if last["verdict"] not in ("vague", "partial", "wrong", "no_answer", "off_topic") or not last.get("follow_up"):
            return None
        if last["injection"]:
            return None  # an answer aimed at the evaluator gets no second chance on the same point
        if _similar(last["follow_up"], last["question"]) >= 0.4:
            return None  # the same question in other words would not tell anything new
        if any(_similar(last["follow_up"], t["question"]) >= 0.6 for t in self.turns):
            return None  # nor would one asked earlier in the interview
        if self.follow_ups.get(root, 0) >= heuristics.value("deeper_follow_ups"):
            return None
        if gives_away_history(item, last["follow_up"]):
            return None  # it would tell the candidate what the history question asks them to recall
        waiting = sum(1 for a in AREAS if self.asked_in(a) == 0) + len(self.undiscussed())
        if waiting and QUESTION_LIMIT - len(self.turns) <= waiting:
            return None  # the last questions are kept for areas and projects that have none yet
        return {"id": "f%d" % (len(self.turns) + 1), "root": root, "area": item["area"], "level": item["level"],
                "project": item["project"], "repo": item.get("repo"), "kind": "follow_up",
                "question": last["follow_up"], "chunks": item.get("chunks", []), "expect": item.get("expect"),
                "req": item.get("req"), "req_cap": item.get("req_cap"), "claim": item.get("claim"),
                "conflict": item.get("conflict", False), "evidence": item.get("evidence", []),
                "diff": item.get("diff"), "timeline": item.get("timeline"),
                "reason": "Follow-up: the answer in turn %d was %s, so the same point is asked more precisely."
                          % (last["turn"], last["verdict"].replace("_", " "))}

    def blocking(self):
        """Areas asked once with nothing credited: AI-only mode needs a second try before it can stop."""
        return [a for a in AREAS if self.asked_in(a) == 1 and self.best_level(a) == 0]

    def _next_item(self):
        left = self._left()  # never the same question twice, even when two prepared ones word it differently
        if not left:
            return None
        if not self.turns:
            openers = [i for i in left if i["kind"] == "opener"]
            if openers:
                return openers[0]
        remaining = QUESTION_LIMIT - len(self.turns)
        uncovered = [a for a in AREAS if self.asked_in(a) == 0]
        blocking = self.blocking() if self.mode == "ai_only" else []
        near = self.near_verdict()
        conflict = self.conflict_pending()
        open_points = self.open_points()
        best = None
        for item in left:
            area = item["area"]
            need = BUDGET[area] - self.asked_in(area)
            if remaining <= len(uncovered) and area not in uncovered:
                continue  # the questions left go to areas without any answer yet
            target = self.target_level(area)
            key = (
                0 if area in uncovered else (
                    1 if area in blocking or (conflict and item.get("conflict")) else (
                        2 if item["id"] in open_points or (item["project"] in near and not self.settled(area)) else (
                            4 if self.settled(area) else 3))),
                # a project one correct answer short of a verdict gets the next question in the area
                0 if item["project"] in near else 1,
                open_points.get(item["id"], 9) if area not in uncovered else 0,
                -need,
                # ownership asks about the history first: the final code alone cannot answer it
                0 if self._history_first(item) else 1,
                abs(item["level"] - target) + (0.5 if item["level"] < target else 0),
                -item["priority"],
                self._project_load(item["project"]),
                item["id"],
            )
            if best is None or key < best[0]:
                best = (key, item)
        return best[1] if best else None

    def _history_first(self, item):
        return item["kind"].startswith("history:") and self.history_pending()

    def conflict_pending(self):
        """The repository contradicts a resume claim and the candidate has not been asked about any such claim."""
        return any(i.get("conflict") for i in self.items) and not any(t["item"].get("conflict") for t in self.turns)

    def _history_ids(self):
        return set(i["id"] for i in self.items if i["kind"].startswith("history:"))

    def history_pending(self):
        """A prepared history question exists and none has been asked yet."""
        return bool(self._history_ids()) and not any(
            t["item"].get("kind", "").startswith("history:") or t["item"].get("root") in self._history_ids()
            for t in self.turns)

    def _project_load(self, project):
        return sum(1 for t in self.turns if t["item"]["project"] == project) // 3

    def near_verdict(self):
        """Projects one correct answer short of an Author verdict, with a question left that could
        give it: no answer about them conflicts with the code, and the project has a history question,
        answered already or still unasked (a project without one is not pushed: further answers about
        the final code could come from reading it). One more question on such a project tells more than a
        first question on another, so it comes first and AI-only mode does not stop before it."""
        from .report import _good, _history_turn  # the same rule the report applies
        need = heuristics.value("author_min_good_turns")
        asked = [t["question"] for t in self.turns]
        out = set()
        for project in sorted(set(i["project"] for i in self.items if i.get("repo"))):
            on = [t for t in self.turns if t["item"]["project"] == project]
            good = [t for t in on if _good(t)]
            if len(good) != need - 1 or len(on) >= heuristics.value("near_verdict_max_turns"):
                continue
            if any(t.get("contradicts") is not None or (t["verdict"] == "wrong" and t.get("matches_code") == "no") for t in on):
                continue
            left = [i for i in self.items if i["project"] == project and i["id"] not in self.used
                    and not any(_similar(i["question"], q) >= 0.6 for q in asked)]
            if any(i["project"] == project and i["kind"].startswith("history:") for i in self.items):
                if not any(_history_turn(t) for t in good):
                    left = [i for i in left if i["kind"].startswith("history:")]
            else:
                continue  # without the history, more answers about the final code could come from reading it
            if left:
                out.add(project)
        return out

    # ---- asked -----------------------------------------------------------
    def asked(self, question):
        """The item behind the question actually asked: the suggestion, a close match, or a new one."""
        question = one_line(question, 1000)
        p = self.pending
        if p is not None and _similar(p["question"], question) >= 0.6:
            item = dict(p, question=question) if p["question"] != question else p
        else:
            item = self._match_backlog(question) or self._classify(question)
        if isinstance(item["id"], int):
            self.used.add(item["id"])
        if item.get("kind") == "follow_up":
            self.follow_ups[item["root"]] = self.follow_ups.get(item["root"], 0) + 1
        self.current = item
        self.pending = None
        return item

    def _match_backlog(self, question):
        best, score = None, 0.0
        for item in self.items:
            s = _similar(item["question"], question)
            if s > score:
                best, score = item, s
        return dict(best, question=question) if best is not None and score >= 0.6 else None

    def _classify(self, question):
        area = "understanding"
        for name, pattern in _AREA_WORDS:
            if pattern.search(question):
                area = name
                break
        level = 1
        for lvl, pattern in _LEVEL_WORDS:
            if pattern.search(question):
                level = lvl
                break
        lowered = question.lower()
        project = None
        for j in self.judgements:
            if j["name"].lower() in lowered or (j["repo"] and j["repo"].lower() in lowered):
                project = j
                break
        if project is None:
            recent = [t["item"]["project"] for t in self.turns]
            names = [j["name"] for j in self.judgements]
            name = recent[-1] if recent else (names[0] if names else None)
            project = next((j for j in self.judgements if j["name"] == name), None)
        ev = []
        if project is not None and project["repo"]:
            ev = [project["history"]["evidence"]["last"]]
        req, cap = None, None
        if area == "job_fit":
            req = match_requirement(question, self.reqs)
            if req is not None:
                cap = best_for_requirement(self.judgements, req)[1] + 1
        return {"id": "h%d" % (len(self.turns) + 1), "area": area, "level": level,
                "project": project["name"] if project else "the projects", "repo": project["repo"] if project else None,
                "kind": "interviewer", "question": question, "chunks": [], "expect": None, "req": req, "req_cap": cap,
                "claim": None,
                "priority": 0, "evidence": [e for e in ev if e],
                "reason": "The interviewer's own question, classified as %s at level %d." % (area, level)}


BROKEN = ("flag:build_failed", "flag:run_failed")


def _on_history(item):
    """The final code alone cannot answer it: a removed part, a one-line fix, or the order of the changes."""
    return item.get("kind", "").startswith("history:") or bool(item.get("diff")) or bool(item.get("timeline"))


def gives_away_history(item, follow_up):
    """True when a follow-up to a history question names something from the old line that the
    question left out on purpose (the judge sees the diff, so its follow-up can quote it):
    "why did you change sync_every_ from 1 to kDefaultSyncEvery?" hands over the answer."""
    from .history import _TOKEN
    lines = (item.get("diff") or "").split("\n")
    old = [l[2:] for l in lines if l.startswith("- ")]
    new = [l[2:] for l in lines if l.startswith("+ ")]
    if not old:
        return False
    kept = set(_TOKEN.findall(" ".join(new)))
    gone = set(t for t in _TOKEN.findall(" ".join(old)) if t not in kept)
    asked = set(_TOKEN.findall(re.sub(r"\b[0-9a-f]{7,40}\b", " ", item.get("question", ""))))  # not commit ids
    return bool((gone - asked) & set(_TOKEN.findall(follow_up)))


def _similar(a, b):
    ta, tb = set(tokens(a)), set(tokens(b))
    if not ta or not tb:
        return 1.0 if a.strip() == b.strip() else 0.0
    return len(ta & tb) / float(len(ta | tb))
