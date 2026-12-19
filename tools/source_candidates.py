"""Find and verify public candidates for a job description (the bonus pipeline).

    python tools/source_candidates.py path/to/job_description.md [--max 8] [--json out.json]

Uses the public GitHub REST API. Set GITHUB_TOKEN in the environment for a higher rate limit;
without it the run stays inside the unauthenticated quota. Prints a markdown table.
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from interviewer.bonus.github import GitHub  # noqa: E402
from interviewer.bonus.verify import markdown, source  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("job_description")
    ap.add_argument("--max", type=int, default=None, help="candidates to verify (default 8)")
    ap.add_argument("--json", help="also write the full result here")
    args = ap.parse_args()
    with open(args.job_description, encoding="utf-8") as f:
        jd = f.read()
    gh = GitHub()
    result = source(jd, gh, args.max)
    print(markdown(result))
    print("\n(%d GitHub request(s); %s left this hour)" % (gh.calls, gh.remaining))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1)
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
