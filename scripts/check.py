#!/usr/bin/env python3
"""Single pre-push check runner for KlipperScreen-AFC-Touch.

Usage:
    python scripts/check.py          # Full check (includes headless UI audit)
    python scripts/check.py --fast   # Skip headless Chrome UI audit
"""

import argparse
import os
import py_compile
import re
import shutil
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def iter_py_files():
    for folder in ("panels", "ks_includes", "scripts", "tests"):
        base = os.path.join(REPO, folder)
        if not os.path.isdir(base):
            continue
        for root, _, files in os.walk(base):
            for name in sorted(files):
                if name.endswith(".py"):
                    yield os.path.join(root, name)


def check_py_compile():
    errors = []
    count = 0
    for path in iter_py_files():
        count += 1
        try:
            py_compile.compile(path, doraise=True)
        except py_compile.PyCompileError as exc:
            errors.append(f"{os.path.relpath(path, REPO)}: {exc.msg}")
    if errors:
        return False, "\n".join(errors)
    return True, f"{count} files compiled"


def check_icon_parity():
    widgets_path = os.path.join(REPO, "ks_includes", "afc_lite", "widgets.py")
    preview_path = os.path.join(REPO, "preview", "index.html")
    with open(widgets_path, encoding="utf-8") as f:
        widgets = f.read()
    with open(preview_path, encoding="utf-8") as f:
        preview = f.read()

    # Extract kinds handled in _ActionIcon.on_draw (both `== "x"` and `in ("x", "y")`).
    gtk_block = widgets.split("class _ActionIcon", 1)[1].split("class _LaneCard", 1)[0]
    gtk_kinds = set(re.findall(r'self\.kind\s*==\s*"([a-z0-9_]+)"', gtk_block))
    for grp in re.findall(r'self\.kind\s+in\s*\(([^)]+)\)', gtk_block):
        gtk_kinds.update(re.findall(r'"([a-z0-9_]+)"', grp))
    # "prep" is the else branch in both implementations.
    gtk_kinds.add("prep")

    svg_block = preview.split("function actionIconSvg", 1)[1].split("function fontScaleRatio", 1)[0]
    svg_kinds = set(re.findall(r'kind\s*===\s*"([a-z0-9_]+)"', svg_block))
    svg_kinds.add("prep")

    # bypass and edit are intentionally drawn inline / only in GTK.
    ignore = {"bypass", "edit"}
    only_gtk = sorted((gtk_kinds - svg_kinds) - ignore)
    only_svg = sorted((svg_kinds - gtk_kinds) - ignore)
    if only_gtk or only_svg:
        parts = []
        if only_gtk:
            parts.append(f"missing in preview SVG: {', '.join(only_gtk)}")
        if only_svg:
            parts.append(f"missing in GTK _ActionIcon: {', '.join(only_svg)}")
        return False, "; ".join(parts)
    return True, f"in sync ({', '.join(sorted((gtk_kinds | svg_kinds) - ignore))})"


def check_readme_screenshots():
    readme_path = os.path.join(REPO, "README.md")
    with open(readme_path, encoding="utf-8") as f:
        readme = f.read()
    refs = set(re.findall(r"docs/screenshots/([A-Za-z0-9._-]+\.png)", readme))
    missing = sorted(r for r in refs if not os.path.isfile(os.path.join(REPO, "docs", "screenshots", r)))
    if missing:
        return False, f"missing files referenced in README.md: {', '.join(missing)}"
    return True, f"{len(refs)} referenced screenshots exist"


def run_cmd(cmd):
    proc = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True)
    tail = (proc.stdout + proc.stderr).strip().splitlines()
    summary = tail[-1] if tail else f"exit {proc.returncode}"
    return proc.returncode == 0, summary, proc.stdout + proc.stderr


def main():
    parser = argparse.ArgumentParser(description="Run pre-push checks for KlipperScreen-AFC-Touch.")
    parser.add_argument("--fast", action="store_true", help="Skip headless Chrome UI audit.")
    args = parser.parse_args()

    steps = [
        ("py_compile", check_py_compile),
        ("icon_parity", check_icon_parity),
        ("readme_images", check_readme_screenshots),
        ("unittest", lambda: run_cmd([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-q"])[:2]),
        ("contrast", lambda: run_cmd([sys.executable, "scripts/check_contrast.py"])[:2]),
    ]
    if shutil.which("node"):
        steps.append(("preview_js", lambda: run_cmd(["node", "--test", "tests/preview.test.cjs"])[:2]))
    else:
        steps.append(("preview_js", lambda: (True, "skipped (node not found)")))

    if not args.fast:
        steps.append(("ui_audit", lambda: run_cmd([sys.executable, "scripts/ui_check.py", "--audit"])[:2]))

    failed = 0
    t0 = time.monotonic()
    for name, fn in steps:
        st = time.monotonic()
        ok, msg = fn()
        dt = time.monotonic() - st
        tag = "PASS" if ok else "FAIL"
        print(f"[{tag}] {name:14} ({dt:4.1f}s)  {msg}")
        if not ok:
            failed += 1

    total = time.monotonic() - t0
    print(f"\nSummary: {len(steps) - failed}/{len(steps)} passed in {total:.1f}s.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
