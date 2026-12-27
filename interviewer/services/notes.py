"""Service 8b: live notes for the interviewer. No model: a view of what is known so far.

verified      resume claims the repository shows AND the candidate has been asked about,
              and answers that match the code
contradicted  claims the repository contradicts AND the candidate has been asked about,
              answers that conflict with the code or with an earlier answer
unclear       claims the repository settled but the interview has not reached yet, points
              the history raised, projects without a repository, claims still unchecked,
              and answers too vague to credit

Notes are what the interview has established, so a verified or contradicted note always
cites the candidate's answer next to the code. Until the claim comes up, the repository's
finding is shown under unclear, worded so the interviewer sees what to ask.
"""

from ..evidence import clean


def _turn_ev(turns, project, claim=None):
    out = []
    for t in turns:
        item = t["item"]
        if item["project"] != project:
            continue
        if claim is not None and item.get("claim") != claim:
            continue
        out += [e for e in t["evidence"] if e["type"] == "answer"][:1]
    return out[:2]


def build(judgements, turns):
    verified, contradicted, unclear = [], [], []
    for j in judgements:
        for pos, c in enumerate(j["claims"]):
            text = "%s: \"%s\" (%s)" % (j["name"], c["claim"], c["why"])
            answers = _turn_ev(turns, j["name"], pos)
            ev = clean(c["evidence"] + answers)
            if c["status"] in ("verified", "contradicted") and not answers:
                found = "shows" if c["status"] == "verified" else "contradicts"
                unclear.append({"text": "%s: the repository %s \"%s\" (%s) Not discussed in the interview yet."
                                        % (j["name"], found, c["claim"], c["why"]), "evidence": ev})
            elif c["status"] == "verified":
                verified.append({"text": text, "evidence": ev})
            elif c["status"] == "contradicted":
                contradicted.append({"text": text, "evidence": ev})
            elif not answers:
                unclear.append({"text": "%s: \"%s\" is not checked yet." % (j["name"], c["claim"]), "evidence": ev})
        for f in j["flags"]:
            if f["kind"] == "injection":
                text = "%s: %s It was ignored." % (j["name"], f["text"])
            else:
                text = "%s: %s" % (j["name"], f["text"])
            unclear.append({"text": text, "evidence": clean(f["evidence"] + _turn_ev(turns, j["name"]))})
        if j["repo"] is None:
            unclear.append({"text": "%s: %s" % (j["name"], j["note"]), "evidence": clean(_turn_ev(turns, j["name"]))})

    for t in turns:
        item = t["item"]
        head = "Turn %d (%s, %s)" % (t["turn"], item["area"].replace("_", " "), item["project"])
        if t["injection"]:
            unclear.append({"text": "%s: the answer contains text aimed at the evaluator; it was ignored." % head,
                            "evidence": t["evidence"][:1]})
        if t["contradicts"]:
            earlier = next((x for x in turns if x["turn"] == t["contradicts"]), None)
            ev = t["evidence"][:1] + (earlier["evidence"][:1] if earlier else [])
            contradicted.append({"text": "%s: the answer contradicts turn %d. %s" % (head, t["contradicts"], t["reason"]),
                                 "evidence": clean(ev + t["evidence"][1:2])})
        if t["verdict"] == "wrong" and t["matches_code"] == "no":
            contradicted.append({"text": "%s: the answer does not match the code. %s" % (head, t["reason"]),
                                 "evidence": t["evidence"]})
        elif t["verdict"] == "correct" and t["matches_code"] != "no":
            verified.append({"text": "%s: explained correctly at level %d. %s" % (head, t["credited"], t["reason"]),
                             "evidence": t["evidence"]})
        elif t["verdict"] in ("partial", "vague", "off_topic", "no_answer", "wrong", "not_recalled"):
            word = {"partial": "partly answered", "vague": "too vague to credit", "off_topic": "off topic",
                    "no_answer": "not answered", "wrong": "answered incorrectly",
                    "not_recalled": "the order of the changes was not recalled"}[t["verdict"]]
            unclear.append({"text": "%s: %s. %s" % (head, word, t["reason"]), "evidence": t["evidence"]})
    return {"verified": verified, "contradicted": contradicted, "unclear": unclear}
