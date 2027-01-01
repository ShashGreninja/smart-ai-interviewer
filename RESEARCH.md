
## 1. How interviewers judge projects today

Each interview has a 10-question limit. I use the same four assessment areas and four levels (1/2/3/4) for every candidate, and draw the project questions from their own repositories. The questions change with the project, but the areas I assess stay the same. Sackett et al. found that structured interviews predicted job performance better than unstructured interviews. [Sackett et al.](https://gwern.net/doc/statistics/meta-analysis/2021-sackett.pdf)

  In *Hiring Is Broken*, developers posting on Hacker News described interviews that felt disconnected from their day-to-day work. In Ashby’s past-project interview, candidates walk through decisions they made, issues they ran into, and what they built. In my system, we also check the candidate’s claims against the repository and use the results to decide what to ask. [Hiring Is Broken](https://web.eecs.umich.edu/~weimerw/2022-481W/readings/hiring-is-broken.pdf), [Ashby’s interview guide](https://www.ashbyhq.com/resources/engineer-past-projects-deep-dive)

  In a whiteboard study, among participants who finished, the median was three passing test cases in private and one while being observed. In an introductory programming course, about a third of students struggled to explain their own code. In our interviews, “I don’t remember” counts as no answer. Weak answers alone can’t give someone a “Not Author” verdict. I also tested a simulated nervous author to see what happened when a candidate gave shorter answers in less fluent English. [Whiteboard study](https://static.barik.net/barik/publications/fse2020/behroozi_fse2020.pdf), [Lehtinen et al.](https://arxiv.org/abs/2104.06710)

  

## 2. Existing tools

  I’ve used Chakra in two HackerRank interviews. I felt rushed at points, found the hints unhelpful, and wasn’t asked about my commit history. HackerRank’s guide describes a repository exercise where the candidate works on a given task and then explains their decisions. My questions come from projects the candidate already worked on. [HackerRank’s Chakra guide](https://candidatesupport.hackerrank.com/articles/1747930083-attempt-a-code-repository-question-in-chakra)

  CodeSignal says it uses the same rubric and scale for each candidate and provides follow-up questions and transcripts. HireVue describes evaluating the content of interview responses and announced the removal of facial analysis in January 2021. Our interview is text-only, and we check project-specific answers against the candidate’s code and history. [CodeSignal](https://codesignal.com/ai-interviewer/), [HireVue](https://www.hirevue.com/platform/our-science), [SHRM reporting](https://www.shrm.org/topics-tools/news/talent-acquisition/hirevue-discontinues-facial-analysis-screening)

  HackerRank’s open-source hiring-agent fetches GitHub repositories linked from a resume and scores the application. In one independent write-up, the same resume scored anywhere from 66 to 99. Our system asks the candidate questions about those projects and uses fixed rules to produce the report and ranking after the interview. [hiring-agent](https://github.com/interviewstreet/hiring-agent), [Independent write-up](https://danunparsed.com/p/hackerrank-open-source-ats)

  In one micro1 field experiment, 46% of candidates shortlisted using AI interview information passed a blinded final interview, compared with 29% under resume screening alone. In a second experiment, 75% of invitees didn’t complete the required AI interview. Our Copilot mode keeps a human in the interview and suggests the next question. The closest comparison I found was *Interviewer but Better*, which inspects commits and generates questions from the resume and role. I didn’t find a tool that describes asking candidates about their own commit history and checking their answers against it. [micro1 field experiments](https://arxiv.org/html/2507.08029), [Interviewer but Better](https://abuynits.github.io/projects/interviewer)

  

## 3. Methods studied

  
### Repository evidence

  We cut files into 30-line chunks and give each chunk an ID. BM25 finds up to four chunks for a resume claim. When the model cites a chunk ID, our code turns it back into a file and line range. This keeps the amount of code in the prompt small and gives us a citation we can check. RepoCoder uses similarity-based retrieval for code completion. cAST points out that a fixed line count can cut a function in half. A RepoGraph-style graph would take more work to build, and the claim lookup only needed a few relevant chunks at a time. [RepoCoder](https://arxiv.org/abs/2303.12570), [cAST](https://arxiv.org/abs/2506.15655), [RepoGraph](https://arxiv.org/abs/2410.14684)

In a shared repo, a feature can be present even if someone else wrote it. We use Git blame to see who last changed the relevant lines. That gives us something to ask about. Commit dates work the same way in the interview. They can be inaccurate or set by the user, so unusual dates raise a flag for follow-up. I left out stylistic attribution because matching short code samples to known accounts would give me a different answer from checking who built a feature. I also left out AI-code detectors. Pan et al. found that the ones they tested performed poorly on generated code. [Git blame documentation](https://git-scm.com/docs/git-blame), [Flint et al.](https://arxiv.org/abs/2103.11339), [Dauber et al.](https://arxiv.org/abs/1701.05681), [Pan et al.](https://arxiv.org/abs/2401.03676)

  

### Question selection

We ask about deleted functions or classes and one-line changes where the current code gives the candidate a starting point without giving away the answer. In the final rounds, commit order turned out to be partly inferable from the finished code, so we still report those answers and leave them out of the authorship verdict. Lehtinen et al. describe using questions about a learner’s own program to check understanding. A later study found that GPT-4 got 88% of 399 comprehension questions right on model-generated introductory programs. That helps explain why being able to answer questions about the finished code is weak evidence of authorship. [Questions about learners’ code](https://arxiv.org/abs/2103.11138), [Let’s Ask AI About Their Programs](https://arxiv.org/pdf/2404.11734)

  CodeGENCAT influenced how I picked question difficulty. After each answer, the rules use the level the candidate has shown so far to help pick the next question. For example, a “Why?” question can tell us more once the candidate has shown they can answer “How?” questions. We don’t have a calibrated question bank for these projects, so difficulty is one factor alongside which areas and projects still need coverage. [CodeGENCAT](https://arxiv.org/abs/2602.20020), [Survey of computerized adaptive testing](https://arxiv.org/abs/2404.00712)

  
### Answer grading and safeguards

I used the reference answer and rubric idea from Prometheus. Our prompt gives the model one line of criteria per level and asks it to give a reason before grading the answer. The paper’s 0.897 Pearson correlation with human evaluations was for its own trained grader. Li et al. prompted me to test the order of our rubric. Putting the highest level first raised 18 of 64 grades, so the submitted prompt starts with the lowest level. [Prometheus](https://arxiv.org/abs/2310.08491), [Li et al.](https://arxiv.org/html/2506.22316)

  If the model’s confidence is below 3 out of 5, the answer can’t count toward an authorship verdict. I added that rule after reading the study on grader confidence. It never fired in my logged runs. The model grades the answer, and `report.py` and `ranking.py` apply the final rules. [Grader confidence study](https://arxiv.org/abs/2603.29559)

 We mark candidate answers and repository text as data in the prompt. I got this idea from Spotlighting, where delimiters alone reduced successful injections by about half in one GPT-3.5-Turbo experiment. We also strip and flag suspected injected instructions. After reading Wilson and Caliskan’s study on name bias, I kept names and colleges out of the prompts and added a test that checks this. [Spotlighting](https://arxiv.org/html/2403.14720), [Wilson and Caliskan](https://arxiv.org/abs/2407.20371)

  

We run Qwen3-8B through vLLM on one Kaggle T4. vLLM uses PagedAttention to manage the KV cache, and peak GPU memory in my tests was about 9 GiB. [PagedAttention](https://arxiv.org/abs/2309.06180)

  

## 4. Bonus candidate sourcing

  

The bonus function `source()` uses the GitHub API to find repositories based on the must-haves in the job description. GitHub’s primary limit for unauthenticated REST requests is 60 per hour per originating IP, and some search endpoints have tighter limits. GitHub prohibits using service data for spam, including unsolicited emails, or to sell personal information to recruiters. The policies I reviewed don’t explicitly address this search workflow. Our function stores no email addresses and contacts nobody. And it's a person who reviews the shortlist in the end. [GitHub REST API rate limits](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api), [GitHub Acceptable Use Policies](https://docs.github.com/en/site-policy/acceptable-use-policies/github-acceptable-use-policies#7-information-usage-restrictions)

For each person we find on GitHub, we check up to 3 of their repos. We look for at least 70% of commits from the candidate, commits spread over at least 7 days, at least 4 active days, and tests in the repo.

The idea is to look for signs that the candidate worked on the project over time. For example, a copied project uploaded in one big commit would fail the time span and active-day checks. Git names and dates can be changed, so we use these checks to shortlist people for review. A person makes the final call.
