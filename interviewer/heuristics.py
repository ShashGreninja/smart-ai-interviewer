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
    "ai_only_min_turns": {
        "value": 5,
        "measures": "Turns asked before an AI-only interview may end early",
        "source": "Design choice: four areas at one question each plus one deeper question is the least that "
                  "gives every area a judged answer; the interview ends early only after this and only when "
                  "every area has an answer judged at level 1 or higher, or two answers that did not reach it.",
    },
    "deeper_follow_ups": {
        "value": 1,
        "measures": "Follow-up questions asked on one point after a vague or partial answer",
        "source": "Design choice: one follow-up separates a nervous or terse author from someone who cannot "
                  "answer; more than one would spend the 10-question budget on a single point.",
    },
    "specific_terms_min": {
        "value": 1,
        "measures": "Terms from the cited code (names, identifiers, file names) that an answer uses and the question did "
                    "not already contain",
        "source": "Design choice: an answer credited with a level must say something specific to this code. Generic "
                  "answers that only echo the question are not credited, whatever the model says; this guards "
                  "against fluent but empty answers.",
    },
    "job_fit_level_cap": {
        "value": "relevance score + 1",
        "measures": "Highest job-fit level an answer can earn for a requirement, from how well the project shows it "
                    "(relevance score 0-3)",
        "source": "Design choice: talk alone cannot prove a requirement the project does not show. An answer about a "
                  "requirement the project covers not at all (score 0) earns at most level 1; one it covers in depth "
                  "(score 3) can earn level 4.",
    },
    "fallback_code_names": {
        "value": 3,
        "measures": "Names from the cited code (functions, files, variables) an answer must use to count as level 1 "
                    "when no model judgement is available",
        "source": "Design choice: naming three real parts of the code is hard to do without having seen it; this "
                  "rule is only used when the model fails, and it never gives more than level 1.",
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
