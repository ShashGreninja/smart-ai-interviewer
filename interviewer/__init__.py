"""AI interviewer: the seven harness methods, wired to the services.

Milestone 1: start() runs the real preparation (resume parsing, repository
judgement, brief). The interview methods are interim placeholders that keep the
format valid; they are replaced by the question backlog, the answer judge and
the report/ranking services in later milestones.
"""

import re

from .evidence import EvidenceStore, clean, read_text
from .services import brief as brief_service
from .services import candidate as candidate_service
from .services import jd as jd_service
from .services.judgement import judge_project

QUESTION_LIMIT = 10
AI_ONLY_QUESTIONS = 5  # interim: milestone 3 ends the interview when every area has evidence


def _first_words(answer, count=8):
    words = [w for w in re.split(r"[ \t\r\n]+", answer) if w]
    return len(words), (" ".join(words[:count]) or None)


class Copilot(object):

    # ---- preparation ---------------------------------------------------
    def start(self, resume, repos, job_description, build_results, mode):
        self.mode = mode
        resume_text = read_text(resume["text_path"])
        jd_text = read_text(job_description["path"])
        self.store = EvidenceStore(resume_text, jd_text, repos, build_results)
        self.requirements = jd_service.requirements(jd_text)
        builds = dict((b["repo"], b) for b in build_results)

        parsed = candidate_service.parse_resume(resume_text, [r["url"] for r in repos])
        handles = candidate_service.handles(parsed["projects"])
        self.judgements = [judge_project(p, repos, builds, handles, self.store) for p in parsed["projects"]]

        # A repository given to start that no resume project links to still gets checked.
        linked = set(j["repo"] for j in self.judgements if j["repo"])
        for repo in repos:
            if repo["name"] not in linked:
                stub = {"name": repo["name"], "url": repo["url"], "bullets": [], "bullet_texts": [], "dates": None}
                while any(j["name"] == stub["name"] for j in self.judgements):
                    stub["name"] += " (repository)"
                self.judgements.append(judge_project(stub, repos, builds, handles, self.store))

        skills = candidate_service.skills_lines(parsed["info"])
        self.turns = []
        self.question = ""
        return brief_service.build_brief(parsed, self.judgements, self.requirements, skills, self.store)

    # ---- interview (interim) -------------------------------------------
    def suggest(self):
        number = len(self.turns) + 1
        if number > QUESTION_LIMIT:
            return {"question": None, "reason": "The limit of %d questions is reached." % QUESTION_LIMIT}
        if self.mode == "ai_only" and number > AI_ONLY_QUESTIONS:
            return {"question": None, "reason": "Interim rule: the AI-only interview stops after %d questions." % AI_ONLY_QUESTIONS}
        with_repo = [j for j in self.judgements if j["repo"]] or self.judgements
        if not with_repo:
            return {"question": "Which project are you most proud of, and what did you build in it yourself?",
                    "reason": "No project could be read from the resume.", "area": "ownership"}
        j = with_repo[(number - 1) % len(with_repo)]
        area, question, reason = _INTERIM[(number - 1) % len(_INTERIM)]
        out = {"question": question.format(project=j["name"]), "reason": reason, "area": area, "project": j["name"]}
        if j["repo"] and j["history"]["evidence"]["last"]:
            out["evidence"] = [j["history"]["evidence"]["last"]]
        return out

    def asked(self, question):
        self.question = question
        return {}

    def record(self, candidate_answer):
        turn = len(self.turns) + 1
        self.store.add_answer(turn, candidate_answer)
        words, quote = _first_words(candidate_answer)
        self.turns.append({"question": self.question, "answer": candidate_answer, "quote": quote})
        feedback = {"assessment": "Turn %d recorded (%d words). Answer judging is added in a later milestone." % (turn, words),
                    "follow_up": None if words else "The answer was empty. Could you answer the last question again?"}
        ev = clean([self.store.answer(turn, quote)]) if quote else []
        if ev:
            feedback["evidence"] = ev
        return feedback

    def notes(self):
        verified, contradicted, unclear = [], [], []
        for j in self.judgements:
            for c in j["claims"]:
                note = {"text": "%s: %s (%s)" % (j["name"], c["claim"], c["why"]), "evidence": c["evidence"]}
                if c["status"] == "verified":
                    verified.append(note)
                elif c["status"] == "contradicted":
                    contradicted.append(note)
            for f in j["flags"]:
                unclear.append({"text": f["text"], "evidence": f["evidence"]})
            if j["repo"] is None:
                unclear.append({"text": "%s: %s" % (j["name"], j["note"]), "evidence": []})
        return {"verified": verified, "contradicted": contradicted, "unclear": unclear}

    def report(self):
        answers = clean([self.store.answer(n, t["quote"]) for n, t in enumerate(self.turns, 1) if t["quote"]])
        no_level = {"level": None, "evidence": []}
        projects = []
        heuristics = []
        for j in self.judgements:
            ev = []
            if j["repo"]:
                ev = clean([j["history"]["evidence"]["first"], j["history"]["evidence"]["last"]])
            projects.append({"name": j["name"], "repo": j["repo"], "verdict": "Inconclusive", "evidence": ev})
            heuristics.extend(j["heuristics"])
        return {
            "verdict": "Inconclusive",
            "evidence": answers,
            "summary": "Interim report: answers are not judged yet, so the verdict is Inconclusive and every level is null "
                       "because the areas were not assessed. %d answer(s) recorded." % len(self.turns),
            "projects": projects,
            "skills": {"ownership": dict(no_level), "understanding": dict(no_level), "design_reasoning": dict(no_level)},
            "job_fit": [{"requirement": r["text"], "level": None,
                         "evidence": clean([self.store.jd_quote(r["line"])])} for r in self.requirements],
            "heuristics": heuristics,
        }

    # ---- ranking (interim) ---------------------------------------------
    def rank(self, job_description, reports):
        return {"ranking": [{"candidate": e["candidate"], "reason": "Interim: ranking is added in a later milestone; order kept."}
                            for e in sorted(reports, key=lambda e: e["candidate"])]}


_INTERIM = (
    ("understanding", "In a few sentences, what does {project} do?", "Level 1: what the project does."),
    ("understanding", "What happens inside {project}, step by step, when it runs?", "Level 2: how it works."),
    ("ownership", "Which part of {project} took you the longest to write, and why?", "An author can say where the time went."),
    ("design_reasoning", "Why is {project} structured the way it is?", "Level 3: why the trade-offs were made."),
    ("design_reasoning", "What would break first in {project} if the input became ten times larger?", "Level 4: adapting to a new constraint."),
    ("job_fit", "Which requirement of this job does {project} show best?", "Links the project to the job description."),
)
