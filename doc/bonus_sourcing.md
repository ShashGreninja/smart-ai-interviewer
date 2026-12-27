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
terms as keywords, plus `fork:false stars:>=1 pushed:>` (the last two years). Each account appears once, with its
most recently updated match, and organisations are left out, because only a person is a candidate.

## 3. Verify

One repository can be a course template or a one-off, so up to three are checked per person: the one the search
found, and up to two more the person owns, in a language the job asks for, not forks, the most recently pushed first.
The table shows the strongest one, and how many of the checked repositories pass at least three of the four checks.

Two reads per repository: commits (the latest 100) and the file tree. The checks mirror the interviewer's own
repository check of a resume project:

| Check | Threshold | Why |
|---|---|---|
| Own commits (share by the owner's account) | ≥ 0.7 | Mostly the person's own work; below that it is shared work. |
| History span (first to last own commit) | ≥ 7 days | A project built in one sitting is a doubt, as in the interview's history check. |
| History span, when 100 commits were read | counted from the repository's creation | The first commit is not among those read, so a busy project would look younger than it is. |
| Active days | ≥ 4 | Work spread over several days, not one upload. |
| Tests | any test file | Tested code is one of the job requirements in the sample job description. |
| Shows | requirement terms seen in file types, paths, description or topics | What the code itself shows against the job. |

Score = 0.6 × (checks passed / 4) + 0.4 × (requirement terms shown / terms asked). The table links the person's
public profile, the repository, the first and latest own commit and a test file, so a reader can open every
piece of evidence. Commits whose e-mail is not linked to a GitHub account count as not the owner's (shown as a
low share). This is stated, not hidden.

## 4. Prepare the interview

Where a suitable commit is found, a person comes with one first question, taken from their own history the way the interviewer does it: something the
final code no longer shows. Up to two of their own commits are read, fixes first. The question asks about a definition
the commit removed, else about a one-line change, else about the problem the commit says it fixed. It links the commit,
so the reader can check the answer. Text from a repository is shown with Markdown and HTML characters replaced.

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
  the `X-RateLimit-Remaining` header, verifies at most 5 people by default (at most 9 reads each), and stops cleanly
  with a message when the quota runs out. A request that times out skips that repository and the run goes on.
- **Token:** optional, read only from the `GITHUB_TOKEN` environment variable or the Kaggle secret of that name.
  It is never written in code, printed or stored.

## Measured runs (2026-12-27, unauthenticated)

One search per job description, 5 accounts each, one run per hourly quota of 60 requests.

| Job description | Must-haves / nice / vague lines | Requests | Scores | Repositories read | People with 3+ checks passed on a repository |
|---|---|---|---|---|---|
| `candidate_01` (data) | 4 / 1 / 1 | 42 | 0.85 to 0.95 | 13 | 5 of 5 |
| `candidate_03` (backend) | 3 / 1 / 2 | 34 | 0.47 to 0.92 | 9 | 3 of 5 |
| `candidate_06` (systems, C++) | 4 / 0 / 2 | 33 | 0.43 to 0.80 | 9 | 4 of 5 |

- **The low scores are the ones a reader would expect.** The last account of each of the backend and C++ runs had a
  6-day project without tests, and 5% of the commits of a shared repository.
- **11 of 15 people got a first question.** For the others no commit read was worth asking about, and the output says so.
- **Limits seen.** The C++ search leaned on the words "trees" and "linux" and found two Android device trees, which
  are configuration more than data structures. A person has to look at what the repository is about.

The vague example job description in the notebook is refused without any request. An earlier run (2026-12-20), which
read one repository per person and prepared no question, gave scores from 0.35 to 0.70 with 11 requests.
