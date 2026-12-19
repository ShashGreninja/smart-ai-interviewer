"""Job description requirements, kept verbatim so they can be quoted as evidence."""

import re

HEADING = re.compile(r"^\s*(#+)\s+(\S.*)$")
BULLET = re.compile(r"^\s*[-*\u2022]\s+(\S.*)$")
MUST = re.compile(r"must|required|requirements:|essential|minimum", re.IGNORECASE)
NICE = re.compile(r"nice|good to have|bonus|preferred|plus|optional|desirable", re.IGNORECASE)
REQ_HEADING = re.compile(r"requirement|qualification|what you|skills|must|nice to have|you have", re.IGNORECASE)


def requirements(text):
    """[{"line": verbatim bullet line, "text": bullet text, "priority": "must"|"nice"}].

    Bullets under a requirements-like heading; a plain line such as "Nice to have:" switches
    the priority for the bullets below it. Without such a heading, every bullet counts as must.
    """
    lines = text.split("\n")
    out, in_section, any_section = [], False, False
    level = None
    priority = "must"
    for line in lines:
        heading = HEADING.match(line)
        if heading:
            depth, title = len(heading.group(1)), heading.group(2)
            if level is not None and depth <= level:
                in_section, level = False, None
            if REQ_HEADING.search(title):
                in_section, level, any_section = True, depth, True
                priority = "nice" if NICE.search(title) else "must"
            continue
        if not in_section:
            continue
        bullet = BULLET.match(line)
        if bullet:
            _append(out, line, bullet.group(1), priority)
        elif line.strip().endswith(":"):
            priority = "nice" if NICE.search(line) else ("must" if MUST.search(line) else priority)
        elif out and line[:1] in (" ", "\t") and line.strip():
            out[-1]["line"] += " " + line.strip()
            out[-1]["text"] += " " + line.strip()
    if not any_section:
        for line in lines:
            bullet = BULLET.match(line)
            if bullet:
                _append(out, line, bullet.group(1), "must")
    return out


def _append(out, line, text, priority):
    out.append({"line": line.strip(), "text": text.strip(), "priority": priority})
