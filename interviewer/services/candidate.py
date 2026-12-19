"""Service 1: candidate summarisation.

Splits the resume text into project entries and everything else, keeping every
line verbatim (no model, no rewriting). Only the project entries feed the scoring
services; the rest (contact block, education, achievements) is kept apart so that
name, college and location can never influence a score.
"""

import re

BULLET = re.compile(r"^\s*[-*\u2022]\s+(\S.*)$")
MD_HEADING = re.compile(r"^\s*#+\s+(\S.*)$")
URL = re.compile(r"(?:https?://)?(?:[\w-]+\.)+[a-z]{2,}(?::\d+)?/[^\s|,;()]+", re.IGNORECASE)
# A project title ends at the first dash or bar that stands alone: "Name - what it is | dates".
TITLE_END = re.compile(r"\s+[-|\u2013\u2014]+(?:\s+|$)")

_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
_MONTH_YEAR = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{4})"
DATE_RANGE = re.compile(
    _MONTH_YEAR + r"(?:\s*[-\u2013\u2014to]+\s*(?:" + _MONTH_YEAR + r"|(present|now|ongoing)))?",
    re.IGNORECASE,
)


def section_heading(line):
    """The heading text when the line is a section heading, else None."""
    stripped = line.strip()
    match = MD_HEADING.match(stripped)
    if match:
        return match.group(1).strip()
    letters = re.sub(r"[^A-Za-z]", "", stripped)
    if len(letters) >= 4 and stripped.upper() == stripped and not URL.search(stripped):
        if not BULLET.match(stripped):
            return stripped
    return None


def normalize_url(url):
    url = url.strip().lower()
    url = re.sub(r"^[a-z]+://", "", url)
    url = re.sub(r"^www\.", "", url)
    url = re.sub(r"(\.git)?/*$", "", url)
    return url


def date_range(text):
    """(start, end) as (year, month) tuples from text such as "(Jan 2026 - Mar 2026)", or None."""
    match = DATE_RANGE.search(text)
    if match is None:
        return None
    start = (int(match.group(2)), _MONTHS[match.group(1)[:3].lower()])
    if match.group(3):
        end = (int(match.group(4)), _MONTHS[match.group(3)[:3].lower()])
    elif match.group(5):
        end = None  # ongoing
    else:
        end = start
    return start, end


def _bullet_items(lines):
    """Bulleted items, with indented wrapped lines joined to their bullet."""
    items = []
    wrapped = False
    for line in lines:
        if BULLET.match(line):
            items.append(line.strip())
            wrapped = True
        elif wrapped and line[:1] in (" ", "\t") and line.strip():
            items[-1] += " " + line.strip()
        else:
            wrapped = False
    return items


def _project_name(title):
    title = URL.sub("", title).strip()
    name = TITLE_END.split(title)[0].strip(" \t:(") or title
    # "Chess engine (Oct 2025)": a trailing bracket that holds a date is not part of the name
    bare = re.sub(r"\s*[(\[][^()\[\]]*\b(?:19|20)\d\d\b[^()\[\]]*[)\]]\s*$", "", name).strip()
    return bare or name


def _new_project(title_line):
    urls = URL.findall(title_line)
    return {
        "title_line": title_line.strip(),
        "name": _project_name(title_line),
        "url": urls[0] if urls else None,
        "lines": [],
        "dates": date_range(title_line),
    }


def _finish(project):
    project["bullets"] = _bullet_items(project.pop("lines"))
    project["bullet_texts"] = [BULLET.match(b).group(1) for b in project["bullets"]]
    return project


def parse_resume(text, repo_urls=()):
    """Split a resume into {"projects": [...], "info": {...}}.

    projects: name, title_line, url (verbatim or None), bullets (verbatim lines),
              bullet_texts (bullet text without the marker), dates ((y, m), (y, m) or None).
    info:     header lines and the other sections, verbatim, for the brief only.
    """
    lines = text.split("\n")
    header, sections, order = [], {}, []
    current = None
    for line in lines:
        heading = section_heading(line)
        if heading is not None:
            current = heading
            order.append(heading)
            sections[heading] = []
        elif current is None:
            header.append(line)
        else:
            sections[current].append(line)

    projects = []
    for heading in order:
        if "PROJECT" not in heading.upper():
            continue
        project = None
        for line in sections[heading]:
            if not line.strip():
                continue
            is_bullet = BULLET.match(line) is not None
            indented = line[:1] in (" ", "\t")
            if is_bullet or (indented and project is not None and project["lines"]):
                if project is not None:
                    project["lines"].append(line)
                continue
            if project is not None and project["url"] is None and not project["lines"] and URL.fullmatch(line.strip()):
                project["url"] = line.strip()  # link on its own line under the title
                continue
            if project is not None:
                projects.append(_finish(project))
            project = _new_project(line)
        if project is not None:
            projects.append(_finish(project))

    # Repository links given to the system but placed outside a PROJECTS section
    # (for example under EXPERIENCE) still become projects, found by their link.
    known = set(normalize_url(p["url"]) for p in projects if p["url"])
    for url in repo_urls:
        if normalize_url(url) in known:
            continue
        found = _find_by_link(lines, url)
        if found is not None:
            projects.append(found)
            known.add(normalize_url(url))

    names = set()
    for project in projects:
        base, n = project["name"], 2
        while project["name"] in names:
            project["name"] = "%s (%d)" % (base, n)
            n += 1
        names.add(project["name"])

    info = {"header": [l for l in header if l.strip()],
            "sections": [(h, [l for l in sections[h] if l.strip()]) for h in order if "PROJECT" not in h.upper()]}
    return {"projects": projects, "info": info}


def _find_by_link(lines, url):
    target = normalize_url(url)
    for index, line in enumerate(lines):
        if not any(normalize_url(u) == target for u in URL.findall(line)):
            continue
        title = line
        if not URL.sub("", line).strip() and index > 0:
            title = lines[index - 1]
        project = _new_project(title)
        project["url"] = url
        for following in lines[index + 1:]:
            if BULLET.match(following) or (following[:1] in (" ", "\t") and following.strip() and project["lines"]):
                project["lines"].append(following)
            else:
                break
        return _finish(project)
    return None


def handles(projects):
    """Account names from the project links (first path segment), e.g. gitforge.example/<handle>/repo."""
    found = []
    for project in projects:
        if project["url"]:
            parts = normalize_url(project["url"]).split("/")
            if len(parts) >= 3 and parts[1] not in found:
                found.append(parts[1])
    return found


def skills_lines(info):
    """The verbatim SKILLS section lines (job-related, no personal attributes)."""
    for heading, lines in info["sections"]:
        if "SKILL" in heading.upper():
            return lines
    return []
