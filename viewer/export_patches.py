"""Write the Ibasho series (branch ibasho of a viewer tree) into viewer/patches, without Linden Lab's images.

    python viewer/export_patches.py [--src TREE]

`git format-patch` writes a binary change as two hunks: the new file, then the old one (so the patch can be
reversed). For the branding commit the old files are Linden Lab's Eye-in-Hand icons and logos, which Ibasho
mustn't ship, so this drops every second hunk. `git am` applies a binary patch without it. Run it instead of
format-patch whenever the series changes; it refuses a tree with uncommitted changes. Subjects say [PATCH], not
[PATCH n/m], so a longer series leaves the earlier patches' files as they were.

It then lists any place in the series' net change where an added line closes a block and the next context line
is an `else`: the shape of 0.2.5.45's bug, where code inserted before an `else` took that `else` for its own `if`.
The check is Kit's, from studio-quire/ibasho#1, run on the net change so a later patch's fix counts. A listing
isn't always wrong, so read each one.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
HUNK = re.compile(rb"^(literal|delta) \d+\r?$")


def strip_reverse_hunks(data: bytes) -> tuple[bytes, int]:
    lines = data.split(b"\n")
    out, i, dropped = [], 0, 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        i += 1
        if line.rstrip(b"\r") != b"GIT binary patch":
            continue
        # forward hunk: method line, data, blank line
        while i < len(lines):
            out.append(lines[i])
            i += 1
            if not lines[i - 1].rstrip(b"\r"):
                break
        # reverse hunk, if any: skip it and its blank line
        if i < len(lines) and HUNK.match(lines[i]):
            dropped += 1
            i += 1
            while i < len(lines) and lines[i].rstrip(b"\r"):
                i += 1
            i += 1
    return b"\n".join(out), dropped


def else_after_added_close(diff: str) -> list[str]:
    """Places in a diff where an added `}` is followed by an `else` in the context, as file and hunk."""
    found, file, hunk = [], "", ""
    lines = diff.split("\n")
    for i, line in enumerate(lines):
        if line.startswith("+++ "):
            file = line[4:].removeprefix("b/")
        elif line.startswith("@@"):
            hunk = line.split("@@")[1].strip()
        elif line.startswith("+") and line[1:].strip() == "}":
            j = i + 1
            while j < len(lines) and lines[j].startswith("\\"):
                j += 1
            if j < len(lines) and lines[j].startswith(" ") and lines[j].strip().startswith("else"):
                found.append(f"{file} {hunk}")
    return found


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    work = Path(os.environ.get("IBASHO_VIEWER_WORK") or HERE / "work")
    ap.add_argument("--src", default=str(work / "viewer-src"), help="the viewer tree (default: work/viewer-src)")
    a = ap.parse_args()
    src = Path(a.src)
    base = (HERE / "BASE").read_text().strip()
    if subprocess.run(["git", "-C", str(src), "status", "--porcelain", "--untracked-files=no"],
                      capture_output=True, text=True, check=True).stdout.strip():
        sys.exit(f"{src} has uncommitted changes: commit them to branch ibasho first")

    patches = HERE / "patches"
    for p in patches.glob("*.patch"):
        p.unlink()
    subprocess.run(["git", "-C", str(src), "format-patch", "-q", "-o", str(patches), "--zero-commit",
                    "--no-signature", "--no-numbered", f"{base}..ibasho"], check=True)
    total = 0
    for p in sorted(patches.glob("*.patch")):
        data, n = strip_reverse_hunks(p.read_bytes())
        if n:
            p.write_bytes(data)
            total += n
    print(f"{len(list(patches.glob('*.patch')))} patches in {patches}; dropped {total} reverse binary hunks")
    net = subprocess.run(["git", "-C", str(src), "diff", f"{base}..ibasho"], capture_output=True, text=True,
                         encoding="utf-8", errors="replace", check=True).stdout
    for where in else_after_added_close(net):
        print(f"check: {where} adds a closing brace just before an else; is that else still the right if's?")


if __name__ == "__main__":
    main()
