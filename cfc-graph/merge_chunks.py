"""Merge the cfc graphify extraction parts into graphify-out/.graphify_extract.json.

Run from cfc-graph/. Reads graphify-out/chunk_NN_pK.json (written by the
extraction subagents), then:
- normalizes node/edge/hyperedge fields to the graphify schema;
- dedupes nodes by id, preferring the node whose source_file is its own chapter;
- rewrites every node's source_file from its id's chapter token, so stub
  nodes point at the real chapters/<file>;
- drops placeholder ids (``..._stub``) and creates a minimal node for dangling
  section/table edge targets whose chapter token exists, dropping other
  dangling edges;
- refuses ids that lack a known chapter-file token prefix.
"""

import json
import re
import sys
from pathlib import Path

OUT = Path("graphify-out")
files_by_token = {p.name.split("_")[0]: f"chapters/{p.name}"
                  for p in sorted(Path("chapters").glob("*.md"))}
if not files_by_token:
    sys.exit("no chapters/ here: run from cfc-graph/ with chapters rebuilt")

plan = json.loads((OUT / "chunk_plan.json").read_text(encoding="utf-8"))
missing = [c for c in sorted(plan) if not (OUT / f"chunk_{c}_done.json").exists()]
if missing and "--partial" not in sys.argv:
    sys.exit(f"chunks not finished: {missing} (pass --partial to merge anyway)")

ID_RE = re.compile(r"[a-z0-9_]+")


def token(nid):
    return nid.split("_")[0]


def label_from_id(nid):
    m = re.fullmatch(r"([a-z0-9]+)_(section|table)_(.+)", nid)
    if not m:
        return None
    num = m.group(3)
    if m.group(2) == "section":
        return "Section " + num.replace("_", ".").upper()
    return "Table " + num.replace("_", ".").upper()


nodes, edges, hypers = {}, [], []
for f in sorted(OUT.glob("chunk_[0-9][0-9]_p*.json")):
    d = json.loads(f.read_text(encoding="utf-8"))
    for n in d.get("nodes", []):
        nid = n.get("id")
        if not nid or not n.get("label") or nid.endswith("_stub"):
            continue
        if not ID_RE.fullmatch(nid) or token(nid) not in files_by_token:
            sys.exit(f"{f.name}: bad id {nid!r}")
        home = files_by_token[token(nid)]
        own = n.get("source_file") == home
        cur = nodes.get(nid)
        if cur is None or (own and not cur["_own"]):
            nodes[nid] = {
                "id": nid, "label": n["label"], "file_type": "document",
                "source_file": home, "source_location": n.get("source_location"),
                "source_url": None, "captured_at": None, "author": None,
                "contributor": None, "_own": own,
            }
            if n.get("rationale"):
                nodes[nid]["rationale"] = n["rationale"]
    for e in d.get("edges", []):
        s, t = e.get("source"), e.get("target")
        if not s or not t or s == t:
            continue
        conf = e.get("confidence") or "INFERRED"
        score = e.get("confidence_score")
        edges.append({
            "source": s, "target": t,
            "relation": e.get("relation") or "references",
            "confidence": conf,
            "confidence_score": float(score if score is not None else
                                      (1.0 if conf == "EXTRACTED" else 0.7)),
            "source_file": e.get("source_file") or "",
            "source_location": e.get("source_location"),
            "weight": float(e.get("weight", 1.0)),
        })
    for h in d.get("hyperedges", []):
        if len(h.get("nodes", [])) >= 3 and h.get("id"):
            hypers.append(h)

created = dropped = 0
for e in edges:
    for end in ("source", "target"):
        nid = e[end]
        if nid in nodes:
            continue
        lab = label_from_id(nid)
        if lab and ID_RE.fullmatch(nid) and token(nid) in files_by_token:
            nodes[nid] = {
                "id": nid, "label": lab, "file_type": "document",
                "source_file": files_by_token[token(nid)],
                "source_location": lab.split(" ", 1)[1], "source_url": None,
                "captured_at": None, "author": None, "contributor": None,
                "_own": False,
            }
            created += 1

seen, kept = set(), []
for e in edges:
    if e["source"] not in nodes or e["target"] not in nodes:
        dropped += 1
        continue
    k = (e["source"], e["target"], e["relation"])
    if k not in seen:
        seen.add(k)
        kept.append(e)

hyper_out, hseen = [], set()
for h in hypers:
    members = sorted({m for m in h["nodes"] if m in nodes})
    if len(members) >= 3 and h["id"] not in hseen:
        hseen.add(h["id"])
        hyper_out.append({
            "id": h["id"], "label": h.get("label", "Group"), "nodes": members,
            "relation": h.get("relation") or "participate_in",
            "confidence": h.get("confidence", "INFERRED"),
            "confidence_score": float(h.get("confidence_score", 0.75)),
            "source_file": h.get("source_file", ""),
        })

for n in nodes.values():
    n.pop("_own")
merged = {
    "nodes": [nodes[k] for k in sorted(nodes)],
    "edges": sorted(kept, key=lambda e: (e["source"], e["target"], e["relation"])),
    "hyperedges": sorted(hyper_out, key=lambda h: h["id"]),
    "input_tokens": 0, "output_tokens": 0,
}
(OUT / ".graphify_extract.json").write_text(json.dumps(merged, indent=1), encoding="utf-8", newline="\n")
print(f"merged: {len(merged['nodes'])} nodes, {len(kept)} edges, "
      f"{len(hyper_out)} hyperedges; {created} section/table stubs created, "
      f"{dropped} dangling edges dropped")
