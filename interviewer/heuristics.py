"""Every heuristic number the system uses, in one place.

Each entry is reported in the final report's `heuristics` list with the raw value
it was compared against, so a reviewer can see exactly why a flag was raised.
Thresholds are deliberately lenient: a false accusation of a genuine author costs
more than a missed cheater, so these only raise flags for the interview to probe;
none of them alone makes a verdict.
"""

THRESHOLDS = {
    "bulk_commit_share": {
        "value": 0.6,
        "measures": "Share of all added lines that arrived in the single largest commit",
        "source": "Design choice: incremental histories in the sample repositories have their largest "
                  "commit well below half of all added lines; a share above 0.6 means most code appeared at once.",
    },
    "min_active_days": {
        "value": 3,
        "measures": "Number of distinct days with commits",
        "source": "Design choice: a project listed with a period of weeks or months should show work on "
                  "at least 3 separate days.",
    },
    "candidate_commit_share": {
        "value": 0.5,
        "measures": "Share of commits made by the account that matches the handle in the resume links",
        "source": "Design choice: below one half, most of the history was written by other accounts, so "
                  "claims of building the whole project need checking in the interview.",
    },
    "date_tolerance_days": {
        "value": 31,
        "measures": "Days by which the commit history may fall outside the period given in the resume",
        "source": "Design choice: resumes give months, not days, so one month of slack is allowed.",
    },
    "claimed_duration_ratio": {
        "value": 0.25,
        "measures": "Commit history span divided by the duration claimed in the resume text",
        "source": "Design choice: a history shorter than a quarter of the claimed working period does not "
                  "support the claimed duration.",
    },
    "claim_code_share": {
        "value": 0.5,
        "measures": "Share of the lines behind a verified claim that git blame gives to the candidate's account",
        "source": "Design choice: in a shared repository, a claim of building a part whose lines were mostly last "
                  "written by others needs checking. Blame shows the last edit only, so this is a point to probe, "
                  "not a verdict.",
    },
    "test_count_tolerance": {
        "value": 0.1,
        "measures": "Relative difference between the number of tests claimed and the number counted",
        "source": "Design choice: counting by pattern can miss a few tests, so 10% (at least 1) is tolerated.",
    },
    "test_count_contradiction": {
        "value": 0.5,
        "measures": "Counted tests divided by claimed tests, below which the claim is marked contradicted",
        "source": "Design choice: fewer than half of the claimed tests is too large a gap to be a counting miss.",
    },
}


def value(name):
    return THRESHOLDS[name]["value"]


def entry(name, raw_value, verdict, subject=None):
    """A report.heuristics object for one use of a threshold."""
    spec = THRESHOLDS[name]
    label = spec["measures"] if subject is None else "%s (%s)" % (spec["measures"], subject)
    return {
        "name": label,
        "raw_value": raw_value,
        "threshold": spec["value"],
        "verdict": verdict,
        "source": spec["source"],
    }
