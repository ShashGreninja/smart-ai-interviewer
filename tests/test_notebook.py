"""The submission notebook carries exactly the package's code and ends with run(Copilot())."""

import json
import os
import sys
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(ROOT, "tools"))

import build_notebook  # noqa: E402


class Notebook(unittest.TestCase):
    def setUp(self):
        with open(build_notebook.OUT, encoding="utf-8") as f:
            self.nb = json.load(f)

    def test_up_to_date(self):
        with open(build_notebook.OUT, encoding="utf-8") as f:
            self.assertEqual(f.read(), build_notebook.render(),
                             "notebook/interviewer.ipynb is out of date: run python tools/build_notebook.py")

    def test_every_package_file_is_embedded_unchanged(self):
        files = build_notebook.embedded(self.nb)
        self.assertEqual(sorted(files), sorted(build_notebook.package_files()))
        for path, body in files.items():
            self.assertEqual(body.rstrip("\n"), build_notebook.read(path).rstrip("\n"), path)

    def test_no_writefile_cell_is_empty(self):
        # IPython raises a UsageError for %%writefile with no body, which stops "Run all"
        for path, body in build_notebook.embedded(self.nb).items():
            self.assertTrue(body.strip(), path)

    def test_last_cell_is_the_evaluated_call(self):
        last = self.nb["cells"][-1]
        self.assertEqual((last["cell_type"], "".join(last["source"])), ("code", "run(Copilot())"))

    def test_no_dependency_on_our_own_dataset_or_repository(self):
        text = "".join("".join(c["source"]) for c in self.nb["cells"])
        for word in ("REPO_URL", "INTERVIEWER_DIR", "ai-interviewer-code", "smart-ai-interviewer", "git clone"):
            self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
