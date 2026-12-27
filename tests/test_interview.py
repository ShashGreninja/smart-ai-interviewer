"""Question selection rules (no model, no repository)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from interviewer.services.interview import Interview, gives_away_history  # noqa: E402


def item(i, area, level, question, kind="template", priority=50):
    return {"id": i, "area": area, "level": level, "project": "P", "repo": "p", "kind": kind, "question": question,
            "priority": priority, "chunks": [], "evidence": [], "reason": "r"}


def answer(iv, verdict, credited):
    it = iv.current
    iv.turns.append({"turn": len(iv.turns) + 1, "item": it, "question": it["question"], "verdict": verdict,
                     "credited": credited, "injection": False, "follow_up": None, "contradicts": None})


class Selection(unittest.TestCase):
    def ask(self, iv):
        q, _reason = iv.suggest()
        self.assertIsNotNone(q)
        iv.asked(q["question"])
        return q

    def test_near_duplicate_is_not_asked(self):
        items = [item(1, "understanding", 1, "What does P do?", kind="opener"),
                 item(2, "design_reasoning", 3, "Why did you store prices as whole paise instead of floats?", priority=90),
                 item(3, "design_reasoning", 3, "Can you explain why you stored prices as whole paise instead of floats?",
                      priority=89),
                 item(4, "design_reasoning", 3, "Why is the cart a dict keyed by SKU?", priority=10)]
        iv = Interview(items, [], [], "copilot")
        self.ask(iv); answer(iv, "correct", 1)
        self.assertEqual(self.ask(iv)["id"], 2); answer(iv, "correct", 3)
        self.assertEqual(self.ask(iv)["id"], 4)

    def test_follow_up_repeating_an_earlier_question_is_dropped(self):
        items = [item(1, "understanding", 1, "What does P do?", kind="opener"),
                 item(2, "design_reasoning", 3, "Why did you store prices as whole paise instead of floats?"),
                 item(3, "design_reasoning", 3, "Why is the cart a dict keyed by SKU, and what does it cost?")]
        iv = Interview(items, [], [], "copilot")
        self.ask(iv); answer(iv, "correct", 1)
        self.ask(iv); answer(iv, "correct", 3)
        self.ask(iv); answer(iv, "wrong", 0)
        iv.turns[-1]["follow_up"] = "Can you explain why you stored prices as whole paise instead of floats?"
        self.assertIsNone(iv._follow_up())
        iv.turns[-1]["follow_up"] = "Which function adds an item to the dict, and what happens on a second add?"
        self.assertIsNotNone(iv._follow_up())

    def test_ai_only_retries_an_area_that_earned_nothing(self):
        items = [item(1, "understanding", 1, "What does P do?", kind="opener"),
                 item(2, "job_fit", 3, "How does P show SQL skills for this role?"),
                 item(3, "ownership", 2, "Which commit of P fixed the batch bug?"),
                 item(4, "design_reasoning", 3, "Why batches of 500 rows?"),
                 item(5, "job_fit", 4, "What would you add to P to schedule it nightly in production?"),
                 item(6, "ownership", 2, "Who else committed to P, and what did they write?", priority=99),
                 item(7, "understanding", 2, "How does the loader report a bad row?", priority=99)]
        iv = Interview(items, [], [], "ai_only")
        areas = []
        for verdict, credited in (("correct", 1), ("wrong", 0), ("correct", 2), ("correct", 3)):
            areas.append(self.ask(iv)["area"]); answer(iv, verdict, credited)
        self.assertEqual(len(set(areas)), 4)  # every area asked once
        failed = areas[1]
        self.assertEqual(iv.blocking(), [failed])
        self.assertEqual(self.ask(iv)["area"], failed)  # not the high-priority item of another area

    def test_project_one_answer_short_of_a_verdict_comes_first(self):
        def on(project, it):
            return dict(it, project=project, repo=project.lower())
        items = [
            on("A", item("a1", "ownership", 2, "What did commit abc change in config.js?", kind="history:change")),
            on("B", item("b1", "design_reasoning", 3, "Why does the store keep notes in one JSON file?", priority=90)),
            on("A", item("a2", "design_reasoning", 3, "Why does the game loop use a fixed timestep?", priority=10)),
            on("A", item("a3", "understanding", 2, "How does the river scroll past the raft?")),
            on("B", item("b2", "job_fit", 2, "How do you test the search command?")),
        ]
        iv = Interview(items, [], [], "ai_only")
        self.assertEqual(self.ask(iv)["id"], "a1")
        answer(iv, "correct", 3)  # A has one correct answer, on its history
        self.assertEqual(iv.near_verdict(), {"A"})
        self.assertEqual(self.ask(iv)["id"], "a2")  # not B's higher-priority question in the same area
        answer(iv, "correct", 3)
        self.assertEqual(iv.near_verdict(), set())  # A now has the two answers it needs

    def test_follow_up_that_names_the_old_line_is_not_asked(self):
        hist = dict(item("h1", "ownership", 2, "Commit 1e9faf2 changed one line of src/wal.cpp; it now reads "
                         "`sync_every_(kDefaultSyncEvery)`. What did that line do before the change?",
                         kind="history:changed"),
                    diff="1e9faf2 wal: fsync every 64 records\nsrc/wal.cpp\n- sync_every_(1), unsynced_(0)\n"
                         "+ sync_every_(kDefaultSyncEvery), unsynced_(0)")
        self.assertTrue(gives_away_history(hist, "Why did you change sync_every_ from 1 to kDefaultSyncEvery?"))
        self.assertFalse(gives_away_history(hist, "Which change in the project did you make for this yourself?"))
        iv = Interview([hist, item("u1", "understanding", 1, "What does the store do?")], [], [], "ai_only")
        self.assertEqual(self.ask(iv)["id"], "h1")
        answer(iv, "partial", 1)
        iv.turns[-1]["follow_up"] = "Why did you change sync_every_ from 1 to kDefaultSyncEvery?"
        self.assertNotEqual(self.ask(iv)["question"], iv.turns[-1]["follow_up"])

    def test_contradicted_claim_is_asked_before_an_ai_only_interview_ends(self):
        items = [item(1, "understanding", 1, "What does P do?", kind="opener"),
                 item(2, "ownership", 2, "Commit abc removed `parse`. What did it do?", kind="history:removed"),
                 item(3, "design_reasoning", 3, "Why batches of 500 rows?"),
                 item(4, "job_fit", 3, "Pick one part that shows SQL. What did it cost?"),
                 dict(item(5, "ownership", 2, "Your resume says Redis, but no code uses Redis. What explains the difference?",
                           kind="claim"), conflict=True),
                 item(6, "understanding", 2, "How does the loader report a bad row?", priority=99)]
        iv = Interview(items, [], [], "ai_only")
        asked = []
        for credited in (1, 3, 3, 3):
            asked.append(self.ask(iv)["id"]); answer(iv, "correct", credited)
        self.assertEqual(sorted(asked), [1, 2, 3, 4])  # the history question comes first in ownership
        self.assertEqual(self.ask(iv)["id"], 5); answer(iv, "correct", 1)
        self.assertFalse(iv.conflict_pending())
        # only the opening question touched how the code works, so that is asked before the interview ends
        self.assertEqual(self.ask(iv)["id"], 6); answer(iv, "correct", 2)
        self.assertIsNone(iv.suggest()[0])

    def test_follow_up_keeps_the_job_fit_cap(self):
        it = dict(item(1, "job_fit", 4, "What would you add to P for SQL?"), req=0, req_cap=1)
        iv = Interview([it, item(2, "ownership", 2, "Who wrote P?")], [], [], "copilot")
        iv.asked(it["question"]); answer(iv, "partial", 1)
        iv.turns[-1]["follow_up"] = "Which table would hold the orders?"
        self.assertEqual(iv._follow_up()["req_cap"], 1)


if __name__ == "__main__":
    unittest.main()
