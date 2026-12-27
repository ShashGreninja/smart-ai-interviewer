"""Public GitHub REST API: repository search and the few reads verification needs.

Only public data. Only these fields are kept: repository full name, URL, description,
language, stars, push date, topics; commit SHA, date, message subject and the author's
public login; contributor logins and counts; the file tree paths. No e-mail addresses or
other profile fields are read or stored (commit author e-mails are dropped on arrival).

Authentication is optional: a token is read only from the GITHUB_TOKEN environment variable,
never from code or arguments. Without one GitHub allows 10 searches and 60 other requests an
hour; the client stops cleanly when the remaining quota runs out and waits between searches.
"""

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"
SEARCH_PAUSE = 6.5  # seconds between searches: under 10 a minute, GitHub's unauthenticated search limit


class RateLimited(Exception):
    pass


class Unreachable(Exception):
    """One request failed (timeout, connection error, server error): skip that repository."""


def _repository(r):
    return {"full_name": r["full_name"], "owner": r["owner"]["login"], "owner_type": r["owner"].get("type", "User"),
            "url": r["html_url"], "description": (r.get("description") or "")[:200], "language": r.get("language"),
            "stars": r.get("stargazers_count", 0), "pushed_at": r.get("pushed_at"), "fork": r.get("fork", False),
            "created_at": r.get("created_at"), "topics": r.get("topics") or [], "default_branch": r.get("default_branch") or "main"}


class GitHub(object):
    def __init__(self, token=None, opener=None, pause=SEARCH_PAUSE):
        self.token = token if token is not None else os.environ.get("GITHUB_TOKEN")
        self.opener = opener or urllib.request.urlopen  # injectable for offline tests
        self.pause = pause
        self.remaining = None
        self.calls = 0
        self._last_search = 0.0

    def get(self, path, params=None):
        url = API + path + ("?" + urllib.parse.urlencode(params) if params else "")
        if self.remaining == 0:
            raise RateLimited("GitHub's request quota is used up; try again later or set GITHUB_TOKEN.")
        req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                                   "X-GitHub-Api-Version": "2022-11-28",
                                                   "User-Agent": "candidate-sourcing-demo"})
        if self.token:
            req.add_header("Authorization", "Bearer " + self.token)
        try:
            with self.opener(req, timeout=20) as resp:
                self.calls += 1
                left = resp.headers.get("X-RateLimit-Remaining")
                self.remaining = int(left) if left is not None and left.isdigit() else self.remaining
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (403, 429):
                raise RateLimited("GitHub refused the request (HTTP %d): rate limit reached." % e.code)
            if e.code in (404, 409):  # missing or empty repository
                return None
            raise Unreachable("HTTP %d from GitHub" % e.code)
        except (urllib.error.URLError, OSError, ValueError) as e:  # timeouts are OSError
            raise Unreachable(str(e) or e.__class__.__name__)

    def search_repositories(self, query, per_page=10):
        wait = self.pause - (time.time() - self._last_search)
        if self._last_search and wait > 0:
            time.sleep(wait)
        self._last_search = time.time()
        data = self.get("/search/repositories", {"q": query, "sort": "updated", "order": "desc",
                                                 "per_page": per_page}) or {}
        return [_repository(r) for r in data.get("items", [])]

    def user_repositories(self, login, per_page=30):
        """The public repositories an account owns, the most recently pushed first."""
        data = self.get("/users/%s/repos" % urllib.parse.quote(login),
                        {"type": "owner", "sort": "pushed", "per_page": per_page}) or []
        return [_repository(r) for r in data]

    def patch(self, full_name, sha):
        """{path: patch text} of one commit."""
        data = self.get("/repos/%s/commits/%s" % (full_name, sha)) or {}
        return dict((f["filename"], f.get("patch") or "") for f in data.get("files") or [])

    def commits(self, full_name, per_page=100):
        data = self.get("/repos/%s/commits" % full_name, {"per_page": per_page}) or []
        out = []
        for c in data:
            author = c.get("author") or {}
            out.append({"sha": c["sha"], "date": ((c.get("commit") or {}).get("author") or {}).get("date"),
                        "subject": ((c.get("commit") or {}).get("message") or "").split("\n")[0][:160],
                        "login": author.get("login")})  # the commit's e-mail is deliberately not kept
        return out

    def contributors(self, full_name):
        data = self.get("/repos/%s/contributors" % full_name, {"per_page": 30}) or []
        return [{"login": c.get("login"), "contributions": c.get("contributions", 0)} for c in data
                if c.get("type") != "Bot"]

    def tree(self, full_name, branch):
        data = self.get("/repos/%s/git/trees/%s" % (full_name, urllib.parse.quote(branch)), {"recursive": "1"}) or {}
        return [t["path"] for t in data.get("tree", []) if t.get("type") == "blob"]
