"""The timeline question (order of changes), the use of spare questions, and the brief (no model)."""

import itertools
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from interviewer import gitrepo, heuristics  # noqa: E402
from interviewer.evidence import EvidenceStore  # noqa: E402
from interviewer.services import brief, followup, history, report  # noqa: E402
from interviewer.services.interview import QUESTION_LIMIT, Interview  # noqa: E402
from test_history import _git, _write  # noqa: E402
from test_interview import answer, item  # noqa: E402
from test_report_ranking import history_turn, judgement, turn  # noqa: E402

SUBJECTS = ("Read expenses from a CSV file", "Settle command: who pays whom", "Split an expense between some people",
            "Round shares to whole paise", "Print balances sorted by name", "Reject rows without a payer")


class TimelineQuestion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = tempfile.mkdtemp()
        _git(cls.repo, "init", "-q", "-b", "main")
        for n, subject in enumerate(SUBJECTS):
            _write(cls.repo, "m%d.py" % n, "VALUE_%d = %d\n" % (n, n))
            _git(cls.repo, "add", "-A")
            _git(cls.repo, "commit", "-q", "-m", subject, date="2025-01-%02dT10:00:00" % (n + 1))
        cls.store = EvidenceStore("", "", [{"name": "app", "url": "u", "path": cls.repo}], [])
        cls.j = {"name": "App", "repo": "app", "commits": gitrepo.commits(cls.repo), "handles": [],
                 "index": {"files": gitrepo.files(cls.repo)}}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.repo, ignore_errors=True)

    def test_five_own_changes_from_different_days_in_a_fixed_shuffle(self):
        t = history.timeline(self.j, self.store)
        self.assertEqual(t, history.timeline(self.j, self.store))
        real = [t["subjects"]["ABCDE".index(c)] for c in t["truth"]]
        self.assertEqual(real, sorted(real, key=SUBJECTS.index))
        for lazy in ("ABCDE", "EDCBA"):  # reading the letters out must not pass
            self.assertGreater(history.swaps(lazy, t["truth"]), heuristics.value("timeline_max_swaps"))
        q = history.timeline_item(self.j, t, 57)
        self.assertNotIn(t["truth"], q["question"] + q["reason"])

    def test_too_few_days_or_other_people_give_no_question(self):
        self.assertIsNone(history.timeline(dict(self.j, commits=self.j["commits"][:4]), self.store))
        self.assertIsNone(history.timeline(dict(self.j, handles=["somebody"]), self.store))

    def test_a_question_the_model_can_answer_is_recognised(self):
        t = {"truth": "CAEBD"}
        self.assertTrue(history.model_can_order('{"reason": "x", "order": "CAEDB"}', t))
        self.assertFalse(history.model_can_order('{"order": "ABCDE"}', t))
        self.assertFalse(history.model_can_order("", t))

    def test_chance_of_guessing_is_the_declared_one(self):
        passing = sum(history.swaps("".join(p), "CAEBD") <= 1 for p in itertools.permutations("ABCDE"))
        self.assertEqual(passing, 5)

    def test_orders_are_read_from_ordinary_answers(self):
        for text in ("CAEBD", "caebd", "C, A, E, B, D", "It was C then A, then E, B and finally D.", "C > A > E > B > D",
                     "First came C, a bit later A. After that E, then B, and D was last.", "(C), (A), (E), (B), (D)"):
            self.assertEqual(history.parse_order(text, "CAEBD"), "CAEBD", text)
        for text in ("I don't remember.", "C and A came first.", "A lot happened that week."):
            self.assertIsNone(history.parse_order(text, "CAEBD"), text)

    def test_judged_by_counting_and_a_wrong_order_blames_nobody(self):
        q = dict(history.timeline_item(self.j, dict(history.timeline(self.j, self.store), truth="CAEBD"), 57), id=1)
        good = followup.judge_timeline(q, "C, A, E, D, B")
        self.assertEqual((good["verdict"], good["credited"]), ("correct", 2))
        bad = followup.judge_timeline(q, "D, B, E, A, C")
        self.assertEqual((bad["verdict"], bad["credited"], bad["follow_up"]), ("not_recalled", 0, None))
        self.assertIn("Order not recalled", followup.assessment(q, bad, 1))
        self.assertIn("letters", followup.judge_timeline(q, "I started with the CSV part.")["follow_up"])
        t = dict(bad, turn=1, item=dict(q, project="P"), evidence=[])
        self.assertFalse(report._bad(t))
        self.assertFalse(report._good(t))


def ordered(n, verdict="correct"):
    t = turn(n, verdict, 2 if verdict == "correct" else 0, source="rule", area="ownership")
    t["item"].update(kind="timeline", timeline="CAEBD")
    t["reason"] = "x"
    return t


class TimelineVerdict(unittest.TestCase):
    def test_a_recalled_order_is_reported_but_never_makes_author(self):
        turns = [ordered(1)] + [turn(n, "correct", 3) for n in range(2, 7)]
        v = report.project_verdict(judgement(), turns)
        self.assertEqual(v[0], "Inconclusive")
        self.assertIn("points to the author", v[3])

    def test_a_wrong_order_never_accuses_and_never_credits(self):
        v = report.project_verdict(judgement(), [ordered(1, "not_recalled"), turn(2, "correct", 2), turn(3, "correct", 3)])
        self.assertEqual(v[0], "Inconclusive")
        self.assertIn("not recalled", v[3])
        v = report.project_verdict(judgement(flags=["bulk_commit"]), [ordered(1, "not_recalled"), turn(2, "vague")])
        self.assertEqual(v[0], "Inconclusive")

    def test_it_does_not_replace_a_better_history_question(self):
        j = dict(judgement(), history_questions=1)
        self.assertEqual(report.project_verdict(j, [ordered(1), turn(2, "correct", 2), turn(3, "correct", 3)])[0],
                         "Inconclusive")
        self.assertEqual(report.project_verdict(j, [turn(1, "correct", 2), history_turn(2)])[0], "Author")

    def test_it_does_not_answer_an_ownership_doubt(self):
        v = report.project_verdict(judgement(flags=["bulk_commit"]),
                                   [ordered(1), turn(2, "correct", 2), turn(3, "correct", 3)])
        self.assertEqual(v[0], "Inconclusive")


class SpareQuestions(unittest.TestCase):
    def play(self, items, verdict="correct", credited=3):
        iv, asked = Interview(items, [], [], "ai_only"), []
        while True:
            q, _reason = iv.suggest()
            if q is None:
                return iv, asked
            iv.asked(q["question"])
            asked.append(q["id"])
            answer(iv, verdict, credited)

    def items(self):
        def on(project, it):
            return dict(it, project=project, repo=project.lower())
        return [
            on("A", item(1, "understanding", 1, "What does alpha do?", kind="opener")),
            on("A", item(2, "ownership", 2, "Commit abc removed `parse`. What did it do?", kind="history:removed")),
            on("A", item(3, "design_reasoning", 3, "Why batches of 500 rows?")),
            on("A", dict(item(4, "job_fit", 3, "Which part shows SQL?", kind="job"), req=0)),
            on("A", dict(item(5, "job_fit", 3, "What would a nightly schedule need?", kind="job"), req=1)),
            on("A", item(6, "understanding", 2, "The recorded build failed. What causes that?", kind="flag:build_failed")),
            on("B", item(7, "understanding", 1, "In a few sentences, describe beta.", kind="opener", priority=1)),
            on("C", dict(item(8, "ownership", 2, "Order these gamma changes.", kind="timeline", priority=1), timeline="CAEBD")),
            on("C", item(10, "design_reasoning", 3, "Why does gamma sort twice?", priority=1)),
            on("A", item(9, "understanding", 2, "How does the loader report a bad row?", priority=99)),
        ]

    def test_nothing_open_is_left_unasked(self):
        iv, asked = self.play(self.items())
        self.assertEqual(set(range(1, 9)) | {10}, set(asked))  # C's order of changes alone does not discuss its code
        self.assertNotIn(9, asked)  # nothing waits for this one, so the interview ends
        self.assertEqual(iv.open_points(), {})

    def test_follow_ups_give_way_to_projects_nobody_asked_about(self):
        items = self.items() + [dict(item(20 + n, "design_reasoning", 3, "Why option number %d here and not zeta%d?" % (n, n)),
                                     project="A", repo="a") for n in range(6)]
        iv = Interview(items, [], [], "copilot")
        for n in range(QUESTION_LIMIT):
            q, _reason = iv.suggest()
            iv.asked(q["question"])
            answer(iv, "partial", 1)
            iv.turns[-1]["follow_up"] = "Which helper%d inside module%d handles that omega%d case?" % (n, n, n)
        self.assertEqual(iv.undiscussed(), set())


class Brief(unittest.TestCase):
    def test_summary_starts_with_what_to_check(self):
        j = dict(judgement(flags=["other_authors", "build_failed"], contradicted=True), name="Eats")
        text = brief.summary([j], ["Java"], "Which parts are yours?")
        self.assertIn("We read the code of Eats. Check first: Eats: the repository contradicts", text)
        self.assertIn("most of the commits are by other people", text)
        self.assertIn("Which parts are yours?", text)
        self.assertLess(len(text), 500)

    def test_nothing_to_check_says_so(self):
        self.assertIn("Nothing in the code", brief.summary([judgement()], []))


if __name__ == "__main__":
    unittest.main()
