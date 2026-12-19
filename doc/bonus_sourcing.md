# Bonus: sourcing candidates from a job description

Notebook: `notebook/bonus_sourcing.ipynb` (built by `tools/build_bonus_notebook.py`, CPU only, internet on).
Command line: `python tools/source_candidates.py candidates/candidate_01/job_description.md --max 5`.
Code: `interviewer/bonus/` (`jd_check.py`, `github.py`, `verify.py`). Tests: `tests/test_bonus.py` (offline, a fake GitHub).

This is the only part of the solution that uses the internet. The interview notebook does not contain it
(`tests/test_notebook.py` checks that no `bonus/` file and no GitHub call is embedded there).

## 1. Refuse or split the job description

Requirement lines are read with the interviewer's own parser (`services/jd.py`): bullets under a
requirements-like heading, with "Nice to have" switching the priority. A requirement is **concrete** when it
names something a public repository can show:

- a term from a fixed vocabulary of languages, tools and techniques (`TECH` and `_PHRASES` in `jd_check.py`),
  where multi-word terms such as "hash tables" count only as whole phrases, never as their single words;
- or a number (years, scale, latency) in a line that is not a soft-skill phrase.

"Team player", "passionate about technology" and "strong communication" are vague. With fewer than
`MIN_CONCRETE = 2` concrete must-haves the job description is **refused**, and the reason quotes the vague
lines. It is never guessed at. Otherwise the output is the must-have and nice-to-have lists, and the vague
lines are ignored and listed.

## 2. Search

One GitHub repository search per main language in the must-haves, using the two most frequent non-language
terms as keywords, plus `fork:false stars:>=1 pushed:>` (the last two years). It takes one repository per
account (the most recently updated match) and leaves out organisations, because only a person is a candidate.

## 3. Verify

Three reads per repository: commits (the latest 100), contributors, and the file tree. The checks mirror the
interviewer's own repository check of a resume project:

| Check | Threshold | Why |
|---|---|---|
| Own commits (share by the owner's account) | ≥ 0.7 | Mostly the person's own work; below that it is shared work. |
| History span (first to last own commit) | ≥ 7 days | A project built in one sitting is a doubt, as in the interview's history check. |
| Active days | ≥ 4 | Work spread over several days, not one upload. |
| Tests | any test file | Tested code is one of the job requirements in the sample job description. |
| Shows | requirement terms seen in file types, paths, description or topics | What the code itself shows against the job. |

Score = 0.6 × (checks passed / 4) + 0.4 × (requirement terms shown / terms asked). The table links the person's
public profile, the repository, the first and latest own commit and a test file, so a reader can open every
piece of evidence. Commits whose e-mail is not linked to a GitHub account count as not the owner's (shown as a
low share). This is stated, not hidden.

The result is a **shortlist to look at**, never a decision about anyone: a low score can mean the history is
private or elsewhere, not that the person cannot do the job.

## Data, terms and limits

- **What is read and kept:** public repository metadata (name, URL, description, language, stars, push date,
  topics), commit SHA, date, subject and the author's public login, contributor logins and counts, and file
  paths. Commit e-mail addresses arrive in the API response and are dropped there; no e-mail, name, location
  or other profile field is stored or shown. Nothing is posted or sent to anyone.
- **GitHub's terms:** information from GitHub, scraped or from the API, may not be used for spam, including
  selling users' personal information to recruiters, headhunters or job boards. Anyone who collects personal
  information must use it only for the purpose the user authorised, keep it secure, and respond to removal and
  "do not contact" requests. Collecting through the API is not scraping. Sharing tokens to exceed the rate
  limits is not allowed. ([Acceptable Use Policies](https://docs.github.com/en/site-policy/acceptable-use-policies/github-acceptable-use-policies),
  [Terms of Service](https://docs.github.com/en/site-policy/github-terms/github-terms-of-service))
  The pipeline therefore keeps no contact data, sends no message, and shows only what each person published as
  public code. Contacting anyone found here is a human decision, and it must follow those terms.
- **Rate limits:** unauthenticated, 60 requests an hour per IP, and search 10 requests a minute. With a personal
  token, 5,000 an hour. Exceeding a limit returns 403 or 429. ([REST rate limits](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api),
  [Search API](https://docs.github.com/en/rest/search/search)) The client waits 6.5 s between searches, reads
  the `X-RateLimit-Remaining` header, verifies at most 8 candidates by default (3 reads each), and stops cleanly
  with a message when the quota runs out. A request that times out skips that repository and the run goes on.
- **Token:** optional, read only from the `GITHUB_TOKEN` environment variable or the Kaggle secret of that name.
  It is never written in code, printed or stored.

## Measured run (2026-12-20, unauthenticated)

The sample job description (`candidates/candidate_01/job_description.md`) gave 4 concrete must-haves, 1
nice-to-have and 1 vague line. One search was run, and 5 accounts were verified with 11 requests (50 of 60 left
that hour). Scores ranged from 0.35 to 0.70. The highest-scoring account had 100% own commits over a 14-day history
with test files, and the lowest had no commits linked to its own account. The vague example job description in
the notebook was refused without any request.
