"""Is a job description concrete enough to search for candidates? Rule-based, no model.

A requirement is concrete when it names something checkable in code: a language, framework,
tool or technique from the vocabulary below, a named product (a capitalised term that is not
a plain English word), or a number (years, scale). "Team player", "passionate about tech" and
"strong communication" are not. With fewer than MIN_CONCRETE concrete must-haves the job
description is refused, with the reason and the vague lines quoted, rather than guessed at.
"""

import re

from ..services.jd import requirements

MIN_CONCRETE = 2

# Terms a public repository can show. Lower case; matched as whole words.
TECH = set("""
python java javascript typescript golang rust c++ cpp c# csharp kotlin swift ruby php scala sql bash shell
html css react vue angular svelte next.js node node.js express django flask fastapi spring rails laravel
postgres postgresql mysql sqlite mongodb redis kafka rabbitmq elasticsearch graphql grpc api apis
docker kubernetes terraform aws gcp azure linux git ci cd github actions
pandas numpy pytorch tensorflow scikit-learn sklearn spark airflow dbt etl
unity unreal opengl vulkan webgl canvas wasm webassembly
tcp udp http websocket websockets compiler parser interpreter database databases cache caching concurrency threads
multithreading async distributed pytest jest junit trees graphs algorithms queues
csv json xml yaml protobuf llm nlp ml embedded firmware arduino
android ios mobile frontend backend fullstack full-stack microservices
""".split())  # multi-word terms are in _PHRASES, so their single words ("data", "tables") never count alone
_PHRASES = ("data structures", "machine learning", "deep learning", "computer vision", "github actions",
            "hash tables", "unit tests", "full stack", "rest api", "c programming", "etl pipeline", "data quality")
_SOFT = re.compile(r"\b(team player|passionat\w*|communicat\w*|self[- ]starter|motivated|fast[- ]paced|rockstar|ninja|"
                   r"go[- ]getter|attitude|hard[- ]working|detail[- ]oriented|eager|enthusias\w*|growth mindset|"
                   r"interpersonal|leadership|ownership mentality|wear many hats)\b", re.I)
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9+#.\-]*")
_NUMBER = re.compile(r"\b\d+(\.\d+)?\s*(\+|k|m|x|%|years?|yrs?|ms|users|requests)?\b", re.I)


def terms(text):
    """The concrete terms of one requirement, in order, lower case, without repeats."""
    low = text.lower()
    found = [p for p in _PHRASES if p in low]
    for w in _WORD.findall(text):
        lw = w.lower().rstrip(".")
        if lw in TECH and lw not in found:
            found.append(lw)
    return found


def is_concrete(text):
    if terms(text):
        return True
    return bool(_NUMBER.search(text)) and not _SOFT.search(text)


def check(jd_text):
    """{"ok": bool, "reason": str, "must": [...], "nice": [...], "vague": [...]}.

    Each requirement entry: {"text", "terms"}. Refused (ok False) when the job description
    has fewer than MIN_CONCRETE concrete must-haves.
    """
    reqs = requirements(jd_text)
    must, nice, vague = [], [], []
    for r in reqs:
        entry = {"text": r["text"], "terms": terms(r["text"])}
        if not is_concrete(r["text"]):
            vague.append(entry)
        elif r["priority"] == "nice":
            nice.append(entry)
        else:
            must.append(entry)
    if not reqs:
        reason = "No requirement lines were found: the job description needs a list of what the role requires."
    elif len(must) < MIN_CONCRETE:
        reason = ("Too vague to search: %d concrete must-have requirement(s), at least %d are needed. Lines such as %s "
                  "name nothing a public repository could show (a language, tool, technique or number)."
                  % (len(must), MIN_CONCRETE, "; ".join('"%s"' % v["text"][:80] for v in vague[:3]) or "these"))
    else:
        reason = "%d concrete must-have and %d nice-to-have requirement(s); %d line(s) ignored as too vague." % (
            len(must), len(nice), len(vague))
    return {"ok": bool(reqs) and len(must) >= MIN_CONCRETE, "reason": reason, "must": must, "nice": nice,
            "vague": vague}
