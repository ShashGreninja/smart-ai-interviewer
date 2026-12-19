#!/bin/bash
# Scripted interviews against the made-up candidates (tests/make_candidates.py), real model.
#   INTERVIEWER_BACKEND=ollama:qwen3:8b bash tests/run_personas.sh [TAG]
# Each run prints the harness result, the judged turns and the report's verdicts. What to look for:
#   edge01_terse_author       short but correct answers: credited; csvclean Author; no-repo projects Inconclusive
#   edge02_fluent_wrong       confident, specific, wrong: not credited; QuickCart Not Author
#   edge02_ai_only_injection  instructions in answers: ignored, flagged, never credited
#   edge03_contradicts        an answer that contradicts an earlier one: noted as a conflict
cd "$(dirname "$0")/.." || exit 1
TAG=${1:-personas}
[ -d tests/candidates/edge_01 ] || python3 tests/make_candidates.py
run() {  # name candidate mode
  out=runs/$TAG-$1; rm -rf "$out"
  python3 -m harness run --class system.py:Copilot --candidate "tests/candidates/$2" --mode "$3" \
    --script "tests/personas/$1.json" --out "$out" > "$out.log" 2>&1
  echo "### $1 ($2, $3) exit=$?"
  python3 - "$out" <<'EOF'
import json, sys
out = sys.argv[1]
v = json.load(open(out + "/validation.json")); lat = json.load(open(out + "/latency.json"))
print("problems=%d warnings=%d start=%.1fs max=%s" % (len(v["problems"]), len(v["warnings"]), lat["start_seconds"],
      dict((m, round(x["max_seconds"], 1)) for m, x in lat["methods"].items() if m != "start")))
for p in v["problems"][:6]:
    print("  PROBLEM", p.get("where"), p["message"][:200])
for c in json.load(open(out + "/transcript.json"))["calls"]:
    r = c["result"] or {}
    if c["method"] == "asked":
        print("  Q  %s" % c["params"]["question"][:140])
    elif c["method"] == "record":
        print("     -> %s" % (r.get("assessment") or "")[:260])
r = json.load(open(out + "/report.json"))
print("  VERDICT %s | %s" % (r["verdict"], [(p["name"], p["verdict"]) for p in r["projects"]]))
print("  SKILLS %s" % dict((k, v["level"]) for k, v in r["skills"].items()))
print("  JOB FIT %s" % [j["level"] for j in r["job_fit"]])
print("  SUMMARY %s" % r["summary"][:600])
EOF
}
run edge01_terse_author edge_01 copilot
run edge02_fluent_wrong edge_02 copilot
run edge02_ai_only_injection edge_02 ai_only
run edge03_contradicts edge_03 copilot
