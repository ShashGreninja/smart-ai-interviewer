"""Which questions the backlog holds and how weak answers are followed up (no model). Run: python3 -m unittest."""

import json
import os
import shutil
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from interviewer.evidence import EvidenceStore  # noqa: E402
from interviewer.retrieval import CodeIndex  # noqa: E402
from interviewer.services import followup, judgement, questions, report  # noqa: E402
from interviewer.services.candidate import parse_resume  # noqa: E402
from test_safety import make_repo  # noqa: E402

BULLETS = ("- Built over three months from scratch.", "- Added a Redis caching layer.")
RESUME = "PROJECTS\nDemo - thing (Jan 2026)\nhttps://gitforge.example/dev/demo\n%s\n" % "\n".join(BULLETS)


class QuestionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = make_repo({"app.py": "def cache_lookup(key):\n    return STORE.get(key)\n"})
        repos = [{"name": "demo", "url": "https://gitforge.example/dev/demo", "path": cls.path}]
        jd = "- SQL and database design.\n"
        cls.store = EvidenceStore(RESUME, jd, repos, [])
        cls.j = judgement.judge_project(parse_resume(RESUME)["projects"][0], repos, {}, ["dev"], cls.store)
        cls.ci = CodeIndex("demo", cls.j["index"]["files"], cls.store)
        reqs = [{"text": "SQL and database design.", "line": "- SQL and database design.", "priority": "must"}]
        cls.items = questions.build_backlog([cls.j], reqs, cls.store, {"demo": cls.ci}, [])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.path, ignore_errors=True)

    def conflict(self, word):
        return next(i for i in self.items if i["conflict"] and word in i["question"])

    def test_contradicted_claims_say_what_the_repository_shows(self):
        self.assertIn("all 1 commit", self.conflict("three months")["question"])
        self.assertIn("no code in the repository uses Redis", self.conflict("Redis")["question"])
        kinds = [i["kind"] for i in self.items]
        self.assertNotIn("flag:short_history", kinds)  # the duration question covers it

    def test_missing_requirement_gets_a_concrete_question(self):
        job = next(i for i in self.items if i["kind"] == "job")
        self.assertIn("Which tables would you give Demo", job["question"])

    def test_long_requirement_is_named_by_its_label(self):
        long = "ETL pipelines: you understand the extract, transform and load steps and how a pipeline should behave when run twice"
        self.assertEqual(questions._requirement(long), "ETL pipelines.")
        self.assertEqual(questions._requirement("Java: reads and writes Java 11."), "Java: reads and writes Java 11.")

    def test_only_personal_questions_are_personal(self):
        for q in ("How does the agent retry?", "What does School Portal do?", "Why this font family?"):
            self.assertIsNone(questions.PERSONAL.search(q), q)
        for q in ("What is your age?", "Which college did you attend?", "What does your family do?"):
            self.assertIsNotNone(questions.PERSONAL.search(q), q)

    def judge(self, item, answer, **model):
        chunks = [self.ci.chunks[0]]
        absent = judgement.absent_tech(answer, self.j, self.store)
        return followup.judge(item, answer, 1, chunks, [], json.dumps(dict({"reason": "x", "confidence": 5}, **model)), absent)

    def test_honest_explanation_of_a_mismatch_is_never_held_against_the_candidate(self):
        item = self.conflict("Redis")
        for answer in ("That line is wrong, sorry. The Redis layer never made it in.",
                       "Redis was only planned, I ran out of time."):
            r = self.judge(item, answer, verdict="correct", level=2, matches_code="yes")
            self.assertEqual((r["verdict"], r["credited"]), ("correct", 1), answer)
            self.assertFalse(report._good(dict(r, item=item)))  # and it proves nothing either
            r = self.judge(item, answer, verdict="wrong", level=0, matches_code="no")
            self.assertFalse(report._bad(dict(r, item=item)), answer)
        earlier = [{"turn": 1, "question": "q", "answer": "It took three months."}]
        model = json.dumps({"verdict": "partial", "level": 1, "matches_code": "no", "contradicts_turn": 1, "reason": "x"})
        r = followup.judge(item, "It was one week.", 2, [self.ci.chunks[0]], earlier, model)
        self.assertIsNone(r["contradicts"])
        r = self.judge(item, "I cached the list requests in Redis.", verdict="correct", level=2, matches_code="yes")
        self.assertEqual((r["verdict"], r["matches_code"]), ("wrong", "no"))

    def test_not_remembering_is_not_a_conflict(self):
        item = {"area": "understanding", "level": 2, "question": "How is it filled?", "project": "Demo"}
        r = self.judge(item, "I don't remember that part.", verdict="wrong", level=0, matches_code="no")
        self.assertEqual((r["verdict"], r["credited"], r["matches_code"]), ("no_answer", 0, "unclear"))
        r = self.judge(item, "Not sure, but cache_lookup writes to disk.", verdict="wrong", level=0, matches_code="no")
        self.assertEqual(r["verdict"], "wrong")

    def test_yes_no_follow_up_is_replaced(self):
        item = {"area": "understanding", "level": 2, "question": "How is it filled?", "project": "Demo", "evidence": []}
        r = self.judge(item, "cache_lookup reads it.", verdict="partial", level=1, matches_code="yes",
                       follow_up="Does the code log an error for a missing key, or does it silently skip it?")
        self.assertIsNone(r["follow_up"])
        self.assertTrue(followup.default_follow_up(item, r).startswith("Which"))
        for q in ("Why is it a dict?", "Does it scale, and how do you know?", "Can you explain the lookup?"):
            self.assertFalse(followup.yes_no(q), q)


if __name__ == "__main__":
    unittest.main()
