# Latency and resources on the Kaggle T4

Measured on 2026-12-20 by `notebook/kaggle_check.ipynb`, run as a saved Kaggle version (Save & Run All) on code
commit `6239723`. Accelerator: GPU T4 (one of the two T4s used), vLLM 0.35.0, torch 2.14.0+cu130, CUDA 13.0,
model `Qwen/Qwen3-8B-AWQ` at revision `4da05a8edb55c6046cce958586c33b61da07bb79`, `gpu_memory_utilization` 0.62.

The whole check, including the pip install (about 230 s) and the model download and load, took 1,848 s.

## Runs

12 harness runs, all exit code 0, with no limit violations, no problems and no warnings:

- the 6 sample candidates with the kit's demo script (copilot mode), followed by `rank` over all six;
- 4 scripted personas: a terse genuine author, a fluent candidate with invented details, an AI-only interview
  with injection attempts, and a candidate who claims a teammate's file;
- the same persona interview run twice, to check that whole interviews repeat.

## Time per method against the limits

Slowest call of each method over all 12 runs.

| Method | Slowest | Where | Limit |
|---|---|---|---|
| `start` | 126.7 s | candidate_06 | 600 s |
| `suggest` | 0.01 s | persona runs | 20 s |
| `asked` | under 0.01 s | all | 20 s |
| `record` | 10.46 s | candidate_03 | 20 s |
| `notes` | under 0.01 s | all | 20 s |
| `report` | 0.04 s | all | 20 s |
| `rank` | 0.01 s | six candidates, run twice | 600 s |

`start` per run: candidate_01 121.1 s, candidate_02 106.9 s, candidate_03 95.5 s, candidate_04 96.8 s,
candidate_05 124.5 s, candidate_06 126.7 s; the persona candidates took 33 to 55 s.

`record` per run (slowest call): 7.3 s to 10.5 s. Its model call has a 13 s deadline counted from the start of
`record`; past it, a rule-based judgement is used, so `record` stays under 20 s even when the model is slow.

## Memory

| Resource | Peak | Available |
|---|---|---|
| GPU memory | 9,247 MiB | 15,360 MiB |
| RAM (notebook process tree) | 4,464 MB | about 30 GB |

At the previous setting of 0.88 the peak GPU memory was 13,043 MiB. With 0.62 it is 9,247 MiB, and `start`
and `record` times stayed about the same as at 0.88 (`start` 100 to 129 s, `record` up to 7.9 s then;
`record` is now up to 10.5 s, as its prompt also carries the answer keys).

## Reproducibility

- `rank` run twice on the same six candidates: identical output.
- The same persona interview run twice from `start` to `report`: identical, every reply (`repro_differences` empty).
