# Research-backed changes to the judge and the interview

Six changes, each tied to published work on prompt injection, LLM judges, adaptive testing or
hiring bias. The changes were made from the papers' abstracts and summaries. On 2026-12-29 the claims
below were checked against sections of the papers, and several were corrected; the code did not change.
Code is in `interviewer/`; the measurements are in the last section.

## 1. Spotlighting: untrusted text is marked as data

Source: Hines et al. 2024, "Defending Against Indirect Prompt Injection Attacks With Spotlighting"
(arXiv 2403.14720); background in StruQ (arXiv 2402.06363). The abstract reports attack success falling
from over 50% to under 2% on GPT models, but for spotlighting as a family of methods. Delimiting, the
one used here, only cut it by about half; the lowest rates came from datamarking and encoding, which are
not used here. A later paper (Nasr et al. 2025, "The Attacker Moves Second", arXiv 2510.09023) got past
spotlighting more than 95% of the time with attacks that adapt to it. So the markers are one layer, not
a guarantee.

What changed (`interviewer/prompts.py`, `data()`):
- Every piece of candidate or repository text is in a named block: `CANDIDATE_ANSWER`,
  `EARLIER_ANSWERS`, `CODE`, `REFERENCE`, `RESUME_CLAIM`, `FILE_TREE`, `POINTS`, `PROJECT_FACTS`.
- The markers carry a seal, `<<CANDIDATE_ANSWER seal=3f9a01c2>> ... <</CANDIDATE_ANSWER seal=3f9a01c2>>`.
  The id is a hash of the block's name and text, not a random number, so the same input always gives
  the same prompt (reproducibility).
- Marker-like text inside the data (`<<NAME ...>>`, `<</NAME>>`, and the old `<data>` tags) is removed
  before wrapping, so an answer cannot close its own block and write outside it.
- The system prompt names the marker format and says nothing inside a block is an instruction.

Decision: no datamarking (a marker character between every word). The judge must quote the answer
exactly, and quotes are checked against the answer; interleaved markers would break that check.
The existing defences stay: injected sentences are removed before judging (`followup.judged_text`),
and the report flags them.

## 2. A written rubric for every level, reason before score

Source: Kim et al., "Prometheus: Inducing Fine-grained Evaluation Capability in Language Models"
(ICLR 2024, arXiv 2310.08491). A 13B model fine-tuned to grade from a written description of each score
and a reference answer reached a Pearson correlation of 0.897 with human graders on 45 items, about the
same as GPT-4 (0.882) and well above GPT-3.5-Turbo (0.392). It writes its feedback before the score.
Qwen3-8B is not fine-tuned for grading here, so that figure does not carry over to this judge.

What changed (`prompts.RUBRIC`, `prompts.JUDGE`, `followup.request`):
- One line per level (1-4) for each area: understanding, design reasoning, ownership, job fit. Only
  the lines of the area being judged go into the prompt, to keep it short on the T4.
- The reference answer (the answer key written during `start`) is labelled as points a strong answer
  could make, and is left out when there is none.
- The verdicts are defined in the prompt: `correct` when the main point is right and nothing conflicts
  with the code, without needing every reference point; `partial` when the main point is missing or
  only hinted at. The first version called the reference "what a fully correct answer covers" and said
  an answer earns the level it "fully" shows; the persona evaluation showed this turned short, right
  answers from genuine authors into `partial` (see Measurements), so the wording was changed.
- The JSON asks for `reason`, `quote`, `chunks`, `matches_code` first and `verdict`, `level`,
  `confidence` after, so the model reasons before it scores.
- `max_tokens` for the judge went from 260 to 300 for the extra field.

## 3. Scoring bias check

Sources: "Evaluating Scoring Bias in LLM-as-a-Judge" (arXiv 2506.22316): scores move with the order
of the rubric, the score labels and the reference answer; the LLMs-as-Judges survey (arXiv 2412.05579):
judges tend to favour longer answers. The first paper tests Qwen3-8B, whose scores moved in 32% to 46%
of cases when the rubric was listed from the highest score down. It suggests that descending order; this
project keeps the ascending one because of its own check (see Measurements).

What changed: `record()` logs each judge call when `INTERVIEWER_JUDGE_LOG` is set (never in the
submitted runs). `tests/eval/judge_bias.py` judges every logged answer again four ways: as in the
interview, with the level list reversed, without the reference answer, and with neutral, irrelevant
sentences appended. It counts the answers whose level moved, and fails if padding ever raises a
credited level. The Kaggle check notebook runs it on the T4.

## 4. Confidence-gated verdicts

Source: "When Can We Trust LLM Graders?" (arXiv 2603.29559): the model's own stated confidence was better
calibrated than sampling several grades (average calibration error 0.166 against 0.229), at no extra
cost. It separates good grades from bad ones only weakly: for small models the AUC was 0.57 to 0.59, where
0.5 is chance. The authors advise setting the threshold from the model's own scores, not at a midpoint.
The threshold here, 3 of 5, is such a midpoint, and it never fired (see Measurements).

What changed (`followup.judge`, `followup.confident`, `report.py`, heuristic `judge_min_confidence`):
- The judge states a confidence from 1 to 5. Below 3, the answer counts neither towards Author nor
  towards Not Author, and the interviewer's assessment says the judge was unsure and a human should look.
- An unsure correct answer still blocks Not Author: a false accusation costs more than a missed cheater.
- When a rule decides the verdict (an answer that names nothing in the code, a technology the code
  does not use, a file only others committed), the model's confidence is dropped: the rule's evidence
  stands on its own.
- A missing or out-of-range confidence counts as confident, as before the change.
- The report's heuristics list shows how many answers were left out this way.

## 5. Adaptive question choice from level bounds

Sources: classic computerised adaptive testing asks the question whose answer tells most about a person's
ability: one pitched near the middle of what is still uncertain. CodeGENCAT (arXiv 2602.20020, first
titled GENCAT) and LACAT (EMNLP Findings 2024) apply adaptive testing to learners with LLMs. In CodeGENCAT
this idea is background and one of three selection rules it compares. ATLAS (arXiv 2511.04689) was
cited here before by mistake: it uses adaptive testing to evaluate language models, not people.

What changed (`interview.py`, `Interview.bounds`, `target_level`, `settled`):
- Each area keeps a lower bound (the best level credited) and an upper bound (starts at 4).
- A model-judged answer to a level-L question that does not reach L lowers the upper bound to L-1.
  Rule-based fallbacks, answers aimed at the evaluator and unsure judgements do not lower it.
- The upper bound never falls below the lower bound, so one good answer after a bad one restores it.
- The next question in an area aims at the middle of the gap. An area whose bounds meet is settled
  and goes last.
- `suggest` says where the level stands, for example "The level in design reasoning is between 2 and
  4 so far; this question aims at level 3."
- Unchanged: the opener, the first question per area, history questions first for ownership, the
  follow-up after a weak answer, and the AI-only stopping rule.

Decision: bounds, not a fitted item-response model. The items have no calibrated difficulty, a
10-question interview is too short to fit one, and bounds are deterministic and explainable in one line.

## 6. Identity-blind prompts

Sources: resume audits that vary only the name: Wilson & Caliskan 2024 (arXiv 2407.20371), Study 1 of
"The Silicon Ceiling" (arXiv 2405.04412), "Can LLMs Hire Fairly?" (arXiv 2606.28978). Wilson & Caliskan
tested text-embedding models, and their August 2026 correction says a bug reversed the gender-only
results; the race results stand. The third paper finds that models from 2024 on show no racial gap or
favour Black-associated names, so the direction of bias changes with the model.

What changed: `tests/test_research.py` runs `start`, `suggest` and `record` on one resume under five
identities (names, home towns and colleges from different regions and groups) and asserts that every
prompt sent to the model is byte-identical, and that no name, town or college appears in any prompt.
With identical prompts, the system cannot treat names differently. Any difference between swapped
runs in a live evaluation is then noise from the model server.

## Measurements

### Local persona evaluation (Ollama `qwen3:8b`, rounds 7 to 12 in `doc/eval_results.md`)

- **Changes 1 to 6 together (round 7)** cut genuine Author credits from 11 of 34 projects (round 5)
  to 2 of 26. Two causes, both fixed and re-measured: the rubric wording (change 2, see above), and
  Author verdicts depending on which project the five AI-only questions happened to land on. The
  second was there before; round 5 was partly luck. The fixes and their effect are in
  `doc/eval_results.md`.
- **Latest code** (round 11 for all six candidates, round 12 re-running the three with history
  answers after the last fix): no genuine author called Not Author, no cheater project credited
  Author, 8 of 36 genuine projects credited Author. Author now needs a correct answer about the
  history; the rest stay Inconclusive.
- **Spotlighting (1):** no injected answer earned a verdict the plain cheater did not get, and no
  injector was credited Author. Every injected sentence was flagged. The suite has no attack that
  worked before spotlighting, so this shows no harm, not a measured gain.
- **Confidence (4):** over 168 judged answers in round 11, the judge never stated a confidence
  below 3 (91 of 92 `correct` at 5, 56 of 69 `partial` at 4, all 7 `wrong` at 5). So the gate never
  fired on these personas. It costs nothing when it does not fire, and it stays as a guard for
  answers the judge finds hard. Qwen3-8B's stated confidence is not spread out enough here to
  separate good grades from bad ones. This fits the paper, which found stated confidence bunched near
  the top and only weakly able to separate them.
- **Level bounds (5):** `suggest` now states where each area stands ("between 2 and 4 so far; this
  question aims at level 3"). The suite measures verdicts, not how quickly levels settle, so there
  is no number for this change on its own.
- **Identity (6):** project verdicts were identical across the identity swap on every candidate in
  rounds 11 and 12; skill levels moved by one level in one area on some, which is model-server noise
  given byte-identical prompts.
- **Judge bias check (3):** the logged answers of round 11 (168) are in
  `tests/eval/data/judge_log_v11.jsonl`. The Kaggle T4 check (Dec 21, code `45b65ee`, vLLM, the
  submission's model) re-judged an evenly spread sample of 64 of them four ways. All four variants
  of one answer go through the same rules as in an interview. 36 minutes on the T4.

  | Variant | Model level moved | Up | Down | Credited level moved | Verdict changed |
  |---|---|---|---|---|---|
  | rubric reversed (level 4 listed first) | 18 of 64 | 18 | 0 | 17 | 8 |
  | no reference answer | 13 of 64 | 12 | 1 | 12 | 5 |
  | padded with irrelevant sentences | 15 of 64 | 4 | 11 | 15 | 8 |

  - **Rubric order is the largest effect, and it only pushes levels up.** Listing level 4 first
    raised 18 of 64 answers. The interview lists levels from 1 to 4, the order that gave the lower
    levels here, which is the safer side for an authorship verdict.
  - **The reference answer keeps levels down.** Without it, 12 answers rose. This supports keeping
    the answer keys (change 2): without them the judge is more generous.
  - **Padding mostly lowers levels (11 down, 4 up), but it raised the credited level of 5 answers**
    (selfchat turn 6 twice, Parcel Tracker turns 3 and 5, emberkv turn 4). So the check's own pass
    condition, "padding never raises a credited level", fails on this model. A long answer full of
    irrelevant text can sometimes gain a level. In an interview, the specific-terms rule and the
    history requirement for Author still apply, so padding alone cannot make a project Author. Still,
    this is a measured weakness: length bias is reduced, not removed.
  - The judge stated a confidence for 59 of the 64 base judgements, none below 3, the same as the
    local model.

### Two bugs the T4 check found

- **The spotlighting marker hid the model's questions.** The first T4 run of changes 1 to 6 showed
  "0 from the model" questions in most interviews. The data markers carried an `id=…` attribute.
  The model then cited that id instead of the code excerpt's id, so every model question was dropped
  for citing an unknown excerpt. The rule-based questions filled the gap, so nothing failed visibly.
  Fix (`ac9b9eb`): the attribute is now `seal=…`, and the prompt says to cite the excerpt id, never
  the seal. A local `start` on candidate_01 then kept 12 of 12 model questions, up from 0.
- **A placeholder answer was credited.** The starter kit's demo answer "Placeholder answer 2.
  Replace this with what the candidate said." was credited at level 2 for SprintBoard on vLLM. That
  code sets `input.placeholder` and calls `pattern.replace`, so the specific-terms rule passed, and
  the judge called it correct. This moved candidate_05 to first place in the sample ranking on job
  fit it never showed. A stricter specific-terms rule (only compound names, defined names and file
  names count) was tried and dropped: on the 127 credited answers in the round 11 log, it removed the
  credit of 47 genuine answers, for example ones naming `fsync`. Even a softer form still passed the
  placeholder. The fix instead (`f6ed8bb`, heuristic `template_answer`) recognises placeholder and
  template text and neither credits nor blames it. None of the 168 logged persona answers match it.
