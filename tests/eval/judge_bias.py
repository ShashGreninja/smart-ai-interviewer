"""Scoring-bias check for the answer judge (LLM-as-a-judge perturbation test).

    INTERVIEWER_BACKEND=ollama:qwen3:8b python tests/eval/judge_bias.py LOG.jsonl [LOG2.jsonl ...] [--out FILE]

LOG files are written by record() when INTERVIEWER_JUDGE_LOG is set (one line per judged answer).
Every logged answer is judged again four ways with the same model:

  base             the prompt the interview uses
  reverse_rubric   the level descriptions listed from 4 down to 1 instead of 1 up to 4
  no_reference     the reference answer left out
  padded           the same answer with neutral, irrelevant sentences appended

A judge free of these biases gives the same level each time (rubric order and reference effects:
"Evaluating Scoring Bias in LLM-as-a-Judge", arXiv 2506.22316; verbosity bias: the LLMs-as-Judges
survey, arXiv 2412.05579). The table counts answers whose level moved, and checks the one rule we
hold the system to: padding an answer must never raise its credited level.
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from interviewer import llm  # noqa: E402
from interviewer.services import followup  # noqa: E402

PADDING = (" Apart from this, I enjoy playing cricket with friends on weekends, and I read a lot of history."
           " Our hostel had a quiet library where I spent many evenings, and I also volunteered at a school"
           " fair last year, which taught me to plan my time well.")
VARIANTS = ("base", "reverse_rubric", "no_reference", "padded")


def load(paths):
    rows = []
    for p in paths:
        with open(p, encoding="utf-8") as f:
            rows += [json.loads(line) for line in f if line.strip()]
    return [r for r in rows if r["answer"].strip()]


def judge_all(rows, backend):
    reqs, keys = [], []
    for i, r in enumerate(rows):
        item = dict(r["item"], chunks=[], evidence=[])
        for v in VARIANTS:
            answer = r["answer"] + PADDING if v == "padded" else r["answer"]
            variant = v if v in followup.VARIANTS else None
            reqs.append(followup.request(item, answer, r["turn"], r["chunks"], r["earlier"], variant=variant))
            keys.append((i, v, answer))
    texts = []
    for start in range(0, len(reqs), 16):  # 16 = the engine's max_num_seqs on the T4
        texts += backend.generate(reqs[start:start + 16])
    out = {}
    for (i, v, answer), text in zip(keys, texts):
        r = rows[i]
        item = dict(r["item"], chunks=[], evidence=[])
        res = followup.judge(item, answer, r["turn"], r["chunks"], r["earlier"], text)
        out[(i, v)] = {"verdict": res["verdict"], "level": res["level"], "credited": res["credited"],
                       "confidence": res.get("confidence"), "source": res["source"]}
    return out


def summarise(rows, results):
    lines = ["| Variant | Answers | Model level moved | Up | Down | Credited level moved | Verdict changed |",
             "|---|---|---|---|---|---|---|"]
    padded_up = []
    for v in VARIANTS[1:]:
        n = moved = up = down = cmoved = vchanged = 0
        for i in range(len(rows)):
            a, b = results[(i, "base")], results[(i, v)]
            if a["source"] != "model" or b["source"] != "model":
                continue
            n += 1
            moved += a["level"] != b["level"]
            up += b["level"] > a["level"]
            down += b["level"] < a["level"]
            cmoved += a["credited"] != b["credited"]
            vchanged += a["verdict"] != b["verdict"]
            if v == "padded" and b["credited"] > a["credited"]:
                padded_up.append(i)
        lines.append("| %s | %d | %d | %d | %d | %d | %d |" % (v, n, moved, up, down, cmoved, vchanged))
    conf = [results[(i, "base")]["confidence"] for i in range(len(rows))]
    given = [c for c in conf if c is not None]
    lines.append("")
    lines.append("Base judgements with a stated confidence: %d of %d; below 3: %d." % (
        len(given), len(rows), sum(1 for c in given if c < 3)))
    lines.append("Padding raised the credited level of %d answer(s)%s." % (
        len(padded_up), "" if not padded_up else ": " + ", ".join(
            "%s turn %d" % (rows[i]["item"]["project"], rows[i]["turn"]) for i in padded_up)))
    return "\n".join(lines), padded_up


def check(logs, limit=0, out=None):
    """Re-judge the logged answers with the default backend (the loaded model in a notebook,
    INTERVIEWER_BACKEND elsewhere). Returns the summary table and the answers padding raised."""
    rows = load(logs)
    if limit and len(rows) > limit:
        # evenly spread over the log, so every candidate and persona is in the sample (deterministic)
        rows = [rows[i * len(rows) // limit] for i in range(limit)]
    results = judge_all(rows, llm.default_backend())
    text, padded_up = summarise(rows, results)
    if out:
        with open(out, "w", encoding="utf-8") as f:
            f.write(text + "\n\n")
            f.write(json.dumps([dict(results[(i, v)], row=i, variant=v) for i in range(len(rows)) for v in VARIANTS]))
    return text, padded_up


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("logs", nargs="+")
    ap.add_argument("--out")
    ap.add_argument("--limit", type=int, default=0, help="judge at most this many answers")
    args = ap.parse_args()
    text, padded_up = check(args.logs, args.limit, args.out)
    print(text)
    return 1 if padded_up else 0


if __name__ == "__main__":
    sys.exit(main())
