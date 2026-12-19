# AI interviewer

A copilot for technical interviews: it checks a candidate's resume projects against their repositories, suggests questions, judges answers against the code, and writes a report and a ranking. It runs on one T4 GPU with a local model (Qwen3-8B, AWQ) on vLLM.

This file only says how to run and test the system.

## Layout

| Path | What it is |
| --- | --- |
| `notebook/interviewer.ipynb` | The submission notebook. Setup cells install the pinned packages and load the model; the last cell is `run(Copilot())`. |
| `interviewer/` | The system. `__init__.py` holds the seven harness methods; `services/` holds one module per step. |
| `interviewer/heuristics.py` | Every threshold the system uses, with what it measures and where it comes from. |
| `system.py` | Entry point for the harness's class mode: `--class system.py:Copilot`. |
| `harness/`, `candidates/`, `schemas/`, `ranking/`, `scripts/` | From the starter kit, unchanged. |
| `tests/` | Unit tests, a generator for edge-case candidates, and scripted interviews (personas). |
| `notebook/kaggle_check.ipynb` | Development check on a Kaggle T4: timings, memory, personas, ranking and reproducibility. Not the submission. |

## Running on Kaggle

1. Attach this repository as a Kaggle dataset (or set `REPO_URL` and `REPO_COMMIT` in the first code cell).
2. Accelerator: GPU T4. Internet: on (the setup cells install vLLM and download the model).
3. Run all cells. The candidate, script, mode and output folder come from `HARNESS_CANDIDATE`, `HARNESS_SCRIPT`, `HARNESS_MODE` and `HARNESS_OUT`; `HARNESS_RANK_RUNS` makes the last cell rank instead.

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
