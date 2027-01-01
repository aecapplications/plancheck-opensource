"""
Auto-fixup of validation errors in extracted rule packs.

Strategy:
  Pass 1 — collect every missing ID from every rule pack (section_node, depends_on)
  Pass 2 — fuzzy-match each missing ID against existing graph node IDs (CFC):
              a) direct / case-insensitive match
              b) standards: match a `_std_` node by its whole designation (nfpa_13r)
              c) table/figure/section: match a node of the same kind and number
  Pass 3 — write remap.json (alias → canonical)
  Pass 4 — auto-create new graph nodes for any unresolvable IDs that look legitimate
              (real-looking section, table, figure, or std identifier)
  Pass 5 — apply remap to every rule pack (with .pre-fixup backup)
  Pass 6 — re-validate; report error delta
"""

import json
import re
from collections import defaultdict
from pathlib import Path
from networkx.readwrite import json_graph
import networkx as nx


PLAN_DIR = Path(__file__).parent
GRAPH_PATH = PLAN_DIR.parent / 'graphify-out' / 'graph.json'
PACK_GLOB = '*_rules.json'  # both wui and c?? packs


def load_graph():
    data = json.loads(GRAPH_PATH.read_text(encoding="utf-8"))
    return data, json_graph.node_link_graph(data, edges='links')


def collect_missing_ids(packs: list[tuple[Path, dict]], graph_ids: set[str]) -> dict[str, list[str]]:
    """Return {missing_id: [rule_id, rule_id, ...]} across all packs."""
    missing = defaultdict(list)
    for path, pack in packs:
        for r in pack.get('rules', []):
            rid = f'{path.stem}::{r["id"]}'
            sn = r.get('section_node')
            if sn and sn not in graph_ids:
                missing[sn].append(rid)
            for d in r.get('depends_on') or []:
                if d not in graph_ids:
                    missing[d].append(rid)
    return missing


# Standards nodes are `ch80_std_<org>_<number>`. Group 1 is the whole designation, so
# nfpa_13, nfpa_13r and nfpa_13d stay distinct and no list of bodies is needed.
STD_TOKEN_RE = re.compile(r'(?:ch\d+_)?(?:std_)?(\w+)')

# <chapter token>_<kind>_<number>, optionally followed by title words (CBC-style).
ID_RE = re.compile(r'(?:(ch\d+[a-z]?|app[a-z]+\d*)_)?(section|table|figure)_'
                   r'([a-z]{0,2}\d+[a-z]?(?:_\d+[a-z]?)*)(?:_\w+)?')
# 903.3.1.1, B105.1, Section 903.2, Table 5003.1.1(1)
CITE_RE = re.compile(r'(?:cfc\s+)?(?:(section|sec\.|§|table|figure)\s*)?'
                     r'([a-z]{0,2}\d+[a-z]?(?:[._]\d+[a-z]?)*)\s*((?:\(\w+\))*)')


def parse_ref(s: str) -> tuple[str, str, str]:
    """Split a CFC id or cite into (chapter token, kind, number); all '' if it is neither.

    `ch50_table_5003_1_1_1` → (ch50, table, 5003_1_1_1);  `B105.1` → ('', section, b105_1).
    A table's note index is part of its number (`Table 5003.1.1(1)` → 5003_1_1_1).
    A section's is a list item, so it is dropped: 903.2.8(1) is not section 903.2.8.1.
    """
    s = (s or '').strip().lower()
    m = ID_RE.fullmatch(s.replace('.', '_'))
    if m:
        return m.group(1) or '', m.group(2), m.group(3)
    m = CITE_RE.fullmatch(s)
    if m:
        kind = m.group(1) if m.group(1) in ('table', 'figure') else 'section'
        number = m.group(2) + (m.group(3) if kind != 'section' else '')
        return '', kind, re.sub(r'[^a-z0-9]+', '_', number).strip('_')
    return '', '', ''


def section_core(s: str) -> str:
    """Bare section-number token of a CFC section id or cite; '' for anything else.

    `ch9_section_903_3_1_1` → `903_3_1_1`;  `Section 903.2` → `903_2`.
    Agrees with chain.py's _section_core() on ids.
    """
    _, kind, number = parse_ref(s)
    return number if kind == 'section' else ''


def normalize_candidate(candidate: str) -> list[str]:
    """Generate alternate forms of a candidate ID for fuzzy matching."""
    forms = {candidate, candidate.lower()}
    core = section_core(candidate)
    if core:
        forms.add(core)
    return list(forms)


def find_match(missing_id: str, graph_ids: set[str], graph_id_index: dict[str, list[str]]) -> str | None:
    """Try to match a missing ID to an existing CFC graph ID. Returns the canonical ID or None."""
    # Layer 1 — direct (case-insensitive) match
    for form in normalize_candidate(missing_id):
        if form in graph_ids:
            return form
    lower_index = {nid.lower(): nid for nid in sorted(graph_ids)}
    if missing_id.lower() in lower_index:
        return lower_index[missing_id.lower()]

    # Layer 2 — standards / referenced codes: match by whole designation
    s = re.sub(r'[^a-z0-9]+', '_', missing_id.lower()).strip('_')
    m = STD_TOKEN_RE.fullmatch(s)
    if m and 'ch80_std_' + m.group(1) in lower_index:
        return lower_index['ch80_std_' + m.group(1)]

    # Layer 3 — table/figure/section: same kind and same number
    chapter, kind, number = parse_ref(missing_id)
    if not number:
        return None
    hits = [nid for nid in sorted(graph_ids) if parse_ref(nid)[1:] == (kind, number)]
    # The number decides the chapter (903 is in ch9 whatever the prefix says), except
    # in an appendix: appb_section_105_1 means B105.1, not Chapter 1's 105.1.
    if chapter.startswith('app'):
        hits = [nid for nid in hits if parse_ref(nid)[0] == chapter]
    # Don't guess between chapters; within one, prefer the shortest id (fewest title words)
    if len({parse_ref(nid)[0] for nid in hits}) != 1:
        return None
    return min(hits, key=len)


def looks_legitimate(missing_id: str) -> str | None:
    """Decide whether a missing ID is genuinely a real CFC entity worth creating.

    Only complete, canonical ids qualify (never bare cites or ids with trailing
    words), and the number must belong to the chapter: 9xx in ch9, B1xx in appb,
    4xx in appch4, and 1xx or 1.x in ch1.
    Returns the inferred type ('section', 'table', 'figure', 'standard') or None.
    """
    if re.fullmatch(r'ch80_std_[a-z]+(?:_[a-z0-9]+)+', missing_id):
        return 'standard'
    chapter, kind, number = parse_ref(missing_id)
    if not chapter or missing_id != f'{chapter}_{kind}_{number}':
        return None
    m = re.match(r'(?:app)?ch(\d+)', chapter)
    if m:
        fits = re.match(rf'{m.group(1)}\d\d[a-z]?(?:_|$)', number) or (chapter == 'ch1' and number.startswith('1_'))
    else:
        fits = re.match(chapter[len('app'):] + r'\d', number)
    return kind if fits else None


def derive_label(missing_id: str, kind: str, rule_packs: list[dict]) -> str:
    """Best-effort label for a new node."""
    # If a rule names this as its section_node, use its cite + title
    for pack in rule_packs:
        for r in pack.get('rules', []):
            if r.get('section_node') == missing_id:
                return f'{r.get("cite", missing_id)} {r.get("title","")[:40]}'.strip()
    number = parse_ref(missing_id)[2].replace('_', '.').upper()
    if kind == 'section':
        # b105_1 → B105.1
        return number or missing_id
    if kind == 'standard':
        return missing_id.replace('ch80_std_', '').upper().replace('_', ' ')
    if kind == 'table':
        return 'Table ' + number
    if kind == 'figure':
        return 'Figure ' + number
    return missing_id


def main():
    data, G = load_graph()
    graph_ids = set(G.nodes())
    graph_id_index = {nid: nid for nid in graph_ids}

    # Load all packs
    pack_paths = sorted(PLAN_DIR.glob(PACK_GLOB))
    # exclude all_rules.json (merged) from per-pack fixup
    pack_paths = [p for p in pack_paths if p.name != 'all_rules.json']
    packs = [(p, json.loads(p.read_text(encoding="utf-8"))) for p in pack_paths]

    print(f'Loaded {len(packs)} rule packs, graph has {len(graph_ids)} nodes')

    # Pass 1
    missing = collect_missing_ids(packs, graph_ids)
    print(f'\nPass 1: {len(missing)} unique missing IDs across all packs')

    # Pass 2 — fuzzy match
    remap = {}      # missing_id → canonical_id (already in graph)
    unresolved = {} # missing_id → (kind, [rule refs])
    for mid, refs in missing.items():
        m = find_match(mid, graph_ids, graph_id_index)
        if m:
            remap[mid] = m
        else:
            kind = looks_legitimate(mid)
            if kind:
                unresolved[mid] = (kind, refs)
    print(f'Pass 2: {len(remap)} resolved by fuzzy match, {len(unresolved)} unresolved-but-legitimate')
    print(f'        {len(missing) - len(remap) - len(unresolved)} unresolvable (will leave as-is)')

    # Pass 3 — write remap.json
    fixup_dir = PLAN_DIR / '.fixup'
    fixup_dir.mkdir(exist_ok=True)
    (fixup_dir / 'remap.json').write_text(json.dumps(remap, indent=2, sort_keys=True), encoding="utf-8", newline="\n")
    (fixup_dir / 'unresolved.json').write_text(json.dumps(
        {k: {'kind': v[0], 'rule_count': len(v[1]), 'sample_rules': v[1][:3]}
         for k, v in unresolved.items()}, indent=2, sort_keys=True), encoding="utf-8", newline="\n")

    # Pass 4 — auto-create graph nodes for unresolved-but-legitimate
    new_node_count = 0
    for mid, (kind, refs) in unresolved.items():
        label = derive_label(mid, kind, [p for _, p in packs])
        file_type = 'document' if kind in ('section', 'table', 'figure') else 'paper'  # standards = 'paper' (closest existing type)
        G.add_node(mid, label=label, file_type=file_type, source_file='', auto_added=True, kind=kind)
        new_node_count += 1
    print(f'Pass 4: added {new_node_count} new nodes to graph (auto_added=true)')

    # Save augmented graph
    if new_node_count > 0:
        # Backup
        Path(str(GRAPH_PATH) + '.before-fixup').write_text(GRAPH_PATH.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
        out = {
            **data,  # keep every other top-level key, notably hyperedges
            'nodes': [{'id': n, **d} for n, d in G.nodes(data=True)],
            'links': [{'source': u, 'target': v, **d} for u, v, d in G.edges(data=True)],
        }
        GRAPH_PATH.write_text(json.dumps(out, indent=2), encoding="utf-8", newline="\n")

    # Pass 5 — apply remap to every rule pack
    print(f'\nPass 5: applying remap to {len(packs)} rule packs')
    fixes_applied = 0
    for path, pack in packs:
        # backup
        backup = path.parent / '.fixup' / (path.stem + '.pre-fixup.json')
        backup.write_text(path.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
        for r in pack.get('rules', []):
            if r.get('section_node') in remap:
                r['_was_section_node'] = r['section_node']
                r['section_node'] = remap[r['section_node']]
                fixes_applied += 1
            if r.get('depends_on'):
                new_deps = []
                for d in r['depends_on']:
                    if d in remap:
                        new_deps.append(remap[d])
                        fixes_applied += 1
                    else:
                        new_deps.append(d)
                r['depends_on'] = new_deps
        path.write_text(json.dumps(pack, indent=2), encoding="utf-8", newline="\n")
    print(f'Applied {fixes_applied} ID fixes total')

    # Pass 6 — re-validate
    # reload graph IDs (new nodes added)
    graph_ids = set(G.nodes())
    new_packs = [(p, json.loads(p.read_text(encoding="utf-8"))) for p in pack_paths]
    final_missing = collect_missing_ids(new_packs, graph_ids)
    print(f'\nPass 6: {len(final_missing)} missing IDs remain after fixup')
    if final_missing:
        print('Sample remaining issues:')
        for mid in list(final_missing.keys())[:10]:
            print(f'  {mid:40s}  ({len(final_missing[mid])} rules)')


if __name__ == '__main__':
    main()
