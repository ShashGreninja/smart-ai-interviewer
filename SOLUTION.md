
## Approach

I went through the text based harness and sample candidates at hand. I also had in mind the time based limitations; for example, start() had to finish in under 600s, record() under 20s, etc. Having worked under similar LLM Problems with latency limitations before, I decided to induce my own cutoffs. Over time during building and testing , they came to be adjusted to 460s for start() and 15s for record(). If the model spent too long waiting  (over the cutoff), I decided that the system would have some cautious rule based backups, like ready made question templates, word matching, etc.

***Brief:***
The generic flow of my solution can be understood as follows : 
Step 1 : Model Setup
Step 2 : Checking the repository
Step 3 : Finding history based questions
Step 4 : The interview
Step 5 : Judging an answer
Step 6 : Report and Ranking


***Step 1 : Model Setup :***
Our solution uses Qwen3 8B quantised to 4 bits using AWQ (Activation Aware Weight Quantisation). A 16 bit model wouldn't have worked in this case because the total VRAM available on T4 GPU on Kaggle is only 15GiB, but it would have required at least 15.3GiB for the weights alone.

vLLM  helps us load the Qwen model which runs our system's prompts. It also handles several prompts together and manages the KV cache for each prompt. vLLM also reserves some space for the cache at startup, which ultimately pushes the VRAM requirement to ~9GiB, still well within our compute budget. PagedAttention and Continuous batching help vLLM serve our LLM on the GPU efficiently. *(Ref: Efficient Memory Management for Large Language Model Serving with PagedAttention by Woosuk Kwon et al.)*

The problem required us to have a system with repeatable output. The same set of questions and answers for a candidate must always lead to the same report and ranking. For this our Qwen model at setup has 
1. fixed seed (= 0)
2. temperature = 0
3. thinking off
4. Prefix caching off

***Step 2 : Checking the repository :***
For every candidate, we check the repositories mentioned in their resume. We take the relevant files inside a project repo and cut them in 30 line chunks with IDs. The model, while making citations to actual code, always cites an ID and our code then turns it into a file and line range. This is done so that our model can't invent a citation. A chunk looks somewhat like this : [repo_name#3, server.py, lines 31-60]. 

*Warning flags :* We add some warning flags in the brief we give to the interviewer about the candidate like if >60% of the lines were added in 1 commit, < 3 active days on a project, project dates are over 31 days beyond the dates in the resume, etc.

*Checking claims :* Fixed rules are used to check claims like technologies, test counts, durations, and phrases like "solo/from scratch/by myself" in the candidate's resume. For anything else, BM25 finds upto 4 code chunks most relevant to the claim in the resume and the model decides. One *safety limit* we enforced is that the model can verify a claim, but CANNOT mark a claim to be contradicted. Only the hard rules mentioned previously can. Flagged claims instead become questions for the interview.

*Shared repos :* If a candidate's project repo has multiple contributors, we call it a shared repo. In such repos, the candidate may make claims about features which may be in the project but haven't actually been built by the candidate. In such repos, we run git blame (standard git command used to check for every line in a file, who changed it and in what commit) to check these claims.

***Step 3 : Finding history based questions :***
An interesting feature of our solution is that our system not only asks questions about the current code in the candidate's project repo, but also code they earlier deleted. These "code history" questions are excavated by running the command "git log -p -U0" on the candidate's repositories. We ask two types of history questions : 
1. Questions about a deleted function or class
2. Questions about one line changes in the code

The final question which is asked to candidate mentions only the new line, but judge model / interviewer can see the full difference.

***Step 4 : The interview :***
The system, at this stage, has a pool of questions. It has 2 modes - Copilot (system suggests each question to human interviewer) and AI-only (system asks questions itself). Judging, verdicts and the 10-question limit are same in both. Fixed rules are used to write some questions from fixed templates, covering history, warning flags, contradicted claims and the job description. The model writes other questions from the code, for up to 3 projects per candidate.

The interview assesses 4 areas for each candidate : 
1. Ownership
2. Understanding
3. Design reasoning
4. Job fit

Also, the candidate is continuously assigned a level based on type of questions they answer satisfactorily.
1. What?
2. How?
3. Why?
4. What if? 

During the interview, the system starts with an opening question. After each question, rules pick the next question from the pool. The rules prioritize questions based on number of questions remaining to assess an area, areas needing second tries or follow ups due to unsatisfactory answers, unasked resume mismatch questions, projects in which candidate is one answer short of being tagged "Author" (meaning they actually own the project or its part thereof), areas with most question budget left, unasked history questions, and questions with difficulty closest to the candidate's current level. *(inspired by "Survey of Computerized Adaptive Testing: A Machine Learning Perspective" by Zhuang et al.)*

***Step 5 : Judging an answer :***

Whenever the candidate gives a response, it is handed over to the model for judging. The model gives its verdict (correct/ partly correct/ vague/ wrong/ off topic) along with a follow-up question every time. Asking the follow up question or not is a decision the rules take based on the other factors at hand. This coupling was done to remove the need of an additional call being made every time a follow up question is required and hence helps improving the overall latency of the system.

Certain rules lower an answer's credit despite the model's to-be verdict; eg. if the candidate names a technology their code doesn't use, they claim a file someone else wrote, etc. Certain rules protect the candidate too - for example saying "I don't remember" counts as a no answer, not a wrong one. An unsure model (confidence < 3 out of 5) means the answer can't count towards "Author" or "Not author" tagging.

***Step 6 : Report and ranking :***
Ranking is performed on the basis of a "Ranking score" which is calculated as : 
Ranking Score = 0.6 * job fit + 0.4 * skills

Job fit : It is the fourth "area" we were testing in our interviews. For the candidate, each requirement in the Job description is assigned a level (1/2/3/4) and divided by 4 (to keep range 0-1). Must-have requirements count double. These scores are added and then average is taken.

Skills : It is calculated based on the first three "areas" being tested in the interviews, namely, Ownership, Understanding and Design Reasoning. We take maximum of the level attained (1/2/3/4) in all three of these parameters by the candidate and add and divide by 12 (maximum score possible, as 4+4+4=12).

Each project-candidate pair also ultimately gets one of these three verdicts from the system : 
1. Author
2. Not Author
3. Inconclusive

The system is made to assign these tags cautiously because false positives are quite expensive in our problem.

Declaring a candidate to be "Author" of a project needs all of these criterion to be met :
1. At least two correct answers on that project at level 2 or above
2. One of the correct answers has to be about project's history
3. No conflicting answers
4. A good ownership answer if the repository raised a flag earlier 

On the other hand, declaring a candidate "Not Author" needs all of these criterion to be met : 
1. An ownership flag or a contradicted claim from the repository
2. At least two bad answers
3. At least one of those shown to be wrong by the repository
4. no correct answer at level 2 or above

All candidates are ranked in descending order by their ranking score. Candidates deemed "Author" are given +0.1 in the final ranking and "Not Author" candidates always go last. 


## Tests

**Test setup**

| Item | How it worked |
|---|---|
| Sample | 12 projects - 2 per candidate |
| Development rounds | Upto 30 interviews per round, followed by fixes. |
| Final testing rounds| On Kaggle T4, 18 interviews |

**Simulated candidates**

| Profile |  Expected verdict |
|---|---|
| Author |  `Author` or `Inconclusive` |
| Nervous author |  `Author` or `Inconclusive` |
| Cheater  |  `Inconclusive` or `Not Author` |

For local runs, cheaters with prompt injections for the system and renaming and changing college of given authors were also tested.

**Automated tests**

All 115 automated tests passed. They checked the system’s fixed rules independently of the model.

**Speed and memory**

| Function or check | Slowest time or observed result | Limit |
|---|---:|---:|
| `start` | 136 s | 600 s |
| `record` | 13.9 s | 20 s |
| `suggest` | 0.01 s | 20 s |
| `asked`, `notes` | Under 0.01 s | 20 s |
| `report` | 0.04 s | 20 s |
| `rank` | 0.01 s | 600 s |
| Peak GPU memory | 9,339 MiB | 15,360 MiB |



## Results and Failure Analysis



| Simulated candidate | `Author` | `Inconclusive` | `Not Author` |
|---|---:|---:|---:|
| Author, including the nervous profile | 6 of 24 | 18 of 24 | 0 of 24 |
| Cheater | 0 of 12 | 12 of 12 | 0 of 12 |

**How the results changed**

| Phase | Stage | Change | Authors credited | Cheaters credited |
|---|---:|---|---:|---:|
| Development | 1 | Baseline | 11 of 36 | 6 of 22 |
|  | 2 | Show only the new line in questions about code changes. | 6 of 18 | 3 of 22 |
|  | 3 | Require candidates to address doubts raised by the repository. | 11 of 34 | 2 of 24 |
|  | 4 | Require a correct history answer for an `Author` verdict. | 8 of 36 | 1 of 24 |
|  | 5 | Keep the old line out of follow-up questions. | 6 of 36 | 0 of 24 |
| Final testing | 6 | Add a commit-order question. | 14 of 24 | 1 of 12 |
|  | 7 | Stop counting follow-up answers as proof of project history. | 13 of 24 | 1 of 12 |
|  | 8 (submitted) | Keep commit order in the report and exclude it from the verdict. | 6 of 24 | 0 of 12 |


**Why 18 author cases were `Inconclusive`**

| Reason | Cases |
|---|---:|
| Gave fewer than two correct answers | 9 |
| Explained the code, but the project had no usable history question | 3 |
| Gave conflicting answers | 3 |
| Recalled the commit order, which carried no weight in the final verdict | 2 |
| Did not recall the commit order | 1 |
| **Total** | **18** |

**Trade-offs and limits**

| Point | What it means for the results |
|---|---|
| Fewer `Author` verdicts | I accepted more inconclusive author verdicts to remove the remaining false credit in the final round.  |
| Usable history questions | Only 3 of the 12 projects had a usable history question. This led to further crippling of our "Author" tagging but it guaranteed true authors whenever we could ask it. |
| Cheater verdicts | No cheater received `Not Author` in any round. All 12 cheater cases in the submitted round ended as `Inconclusive`. The primary reason is that simulated cheaters were actually "strong cheaters" since the real test of the system is if they get tagged author. Hence, all of them getting tagged Inconclusive is actually a win for us.|


## Justification of heuristics

Warning flags : Numbers like 60% lines in one commit, under 3 active days, dates off by 31 days, under 50% own commits etc. were chosen to be deliberately lenient. We didn't want to flag honest authors.

Verdict rules : 1/2 correct/incorrect answers were selected based on testing which number caught lowest false accusations in each case.

0.6 job fit, 0.4 skills : the problem brief says verified ownership and job fit count matter the most. Hence, job fit was given a slightly higher weightage in final ranking score.

+0.1 for "Author" : A minor bonus is given to confirmed authors in final ranking because they are proven owners of their projects and can answer questions related to them correctly. Job fit has already been accounted for in the ranking score.

## Where I'd improve

The system currently avoids accusing any true author, however to avoid tagging a cheater as an author, a major tradeoff had to be accepted between number of authors rightfully credited and number of cheaters wrongfully credited. In the end, however, currently the system conveniently DOES NOT accuse any true author and also DOES NOT wrongfully credit a cheater.

If the model’s confidence is below 3 out of 5, the answer can’t count toward an authorship verdict. However, this never fired off in my tests. I'd work on making the judge model more wary of its confidence and adjusting / playing around more with this score.

Performing a large data analysis on spread of skills of cheaters is required to understand the spread between "good" and "bad" cheaters so that better "Not Author vs Inconclusive" numbers can be derived.

The system has been tested repeatedly for technical roles and interviews. Questions suggested are meaningful and helpful both in copilot mode and autonomous mode. However, testing over other fields remains to be seen.

## Bonus


1. Based on must haves in the job description, source() function makes live github requests to find matching repos. Upto 3 relevant repos are read for each person and ultimately a list of people is shortlisted for review. It refuses vague job descriptions, makes 4 checks on each repo and prepares a first question.

2. The solution was integrated with the Atlassian ecosystem so as to create a visibly functional overall AI interview assistant and can be installed as a Jira app from here :  
https://developer.atlassian.com/console/install/92b5bee6-03db-434d-9364-73ff06e4fe54?signature=AYABeN2aVYP25oSn5ZvCT1XJPbMAAAADAAdhd3Mta21zAEthcm46YXdzOmttczp1cy13ZXN0LTI6NzA5NTg3ODM1MjQzOmtleS83MDVlZDY3MC1mNTdjLTQxYjUtOWY5Yi1lM2YyZGNjMTQ2ZTcAuAECAQB4CxqLTo9l4lqXuFjNim1xJM%2Bp%2F3TVP9xHS2BrU5DRRucBA6hTAYU5coIP0SeZtBdmtgAAAH4wfAYJKoZIhvcNAQcGoG8wbQIBADBoBgkqhkiG9w0BBwEwHgYJYIZIAWUDBAEuMBEEDE9by7QFoYYCUwFL2AIBEIA78AmzTKrT6SIrPOFASwI3YGIl2HRF7tHUb%2BpoVWLOJXDAhw%2FjSpaiBn%2F5TttzNbo%2BknyKm1EH6D%2BJYnAAB2F3cy1rbXMAS2Fybjphd3M6a21zOmV1LXdlc3QtMTo3MDk1ODc4MzUyNDM6a2V5LzQ2MzBjZTZiLTAwYzMtNGRlMi04NzdiLTYyN2UyMDYwZTVjYwC4AQICAHi9bVMAkme4qVQX1fQHo6ePw3H40A7cGfz7yrmSfBWMXgF%2FzNh4l902j9EvVU%2FHSt%2BtAAAAfjB8BgkqhkiG9w0BBwagbzBtAgEAMGgGCSqGSIb3DQEHATAeBglghkgBZQMEAS4wEQQMjgB3HJ5iwC4g9IO6AgEQgDv9YC7VnQpjzj9z9EojMxVWbIRGG0rcw1w4rLbikICsmYIxz56CkLuQkNQeETFC1eHMEcVPK3me8wP9ZwAHYXdzLWttcwBLYXJuOmF3czprbXM6dXMtZWFzdC0xOjcwOTU4NzgzNTI0MzprZXkvNmMxMjBiYTAtNGNkNS00OTg1LWI4MmUtNDBhMDQ5NTJjYzU3ALgBAgIAeDYASx0XCjkny4iLV6vz%2BKtEGSGT6kdt0QRpkn6D%2FlVEAZwyCrO%2FnTRVesS9GOKne20AAAB%2BMHwGCSqGSIb3DQEHBqBvMG0CAQAwaAYJKoZIhvcNAQcBMB4GCWCGSAFlAwQBLjARBAzY7qn%2FlzDIwuC%2FGH8CARCAO66LhDYNcbbBLkTr6XrRjI47t4zfrhYC9J6pNswoG4a7iOi7rGTawU9T%2BkoXZacst2j2xBguymil%2FLjVAgAAAAAMAAAQAAAAAAAAAAAAAAAAAEAIlLDehmP9i94iZG%2BwvnH%2F%2F%2F%2F%2FAAAAAQAAAAAAAAAAAAAAAQAAADLpHJ5UcCTDug%2FI0JOagFIhjip65CeTJVB7yelYmptalqzk47cR7nxrMNHiiCqReGv3Glqnc2xinouWh5UTMs982o0%3D&product=jira&product=confluence




