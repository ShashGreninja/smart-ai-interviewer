"""Bonus sourcing: job description check, search queries and verification, offline (a fake GitHub)."""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from interviewer.bonus import jd_check, verify  # noqa: E402
from interviewer.bonus.github import GitHub, RateLimited  # noqa: E402

CONCRETE = """# Backend intern
## Requirements
- Python: you write clear, tested scripts that read and write CSV and JSON files
- SQL: queries with joins and grouping against PostgreSQL
- Git: small commits with clear messages
## Nice to have
- Docker for local setup
- A team player with a positive attitude
"""

VAGUE = """# Rockstar wanted
## Requirements
- Passionate about technology
- Great communication skills and a team player
- Hungry to learn new things
"""


class FakeResponse(object):
    def __init__(self, body, remaining="50"):
        self.body = json.dumps(body).encode("utf-8")
        self.headers = {"X-RateLimit-Remaining": remaining}

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def fake_opener(routes, seen):
    def opener(req, timeout=None):
        url = req.full_url
        seen.append(req)
        for prefix, body in routes:
            if prefix in url:
                return FakeResponse(body)
        return FakeResponse([])
    return opener


def commit(sha, date, login, email="hidden@example.com"):
    return {"sha": sha, "author": {"login": login},
            "commit": {"author": {"date": date, "email": email}, "message": "Work on %s\n\nbody" % sha}}


class JobDescriptionCheck(unittest.TestCase):
    def test_vague_job_description_is_refused_with_the_lines_quoted(self):
        r = jd_check.check(VAGUE)
        self.assertFalse(r["ok"])
        self.assertIn("Too vague", r["reason"])
        self.assertIn("Passionate about technology", r["reason"])

    def test_concrete_job_description_is_split_into_must_and_nice(self):
        r = jd_check.check(CONCRETE)
        self.assertTrue(r["ok"])
        self.assertEqual(len(r["must"]), 3)
        self.assertEqual([n["text"] for n in r["nice"]], ["Docker for local setup"])
        self.assertEqual(len(r["vague"]), 1)  # the team player line
        self.assertIn("python", r["must"][0]["terms"])

    def test_no_requirements_at_all_is_refused(self):
        self.assertFalse(jd_check.check("We are hiring. Apply now.")["ok"])

    def test_queries_use_languages_from_must_haves(self):
        qs = verify.queries(jd_check.check(CONCRETE))
        self.assertTrue(qs and "language:Python" in qs[0])
        self.assertIn("fork:false", qs[0])


class Sourcing(unittest.TestCase):
    def test_vague_job_description_makes_no_request(self):
        seen = []
        out = verify.source(VAGUE, GitHub(token="", opener=fake_opener([], seen), pause=0))
        self.assertFalse(out["ok"])
        self.assertEqual(seen, [])

    def test_candidates_are_verified_from_their_history_and_emails_are_not_kept(self):
        repo = {"full_name": "dev1/csv-tool", "owner": {"login": "dev1"}, "html_url": "https://github.com/dev1/csv-tool",
                "description": "Clean CSV files into SQL tables", "language": "Python", "stargazers_count": 3,
                "pushed_at": "2026-10-01T00:00:00Z", "fork": False, "topics": ["csv"], "default_branch": "main"}
        commits = [commit("c%d" % i, "2026-09-%02dT10:00:00Z" % d, "dev1") for i, d in enumerate((20, 12, 8, 4, 1))]
        routes = [("/search/repositories", {"items": [repo]}),
                  ("/repos/dev1/csv-tool/commits/c", {"files": []}),
                  ("/repos/dev1/csv-tool/commits", commits),
                  ("/repos/dev1/csv-tool/git/trees/main", {"tree": [{"path": "clean.py", "type": "blob"},
                                                                    {"path": "tests/test_clean.py", "type": "blob"},
                                                                    {"path": "schema.sql", "type": "blob"}]})]
        seen = []
        out = verify.source(CONCRETE, GitHub(token="", opener=fake_opener(routes, seen), pause=0))
        self.assertTrue(out["ok"])
        self.assertEqual(len(out["candidates"]), 1)
        c = out["candidates"][0]
        self.assertEqual(c["login"], "dev1")
        self.assertEqual(c["checks"]["owner_share"]["value"], 1.0)
        self.assertEqual(c["checks"]["span_days"]["value"], 19)
        self.assertTrue(c["checks"]["tests"]["ok"])
        self.assertIn("python", c["matched"])
        self.assertIn("sql", c["matched"])
        self.assertNotIn("hidden@example.com", json.dumps(out))
        self.assertTrue(all("Authorization" not in r.headers for r in seen))  # no token given, none sent
        self.assertIn("| 1 | [dev1]", verify.markdown(out))

    def test_more_repositories_are_checked_and_a_question_is_prepared(self):
        def repo(name, language="Python", fork=False):
            return {"full_name": "dev1/" + name, "owner": {"login": "dev1"}, "html_url": "https://github.com/dev1/" + name,
                    "description": "", "language": language, "fork": fork, "default_branch": "main"}
        days = ["2026-09-%02dT10:00:00Z" % d for d in (20, 12, 8, 4, 1)]
        good = [commit("c%d" % i, d, "dev1") for i, d in enumerate(days)]
        good[1]["commit"]["message"] = "Fix slow | import `x`"
        tests = {"tree": [{"path": "tests/test_a.py", "type": "blob"}]}
        patch = {"files": [{"filename": "load.py", "patch": "@@ -1,2 +1 @@\n-def read_all(path):\n-    pass\n+ROWS = 5"}]}
        routes = [("/search/repositories", {"items": [repo("tiny")]}),
                  ("/users/dev1/repos", [repo("tiny"), repo("big"), repo("copy", fork=True), repo("site", "HTML"),
                                         repo("mid"), repo("extra")]),
                  ("/repos/dev1/tiny/commits", good[:1]),
                  ("/repos/dev1/big/commits/c1", patch),
                  ("/repos/dev1/big/commits", good), ("/repos/dev1/big/git", tests),
                  ("/repos/dev1/mid/commits", good[:3])]
        seen = []
        out = verify.source(CONCRETE, GitHub(token="", opener=fake_opener(routes, seen), pause=0))
        c = out["candidates"][0]
        self.assertEqual(sorted(p["full_name"] for p in c["projects"]), ["dev1/big", "dev1/mid", "dev1/tiny"])
        self.assertEqual(c["repository"], "https://github.com/dev1/big")  # the strongest, not the one the search found
        self.assertIn("took `read_all` out of load.py", c["question"]["question"])
        self.assertTrue(c["question"]["url"].endswith("/dev1/big/commit/c1"))
        self.assertIn("first question to ask", verify.markdown(out))
        self.assertLessEqual(len(seen) - 1, 9)  # reads for one person, without the search

    def test_a_long_history_is_not_called_short_because_only_100_commits_were_read(self):
        class Fake(object):
            def commits(self, name):
                return [{"sha": "a%d" % i, "date": "2026-10-0%dT10:00:00Z" % (1 + i % 4), "subject": "x", "login": "dev1"}
                        for i in range(100)]

            def tree(self, name, branch):
                return []
        repo = {"full_name": "dev1/busy", "owner": "dev1", "url": "u", "default_branch": "main", "language": "Python",
                "description": "", "topics": [], "created_at": "2025-10-01T00:00:00Z"}
        span = verify.verify_repo(Fake(), repo, jd_check.check(CONCRETE))["checks"]["span_days"]
        self.assertEqual((span["value"], span["ok"]), (368, True))

    def test_a_release_note_is_not_a_fix_to_ask_about(self):
        for subject in ("release: 1.25.0 - fixes and materialized views", "v2.0.1 fix crash", "Bump deps to fix build"):
            self.assertIsNotNone(verify._DULL.search(subject), subject)
        self.assertIsNone(verify._DULL.search("Fix the crash on an empty file"))

    def test_text_from_repositories_cannot_break_the_table(self):
        self.assertEqual(verify._said("Fix a | b `c` <img>"), "Fix a / b 'c' (img)")

    def test_rate_limit_stops_cleanly(self):
        def opener(req, timeout=None):
            import urllib.error
            raise urllib.error.HTTPError(req.full_url, 403, "rate limited", {}, None)
        out = verify.source(CONCRETE, GitHub(token="", opener=opener, pause=0))
        self.assertTrue(out["ok"])
        self.assertEqual(out["candidates"], [])
        self.assertIn("rate limit", out["stopped"])

    def test_token_comes_only_from_the_environment(self):
        old = os.environ.get("GITHUB_TOKEN")
        os.environ["GITHUB_TOKEN"] = "from-env"
        try:
            self.assertEqual(GitHub().token, "from-env")
        finally:
            if old is None:
                del os.environ["GITHUB_TOKEN"]
            else:
                os.environ["GITHUB_TOKEN"] = old


if __name__ == "__main__":
    unittest.main()
