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
    "author_min_history_answers": {
        "value": 1,
        "measures": "Correct answers to questions about the project's history (code that was removed or a one-line "
                    "fix) needed for Author; a project whose history has no such moment cannot be Author",
        "source": "Calibrated on sample personas: a persona that saw only the final code was credited as Author on 6 of "
                  "22 projects because every question it got could be answered from the final code. In round 10, on "
                  "the two projects without a history question, that persona gave 3 correct answers about the final "
                  "code and the genuine author 2, so answers about the final code alone do not separate them. Missing "
                  "this answer leaves a project Inconclusive, never Not Author.",
    },
    "author_min_ownership_answers_if_doubts": {
        "value": 1,
        "measures": "Correct ownership answers (level 2 or more) needed for Author when the repository raised an "
                    "ownership doubt (bulk commit, short history, other authors, dates)",
        "source": "Calibrated on sample personas: a persona that saw only the final code was credited as Author on a "
                  "project that arrived in one commit, with only a partly correct answer about how it came together. "
                  "A doubt the repository raised should be answered before crediting authorship. Missing this answer "
                  "leaves a project Inconclusive, never Not Author.",
    },
    "timeline_changes": {
        "value": 5,
        "measures": "Changes the candidate is asked to put in order, each from a different day",
        "source": "Arithmetic: with five changes, 5 of the 120 possible orders pass (4.2%); with four, 4 of 24 would "
                  "(17%), too many lucky guesses. More than five is a lot to hold in mind in an interview.",
    },
    "timeline_max_swaps": {
        "value": 1,
        "measures": "Pairs of changes that may stand the wrong way round for an order to count as recalled",
        "source": "Design choice: authors mix up neighbouring changes, so one swap is allowed. At two, 14 of 120 orders "
                  "would pass (12%). A recalled order never decides a verdict: in a round on a Kaggle T4, a persona that "
                  "saw only the final code gave one of six orders exactly right (the authors gave 10 of 12).",
    },
    "min_must_haves_asked": {
        "value": 2,
        "measures": "Must-have requirements asked about before an AI-only interview ends early",
        "source": "Design choice: interviews that stopped after one job question left 25 of 72 job-fit levels empty in "
                  "persona round 14, and the ranking weighs job fit most.",
    },
    "history_fix_max_lines": {
        "value": 40,
        "measures": "Lines added plus deleted in a commit for its one-line changes to count as a fix worth asking about",
        "source": "Design choice: a one-line change inside a small commit is a deliberate fix the author remembers; "
                  "inside a large commit it is more likely incidental. In the sample repositories, fix commits touch "
                  "well under 40 lines.",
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
        "source": "Design choice: full credit needs something specific to this code; this guards against fluent but "
                  "empty answers. An answer the model is sure is correct but that names nothing from the code gets "
                  "part credit (level 2 at most) and a follow-up asking where in the code it happens. It counts "
                  "neither towards Author nor against the candidate: in persona rounds 13 and 14 the earlier rule "
                  "(no credit at all) hit 12 answers of genuine authors and none of a cheater.",
    },
    "template_answer": {
        "value": "placeholder / template text",
        "measures": "Answers that are placeholder or template text (\"Placeholder answer\", \"Replace this with ...\", "
                    "\"lorem ipsum\", \"your answer here\", a lone TODO or N/A)",
        "source": "Kaggle T4 check (Dec 21): the starter kit's demo answer \"Placeholder answer 2. Replace this with "
                  "what the candidate said.\" was credited at level 2 for SprintBoard, whose code uses "
                  "`input.placeholder` and `pattern.replace`, so it passed the specific-terms rule. Such text is "
                  "never credited, whatever the model says. Checked against 168 logged persona answers: none match.",
    },
    "dont_know_max_words": {
        "value": 14,
        "measures": "Words in an answer that says \"I don't know\" or \"I don't remember\" and names nothing from the "
                    "code, up to which it counts as no answer instead of a wrong one",
        "source": "Design choice: an honest \"I don't remember\" does not conflict with the code, so it must not count as "
                  "a conflict in a verdict. A longer answer says something besides that and is judged as usual.",
    },
    "job_fit_level_cap": {
        "value": "relevance score + 1",
        "measures": "Highest job-fit level an answer can earn for a requirement, from how well the project shows it "
                    "(relevance score 0-3)",
        "source": "Design choice: talk alone cannot prove a requirement the project does not show. An answer about a "
                  "requirement the project covers not at all (score 0) earns at most level 1; one it covers in depth "
                  "(score 3) can earn level 4.",
    },
    "author_min_good_turns": {
        "value": 2,
        "measures": "Answers about a project judged correct at level 2 or more, consistent with its code",
        "source": "Design choice: two independent correct explanations of a project's own code are hard to give "
                  "without having written it; one alone could be a lucky or rehearsed answer.",
    },
    "not_author_min_bad_turns": {
        "value": 2,
        "measures": "Answers about a project that were vague, empty, off topic or in conflict with its code",
        "source": "Design choice: Not Author needs repository doubts AND at least two failed answers AND no correct "
                  "answer; a single bad answer can be nerves, and false accusations cost most.",
    },
    "not_author_min_conflicts": {
        "value": 1,
        "measures": "Answers about a project that state something its code or history contradicts",
        "source": "Design choice: vague, empty or off-topic answers alone never make Not Author (silence or nerves is "
                  "not evidence); at least one answer must be shown wrong by the repository itself.",
    },
    "job_fit_indirect": {
        "value": 2,
        "measures": "Relevance score (0-3) a project needs for a requirement before the candidate's explanation of "
                    "that project counts as job-fit evidence when the requirement was not asked about",
        "source": "Design choice: score 2 means the requirement is clearly shown in the project's code; the level "
                  "given is the lower of that score and the level the candidate reached explaining the project.",
    },
    "job_fit_weight": {
        "value": 0.6,
        "measures": "Weight of job fit in the ranking score (skills get the rest)",
        "source": "Design choice from the ranking rule 'verified ownership and the job fit levels count most': job "
                  "fit leads, skills break ties between similar fits.",
    },
    "author_bonus": {
        "value": 0.1,
        "measures": "Score added in the ranking for a candidate whose report verdict is Author",
        "source": "Design choice: confirmed ownership should move a candidate above an unconfirmed one with about "
                  "the same fit, but not above a clearly better fit (scores run from 0 to 1).",
    },
    "judge_min_confidence": {
        "value": 3,
        "measures": "Confidence (1-5) the judge model states for its verdict, below which an answer counts neither "
                    "towards Author nor towards Not Author",
        "source": "Research-based (selective automation: a grader's own stated confidence separated reliable from "
                  "unreliable grades better than sampling several grades, at no extra cost; 'When Can We Trust LLM "
                  "Graders?', arXiv 2603.29559). 3 is the middle of the scale; below it the judge says it is closer "
                  "to guessing. Such answers still show in the notes, marked for a human look.",
    },
    "near_verdict_max_turns": {
        "value": 4,
        "measures": "Questions already asked about a project, from which a project one correct answer short of "
                    "Author no longer gets the next question first or keeps an AI-only interview going",
        "source": "Assumption, checked on the sample personas: in round 8 of the persona evaluation, 5-question "
                  "interviews spread over two projects left every genuine author one correct answer short on each "
                  "(doc/eval_results.md). 4 leaves room for one follow-up and one more question on the project, "
                  "while an interview that keeps failing on it still ends.",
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
