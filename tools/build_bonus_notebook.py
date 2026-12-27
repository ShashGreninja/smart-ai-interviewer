"""Build notebook/bonus_sourcing.ipynb: the bonus pipeline, separate from the interview notebook.

It embeds only what the pipeline needs (the job description parser and interviewer/bonus/),
needs no GPU and no starter kit, and is the only notebook that uses the internet after setup.

    python tools/build_bonus_notebook.py           write the notebook
    python tools/build_bonus_notebook.py --check   exit 1 if it is out of date
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_notebook import ROOT, code, md, read  # noqa: E402

OUT = os.path.join(ROOT, "notebook", "bonus_sourcing.ipynb")
FOLDER = "sourcing_code"
FILES = ["interviewer/heuristics.py", "interviewer/gitrepo.py", "interviewer/services/__init__.py",
         "interviewer/services/jd.py", "interviewer/services/history.py", "interviewer/bonus/__init__.py",
         "interviewer/bonus/jd_check.py", "interviewer/bonus/github.py", "interviewer/bonus/verify.py"]
PACKAGE_INIT = '"""Only the parts of the interviewer the sourcing pipeline uses: the job description parser."""'

INTRO = """
# Bonus: from a job description to verified candidates

1. **Check the job description.** A vague one is refused, with the reason and the vague lines quoted. A concrete
   one is split into must-have and nice-to-have requirements. A requirement is concrete when it names something
   a public repository can show: a language, tool, technique or a number.
2. **Search** public GitHub repositories that match the must-haves (GitHub REST search API).
3. **Verify** each person from the public history of up to three of their repositories: share of commits by their
   own account, history length, days with commits, test files, and which requirement terms the code shows. Every
   link in the table opens the evidence on GitHub.
4. **Prepare the interview**: each person comes with a first question about a change they made themselves, which
   their final code does not answer.

The result is a shortlist to invite to an interview, never a decision about anyone. Only public data is read;
no e-mail addresses are kept. An optional `GITHUB_TOKEN` (Kaggle secret or environment variable) raises the rate
limit; without it the run stays inside GitHub's unauthenticated quota.

Accelerator: none. Internet: on.
"""

MKDIR = """
import os, sys
CODE_DIR = os.path.abspath("%s")
for sub in ("interviewer/services", "interviewer/bonus"):
    os.makedirs(os.path.join(CODE_DIR, sub), exist_ok=True)
""" % FOLDER

TOKEN = """
# Optional: a GitHub token from Kaggle secrets raises the rate limit. It is only read, never printed.
try:
    from kaggle_secrets import UserSecretsClient
    os.environ.setdefault("GITHUB_TOKEN", UserSecretsClient().get_secret("GITHUB_TOKEN"))
except Exception:
    pass
print("GitHub token:", "set" if os.environ.get("GITHUB_TOKEN") else "not set (unauthenticated quota)")
"""

JD_MD = """
## Job description

Edit `JD` and run the cells below. The first example is refused; the second is searched.
"""

JDS = '''
VAGUE_JD = """# Rockstar developer
## Requirements
- Passionate about technology and a great team player
- Strong communication skills
- Hungry to learn and grow
"""

JD = """# Data engineering intern
## Requirements
- SQL: you can write queries with joins, grouping and subqueries against a relational database.
- Python: you write clear, tested scripts that read, transform and write CSV and JSON files.
- ETL pipelines: extract, transform and load steps, and what a pipeline does when it is run again after a failure.
## Nice to have
- A relational database such as PostgreSQL or SQLite in a project of your own.
"""
'''

RUN = """
sys.path.insert(0, CODE_DIR)
from IPython.display import Markdown, display
from interviewer.bonus.github import GitHub
from interviewer.bonus.verify import markdown, source

display(Markdown(markdown(source(VAGUE_JD, GitHub()))))
"""

RUN2 = """
gh = GitHub()
result = source(JD, gh)
display(Markdown(markdown(result)))
print("%d GitHub request(s); %s left this hour" % (gh.calls, gh.remaining))
"""


def build():
    cells = [md(INTRO), code(MKDIR), code("%%%%writefile %s/interviewer/__init__.py\n%s" % (FOLDER, PACKAGE_INIT))]
    for path in FILES:
        cells.append(code("%%%%writefile %s/%s\n%s" % (FOLDER, path, read(path).rstrip("\n"))))
    cells += [code(TOKEN), md(JD_MD), code(JDS), code(RUN), code(RUN2)]
    return {"cells": cells,
            "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                         "language_info": {"name": "python"},
                         "kaggle": {"accelerator": "none", "isInternetEnabled": True}},
            "nbformat": 4, "nbformat_minor": 4}


def render():
    return json.dumps(build(), indent=1, ensure_ascii=False) + "\n"


def main(argv):
    text = render()
    if "--check" in argv:
        with open(OUT, encoding="utf-8") as f:
            ok = f.read() == text
        print("bonus notebook is up to date" if ok else "bonus notebook is out of date: run "
              "python tools/build_bonus_notebook.py")
        return 0 if ok else 1
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print("wrote %s" % os.path.relpath(OUT, ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
