# AI interviewer

A copilot for technical interviews: it checks a candidate's resume projects against their repositories, suggests questions, judges answers against the code, and writes a report and a ranking. It runs on one T4 GPU with a local model (Qwen3-8B, AWQ) on vLLM.

This file says how to run and test the system, and credits what it is built on.

Kaggle notebook: https://www.kaggle.com/code/shaswatsuman/iicpc-ai-interviewer-submission

## Layout

| Path | What it is |
| --- | --- |
| `notebook/interviewer.ipynb` | The submission notebook, self-contained: it carries every file of `interviewer/` in its own cells. Built by `tools/build_notebook.py`; never edit its code cells by hand. |
| `tools/build_notebook.py` | Regenerates the notebook from the package (`--check` tells whether it is out of date). |
| `interviewer/` | The system. `__init__.py` holds the seven harness methods; `services/` holds one module per step. |
| `interviewer/bonus/` | The bonus: from a job description to verified public candidates. Its own notebook, `notebook/bonus_sourcing.ipynb`, is built by `tools/build_bonus_notebook.py`; the interview never imports it. |
| `interviewer/heuristics.py` | Every threshold the system uses, with what it measures and where it comes from. |
| `system.py` | Entry point for the harness's class mode: `--class system.py:Copilot`. |
| `harness/`, `candidates/`, `schemas/`, `ranking/`, `scripts/` | From the starter kit, unchanged. |
| `tests/` | Unit tests, a generator for edge-case candidates, and scripted interviews (personas). |
| `doc/` | Measurements and working notes: persona rounds, latency on the T4, papers behind single design choices, the bonus pipeline. |
| `notebook/kaggle_check.ipynb` | Development check on a Kaggle T4: timings, memory, personas, ranking and reproducibility. Not the submission. |

## Running on Kaggle

1. After changing anything in `interviewer/`, run `python tools/build_notebook.py`, then import `notebook/interviewer.ipynb` into Kaggle.
2. Attach the starter kit as a Kaggle dataset. Nothing else from this repository is needed.
3. Accelerator: GPU T4. Internet: on (the setup cells install vLLM and download the model).
4. Run all cells. The candidate, script, mode and output folder come from `HARNESS_CANDIDATE`, `HARNESS_SCRIPT`, `HARNESS_MODE` and `HARNESS_OUT`; `HARNESS_RANK_RUNS` makes the last cell rank instead.

## Running locally (Linux, macOS or WSL)

Without a GPU, choose a backend with `INTERVIEWER_BACKEND`:

- `stub`: no model. The rule-based parts run and every model step falls back to its rules. Fast, for format checks.
- `ollama:qwen3:8b`: the same model family through a local Ollama server.

```bash
INTERVIEWER_BACKEND=stub python3 -m harness run --class system.py:Copilot \
  --candidate candidates/candidate_01 --script scripts/demo_script.json --out runs/c01
```

Ranking: interview each candidate with `--job-description ranking/job_description.md`, then
`python3 -m harness rank --class system.py:Copilot --runs runs/<run 1> runs/<run 2> ... --out runs/ranking`.

## Tests

```bash
python3 -m unittest discover -s tests              # rules that must hold whatever the model says
python3 tests/make_candidates.py                    # edge-case candidates in tests/candidates/
INTERVIEWER_BACKEND=ollama:qwen3:8b bash tests/run_personas.sh   # scripted interviews against them
```

The edge-case candidates cover a project without a repository link, a link to a repository that was not provided, a project committed in one go with text aimed at an AI reviewer, a failing build, and a team repository with a failing test run. The persona scripts answer as a terse genuine author, a fluent candidate who is wrong, an AI-only interview with injected instructions, and a candidate who contradicts an earlier answer.

## Credits

| What | Used for | Licence |
| --- | --- | --- |
| [Qwen3-8B-AWQ](https://huggingface.co/Qwen/Qwen3-8B-AWQ) (Qwen team, Alibaba Cloud), revision `4da05a8edb55` | The only model the interviewer uses | Apache 2.0 |
| [vLLM](https://github.com/vllm-project/vllm) 0.35.0 | Runs the model on the T4; `notebook/constraints.txt` fixes the version of every package it needs | Apache 2.0 |
| [PyTorch](https://github.com/pytorch/pytorch), [Transformers](https://github.com/huggingface/transformers), [huggingface_hub](https://github.com/huggingface/huggingface_hub) | Installed with vLLM; the last one downloads the model | BSD 3-Clause, Apache 2.0, Apache 2.0 |
| [Ollama](https://github.com/ollama/ollama) | Development only: the same model family on a laptop | MIT |
| [GitHub REST API](https://docs.github.com/en/rest) | Bonus notebook only: public repositories | GitHub Terms of Service |
| IICPC starter kit (`harness/`, `candidates/`, `schemas/`, `ranking/`, `scripts/`) | The harness and the sample candidates, unchanged | Provided by the organisers |

Everything in `interviewer/` uses only the Python standard library and the `git` command, apart from vLLM. The papers
behind single design choices are listed in `doc/research_notes.md`.
