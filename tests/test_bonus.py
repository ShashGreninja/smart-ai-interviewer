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
