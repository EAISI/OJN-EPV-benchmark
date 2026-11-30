# OJN-EPV-benchmark

What an agent cannot read from the code. The owner's shared agent policy applies on top of this file.

## Source limits

- No source file ends a change over 1,200 lines and no folder over 20 source files directly inside; one already
  over may change but only shrink. Owner rule (shared agent policy, 30 Nov 2026): agents read long files in pieces
  and miss what is already there, and flat folders hide what exists.
- `.github/source_limits.py` enforces it in the pre-commit hook and in CI. Run `python3 .github/source_limits.py`
  before committing and `python3 .github/source_limits.py origin/main` before pushing.
- Split by responsibility and move code in a commit of its own (an unchanged move keeps its old length). Mark
  generated or vendored code `linguist-generated` / `linguist-vendored` in `.gitattributes`, and a folder a tool
  requires to be flat `flat-folder`.
