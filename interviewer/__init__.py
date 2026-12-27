"""AI interviewer: the seven harness methods, wired to the services.

start()   resume parsing, repository judgement, two batched model calls (A: project
          summaries + claim checks; B: relevance + interview questions), the
          question backlog, then the brief.
suggest() / asked()   rule-based question selection (services/interview.py).
record()  one short model call judging the answer (services/followup.py).
notes() / report() / rank()   rule-based, no model.
"""

import json
import os
import sys
import time

from . import llm
from .evidence import EvidenceStore, clean, read_text
from .retrieval import CodeIndex
from .services import brief as brief_service
from .services import candidate as candidate_service
from .services import jd as jd_service
from .services import notes as notes_service
from .services import ranking as ranking_service
from .services import report as report_service
from .services import followup, history, interview, judgement, projsummary, questions, relevance
from .services.judgement import judge_project


# record() has 20 s. The judging call must be done this many seconds after record() begins; past
# it the rule-based judgement is used. The rest covers retrieval, the repository checks and the
# evidence: well under a second normally, but a machine short of memory was measured taking 6 s.
# The slowest answer measured on the T4 took 12.2 s in all, and one hit the earlier limit of 13 s and
# was judged by the rules only; 15 leaves 5 s spare.
RECORD_MODEL_UNTIL = 15

# start() has 600 s. Both batched model calls must be done by this many seconds after start()
# begins; a batch still running then is dropped for the rule-based fallbacks. The time left over
# covers the repository checks, history mining and the brief: a few seconds on the T4, but up to
# about 120 s in total on a machine short of memory.
START_MODEL_SECONDS = 460
# Batch A (summaries, claim checks) may use at most this share of what is left, so batch B
# (relevance, questions) always gets a turn.
BATCH_A_SHARE = 0.6


class Copilot(object):

    # ---- preparation ---------------------------------------------------
    def start(self, resume, repos, job_description, build_results, mode):
        self._model_until = time.time() + START_MODEL_SECONDS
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
        items = questions.build_backlog(self.judgements, self.requirements, self.store, self.code_indexes,
                                        self.model_questions)
        self.interview = interview.Interview(items, self.judgements, self.requirements, mode)
        print("[interview] %d question(s) prepared (%d from the model)" % (len(items), len(self.model_questions)),
              file=sys.stderr)
        # The question on the sharpest doubt: a contradicted claim, else a flag, else the history.
        checks = [i for i in items if i["kind"] not in ("opener", "job", "model")]
        first = max(checks, key=lambda i: (i["conflict"], i["priority"], -i["id"]))["question"] if checks else None
        return brief_service.build_brief(parsed, self.judgements, self.requirements, skills, self.store, first)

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
        left = max(1.0, self._model_until - time.time())
        outputs = backend.generate(requests, deadline=left * BATCH_A_SHARE) if requests else []
        for (kind, j, pos, allowed), text in zip(slots, outputs):
            ci = self.code_indexes[j["repo"]]
            if kind == "summary":
                j["summary"] = projsummary.parse_summary(text, j, ci, self.store)
            else:
                judgement.apply_claim_result(j, pos, text, allowed, ci, self.store)

        # Batch B: relevance per project, and code-grounded interview questions for up to
        # three projects (in resume order, so the batch does not depend on the relevance result).
        reqs = self.requirements
        requests, slots = [], []
        if reqs:
            for j in with_repo:
                requests.append(relevance.request(j, j["summary"], reqs))
                slots.append(("relevance", j, None))
        for j in with_repo[:3]:
            req, allowed = questions.request(j, self.code_indexes[j["repo"]])
            requests.append(req)
            slots.append(("questions", j, allowed))
        # A project whose history has nothing removed or fixed to ask about gets a timeline question,
        # unless the model can answer it from the final code: then so could anyone who asks one.
        for j in with_repo:
            j["moments"] = history.moments(j, self.store)
            j["timeline"] = None if j["moments"] else history.timeline(j, self.store)
            if j["timeline"]:
                requests.append(history.timeline_request(j, j["timeline"], self.code_indexes[j["repo"]]))
                slots.append(("timeline", j, None))
        left = max(1.0, self._model_until - time.time())
        outputs = backend.generate(requests, deadline=left) if requests else []
        self.model_questions = []
        for (kind, j, allowed), text in zip(slots, outputs):
            if kind == "relevance":
                scores = relevance.parse(text, j, j["summary"], reqs)
                j["relevance_scores"] = scores
                j["relevance"] = relevance.overall(scores, reqs)
                j["relevance_text"] = relevance.describe(scores, reqs, j["relevance"])
            elif kind == "timeline":
                j["timeline"]["tried"] = bool(text)
                if history.model_can_order(text, j["timeline"]):
                    j["timeline"] = None
            else:
                self.model_questions += questions.parse(text, j, allowed, self.code_indexes[j["repo"]], self.store)
        for j in self.judgements:
            j.setdefault("summary", {"overview": None, "technologies": [], "decisions": [], "ask_about": []})
            j.setdefault("relevance", 0.0)
            if j["repo"] is None:
                j["relevance_text"] = "Not scored: there is no repository to judge it from."
            j.setdefault("relevance_text", "Not scored: the job description lists no requirements.")
        order = dict((id(j), i) for i, j in enumerate(self.judgements))
        self.judgements.sort(key=lambda j: (j["repo"] is None, -j["relevance"], order[id(j)]))

    # ---- interview -------------------------------------------------------
    def suggest(self):
        item, reason = self.interview.suggest()
        if item is None:
            return {"question": None, "reason": reason}
        out = {"question": item["question"], "reason": reason, "area": item["area"], "project": item["project"]}
        if item["evidence"]:
            out["evidence"] = item["evidence"]
        return out

    def asked(self, question):
        self.interview.asked(question)
        return {}

    def record(self, candidate_answer):
        began = time.time()
        iv = self.interview
        item = iv.current
        turn = len(iv.turns) + 1
        self.store.add_answer(turn, candidate_answer)
        code_index = self.code_indexes.get(item.get("repo"))
        if item.get("timeline"):  # counted against the history, no model
            result = followup.judge_timeline(item, candidate_answer)
            return self._recorded(item, result, turn, candidate_answer,
                                  followup.evidence(item, result, turn, candidate_answer, self.store, code_index))
        chunks = followup.context_chunks(item, candidate_answer, code_index)
        project = next((j for j in self.judgements if j["name"] == item["project"]), None)
        if item["area"] == "ownership" and project is not None and project["repo"]:
            hist = followup.history_chunk(project)  # ownership answers are judged against the history too
            if hist is not None:
                chunks = [hist] + chunks[:3]
        moment = history.diff_chunk(item)  # a history question is judged against the change it names
        if moment is not None:
            chunks = [moment] + chunks[:3]
        earlier = [t for t in iv.turns if t["item"]["project"] == item["project"]]
        judged = followup.judged_text(candidate_answer)  # without text aimed at the evaluator
        text = ""
        if judged.strip():
            text = llm.default_backend().generate([followup.request(item, judged, turn, chunks, earlier)],
                                                  deadline=self._record_deadline(began))[0]
        if os.environ.get("INTERVIEWER_JUDGE_LOG"):
            self._log_judge_call(os.environ["INTERVIEWER_JUDGE_LOG"], item, judged, turn, chunks, earlier, text)
        absent = judgement.absent_tech(judged, project, self.store)
        others = judgement.authorship_conflicts(judged, project)
        result = followup.judge(item, candidate_answer, turn, chunks, earlier, text, absent, others)
        if result["follow_up"] and interview.gives_away_history(item, result["follow_up"]):
            result["follow_up"] = None  # the judge saw the diff; its follow-up would hand over the old line
        result["follow_up"] = result["follow_up"] or followup.default_follow_up(item, result)
        ev = followup.evidence(item, result, turn, candidate_answer, self.store, code_index)
        ev = clean(ev + [self.store.commit(project["repo"], sha) for _p, _n, shas in others for sha in shas[:1]])
        return self._recorded(item, result, turn, candidate_answer, ev)

    def _recorded(self, item, result, turn, candidate_answer, ev):
        self.interview.turns.append(dict(result, turn=turn, item=item, question=item["question"], answer=candidate_answer,
                             evidence=ev))
        feedback = {"assessment": followup.assessment(item, result, turn), "follow_up": result["follow_up"]}
        if ev:
            feedback["evidence"] = ev
        return feedback

    @staticmethod
    def _log_judge_call(path, item, answer, turn, chunks, earlier, model_text):
        """One JSON line per judged answer, for tests/eval/judge_bias.py to re-judge offline.
        Only written when INTERVIEWER_JUDGE_LOG is set (never in the submitted runs)."""
        keep = ("id", "area", "level", "project", "question", "expect", "kind")
        row = {"item": dict((k, item.get(k)) for k in keep), "answer": answer, "turn": turn, "chunks": chunks,
               "earlier": [{"turn": t["turn"], "question": t["question"], "answer": t["answer"]} for t in earlier],
               "model_text": model_text}
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    @staticmethod
    def _record_deadline(began):
        return max(1.0, RECORD_MODEL_UNTIL - (time.time() - began))

    def notes(self):
        return notes_service.build(self.judgements, self.interview.turns)

    def report(self):
        llm.log_resources("report")
        return report_service.build(self.judgements, self.interview.turns, self.requirements, self.store)

    # ---- ranking ----------------------------------------------------------
    def rank(self, job_description, reports):
        return ranking_service.rank(read_text(job_description["path"]), reports)
