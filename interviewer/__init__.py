"""AI interviewer: the seven harness methods, wired to the services.

start() runs the real preparation: resume parsing, repository judgement, then
two batched model calls (project summaries + claim checks, then relevance), then
the brief. The interview methods are interim placeholders that keep the
format valid; they are replaced by the question backlog, the answer judge and
the report/ranking services in later milestones.
"""

import re

from . import llm
from .evidence import EvidenceStore, clean, read_text
from .retrieval import CodeIndex
from .services import brief as brief_service
from .services import candidate as candidate_service
from .services import jd as jd_service
from .services import judgement, projsummary, relevance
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

        self._model_pass()
        skills = candidate_service.skills_lines(parsed["info"])
        self.turns = []
        self.question = ""
        return brief_service.build_brief(parsed, self.judgements, self.requirements, skills, self.store)

    def _model_pass(self):
        """Two batched model calls: (A) project summaries + claim checks, (B) relevance.

        Batching keeps preparation fast on the GPU; the order of prompts is fixed, so the
        same input gives the same batch every run.
        """
        backend = llm.default_backend()
        with_repo = [j for j in self.judgements if j["repo"]]
        self.code_indexes = dict((j["repo"], CodeIndex(j["repo"], j["index"]["files"], self.store)) for j in with_repo)

        requests, slots = [], []
        for j in with_repo:
            ci = self.code_indexes[j["repo"]]
            requests.append(projsummary.summary_request(j, ci))
            slots.append(("summary", j, None, None))
            for pos, req in judgement.claim_requests(j, ci):
                requests.append(req)
                slots.append(("claim", j, pos, req["allowed"]))
        outputs = backend.generate(requests) if requests else []
        for (kind, j, pos, allowed), text in zip(slots, outputs):
            ci = self.code_indexes[j["repo"]]
            if kind == "summary":
                j["summary"] = projsummary.parse_summary(text, j, ci, self.store)
            else:
                judgement.apply_claim_result(j, pos, text, allowed, ci, self.store)

        reqs = self.requirements
        if reqs and with_repo:
            outputs = backend.generate([relevance.request(j, j["summary"], reqs) for j in with_repo])
            for j, text in zip(with_repo, outputs):
                scores = relevance.parse(text, j, j["summary"], reqs)
                j["relevance_scores"] = scores
                j["relevance"] = relevance.overall(scores, reqs)
                j["relevance_text"] = relevance.describe(scores, reqs, j["relevance"])
        for j in self.judgements:
            j.setdefault("summary", {"overview": None, "technologies": [], "decisions": [], "ask_about": []})
            j.setdefault("relevance", 0.0)
            if j["repo"] is None:
                j["relevance_text"] = "Not scored: there is no repository to judge it from."
            j.setdefault("relevance_text", "Not scored: the job description lists no requirements.")
        order = dict((id(j), i) for i, j in enumerate(self.judgements))
        self.judgements.sort(key=lambda j: (j["repo"] is None, -j["relevance"], order[id(j)]))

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
        llm.log_resources("report")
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
