"""Service 8b: live notes for the interviewer. No model: a view of what is known so far.

verified      resume claims the repository shows, and answers that match the code
contradicted  claims the repository contradicts, answers that conflict with the code or
              with an earlier answer
unclear       points the history raised, projects without a repository, claims still
              unchecked, and answers too vague to credit

A note about a project that has been discussed also cites the answers of those turns, so
the notes point at both the code and the conversation.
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
            ev = clean(c["evidence"] + _turn_ev(turns, j["name"], pos))
            if c["status"] == "verified":
                verified.append({"text": text, "evidence": ev})
            elif c["status"] == "contradicted":
                contradicted.append({"text": text, "evidence": ev})
            elif not any(t["item"].get("claim") == pos and t["item"]["project"] == j["name"] for t in turns):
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
        elif t["verdict"] in ("partial", "vague", "off_topic", "no_answer", "wrong"):
            word = {"partial": "partly answered", "vague": "too vague to credit", "off_topic": "off topic",
                    "no_answer": "not answered", "wrong": "answered incorrectly"}[t["verdict"]]
            unclear.append({"text": "%s: %s. %s" % (head, word, t["reason"]), "evidence": t["evidence"]})
    return {"verified": verified, "contradicted": contradicted, "unclear": unclear}
