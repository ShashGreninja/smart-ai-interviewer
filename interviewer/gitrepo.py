"""Read-only git helpers. Everything is read from the branch main, never the working tree."""

import subprocess

TEXT_MODES = (b"100644", b"100755")


def git(repo_path, *args):
    """Run git in a repository and return its standard output as bytes."""
    done = subprocess.run(
        ["git", "-c", "safe.directory=*", "-C", repo_path] + list(args),
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    if done.returncode != 0:
        raise RuntimeError("git %s failed: %s" % (args[0], done.stderr.decode("utf-8", "replace").strip()))
    return done.stdout


def files(repo_path):
    """Paths of the regular files committed on main, sorted."""
    paths = []
    for entry in git(repo_path, "ls-tree", "-r", "-z", "main").split(b"\0"):
        meta, _tab, name = entry.partition(b"\t")
        if meta.split(b" ")[0] in TEXT_MODES:
            try:
                paths.append(name.decode("utf-8"))
            except UnicodeDecodeError:
                pass  # cannot be written in JSON, so it is never cited
    return sorted(paths)


def blob(repo_path, path):
    return git(repo_path, "cat-file", "blob", "main:" + path)


def lines_of(data):
    """Split file bytes into lines the way the harness counts them (\\n only)."""
    lines = data.split(b"\n")
    if lines and lines[-1] == b"":
        lines.pop()
    return [line.decode("utf-8", "replace").rstrip("\r") for line in lines]


def is_binary(data):
    return b"\0" in data[:8000]


def blame(repo_path, path, start, end):
    """[(commit sha, author email)] for each line start..end of a file on main."""
    out = git(repo_path, "blame", "--line-porcelain", "-L", "%d,%d" % (start, end), "main", "--", path)
    result, sha = [], None
    for line in out.decode("utf-8", "replace").split("\n"):
        if len(line) >= 40 and " " in line and all(ch in "0123456789abcdef" for ch in line[:40]):
            sha = line[:40]
        elif line.startswith("author-mail "):
            result.append((sha, line[len("author-mail "):].strip("<> ").lower()))
    return result


def commits(repo_path):
    """Commits on main, oldest first, with their line counts.

    Commit subjects are candidate-controlled text: callers treat them as data only.
    """
    raw = git(
        repo_path, "log", "main", "--reverse", "--numstat",
        "--format=%x1e%H%x1f%at%x1f%aI%x1f%an%x1f%ae%x1f%P%x1f%s",
    ).decode("utf-8", "replace")
    result = []
    for chunk in raw.split("\x1e"):
        if not chunk.strip():
            continue
        head, _nl, stats = chunk.partition("\n")
        sha, ts, iso, name, email, parents, subject = head.split("\x1f", 6)
        added = deleted = 0
        changed = []
        for line in stats.split("\n"):
            parts = line.split("\t")
            if len(parts) != 3:
                continue
            a, d, path = parts
            added += int(a) if a.isdigit() else 0
            deleted += int(d) if d.isdigit() else 0
            changed.append(path)
        result.append({
            "sha": sha, "timestamp": int(ts), "date": iso[:10], "author_name": name,
            "author_email": email.lower(), "merge": len(parents.split()) > 1, "subject": subject,
            "added": added, "deleted": deleted, "files": changed,
        })
    return result
