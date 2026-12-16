"""Print a WCAG contrast audit for every supported KlipperScreen theme.

Usage: python3 scripts/check_contrast.py
Exit status is non-zero if any text pair falls below WCAG AA (4.5:1).
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from ks_includes.afc_lite.palettes import (  # noqa: E402
    AA_NORMAL_TEXT,
    THEME_PALETTES,
    audit_high_contrast,
    audit_palette,
)


def main() -> int:
    failures = 0
    sections = [(name, audit_palette(name)) for name in THEME_PALETTES]
    sections.append(("high-contrast mode", audit_high_contrast()))
    for name, rows in sections:
        print(f"\n== {name} ==")
        for label, ratio in rows:
            ok = ratio >= AA_NORMAL_TEXT
            failures += 0 if ok else 1
            print(f"  {'PASS' if ok else 'FAIL'}  {ratio:5.2f}:1  {label}")
    print(f"\n{failures} failing pair(s).")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
