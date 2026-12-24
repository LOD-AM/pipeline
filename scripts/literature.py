#!/usr/bin/env python3
"""Literature for the converter (ingest#12, ingest#14): FaBiO records from the owner's public Zotero group.

The owner moved the LOD-AM entries into a public group library (no API key needed):
https://www.zotero.org/groups/6765723/lod-am/library. literature.zotero_key is the Zotero
citation key (ingest#12). Patterns: knowledge-graph CONVENTIONS.md ("Literature").

IRIs (LOD-AM/planning#70): every publication is <base>pub/<literature.id_uuid>, with or without a
DOI (the DOI is prism:doi); a chapter's book is <publication>/book. Authors and editors are one
string each (dc:creator, dc:contributor; "Family, Given; Family, Given" in Zotero's order, Zotero's
"others" as a final "et al."), the journal is prism:publicationName: no person or journal resources.

English titles (knowledge-graph CONVENTIONS.md "Literature", knowledge-graph#60) are lines in Zotero's field "Extra":
  English title: …                              the publisher's own  -> dcterms:alternative "…"@en
  English title (translated for LOD-AM): …      our translation      -> rdfs:label "…"@en
A line that says "(translated for LOD-AM, please check)" is not converted until the owner has checked it.

Offline: reads only the snapshot written by the fetch stage (scripts/fetch_zotero.py,
`make fetch`) and never contacts Zotero (planning#5).

Writes (mode `map`, materialize stage: needed before the views are built)
  <out>/publication.csv  zotero_key,publication_iri: loaded into the build database, so the
                         R2RML views can link finds and analyses to their publication (P70i)
Writes (mode `records`, enrich stage)
  <out>/literature.ttl   FaBiO records (publications and the books that contain chapters)
Usage: scripts/literature.py map|records <out dir> <psql command ...>
Every citation key of the database must be in the group; the script fails otherwise.
"""
import csv
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GROUP = 6765723
CACHE = ROOT / ".cache" / "zotero" / f"group-{GROUP}.json"
BASE = "https://w3id.org/lod-am/id/"
FABIO_CLASS = {"journalArticle": "JournalArticle", "book": "Book", "bookSection": "BookChapter",
               "thesis": "Thesis", "conferencePaper": "ConferencePaper",
               "preprint": "Preprint", "dataset": "Dataset"}
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
OTHERS = ("others", "et al.", "u. a.")      # how Zotero entries say "and others"


# (translated for LOD-AM) or (translated for LOD-AM, please check) or nothing = the publisher's own title
ENGLISH = re.compile(r"English title(?:\s*\((translated for LOD-AM)(,\s*please check)?\))?\s*:\s*(\S.*)", re.I)


def english_title(extra, key):
    """The English title in Zotero's "Extra" -> (its triple or None, a note for the log or None).

    The publisher's own title replaces a translation; two of a kind stop the run, because the
    record would have two titles and nothing says which one is right."""
    own, ours, unchecked = [], [], 0
    odd = []
    for line in (x.strip() for x in extra.splitlines()):
        if not line.lower().startswith("english title"):
            continue
        m = ENGLISH.fullmatch(line)
        if not m:
            odd.append(line)
        elif not m[1]:
            own.append(m[3])
        elif m[2]:
            unchecked += 1
        else:
            ours.append(m[3])
    if len(own) > 1 or len(ours) > 1:
        sys.exit(f"FAIL: more than one English title of the same kind in Zotero's Extra ({key})")
    note = f"{key}: line not understood: {odd[0]}" if odd else "unchecked" if unchecked and not own and not ours else None
    if own:
        return f"    dcterms:alternative {lit(own[0])}@en", note
    if ours:
        return f"    rdfs:label {lit(ours[0])}@en", note
    return None, note


def lit(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ").strip() + '"'


def doi_of(d):
    return re.sub(r"^(https?://(dx\.)?doi\.org/|doi:)", "", (d.get("DOI") or "").strip(), flags=re.I)


def names(creators, kind):
    """The creators of one kind (author, editor) as one string in Zotero's order, or None."""
    out, others = [], False
    for c in creators:
        if c.get("creatorType") != kind:
            continue
        fam = (c.get("lastName") or c.get("name") or "").strip()
        giv = (c.get("firstName") or "").strip()
        if fam.lower() in OTHERS and not giv:
            others = True
        elif fam:
            out.append(f"{fam}, {giv}" if giv else fam)
    if not out:
        return None
    return "; ".join(out + (["et al."] if others else []))


def main(mode, out, psql):
    if not CACHE.exists():
        sys.exit(f"FAIL: no Zotero snapshot ({CACHE.relative_to(ROOT)}); run `make fetch`")
    items = json.loads(CACHE.read_text(encoding="utf-8"))
    pubs = {i["data"]["citationKey"]: i["data"] for i in items
            if i["data"]["itemType"] not in ("attachment", "note") and i["data"].get("citationKey")}
    lines = subprocess.run(psql + ["-At", "-F", "\t", "-c", "SELECT zotero_key, id_uuid FROM cau.literature ORDER BY 1"],
                           check=True, capture_output=True, text=True).stdout.splitlines()
    uuids = dict(line.split("\t") for line in lines if line)
    bad = [k for k, u in uuids.items() if not UUID.fullmatch(u)]
    if bad:
        sys.exit(f"FAIL: literature rows without a lower-case id_uuid: {bad}")
    missing = [k for k in uuids if k not in pubs]
    if missing:
        sys.exit(f"FAIL: citation keys not in the Zotero group: {missing}")

    t = ["@prefix fabio: <http://purl.org/spar/fabio/> .", "@prefix prism: <http://prismstandard.org/namespaces/basic/2.0/> .",
         "@prefix dcterms: <http://purl.org/dc/terms/> .", "@prefix dc: <http://purl.org/dc/elements/1.1/> .",
         "@prefix crm: <http://www.cidoc-crm.org/cidoc-crm/> .", "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .",
         "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .", ""]
    rows, notes, english = [], [], 0
    for key, u in uuids.items():
        d = pubs[key]
        iri = f"{BASE}pub/{u}"
        rows.append((key, iri))
        cls = FABIO_CLASS.get(d["itemType"])
        if not cls:
            sys.exit(f"FAIL: no FaBiO class for Zotero type {d['itemType']} ({key})")
        p = [f"<{iri}> a fabio:{cls}, crm:E31_Document", f"    dcterms:title {lit(d.get('title') or key)}",
             f"    dcterms:identifier {lit(key)}"]                     # the citation key (ingest#12)
        title, note = english_title(d.get("extra") or "", key)
        if title:
            p.append(title)
            english += 1
        if note:
            notes.append(note)
        year = re.search(r"\b(\d{4})\b", d.get("date") or "")
        if year:
            p.append(f'    fabio:hasPublicationYear "{year.group(1)}"^^xsd:gYear')
        doi = doi_of(d)
        if doi:
            p.append(f"    prism:doi {lit(doi)}")
        creators = d.get("creators", [])
        authors = names(creators, "author")
        if authors:
            p.append(f"    dc:creator {lit(authors)}")
        editors = names(creators, "editor")
        if editors and d["itemType"] != "bookSection":            # a chapter's editors are the book's
            p.append(f"    dc:contributor {lit(editors)}")
        pages = (d.get("pages") or "").strip()
        m = re.fullmatch(r"(\w+)\s*[-–—]\s*(\w+)", pages)
        if m:
            p += [f"    prism:startingPage {lit(m.group(1))}", f"    prism:endingPage {lit(m.group(2))}"]
        elif pages:
            p.append(f"    prism:pageRange {lit(pages)}")
        for field, prop in (("volume", "prism:volume"), ("issue", "prism:issueIdentifier"), ("ISBN", "prism:isbn"),
                            ("publisher", "dcterms:publisher")):
            if (d.get(field) or "").strip():
                p.append(f"    {prop} {lit(d[field])}")
        if d["itemType"] == "journalArticle" and (d.get("publicationTitle") or "").strip():
            p.append(f"    prism:publicationName {lit(d['publicationTitle'])}")
        if d["itemType"] == "bookSection" and (d.get("bookTitle") or "").strip():
            book = f"{iri}/book"
            p.append(f"    dcterms:isPartOf <{book}>")
            b = [f"<{book}> a fabio:Book, crm:E31_Document", f"    dcterms:title {lit(d['bookTitle'])}"]
            if year:
                b.append(f'    fabio:hasPublicationYear "{year.group(1)}"^^xsd:gYear')
            if editors:
                b.append(f"    dc:contributor {lit(editors)}")
            t.append(" ;\n".join(b) + " .\n")
        t.append(" ;\n".join(p) + " .\n")

    out.mkdir(parents=True, exist_ok=True)
    if mode == "map":
        with open(out / "publication.csv", "w", newline="", encoding="utf-8") as f:
            csv.writer(f, lineterminator="\n").writerows(rows)
        print(f"literature: {len(rows)} citation keys -> publication IRIs")
    else:
        (out / "literature.ttl").write_text("\n".join(t), encoding="utf-8")
        print(f"literature: {len(rows)} publications, {english} with an English title, "
              f"{notes.count('unchecked')} translations not yet checked by the owner (left out)")
        for n in notes:
            if n != "unchecked":
                print(f"  warning: English title of {n}")


if __name__ == "__main__":
    if len(sys.argv) < 4 or sys.argv[1] not in ("map", "records"):
        sys.exit(__doc__)
    main(sys.argv[1], Path(sys.argv[2]), sys.argv[3:])
