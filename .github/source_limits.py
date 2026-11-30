#!/usr/bin/env python3
"""Keep source files short and folders small.

No source file may end a change over 1,200 lines and no folder over 20
source files directly inside it, unless it was already that long or full:
a longer file may only shrink, until it is split by responsibility, and a
fuller folder may only lose files, until they are grouped into subfolders
by domain or responsibility. A renamed file keeps the length it had.
Skipped: node_modules/, vendor/, third_party/, docs/, *.min.* and what
.gitattributes marks linguist-vendored, linguist-generated or
linguist-documentation. Agents read a long file in pieces and miss what
is already in it, files grow where agents work and flat folders hide what
exists, so these limits are checks rather than advice (user, 30 Nov 2026).

  python3 .github/source_limits.py       staged changes against HEAD
                                         (the pre-commit hook)
  python3 .github/source_limits.py BASE  HEAD against commit BASE (CI)
  exit 0 within the limits, 1 a file or folder over one, 2 a usage or
  Git error

Every AIFAA repository carries an identical copy, formatted to pass each
repository's formatters; the master copy and its tests are in the
agent-setup repository's hooks/ folder.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import PurePosixPath

LINE_LIMIT = 1200
FOLDER_LIMIT = 20
SOURCE_SUFFIXES = {
    ".py",
    ".pyi",
    ".pyx",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".mts",
    ".cts",
    ".vue",
    ".svelte",
    ".html",
    ".htm",
    ".css",
    ".scss",
    ".sass",
    ".less",
    ".cs",
    ".java",
    ".kt",
    ".kts",
    ".scala",
    ".swift",
    ".m",
    ".mm",
    ".go",
    ".rs",
    ".c",
    ".h",
    ".cc",
    ".cpp",
    ".cxx",
    ".hpp",
    ".hh",
    ".rb",
    ".php",
    ".lua",
    ".r",
    ".jl",
    ".sh",
    ".bash",
    ".zsh",
    ".ps1",
    ".tf",
    ".hcl",
    ".dockerfile",
}
SKIPPED_DIRS = {
    "node_modules",
    "vendor",
    "third_party",
    "thirdparty",
    "docs",
    "doc",
}
NOT_SOURCE_ATTRIBUTES = [
    "linguist-vendored",
    "linguist-generated",
    "linguist-documentation",
]
HINT = (
    f"Split a long file by responsibility into files of at most "
    f"{LINE_LIMIT} lines, and group a full folder's files into subfolders "
    f"of at most {FOLDER_LIMIT} by domain or responsibility, moving code in "
    "a commit of its own. Vendored or generated code: mark it "
    "linguist-vendored or linguist-generated in .gitattributes."
)


class GitError(Exception):
    pass


def git(*args: str, stdin: bytes = b"") -> bytes:
    command = ["git", *args]
    result = subprocess.run(command, input=stdin, capture_output=True)
    if result.returncode != 0:
        error = result.stderr.decode(errors="replace").strip()
        raise GitError(f"{' '.join(command)}: {error}")
    return result.stdout


def resolves(rev: str) -> bool:
    command = ["git", "rev-parse", "--verify", "-q", f"{rev}^{{commit}}"]
    return subprocess.run(command, capture_output=True).returncode == 0


def nul_split(data: bytes) -> list[str]:
    return data.decode().split("\0")[:-1]


def changed_files(
    old_rev: str,
    staged: bool,
) -> list[tuple[str | None, str]]:
    """(old path, None when added; new path) of each changed file."""
    args = ["diff", "--no-ext-diff", "-z", "--name-status", "-M"]
    args.append("--diff-filter=AMR")
    args += ["--cached", old_rev] if staged else [old_rev, "HEAD"]
    fields = nul_split(git(*args))
    changes: list[tuple[str | None, str]] = []
    i = 0
    while i < len(fields):
        status = fields[i]
        if status.startswith("R"):
            changes.append((fields[i + 1], fields[i + 2]))
            i += 3
        else:
            old = fields[i + 1] if status == "M" else None
            changes.append((old, fields[i + 1]))
            i += 2
    return changes


def is_source(path: str) -> bool:
    p = PurePosixPath(path)
    name = p.name.lower()
    dockerfile = name == "dockerfile" or name.startswith("dockerfile.")
    if p.suffix.lower() not in SOURCE_SUFFIXES and not dockerfile:
        return False
    if ".min." in name:
        return False
    folders = {part.lower() for part in p.parts[:-1]}
    return not SKIPPED_DIRS & folders


def folder_of(path: str) -> str:
    return str(PurePosixPath(path).parent)


class Snapshot:
    """The staged index (rev None) or a commit's tree."""

    def __init__(self, rev: str | None, staged_attributes: bool) -> None:
        self.rev = rev
        self.staged_attributes = staged_attributes
        self.skipped: dict[str, bool] = {}

    def blob(self, path: str) -> str:
        return f":{path}" if self.rev is None else f"{self.rev}:{path}"

    def line_count(self, path: str) -> int | None:
        """Lines like awk's NR (an unterminated last line counts).

        None for a binary file.
        """
        data = git("cat-file", "blob", self.blob(path))
        if b"\0" in data:
            return None
        unterminated = 1 if data and not data.endswith(b"\n") else 0
        return data.count(b"\n") + unterminated

    def files_in(self, folder: str) -> list[str]:
        """The files directly inside a folder ("." is the root)."""
        spec = [] if folder == "." else ["--", f"{folder}/"]
        if self.rev is None:
            paths = nul_split(git("ls-files", "-z", *spec))
        else:
            entries = nul_split(git("ls-tree", "-z", self.rev, *spec))
            paths = []
            for entry in entries:
                info, path = entry.split("\t", 1)
                if info.split(" ")[1] == "blob":
                    paths.append(path)
        return [path for path in paths if folder_of(path) == folder]

    def sources(self, paths: list[str]) -> list[str]:
        """The paths that are source: not skipped by name or attribute."""
        paths = [path for path in paths if is_source(path)]
        self.mark_skipped([p for p in paths if p not in self.skipped])
        return [path for path in paths if not self.skipped[path]]

    def mark_skipped(self, paths: list[str]) -> None:
        if not paths:
            return
        cached = ["--cached"] if self.staged_attributes else []
        attributes = NOT_SOURCE_ATTRIBUTES
        args = ["check-attr", *cached, "-z", "--stdin", *attributes]
        listing = "\0".join(paths).encode() + b"\0"
        fields = nul_split(git(*args, stdin=listing))
        for path in paths:
            self.skipped[path] = False
        for i in range(0, len(fields), 3):
            if fields[i + 2] in ("set", "true"):
                self.skipped[fields[i]] = True


def empty_tree() -> str:
    return git("hash-object", "-t", "tree", "--stdin").decode().strip()


def violations(base: str | None) -> list[tuple[str | None, str]]:
    """(file path or None, message) for every file or folder over a limit."""
    staged = base is None
    if base is None:
        old_rev = "HEAD" if resolves("HEAD") else empty_tree()
    elif resolves(base):
        old_rev = base
    else:
        raise GitError(f"base commit {base} is not in this clone; fetch it")
    old = Snapshot(old_rev, staged)
    new = Snapshot(None if staged else "HEAD", staged)
    changes = changed_files(old_rev, staged)
    sources = set(new.sources([path for _, path in changes]))
    changes = [(was, path) for was, path in changes if path in sources]
    found: list[tuple[str | None, str]] = []
    for was, path in changes:
        lines = new.line_count(path)
        if lines is None or lines <= LINE_LIMIT:
            continue
        had = old.line_count(was) if was else None
        if lines > (had or 0):
            message = f"{path}: {lines} lines; the limit is {LINE_LIMIT}"
            if had:
                message += f", and a longer file may only shrink (had {had})"
            found.append((path, message))
    arrivals = set()  # folders gaining a file: added or moved in
    for was, path in changes:
        if was is None or folder_of(was) != folder_of(path):
            arrivals.add(folder_of(path))
    for folder in sorted(arrivals):
        count = len(new.sources(new.files_in(folder)))
        if count <= FOLDER_LIMIT:
            continue
        had = len(old.sources(old.files_in(folder)))
        if count > had:
            message = f"{folder}/: {count} source files directly inside"
            message += f"; the limit is {FOLDER_LIMIT}"
            if had > FOLDER_LIMIT:
                message += f", and a fuller folder may only shrink (had {had})"
            found.append((None, message))
    return found


def main(argv: list[str]) -> int:
    if len(argv) > 1 or (argv and argv[0].startswith("-")):
        print(__doc__, file=sys.stderr)
        return 2
    try:
        root = git("rev-parse", "--show-toplevel").decode().strip()
        os.chdir(root)
        found = violations(argv[0] if argv else None)
    except GitError as error:
        print(f"source_limits: {error}", file=sys.stderr)
        return 2
    annotate = os.environ.get("GITHUB_ACTIONS") == "true"
    for path, message in found:
        if annotate:
            where = f" file={path}" if path else ""
            print(f"::error{where}::{message}")
        else:
            print(message)
    if found:
        print(HINT)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
