"""start() keeps its time limit when the model hangs: late batches fall back to the rules."""

import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import interviewer  # noqa: E402
from interviewer import llm  # noqa: E402
from test_history import _git, _write  # noqa: E402


class HangingBackend(object):
    name = "hanging"

    def __init__(self):
        self.calls = 0

    def generate(self, requests):
        self.calls += 1
        time.sleep(30)
        return ["" for _ in requests]


class StartDeadlineTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.repo = os.path.join(self.dir, "app")
        os.makedirs(self.repo)
        _git(self.repo, "init", "-q", "-b", "main")
        _write(self.repo, "app.py", "def run(rows):\n    return [r for r in rows if r]\n")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "First version")
        with open(os.path.join(self.dir, "resume.txt"), "w") as f:
            f.write("Test Person\n\nPROJECTS\nApp | https://gitforge.example/me/app\n- Filters rows in Python.\n")
        with open(os.path.join(self.dir, "jd.md"), "w") as f:
            f.write("# Role\n\n## Must have\n- Python: writes clear Python 3.\n")
        self.saved = (interviewer.START_MODEL_SECONDS, llm._DEFAULT)

    def tearDown(self):
        interviewer.START_MODEL_SECONDS, llm._DEFAULT = self.saved
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_hanging_model_does_not_hold_start(self):
        interviewer.START_MODEL_SECONDS = 2
        backend = HangingBackend()
        llm.set_default_backend(backend)
        t = time.time()
        brief = interviewer.Copilot().start(
            {"text_path": os.path.join(self.dir, "resume.txt")},
            [{"name": "app", "url": "https://gitforge.example/me/app", "path": self.repo}],
            {"path": os.path.join(self.dir, "jd.md")}, [], "ai_only")
        self.assertLess(time.time() - t, 10)
        self.assertEqual(backend.calls, 1)  # batch B waited for the late batch A, then fell back
        self.assertTrue(brief["summary"])


if __name__ == "__main__":
    unittest.main()
