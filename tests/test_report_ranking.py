"""Report verdict rules and ranking order, on hand-made inputs (no repository, no model)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from interviewer.services import ranking, report  # noqa: E402

ANSWER = {"type": "answer", "turn": 1, "quote": "x"}
COMMIT = {"type": "commit", "repo": "r", "commit": "abcdef1"}


def judgement(flags=(), contradicted=False):
    claims = [{"claim": "c", "status": "contradicted" if contradicted else "unverifiable", "why": "", "evidence": [COMMIT]}]
    return {"name": "P", "repo": "r", "flags": [{"kind": k, "text": k, "evidence": [COMMIT]} for k in flags],
            "claims": claims, "heuristics": [], "history": {"evidence": {"last": COMMIT}}, "relevance_scores": []}


def turn(n, verdict, credited=0, source="model", area="understanding", matches="unclear"):
    return {"turn": n, "verdict": verdict, "credited": credited, "source": source, "matches_code": matches,
            "contradicts": None, "grounded": True if credited else None, "injection": False,
            "item": {"project": "P", "area": area}, "evidence": [dict(ANSWER, turn=n)]}


def history_turn(n, credited=2, area="ownership"):
    t = turn(n, "correct", credited, area=area)
    t["item"]["kind"] = "history:removed"
    return t


class ReportRules(unittest.TestCase):
    def test_two_good_answers_with_one_on_the_history_make_author(self):
        j = dict(judgement(), history_questions=1)
        v = report.project_verdict(j, [turn(1, "correct", 2), history_turn(2, 3)])
        self.assertEqual(v[0], "Author")
        self.assertTrue(v[1])

    def test_without_a_history_question_answers_about_the_final_code_are_not_enough(self):
        v = report.project_verdict(judgement(), [turn(1, "correct", 2), turn(2, "correct", 3), turn(3, "correct", 3)])
        self.assertEqual(v[0], "Inconclusive")
        self.assertIn("no change to ask about", v[3])

    def test_failed_answers_without_repository_doubts_stay_inconclusive(self):
        v = report.project_verdict(judgement(), [turn(1, "vague"), turn(2, "vague"), turn(3, "vague")])
        self.assertEqual(v[0], "Inconclusive")

    def test_doubts_and_failed_answers_make_not_author(self):
        v = report.project_verdict(judgement(flags=["bulk_commit"]), [turn(1, "vague"), turn(2, "wrong", matches="no")])
        self.assertEqual(v[0], "Not Author")

    def test_vague_or_missing_answers_alone_never_accuse(self):
        turns = [turn(1, "vague"), turn(2, "off_topic"), turn(3, "no_answer"), turn(4, "vague")]
        v = report.project_verdict(judgement(flags=["bulk_commit"], contradicted=True), turns)
        self.assertEqual(v[0], "Inconclusive")

    def test_rule_based_fallback_never_accuses(self):
        turns = [turn(1, "vague", source="rule"), turn(2, "vague", source="rule"), turn(3, "vague", source="rule")]
        v = report.project_verdict(judgement(flags=["bulk_commit"], contradicted=True), turns)
        self.assertEqual(v[0], "Inconclusive")

    def test_with_history_questions_author_needs_one_answered(self):
        j = dict(judgement(), history_questions=2)
        final_code_only = [turn(1, "correct", 2), turn(2, "correct", 3)]
        v = report.project_verdict(j, final_code_only)
        self.assertEqual(v[0], "Inconclusive")  # never Not Author for this
        self.assertIn("history", v[3])
        hist = turn(3, "correct", 2, area="ownership")
        hist["item"]["kind"] = "history:removed"
        self.assertEqual(report.project_verdict(j, final_code_only + [hist])[0], "Author")

    def test_a_follow_up_to_a_history_question_does_not_prove_the_history(self):
        j = dict(judgement(), history_questions=1)
        missed = turn(1, "partial", 1, area="ownership")
        missed["item"]["kind"] = "history:changed"
        follow = turn(2, "correct", 2, area="ownership")
        follow["item"].update(kind="follow_up", diff="- old line\n+ new line")
        v = report.project_verdict(j, [missed, follow, turn(3, "correct", 3)])
        self.assertEqual(v[0], "Inconclusive")
        self.assertIn("history", v[3])

    def test_ownership_doubt_must_be_answered_for_author(self):
        j = dict(judgement(flags=["bulk_commit"]), history_questions=1)
        code_only = [turn(1, "correct", 2), history_turn(2, 3, area="understanding")]
        v = report.project_verdict(j, code_only)
        self.assertEqual(v[0], "Inconclusive")
        self.assertIn("bulk commit", v[3])
        owned = turn(3, "correct", 2, area="ownership")
        self.assertEqual(report.project_verdict(j, code_only + [owned])[0], "Author")

    def test_one_correct_answer_blocks_not_author(self):
        turns = [turn(1, "vague"), turn(2, "vague"), turn(3, "correct", 2)]
        v = report.project_verdict(judgement(flags=["other_authors"]), turns)
        self.assertNotEqual(v[0], "Not Author")


def rep(verdict, fit_levels, skills, code_fit=0.0):
    return {"verdict": verdict, "rank_features": {
        "verdict": verdict, "skills": dict(zip(report.SKILLS, skills)), "code_fit": code_fit,
        "job_fit": [{"requirement": "R%d" % i, "priority": "must", "level": l} for i, l in enumerate(fit_levels)],
        "undecided_projects": []}}


class RankingRules(unittest.TestCase):
    JD = "## Requirements\n- R0\n- R1\n"

    def order(self, reports):
        return [e["candidate"] for e in ranking.rank(self.JD, reports)["ranking"]]

    def test_not_author_is_last_and_inconclusive_is_not_treated_as_it(self):
        reports = [{"candidate": "a", "report": rep("Not Author", [4, 4], [4, 4, 4])},
                   {"candidate": "b", "report": rep("Inconclusive", [2, 1], [2, 2, 1])},
                   {"candidate": "c", "report": rep("Author", [1, 1], [1, 1, 1])}]
        self.assertEqual(self.order(reports), ["b", "c", "a"])

    def test_same_reports_same_ranking_in_any_input_order(self):
        reports = [{"candidate": c, "report": rep("Author", [2, 2], [2, 2, 2])} for c in ("z", "y", "x")]
        self.assertEqual(self.order(reports), ["x", "y", "z"])
        self.assertEqual(self.order(list(reversed(reports))), ["x", "y", "z"])

    def test_code_fit_breaks_ties(self):
        reports = [{"candidate": "a", "report": rep("Inconclusive", [0, 0], [None] * 3, 0.1)},
                   {"candidate": "b", "report": rep("Inconclusive", [0, 0], [None] * 3, 0.5)}]
        self.assertEqual(self.order(reports), ["b", "a"])

    def test_inconclusive_reason_says_where_confirmed_ownership_would_place_it(self):
        reports = [{"candidate": "a", "report": rep("Author", [2, 2], [2, 2, 2])},
                   {"candidate": "b", "report": rep("Inconclusive", [2, 2], [2, 2, 2], code_fit=0.5)},
                   {"candidate": "c", "report": rep("Inconclusive", [0, 0], [0, 0, 0])}]
        out = dict((e["candidate"], e["reason"]) for e in ranking.rank(self.JD, reports)["ranking"])
        self.assertEqual(self.order(reports), ["a", "b", "c"])
        self.assertIn("move it to #1, above a", out["b"])
        self.assertIn("would not change its place", out["c"])

    def test_reasons_are_one_line(self):
        out = ranking.rank(self.JD, [{"candidate": "a", "report": rep("Inconclusive", [1, 0], [1, None, 2])}])
        self.assertNotIn("\n", out["ranking"][0]["reason"])


if __name__ == "__main__":
    unittest.main()
