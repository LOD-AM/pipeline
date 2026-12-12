#!/usr/bin/env python3
"""Export the records of one publication from the converter output (website#18).

The owner released single publications for the website (2026-11-17: the Arslantepe
dataset of hauptmann2002chemical). This writes only what that publication documents,
plus what those records point to; the rest of the database stays private.

Selection, starting from the publication (found by its citation key, dcterms:identifier):
  1. seeds: every resource with crm:P70i_is_documented_in the publication (finds, analyses);
  2. closure over outgoing links to LOD-AM resources (https://w3id.org/lod-am/id/...) and blank
     nodes: parts, samples, measurements, features, sites, places, phases, cultures,
     chronology systems, types and their broader concepts, labs, identifiers, time-spans,
     the publication (authors and journal are text on it, LOD-AM/planning#70), and the source
     publication of each chronology system (dcterms:source: bibliographic data only, never what
     is documented in it; owner 2026-11-19);
  3. a helper node <record>/<role> brings its record (e.g. a find without a feature points
     to its site's place, so the site comes along);
  4. the only incoming link followed is the sampling event of a selected sample
     (crmsci:O5_removed); the sample comes from one of the publication's analyses, and the event
     brings the sampled object (O3_sampled_from, outgoing). Never the incoming O3_sampled_from of
     a find: a find documented here can be analysed in another publication, and that sampling
     event would bring the other publication's analysis (helper-node rule). Nothing else incoming: a site or
     feature never pulls in further finds of other publications.
External resources (AAT, ChEBI, Wikidata, ROR, QUDT, ...) are kept as link targets only.

Usage: scripts/export_publication.py <out/release/lod-am.ttl> <citation-key> <dest.ttl> [<prefixes.ttl>]
   or: scripts/export_publication.py <lod-am.ttl> --each <outdir> <prefixes.ttl> <citation-key>...
       (one parse of the graph for all keys; writes <outdir>/<key>.tmp.ttl; stops at the first failure)
With knowledge-graph's tools/prefixes.ttl (scripts/stages/publish.sh passes it) the file uses the
canonical prefixes (crmsci:, afx:, qudt:, ...) instead of the ns1:, ns2: the converter output carries.
Their numbering changes from run to run, so without it a release with the same triples is a different
file every time (and the website gets a pull request for nothing, website#21).
The result is checked like the full output (scripts/export_publication.sh). Write it to out/
(private) first; it goes to the public website only as released by the owner.
"""
import sys
from collections import Counter

from rdflib import BNode, Graph, Literal, Namespace, URIRef
from rdflib.namespace import DCTERMS

CRM = Namespace("http://www.cidoc-crm.org/cidoc-crm/")
CRMSCI = Namespace("http://www.cidoc-crm.org/extensions/crmsci/")
BASE = "https://w3id.org/lod-am/id/"
SAMPLING_LINKS = (CRMSCI.O5_removed,)

def local(node):
    return isinstance(node, BNode) or (isinstance(node, URIRef) and str(node).startswith(BASE))


def export(g, key, dest, prefixes=None):
    pubs = [s for s in g.subjects(DCTERMS.identifier, Literal(key))]
    if len(pubs) != 1:
        sys.exit(f"FAIL: {len(pubs)} publications with citation key {key!r}")
    pub = pubs[0]
    seeds = set(g.subjects(CRM.P70i_is_documented_in, pub))
    if not seeds:
        sys.exit(f"FAIL: nothing is documented in {pub}")


    selected = set()
    todo = [pub, *seeds]
    while todo:
        node = todo.pop()
        if node in selected:
            continue
        selected.add(node)
        # A helper node <record>/<role> (e.g. a site's place, which finds without a feature point
        # to) brings its record along; the record contributes its outgoing links only.
        if isinstance(node, URIRef) and str(node).startswith(BASE) and str(node)[len(BASE):].count("/") >= 2:
            record = URIRef(BASE + "/".join(str(node)[len(BASE):].split("/")[:2]))
            if record not in selected and any(True for _ in g.predicate_objects(record)):
                todo.append(record)
        for o in g.objects(node, None):
            if local(o) and o not in selected:
                todo.append(o)
        # the source publication of a chronology system (also local since planning#70: pub/<uuid>)
        if isinstance(node, URIRef) and str(node).startswith(BASE + "chronology/"):
            for o in g.objects(node, DCTERMS.source):
                if o not in selected:
                    todo.append(o)
        for p in SAMPLING_LINKS:
            for s in g.subjects(p, node):
                if s not in selected:
                    todo.append(s)

    out = Graph(bind_namespaces="none")
    if prefixes:  # canonical prefixes; the serializer writes only those that are used
        for prefix, ns in sorted(Graph().parse(prefixes, format="turtle").namespaces(), key=lambda x: (x[0] == "lodam", x[0])):
            if prefix != "lodam":       # same namespace as ":"; one name per namespace
                out.bind(prefix, ns, override=True, replace=True)
    else:
        for prefix, ns in g.namespaces():
            out.bind(prefix, ns, override=True)
    for node in selected:
        for p, o in g.predicate_objects(node):
            out.add((node, p, o))

    # Guard: every selected record of a converted kind must come with its own triples
    kinds = Counter(str(n)[len(BASE):].split("/")[0] for n in selected
                    if isinstance(n, URIRef) and str(n).startswith(BASE) and str(n)[len(BASE):].count("/") == 1)
    # (local concepts such as :not_detected live in knowledge-graph data/vocab, not in the output)
    empty = [n for n in selected if isinstance(n, URIRef) and str(n).startswith(BASE) and "/" in str(n)[len(BASE):]
             and not any(True for _ in g.predicate_objects(n))]
    if empty:
        sys.exit(f"FAIL: {len(empty)} selected resources have no triples, e.g. {sorted(map(str, empty))[:3]}")
    if len(out) == 0:
        sys.exit("FAIL: empty export")

    # Privacy guard: no find or analysis of another publication may slip in. Every exported
    # analysis is documented in this publication; every exported find (or part) is, or was
    # sampled for an analysis that is.
    analysed = {o for a in seeds for smp in g.objects(a, URIRef("http://purl.allotrope.org/ontologies/property#AFX_0000399"))
                for st in g.subjects(CRMSCI.O5_removed, smp) for o in g.objects(st, CRMSCI.O3_sampled_from)}
    analysed |= {w for o in analysed for w in g.objects(o, CRM.P46i_forms_part_of)}
    for n in selected:
        if not isinstance(n, URIRef):
            continue
        kind = str(n)[len(BASE):].split("/")[0] if str(n).startswith(BASE) and str(n)[len(BASE):].count("/") == 1 else None
        if kind == "analysis" and n not in seeds:
            sys.exit(f"FAIL: analysis {n} is not documented in {key}")
        if kind == "find" and n not in seeds and n not in analysed:
            sys.exit(f"FAIL: find {n} is neither documented in {key} nor sampled for one of its analyses")

    out.serialize(dest, format="turtle")
    print(f"{key}: {pub}")
    print(f"  {len(seeds)} resources documented in it, {len(selected)} resources, {len(out)} triples")
    print("  records by kind: " + ", ".join(f"{k} {v}" for k, v in sorted(kinds.items())))
    print(f"written: {dest}")


if len(sys.argv) >= 5 and sys.argv[2] == "--each":
    # publish.sh: parse the full graph once for all released publications (each parse of the
    # full graph takes most of an export's time); writes <outdir>/<key>.tmp.ttl per key
    src, outdir, prefixes, keys = sys.argv[1], sys.argv[3], sys.argv[4], sys.argv[5:]
    g = Graph().parse(src, format="turtle")
    for key in keys:
        export(g, key, f"{outdir}/{key}.tmp.ttl", prefixes)
else:
    src, key, dest = sys.argv[1:4]
    export(Graph().parse(src, format="turtle"), key, dest, sys.argv[4] if len(sys.argv) > 4 else None)
