# Latency and resources on the Kaggle T4

Latest full measurement: 2026-12-21, by `notebook/kaggle_check.ipynb`, run as a saved Kaggle version (Save & Run
All) on code commit `45b65ee` (the research changes, see `doc/research_notes.md`). Accelerator: GPU T4 (one of
the two T4s used), vLLM 0.35.0, torch 2.14.0+cu130, CUDA 13.0, model `Qwen/Qwen3-8B-AWQ` at revision
`4da05a8edb55c6046cce958586c33b61da07bb79`, `gpu_memory_utilization` 0.62.

The whole check took 4,242 s. Of that, the pip install took about 270 s, the model download and load about
100 s, and the scoring-bias check (not part of an interview: 64 answers judged four ways) 2,157 s.

The placeholder fix that followed this run (`f6ed8bb`) adds no model call and only a regular expression on
the answer, so these times still apply to it.

## Persona round on the final code, 27 December

18 interviews (six candidates; author, nervous, cheater) in one saved Kaggle version on a T4, with every package at the
version in `notebook/constraints.txt`. No time-limit violations, no late model calls. What the interviews showed is in
`doc/eval_results.md`.

| What | Slowest or peak | Limit |
|---|---|---|
| `start` | 136 s (candidate_06) | 600 s |
| `record` | 13.9 s | 20 s |
| GPU memory | 9,339 MiB | 15,360 MiB |
| whole notebook, with install and model load | 5,350 s | |

`start` now makes one more model call for a project that gets a timeline question, in the same batch as the others.
`rank` and the reproducibility check were not repeated in this run.

## Submission notebook, 27 December

`notebook/interviewer.ipynb` as of commit `75d48d5` (Kaggle Version 5, Save & Run All, GPU T4, every package at the
version in `notebook/constraints.txt`). One run: candidate_01 with the kit's demo script, three placeholder answers.
Exit code 0, "No problems found in the replies". Times are read from the notebook log, so they are rounded and include
the harness's own work.

| What | Time or use | 22 December (Version 4, `5d1a174`) | Limit |
|---|---|---|---|
| `start` | about 135 s | about 125 s | 600 s |
| slowest `record` | about 12.4 s | about 12.2 s | 20 s |
| GPU memory | 9,267 MiB | 9,267 MiB | 15,360 MiB |
| whole notebook, with install and model load | 643 s | 632 s | |

This is one candidate, not the full check: the tables below, over all six candidates and the personas, are from
`45b65ee` and were not repeated on this code.

## Runs

12 harness runs, all exit code 0, with no limit violations, no problems and no warnings:

- the 6 sample candidates with the kit's demo script (copilot mode), followed by `rank` over all six, twice;
- 4 scripted personas: a terse genuine author, a fluent candidate with invented details, an AI-only interview
  with injection attempts, and a candidate who claims a teammate's file;
- the same persona interview run twice, to check that whole interviews repeat.

## Time per method against the limits

Slowest call of each method over all 12 runs.

| Method | Slowest | Where | Limit |
|---|---|---|---|
| `start` | 133.4 s | candidate_05 | 600 s |
| `suggest` | 0.01 s | persona runs | 20 s |
| `asked` | under 0.01 s | all | 20 s |
| `record` | 13.0 s | candidate_02 | 20 s |
| `notes` | under 0.01 s | all | 20 s |
| `report` | 0.04 s | all | 20 s |
| `rank` | 0.01 s | six candidates, run twice | 600 s |

`start` per run: candidate_01 130.1 s, candidate_02 115.5 s, candidate_03 105.4 s, candidate_04 105.7 s,
candidate_05 133.4 s, candidate_06 132.7 s; the persona candidates took 43 to 60 s.

`record` per run (slowest call): 9.3 s to 13.0 s. In this measurement its model call had a 13 s deadline counted from
the start of `record`; past it, a rule-based judgement is used, so `record` stays under 20 s even when the model is
slow. candidate_02's 13.0 s is that deadline: one answer there was judged by the rules. The deadline has since been
raised to 15 s (`RECORD_MODEL_UNTIL`), so that fewer answers fall back to the rules.

## Memory

| Resource | Peak | Available |
|---|---|---|
| GPU memory | 9,267 MiB | 15,360 MiB |
| RAM (notebook process tree) | 4,377 MB | about 30 GB |

## Reproducibility

- `rank` run twice on the same six candidates: identical output.
- The same persona interview run twice from `start` to `report`: identical, every reply (`repro_differences` empty).

## Earlier measurements

| Date | Code | `start` slowest | `record` slowest | GPU memory peak | Note |
|---|---|---|---|---|---|
| 2026-12-21 | `a7f1b42` | 132.3 s | 13.0 s | 9,267 MiB | research changes before the seal fix; stopped during the bias check |
| 2026-12-20 | `6239723` | 126.7 s | 10.46 s | 9,247 MiB | submission Version 2 code |
| before 2026-12-20 | MVP (Version 1) | 116.9 s | 7.9 s | 13,043 MiB | `gpu_memory_utilization` 0.88 |

`record` grew from 7.9 s to 13.0 s with the answer keys (Version 2) and then the rubric, confidence and
spotlighting changes, which make the judge prompt and output longer. It stays under the 20 s limit through the
deadline on its model call (13 s in these runs, 15 s now).
