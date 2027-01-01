#!/usr/bin/env python3
"""English titles from Zotero's "Extra" (scripts/literature.py, english_title), on made-up entries.

Usage: scripts/test_literature.py        (make test-pipeline; no database, no network)
"""
import literature

OWN, OURS = "    dcterms:alternative ", "    rdfs:label "
CASES = [  # name, Extra, expected (triple, note)
    ("nothing in Extra", "", (None, None)),
    ("other lines only", "Added for LOD-AM, please check.\nDOI: 10.1/x", (None, None)),
    ("the publisher's own", "Added for LOD-AM.\nEnglish title: Old metal", (OWN + '"Old metal"@en', None)),
    ("a checked translation", "English title (translated for LOD-AM): Old metal", (OURS + '"Old metal"@en', None)),
    ("an unchecked translation stays out", "English title (translated for LOD-AM, please check): Old metal", (None, "unchecked")),
    ("the publisher's replaces ours", "English title (translated for LOD-AM): A\nEnglish title: B", (OWN + '"B"@en', None)),
    ("... also an unchecked one", "English title (translated for LOD-AM, please check): A\nEnglish title: B", (OWN + '"B"@en', None)),
    ("quotes and colons", 'English title: The "Klady" cemetery: metal', (OWN + '"The \\"Klady\\" cemetery: metal"@en', None)),
    ("another wording is not guessed", "English title in the issue: A hoard", (None, "k: line not understood: English title in the issue: A hoard")),
    ("an unknown remark is not the publisher's", "English title (translated): A", (None, "k: line not understood: English title (translated): A")),
    ("an empty title", "English title:", (None, "k: line not understood: English title:")),
]
bad = 0
for name, extra, want in CASES:
    got = literature.english_title(extra, "k")
    bad += got != want
    print(f"ok   {name}" if got == want else f"FAIL {name}: {got}")
try:
    literature.english_title("English title: A\nEnglish title: B", "k")
    print("FAIL two titles of the publisher were accepted")
    bad += 1
except SystemExit as e:
    print(f"ok   two titles of the publisher stop the run ({e})")
raise SystemExit(1 if bad else 0)
