#!/usr/bin/env python3
"""Has anything changed since the live release? (planning#6, scheduled runs)

Compares the inputs a release would be built from with those in out/release/manifest.json:
the database snapshot (sha256 of out/snapshots/latest.sql), the pipeline commit, the
knowledge-graph commit and the Zotero library version. The release flag
(cau.literature.released_on, planning#27) is part of the snapshot. A date in the future schedules a
release (publish.sh), and its arrival changes none of these inputs: so a date that was still ahead when
the live release was made and has come since counts as a change too.

Writes one line to out/run-decision.txt, read by deploy/run.sh:
  changed: <what changed>     a release run is needed
  unchanged: <inputs>         the live release already reflects these inputs
Exits 0 either way; a missing snapshot is an error (run `make snapshot` first).
Usage: scripts/stages/changed.py      (env: KG=../knowledge-graph)
"""
import json
import os
import re
import subprocess
import sys
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
KG = Path(os.environ.get("KG", ROOT.parent / "knowledge-graph")).resolve()
SNAP = ROOT / "out" / "snapshots" / "latest.sql"
ZOTERO = ROOT / ".cache" / "zotero" / "group-6765723.version"
MANIFEST = ROOT / "out" / "release" / "manifest.json"
DECISION = ROOT / "out" / "run-decision.txt"


def git(repo, *args):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def release_dates(sql):
    """{citation key: released_on} from the snapshot's COPY block of cau.literature (pg_dump's plain format)"""
    dates, columns = {}, None
    with open(sql, encoding="utf-8") as f:
        for line in f:
            if columns is None:
                m = re.match(r"COPY cau\.literature \((.*)\) FROM stdin;", line)
                if m:
                    columns = [c.strip(' "') for c in m[1].split(",")]
                    if "released_on" not in columns or "zotero_key" not in columns:
                        break
            elif line.startswith("\\."):
                return dates
            else:
                row = dict(zip(columns, line.rstrip("\n").split("\t")))
                if row["released_on"] != "\\N":
                    dates[row["zotero_key"]] = date.fromisoformat(row["released_on"])
    sys.exit(f"FAIL: no release dates (cau.literature.released_on) found in {sql}")


def main():
    if not SNAP.exists():
        sys.exit("FAIL: no snapshot (out/snapshots/latest.sql); run `make snapshot` first")
    meta = json.loads(SNAP.resolve().with_suffix(".json").read_text())
    now = {"snapshot": meta["sha256"], "pipeline": git(ROOT, "rev-parse", "HEAD"),
           "knowledge_graph": git(KG, "rev-parse", "HEAD"),
           "zotero": int(ZOTERO.read_text()) if ZOTERO.exists() else None}
    if not MANIFEST.exists():
        decision = "changed: no release yet"
    else:
        m = json.loads(MANIFEST.read_text())
        live = {"snapshot": m["source"].get("sha256"), "pipeline": m["pipeline"]["commit"],
                "knowledge_graph": m["knowledge_graph"]["commit"], "zotero": m["zotero"]["library_version"]}
        diff = [f"{k} {str(live[k])[:12]} → {str(now[k])[:12]}" for k in now if now[k] != live[k]]
        # UTC, as in the manifest and in publish.sh (current_date of the container's PostgreSQL)
        made, today = date.fromisoformat(m["created"][:10]), datetime.now(timezone.utc).date()
        due = sorted(k for k, d in release_dates(SNAP).items() if made < d <= today)
        if due:
            diff.append("release date reached: " + " ".join(due))
        if diff:
            decision = "changed: " + ", ".join(diff)
        else:
            decision = f"unchanged: snapshot {now['snapshot'][:12]}, pipeline {str(now['pipeline'])[:12]}"
    DECISION.parent.mkdir(parents=True, exist_ok=True)
    DECISION.write_text(decision + "\n", encoding="utf-8")
    print(decision)


if __name__ == "__main__":
    main()
