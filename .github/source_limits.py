#!/usr/bin/env python3
"""Keep source files short and folders small.

No source file may end a change over 1,200 lines and no folder over 20
source files directly inside it, unless it was already that long or full:
a longer file may only shrink, until it is split by responsibility, and a
fuller folder may only lose files, until they are grouped into subfolders
by domain or responsibility.
Source is code, markup, styles, SQL, YAML, TOML, XML, TeX, notebooks (their
code cells, measured by the pre-commit hook only, since saved outputs can
hold licensed data), Unity shaders and UI, build and infrastructure files
and executable files without a suffix. Only the contents of changed source
files are read, so a blobless CI clone never fetches data. A moved file
keeps its length only when moved unchanged. Skipped: hidden tool config
(.name), node_modules/, vendor/, third_party/, docs/, *.min.*,
pnpm-lock.yaml and what .gitattributes marks linguist-vendored,
linguist-generated or linguist-documentation. Files a tool keeps in one
flat folder (migrations) can be marked flat-folder: they keep the line
limit but do not count toward their folder. Agents
read a long file in pieces and miss what is already in it, files grow
where agents work and flat folders hide what exists, so these limits are
checks rather than advice (user, 30 Nov 2026).
An AGENTS.md, in any folder but third-party ones, may not end a change over
150 lines or 12,000 characters unless it already was, and then only shrink:
every agent loads it into every call (user, 1 Dec 2026).

  python3 .github/source_limits.py       staged changes against HEAD
                                         (the pre-commit hook)
  python3 .github/source_limits.py BASE  HEAD against commit BASE (CI)
  exit 0 within the limits, 1 a file or folder over one, 2 a usage or
  Git error

Every AIFAA and personal repository carries an identical copy, formatted
to pass each repository's formatters; the master copy and its tests are in
the agent-setup repository's hooks/ folder.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import PurePosixPath

LINE_LIMIT = 1200
FOLDER_LIMIT = 20
AGENTS_NAME = "AGENTS.md"
# An AGENTS.md is checked in every folder but those holding others' code.
THIRD_PARTY_DIRS = {"node_modules", "vendor", "third_party", "thirdparty"}
AGENTS_LINE_LIMIT = 150
AGENTS_CHAR_LIMIT = 12_000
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
    ".sql",
    ".mk",
    ".yml",
    ".yaml",
    ".gradle",
    ".tex",
    ".sty",
    ".cls",
    ".toml",
    ".conf",
    ".properties",
    ".xml",
    ".ipynb",
    ".shader",
    ".cginc",
    ".hlsl",
    ".glsl",
    ".compute",
    ".jslib",
    ".jspre",
    ".uxml",
    ".uss",
    ".tss",
    ".asmdef",
    ".asmref",
}
EXECUTABLE_MODE = "100755"
REGULAR_FILE_MODES = {"100644", EXECUTABLE_MODE}
GENERATED_NAMES = {"pnpm-lock.yaml"}
SOURCE_NAMES = {
    "dockerfile",
    "makefile",
    "gnumakefile",
    "package.json",
    "tsconfig.json",
    "jsconfig.json",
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
FLAT_FOLDER_ATTRIBUTE = "flat-folder"
HINT = (
    f"Split a long file by responsibility into files of at most "
    f"{LINE_LIMIT} lines, and group a full folder's files into subfolders "
    f"of at most {FOLDER_LIMIT} by domain or responsibility, moving code in "
    "a commit of its own. Vendored or generated code: mark it "
    "linguist-vendored or linguist-generated in .gitattributes."
)


AGENTS_HINT = (
    f"Keep an {AGENTS_NAME} to what an agent cannot discover from the "
    "repository; move procedures, findings and history to the docs it "
    "links."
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
) -> list[tuple[str | None, str, str]]:
    """(old path, None when added; new path; new mode) of each changed
    regular file.

    Git's similarity rename detection reads the content of every added and
    deleted file, data included, so only exact moves (same content) are
    paired, from the tree entries alone. Submodule pointers and symbolic
    links are not files to measure.
    """
    args = ["diff", "--no-ext-diff", "-z", "--raw", "--no-renames"]
    args.append("--diff-filter=ADMT")
    args += ["--cached", old_rev] if staged else [old_rev, "HEAD"]
    fields = nul_split(git(*args))
    entries = []
    deleted: dict[str, list[str]] = {}
    for i in range(0, len(fields), 2):
        # ":old_mode new_mode old_sha new_sha status", then the path
        meta = fields[i].split(" ")
        old_mode, new_mode = meta[0][1:], meta[1]
        old_sha, new_sha, status = meta[2], meta[3], meta[4]
        path = fields[i + 1]
        if status == "D" and old_mode in REGULAR_FILE_MODES:
            deleted.setdefault(old_sha, []).append(path)
        elif new_mode in REGULAR_FILE_MODES:
            entries.append((status, old_mode, new_mode, new_sha, path))
    changes: list[tuple[str | None, str, str]] = []
    for status, old_mode, new_mode, new_sha, path in entries:
        old: str | None = None
        if status == "A" and deleted.get(new_sha):
            old = deleted[new_sha].pop(0)  # moved unchanged
        elif status != "A" and old_mode in REGULAR_FILE_MODES:
            old = path
        changes.append((old, path, new_mode))
    return changes


def is_source(path: str, mode: str) -> bool:
    """Whether a file is source, by its name and, for a file without a
    suffix, its executable bit (a script); never by reading it."""
    p = PurePosixPath(path)
    folders = {part.lower() for part in p.parts[:-1]}
    name = p.name.lower()
    if SKIPPED_DIRS & folders or name in GENERATED_NAMES:
        return False
    if name.startswith(".") or ".min." in name:  # tool config, minified
        return False
    if name in SOURCE_NAMES or name.startswith("dockerfile."):
        return True
    if name.startswith("tsconfig.") and name.endswith(".json"):
        return True
    if p.suffix.lower() in SOURCE_SUFFIXES:
        return True
    return not p.suffix and mode == EXECUTABLE_MODE


def text_lines(data: bytes) -> int:
    unterminated = 1 if data and not data.endswith(b"\n") else 0
    return data.count(b"\n") + unterminated


def notebook_code_lines(path: str, data: bytes) -> int:
    """Lines of a notebook's code cells: saved outputs and prose aside."""
    try:
        cells = json.loads(data)["cells"]
    except (ValueError, KeyError, TypeError) as error:
        message = f"{path} is not a readable notebook: {error}"
        raise GitError(message) from error
    total = 0
    for cell in cells:
        if cell.get("cell_type") == "code":
            source = cell.get("source", "")
            text = "".join(source) if isinstance(source, list) else source
            total += text_lines(text.encode())
    return total


def folder_of(path: str) -> str:
    return str(PurePosixPath(path).parent)


class Snapshot:
    """The staged index (rev None) or a commit's tree."""

    def __init__(self, rev: str | None, staged_attributes: bool) -> None:
        self.rev = rev
        self.staged_attributes = staged_attributes
        self.skipped: dict[str, bool] = {}
        self.flat: dict[str, bool] = {}

    def blob(self, path: str) -> str:
        return f":{path}" if self.rev is None else f"{self.rev}:{path}"

    def read(self, path: str) -> bytes:
        return git("cat-file", "blob", self.blob(path))

    def line_count(self, path: str) -> int | None:
        """Lines like awk's NR (an unterminated last line counts).

        None for a binary file.
        """
        data = self.read(path)
        if b"\0" in data:
            return None
        if path.lower().endswith(".ipynb"):
            return notebook_code_lines(path, data)
        return text_lines(data)

    def files_in(self, folder: str) -> list[tuple[str, str]]:
        """(path, mode) of the files directly inside a folder ("." is the
        root)."""
        spec = [] if folder == "." else ["--", f"{folder}/"]
        if self.rev is None:
            entries = nul_split(git("ls-files", "-z", "-s", *spec))
        else:
            entries = nul_split(git("ls-tree", "-z", self.rev, *spec))
        files = []
        for entry in entries:
            # "mode sha stage" (index) or "mode type sha" (tree), tab, path
            info, path = entry.split("\t", 1)
            mode = info.split(" ")[0]
            if mode in REGULAR_FILE_MODES and folder_of(path) == folder:
                files.append((path, mode))
        return files

    def sources(self, files: list[tuple[str, str]]) -> list[str]:
        """The paths that are source: by name and mode, then attributes."""
        paths = [path for path, mode in files if is_source(path, mode)]
        self.read_attributes([p for p in paths if p not in self.skipped])
        return [path for path in paths if not self.skipped[path]]

    def folder_sources(self, folder: str) -> int:
        """Source files directly inside a folder, flat-folder ones aside."""
        sources = self.sources(self.files_in(folder))
        return len([path for path in sources if not self.flat[path]])

    def read_attributes(self, paths: list[str]) -> None:
        if not paths:
            return
        cached = ["--cached"] if self.staged_attributes else []
        attributes = [*NOT_SOURCE_ATTRIBUTES, FLAT_FOLDER_ATTRIBUTE]
        args = ["check-attr", *cached, "-z", "--stdin", *attributes]
        listing = "\0".join(paths).encode() + b"\0"
        fields = nul_split(git(*args, stdin=listing))
        for path in paths:
            self.skipped[path] = False
            self.flat[path] = False
        for i in range(0, len(fields), 3):
            path, attribute, value = fields[i], fields[i + 1], fields[i + 2]
            if value not in ("set", "true"):
                continue
            if attribute == FLAT_FOLDER_ATTRIBUTE:
                self.flat[path] = True
            else:
                self.skipped[path] = True


def agents_sizes(snapshot: Snapshot, path: str) -> tuple[int, int]:
    """(lines, characters) of an AGENTS.md."""
    data = snapshot.read(path)
    return text_lines(data), len(data.decode("utf-8", errors="replace"))


def agents_violations(
    old: Snapshot, new: Snapshot, changed: list[tuple[str | None, str, str]]
) -> list[tuple[str | None, str]]:
    """An AGENTS.md over a limit that it was not already over by as much."""
    found: list[tuple[str | None, str]] = []
    for was, path, _ in changed:
        p = PurePosixPath(path)
        folders = {part.lower() for part in p.parts[:-1]}
        if p.name != AGENTS_NAME or THIRD_PARTY_DIRS & folders:
            continue
        sizes = agents_sizes(new, path)
        had = agents_sizes(old, was) if was else (0, 0)
        limits = (AGENTS_LINE_LIMIT, AGENTS_CHAR_LIMIT)
        for size, before, limit, unit in zip(
            sizes,
            had,
            limits,
            ("lines", "characters"),
            strict=True,
        ):
            if size > limit and size > before:
                message = f"{path}: {size} {unit}, over the limit of {limit}"
                if before > limit:
                    message += f", and it may only shrink (had {before})"
                found.append((path, message))
    return found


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
        raise GitError(f"base commit {base} is not in this clone, fetch it")
    old = Snapshot(old_rev, staged)
    new = Snapshot(None if staged else "HEAD", staged)
    changed = changed_files(old_rev, staged)
    sources = set(new.sources([(path, mode) for _, path, mode in changed]))
    changes = [(was, path) for was, path, _ in changed if path in sources]
    found: list[tuple[str | None, str]] = []
    for was, path in changes:
        if not staged and path.lower().endswith(".ipynb"):
            continue  # saved outputs may hold licensed data: local only
        lines = new.line_count(path)
        if lines is None or lines <= LINE_LIMIT:
            continue
        had = old.line_count(was) if was else None
        if lines > (had or 0):
            message = f"{path}: {lines} lines, over the limit of {LINE_LIMIT}"
            if had:
                message += f", and a longer file may only shrink (had {had})"
            found.append((path, message))
    arrivals = set()  # folders gaining a file: added or moved in
    for was, path in changes:
        if was is None or folder_of(was) != folder_of(path):
            arrivals.add(folder_of(path))
    for folder in sorted(arrivals):
        count = new.folder_sources(folder)
        if count <= FOLDER_LIMIT:
            continue
        had = old.folder_sources(folder)
        if count > had:
            message = f"{folder}/: {count} source files directly inside"
            message += f", over the limit of {FOLDER_LIMIT}"
            if had > FOLDER_LIMIT:
                message += f", and a fuller folder may only shrink (had {had})"
            found.append((None, message))
    return found + agents_violations(old, new, changed)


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
    agents = [p for p, _ in found if p and p.split("/")[-1] == AGENTS_NAME]
    if len(agents) < len(found):
        print(HINT)
    if agents:
        print(AGENTS_HINT)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
