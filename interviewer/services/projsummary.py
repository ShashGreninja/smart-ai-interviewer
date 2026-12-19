"""Service 3: project summarisation.

Part 1 (here, deterministic): a repository index built from the files on main:
languages, manifests, entry points, tests and the README. Part 2 (milestone 2)
adds one model call that writes the overview and key decisions from this index.
"""

import os
import re

LANGUAGES = {
    ".py": "Python", ".js": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript", ".ts": "TypeScript",
    ".tsx": "TypeScript", ".jsx": "JavaScript", ".java": "Java", ".kt": "Kotlin", ".c": "C", ".h": "C/C++",
    ".cc": "C++", ".cpp": "C++", ".hpp": "C++", ".cxx": "C++", ".go": "Go", ".rs": "Rust", ".rb": "Ruby",
    ".php": "PHP", ".cs": "C#", ".swift": "Swift", ".scala": "Scala", ".sh": "Shell", ".sql": "SQL",
    ".html": "HTML", ".css": "CSS", ".dart": "Dart", ".lua": "Lua", ".r": "R",
}
MANIFESTS = (
    "package.json", "pyproject.toml", "setup.py", "setup.cfg", "requirements.txt", "Pipfile", "Makefile",
    "CMakeLists.txt", "pom.xml", "build.gradle", "build.gradle.kts", "Cargo.toml", "go.mod", "Gemfile",
    "composer.json", "Dockerfile", "docker-compose.yml", "build.sh",
)
TEST_PATH = re.compile(
    r"(^|/)(tests?|__tests__|spec|specs)/|(^|/)test_[^/]*$|_test\.[^/]+$|\.(test|spec)\.[^/]+$|Tests?\.(java|kt|cs)$",
    re.IGNORECASE,
)
TEST_PATTERNS = {
    "Python": [re.compile(r"^\s*(?:async\s+)?def\s+test\w*\s*\(")],
    "JavaScript": [re.compile(r"^\s*(?:it|test)(?:\.\w+)?\s*\(\s*['\"`]")],
    "TypeScript": [re.compile(r"^\s*(?:it|test)(?:\.\w+)?\s*\(\s*['\"`]")],
    "Java": [re.compile(r"@Test\b"), re.compile(r"^\s*(?:public\s+|private\s+|protected\s+)?(?:static\s+)?void\s+test\w*\s*\(")],
    "Kotlin": [re.compile(r"@Test\b")],
    "C++": [re.compile(r"^\s*TEST(?:_F|_P)?\s*\("), re.compile(r"^\s*(?:static\s+)?void\s+test_?\w*\s*\(\s*(?:void)?\s*\)")],
    "C": [re.compile(r"^\s*(?:static\s+)?void\s+test_?\w*\s*\(\s*(?:void)?\s*\)")],
    "C/C++": [re.compile(r"^\s*TEST(?:_F|_P)?\s*\("), re.compile(r"^\s*(?:static\s+)?void\s+test_?\w*\s*\(\s*(?:void)?\s*\)")],
    "Go": [re.compile(r"^\s*func\s+Test\w*\s*\(")],
    "Rust": [re.compile(r"#\[test\]")],
}
# Test totals printed by common runners, read from the run output.
RUN_TOTALS = (
    re.compile(r"^Ran (\d+) tests? in", re.MULTILINE),                 # python unittest
    re.compile(r"^# tests (\d+)\s*$", re.MULTILINE),                   # node:test / TAP
    re.compile(r"^Tests run: (\d+)", re.MULTILINE),                    # JUnit
    re.compile(r"^\s*(\d+) passed\b", re.MULTILINE),                   # pytest-ish
    re.compile(r"^\s*Tests:\s+(?:\d+ \w+, )*(\d+) total", re.MULTILINE),  # jest
)
RUN_PER_TEST = re.compile(r"^(?:PASS|FAIL|ok \d+|not ok \d+)\b.*$|^.* \.\.\. (?:ok|FAIL|ERROR|skipped.*)$", re.MULTILINE)
MAX_INDEX_BYTES = 400000


def language_of(path):
    return LANGUAGES.get(os.path.splitext(path)[1].lower())


def build_index(repo, store):
    """A deterministic summary of one repository: everything later services need to cite."""
    from .. import gitrepo
    paths = gitrepo.files(store.repo_paths[repo])
    languages = {}
    tests = []
    for path in paths:
        lang = language_of(path)
        lines = store.file_lines(repo, path)
        if lines is None:
            continue
        if lang:
            languages[lang] = languages.get(lang, 0) + len(lines)
        if TEST_PATH.search(path):
            count, first = _count_tests(lines, lang)
            tests.append({"path": path, "count": count, "first_line": first, "lines": len(lines)})
    readmes = [p for p in paths if "/" not in p and p.lower().startswith("readme")]
    manifests = [p for p in paths if os.path.basename(p) in MANIFESTS]
    main_lang = max(sorted(languages), key=lambda k: languages[k]) if languages else None
    return {
        "repo": repo,
        "files": paths,
        "languages": languages,
        "main_language": main_lang,
        "readme": readmes[0] if readmes else None,
        "manifests": manifests,
        "test_files": tests,
        "test_count": sum(t["count"] for t in tests),
    }


def _count_tests(lines, lang):
    patterns = TEST_PATTERNS.get(lang or "", [])
    for pattern in patterns:  # first pattern that finds anything wins (avoids double counting)
        hits = [i for i, line in enumerate(lines, 1) if pattern.search(line)]
        if hits:
            return len(hits), hits[0]
    return 0, None


def run_test_total(text):
    """(total, quote) from a run output: a runner's total line, or else the per-test lines counted."""
    if not text:
        return None, None
    for pattern in RUN_TOTALS:
        found = pattern.findall(text)
        if found:
            match = list(pattern.finditer(text))[-1]
            return sum(int(n) for n in found), match.group(0).strip()
    per_test = RUN_PER_TEST.findall(text)
    if per_test:
        return len(per_test), per_test[0].strip()
    return None, None
