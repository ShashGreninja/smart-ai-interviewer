"""Build the submission notebook, notebook/interviewer.ipynb, from the interviewer package.

The notebook is the whole submission: it carries the package's code in its own cells
(one %%writefile cell per file), so it needs nothing but the starter kit, which the
evaluators attach, plus the pinned vLLM and model that its setup cells download.

    python tools/build_notebook.py           write the notebook
    python tools/build_notebook.py --check   exit 1 if the notebook is out of date

Edit the package, never the notebook's code cells: they are regenerated from it.
"""

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGE = "interviewer"
OUT = os.path.join(ROOT, "notebook", "interviewer.ipynb")
CODE_FOLDER = "interviewer_code"  # below the notebook's working folder
CONSTRAINTS = "notebook/constraints.txt"  # the exact version of every package, embedded in the notebook

# Pinned versions, checked on a Kaggle T4.
VLLM_VERSION = "0.35.0"
MODEL_ID = "Qwen/Qwen3-8B-AWQ"
MODEL_REVISION = "4da05a8edb55c6046cce958586c33b61da07bb79"


def package_files():
    out = []
    for folder, subfolders, files in os.walk(os.path.join(ROOT, PACKAGE)):
        # bonus/ is the separate sourcing pipeline (it uses the internet); the interview never imports it
        subfolders[:] = sorted(d for d in subfolders if d not in ("__pycache__", "bonus"))
        out += [os.path.relpath(os.path.join(folder, f), ROOT).replace(os.sep, "/")
                for f in sorted(files) if f.endswith(".py")]
    # __init__ of the package last among its files reads best: services first, glue at the end
    return sorted(out, key=lambda p: (p.count("/") == 1 and p.endswith("__init__.py"), p))


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        return f.read()


def md(text):
    return {"cell_type": "markdown", "metadata": {}, "source": _lines(text.strip("\n"))}


def code(text):
    return {"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [],
            "source": _lines(text.strip("\n"))}


def _lines(text):
    lines = text.split("\n")
    return [l + "\n" for l in lines[:-1]] + [lines[-1]]


INTRO = """
# AI interviewer

An interview copilot for the IICPC AI Interviewer problem. It prepares a brief from the resume, the
repositories and the job description, suggests one question at a time, judges each answer against the
candidate's own code and git history, and writes the report and the ranking.

How the notebook runs:

1. **Setup** installs the pinned vLLM, with every package it needs at a fixed version, and downloads the pinned model (`%s`, revision `%s`). This is the only
   part that uses the network.
2. **Starter kit** is found the same way as in the kit's example notebook: attach it as a Kaggle dataset.
3. **Code** cells write the `interviewer` package to `./%s/`. Every file of the system is in this notebook.
4. **Model** is loaded once on the T4, before the harness starts.
5. **Last cell** is `run(Copilot())`. The candidate, script, mode and output folder come from the environment
   variables `HARNESS_CANDIDATE`, `HARNESS_SCRIPT`, `HARNESS_MODE` and `HARNESS_OUT`, and `HARNESS_RANK_RUNS`
   for the ranking.

Accelerator: GPU T4 (one GPU is used). Internet: on, for the setup cells only.
""" % (MODEL_ID, MODEL_REVISION[:12], CODE_FOLDER)

PINS = """
# Pinned versions, checked on a Kaggle T4 (vLLM 0.35.0, torch 2.14.0+cu130).
VLLM_VERSION = "%s"
MODEL_ID = "%s"
MODEL_REVISION = "%s"
""" % (VLLM_VERSION, MODEL_ID, MODEL_REVISION)

INSTALL = """
import subprocess, sys

install = [sys.executable, "-m", "pip", "install", "-q", "vllm==%s" % VLLM_VERSION]
if subprocess.run(install + ["-c", "constraints.txt"]).returncode:
    # Another Python version, or a pinned file withdrawn from PyPI: vLLM itself stays pinned.
    print("The pinned packages could not be installed; installing vLLM %s without the constraints." % VLLM_VERSION)
    subprocess.run(install, check=True)
import vllm, torch
print("vllm", vllm.__version__, "| torch", torch.__version__, "| CUDA", torch.version.cuda)
print("GPU:", torch.cuda.get_device_name(0) if torch.cuda.is_available() else "none")

# Every package vLLM pulls in, with the version in use, for the record.
import importlib.metadata as md, re


def closure(name, seen):
    key = re.sub(r"[-_.]+", "-", name).lower()
    if key in seen:
        return seen
    try:
        seen[key] = md.version(name)
    except md.PackageNotFoundError:
        return seen
    for dep in md.requires(name) or []:
        if "extra ==" not in dep:
            closure(re.match(r"[A-Za-z0-9._-]+", dep).group(0), seen)
    return seen


print("PACKAGES", " ".join("%s==%s" % kv for kv in sorted(closure("vllm", {}).items())))
"""

KIT_MD = """
## Find the starter kit

A folder is the kit folder when it contains both `harness/__init__.py` and `candidates/`. The cell looks in
`STARTER_KIT_DIR`, then the current folder and its parents, then up to five levels below `/kaggle/input`
(a Kaggle dataset), then `/content/starter-kit` (Colab). The kit goes on `sys.path` so `import harness` works.
"""

KIT = """
import os


def is_kit(folder):
    return os.path.isfile(os.path.join(folder, "harness", "__init__.py")) and os.path.isdir(
        os.path.join(folder, "candidates"))


def kit_places():
    if os.environ.get("STARTER_KIT_DIR"):
        yield os.environ["STARTER_KIT_DIR"]
    folder = os.getcwd()
    while True:
        yield folder
        parent = os.path.dirname(folder)
        if parent == folder:
            break
        folder = parent
    top = "/kaggle/input"
    for folder, subfolders, _files in os.walk(top):
        subfolders.sort()
        depth = folder[len(top):].count(os.sep)
        if depth >= 5:
            del subfolders[:]
        if depth >= 1:
            yield folder
    yield "/content/starter-kit"


KIT_DIR = next((os.path.abspath(p) for p in kit_places() if is_kit(p)), None)
if KIT_DIR is None:
    raise RuntimeError("The starter kit folder was not found. Attach it as a dataset, or set STARTER_KIT_DIR "
                       "to the folder that contains harness/ and candidates/.")
sys.path.insert(0, KIT_DIR)
os.environ["STARTER_KIT_DIR"] = KIT_DIR
print("Starter kit folder:", KIT_DIR)
"""

CODE_MD = """
## The system

The next cells write the `interviewer` package, file by file, to `./%s/`. Plain code does most of the work
(resume parsing, git history checks, retrieval, question selection, notes, report and ranking); the model is
used for summaries, claim checks, relevance, drafting questions and judging answers, and it never writes a
citation: it picks evidence by id, and every quote is checked against its source.

| File | Role |
| --- | --- |
| `services/candidate.py` | Splits the resume into personal info and projects, verbatim. |
| `services/judgement.py` | Matches projects to repositories; git history checks; claim checks. |
| `services/projsummary.py`, `services/relevance.py` | Project summaries; fit to each job requirement. |
| `services/brief.py`, `services/questions.py` | The brief and the pool of prepared questions. |
| `services/interview.py`, `services/followup.py` | Picking the next question; judging each answer. |
| `services/notes.py`, `services/report.py`, `services/ranking.py` | Live notes, the report, the ranking (rules only). |
| `heuristics.py` | Every threshold, with what it measures and where it comes from. |
| `evidence.py`, `retrieval.py`, `gitrepo.py`, `llm.py`, `prompts.py` | Evidence checks, BM25 retrieval, git, the model, prompts. |
| `__init__.py` | The `Copilot` class: the seven harness methods. |
""" % CODE_FOLDER

MKDIR = """
CODE_DIR = os.path.abspath("%s")
os.makedirs(os.path.join(CODE_DIR, "interviewer", "services"), exist_ok=True)
""" % CODE_FOLDER

MODEL_MD = """
## Load the model

Downloaded at the pinned revision and loaded once. After this cell nothing uses the network.
"""

MODEL = """
from huggingface_hub import snapshot_download
import time

sys.path.insert(0, CODE_DIR)
MODEL_DIR = snapshot_download(MODEL_ID, revision=MODEL_REVISION)
print("Model:", MODEL_ID, "| revision:", os.path.basename(MODEL_DIR))

from interviewer import llm
t = time.time()
llm.set_default_backend(llm.VLLMBackend(MODEL_DIR))
print("Model loaded in %.1fs" % (time.time() - t))
llm.log_resources("after model load")
os.environ["HF_HUB_OFFLINE"] = "1"
"""

RUN_MD = """
## Run

Without `HARNESS_SCRIPT` the harness would ask at the keyboard, so the kit's demo script is used unless a
script is supplied from outside. The last cell is the one the evaluation runs.
"""

HARNESS = """
from harness import run
from interviewer import Copilot

for demo in (os.path.join(KIT_DIR, "examples", "scripts", "demo_script.json"),
             os.path.join(KIT_DIR, "scripts", "demo_script.json")):
    if os.path.isfile(demo):
        os.environ.setdefault("HARNESS_SCRIPT", demo)
        break
print("Interview script:", os.environ.get("HARNESS_SCRIPT") or "none, the interview is interactive")
"""

LAST = "run(Copilot())"


def build():
    cells = [md(INTRO), code(PINS), code("%%writefile constraints.txt\n" + read(CONSTRAINTS)), code(INSTALL), md(KIT_MD), code(KIT), md(CODE_MD), code(MKDIR)]
    for path in package_files():
        body = read(path).rstrip("\n")
        if not body.strip():
            # IPython refuses %%writefile with an empty body, and the error stops "Run all"
            raise SystemExit("%s is empty: give it a docstring so its %%%%writefile cell has a body" % path)
        cells.append(code("%%%%writefile %s/%s\n%s" % (CODE_FOLDER, path, body)))
    cells += [md(MODEL_MD), code(MODEL), md(RUN_MD), code(HARNESS), code(LAST)]
    return {"cells": cells,
            "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                         "language_info": {"name": "python"},
                         "kaggle": {"accelerator": "gpu", "isInternetEnabled": True}},
            "nbformat": 4, "nbformat_minor": 4}


def render():
    return json.dumps(build(), indent=1, ensure_ascii=False) + "\n"


def embedded(nb):
    """{package path: source} written by the notebook's %%writefile cells."""
    out = {}
    for c in nb["cells"]:
        src = "".join(c["source"])
        if c["cell_type"] == "code" and src.startswith("%%%%writefile %s/" % CODE_FOLDER):
            head, _, body = src.partition("\n")
            out[head.split(" ", 1)[1][len(CODE_FOLDER) + 1:]] = body + "\n"
    return out


def main(argv):
    text = render()
    if "--check" in argv:
        with open(OUT, encoding="utf-8") as f:
            ok = f.read() == text
        print("notebook is up to date" if ok else "notebook is out of date: run python tools/build_notebook.py")
        return 0 if ok else 1
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print("wrote %s (%d files embedded)" % (os.path.relpath(OUT, ROOT), len(package_files())))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
