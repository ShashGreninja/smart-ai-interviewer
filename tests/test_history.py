"""History moments: removed definitions and one-line fixes, mined from a tiny real git repo."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from interviewer import gitrepo  # noqa: E402
from interviewer.evidence import EvidenceStore  # noqa: E402
from interviewer.services import history  # noqa: E402


def _git(repo, *args, **env):
    e = dict(os.environ, GIT_AUTHOR_NAME="Me", GIT_COMMITTER_NAME="Me", GIT_AUTHOR_EMAIL=env.get("email", "me@x.example"),
             GIT_COMMITTER_EMAIL="me@x.example", GIT_AUTHOR_DATE=env.get("date", "2025-01-01T10:00:00"),
             GIT_COMMITTER_DATE=env.get("date", "2025-01-01T10:00:00"))
    subprocess.run(["git", "-C", repo] + list(args), check=True, env=e, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)


def _write(repo, path, text):
    full = os.path.join(repo, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w") as f:
        f.write(text)


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp()
        _git(self.repo, "init", "-q", "-b", "main")
        _write(self.repo, "app.py", "LIMIT = 10\n\ndef helper(x):\n    return x\n\ndef run(rows):\n"
                                    "    return [r for r in rows if len(r) < LIMIT]\n")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "First version", date="2025-01-01T10:00:00")
        _write(self.repo, "app.py", "LIMIT = 10\n\ndef helper(x):\n    return x\n\ndef run(rows):\n"
                                    "    return [r for r in rows if len(r) <= LIMIT]\n")
        _git(self.repo, "commit", "-q", "-am", "Keep rows of exactly LIMIT", date="2025-01-03T10:00:00")
        _write(self.repo, "app.py", "LIMIT = 10\n\ndef run(rows):\n    return [r for r in rows if len(r) <= LIMIT]\n")
        _git(self.repo, "commit", "-q", "-am", "Drop unused helper", date="2025-01-05T10:00:00")

    def tearDown(self):
        shutil.rmtree(self.repo, ignore_errors=True)

    def project(self, handles=()):
        store = EvidenceStore("", "", [{"name": "app", "url": "u", "path": self.repo}], [])
        j = {"name": "App", "repo": "app", "commits": gitrepo.commits(self.repo), "handles": list(handles),
             "index": {"files": gitrepo.files(self.repo)}}
        return j, store

    def test_finds_removed_definition_and_one_line_fix(self):
        j, store = self.project()
        kinds = dict((m["kind"], m) for m in history.moments(j, store))
        self.assertEqual(kinds["removed"]["name"], "helper")
        self.assertEqual(kinds["removed"]["subject"], "Drop unused helper")
        self.assertIn("<=", kinds["changed"]["new"])
        self.assertIn("< LIMIT", kinds["changed"]["old"])
        self.assertIsNotNone(kinds["changed"]["line"])  # the fixed line is still on main

    def test_question_items_cite_real_commits(self):
        j, store = self.project()
        items = history.question_items(j, store, priority=58)
        self.assertEqual(sorted(i["kind"] for i in items), ["history:changed", "history:removed"])
        for i in items:
            self.assertEqual(i["area"], "ownership")
            self.assertTrue(i["question"].endswith("?"))
            commit = [e for e in i["evidence"] if e and e["type"] == "commit"]
            self.assertEqual(len(commit), 1)
            self.assertIsNotNone(store.commit("app", commit[0]["commit"]))
            self.assertIn("History fact", i["expect"])
            self.assertIsNotNone(history.diff_chunk(i))

    def test_change_whose_old_value_is_still_in_the_file_is_skipped(self):
        _write(self.repo, "app.py", "# LIMIT was 10, too few for long rows\nLIMIT = 25\n\ndef run(rows):\n"
                                    "    return [r for r in rows if len(r) <= LIMIT]\n")
        _git(self.repo, "commit", "-q", "-am", "Raise LIMIT", date="2025-01-07T10:00:00")
        j, store = self.project()
        changed = [m for m in history.moments(j, store) if m["kind"] == "changed"]
        self.assertTrue(changed)
        self.assertFalse(any("25" in m["new"] for m in changed))  # "10" is still readable in the comment

    def told(self, comment):
        _write(self.repo, "app.py", comment + "LIMIT = 10\n\ndef run(rows):\n"
                                    "    return [r for r in rows if len(r) <= LIMIT]\n")
        _git(self.repo, "commit", "-q", "-am", "Comment", date="2025-01-08T10:00:00")
        j, store = self.project()
        return "helper" not in [m.get("name") for m in history.moments(j, store)]

    def test_a_removed_part_the_code_still_tells_about_is_skipped(self):
        self.assertTrue(self.told("# The first version had a helper() here that only gave x back.\n"))

    def test_a_comment_that_is_not_about_the_past_gives_nothing_away(self):
        self.assertFalse(self.told("# Keeps the short rows.\n"))
        self.assertFalse(self.told("# The first version was slower.\n"))

    def test_parts_of_a_file_that_was_split_up_are_not_asked_about(self):
        _write(self.repo, "core.py", "def execute(rows):\n    return rows\n")
        _git(self.repo, "rm", "-q", "app.py")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "Make it a package", date="2025-01-09T10:00:00")
        j, store = self.project()
        self.assertEqual([m for m in history.moments(j, store) if m["kind"] == "removed"], [])

    def test_a_part_replaced_on_the_spot_is_not_asked_about(self):
        base = "LIMIT = 10\n\n%sdef run(rows):\n    return [r for r in rows if len(r) <= LIMIT]\n"
        _write(self.repo, "app.py", base % "def read_json(x):\n    return x\n\n")
        _git(self.repo, "commit", "-q", "-am", "Read", date="2025-01-10T10:00:00")
        _write(self.repo, "app.py", base % "def read_note(x):\n    return dict(x)\n\n")
        _git(self.repo, "commit", "-q", "-am", "Check what is read", date="2025-01-11T10:00:00")
        j, store = self.project()
        self.assertEqual([m["name"] for m in history.moments(j, store) if m["kind"] == "removed"], ["helper"])

    def test_code_that_only_moved_is_not_asked_about(self):
        base = "LIMIT = 10\n\n%sdef run(rows):\n    return [r for r in rows if len(r) <= LIMIT]\n"
        body = "    return a.x < b.x + b.w and a.y < b.y + b.h\n"
        _write(self.repo, "app.py", base % ("def hit(a, b):\n" + body + "\n"))
        _git(self.repo, "commit", "-q", "-am", "Collisions", date="2025-01-10T10:00:00")
        _write(self.repo, "app.py", base % "")
        _write(self.repo, "collide.py", "def overlap(a, b):\n" + body)
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "Score", date="2025-01-11T10:00:00")
        j, store = self.project()
        self.assertEqual([m["name"] for m in history.moments(j, store) if m["kind"] == "removed"], ["helper"])

    def test_the_reason_can_be_told_without_naming_the_part(self):
        passage = [history._words("The first version kept one big list and wrote it again for every note. One line per note")]
        self.assertTrue(history._subject_told(passage, "store notes as one line each instead of one big list"))
        self.assertFalse(history._subject_told(passage, "validate the request body"))
        self.assertFalse(history._subject_told(passage, "big list"))  # too few words to tell

    def test_a_change_to_message_text_is_asked_about_last(self):
        _write(self.repo, "app.py", "LIMIT = 10\n\ndef run(rows):\n    print('kept 5 rows')\n"
                                    "    return [r for r in rows if len(r) <= LIMIT]\n")
        _git(self.repo, "commit", "-q", "-am", "Print", date="2025-01-06T10:00:00")
        _write(self.repo, "app.py", "LIMIT = 10\n\ndef run(rows):\n    print('kept 7 rows')\n"
                                    "    return [r for r in rows if len(r) <= LIMIT]\n")
        _git(self.repo, "commit", "-q", "-am", "Reword", date="2025-01-07T10:00:00")
        j, store = self.project()
        changed = [m for m in history.moments(j, store) if m["kind"] == "changed"]
        self.assertEqual([m["minor"] for m in changed], [False, True])
        self.assertIn("<= LIMIT", changed[0]["new"])

    def test_commits_by_other_accounts_are_not_asked_about(self):
        j, store = self.project(handles=["someone-else"])
        self.assertEqual(history.question_items(j, store, priority=58), [])


class Store:
    def __init__(self, text):
        self.text = text

    def file_lines(self, repo, path):
        return self.text.split("\n")


class VisibleInFinal(unittest.TestCase):
    def test_old_value_in_a_comment_gives_the_change_away(self):
        final = "// with RAFT_SPEED 240 the raft only works below level 3\nexport const RAFT_SPEED = 280;"
        self.assertTrue(history._visible_in_final(Store(final), "r", "config.js",
                                          "export const RAFT_SPEED = 240;", "export const RAFT_SPEED = 280;"))

    def test_a_common_token_elsewhere_in_the_file_does_not(self):
        final = ("Wal::Wal() : fp_(NULL), sync_every_(kDefaultSyncEvery), unsynced_(0) {}\n"
                 "int Wal::flush() { unsynced_ = 0; return 1; }")
        self.assertFalse(history._visible_in_final(Store(final), "r", "wal.cpp",
                                           "Wal::Wal() : fp_(NULL), sync_every_(1), unsynced_(0) {}",
                                           "Wal::Wal() : fp_(NULL), sync_every_(kDefaultSyncEvery), unsynced_(0) {}"))

    def test_a_change_that_only_adds_is_visible(self):
        self.assertTrue(history._visible_in_final(Store("x = limit + 1"), "r", "a.py", "x = limit", "x = limit + 1"))


if __name__ == "__main__":
    unittest.main()
