"""The story map: a network of the words, characters or entities of a story, weighted by Shannon's diversity score.

Weights (the same formula in every mode, so maps can be compared):
    shannon  = the node's contribution -p ln p to the diversity H, scaled so the largest is 1
    degree   = the node's weighted degree in the co-occurrence network, scaled so the largest is 1
    weight   = 0.6 * shannon + 0.4 * degree
Two nodes are joined when they occur in the same sentence; the edge weight is the number of sentences they share.
Modes: weight (the words that carry most diversity: the default), entities, characters (people only), words (the reporter's own list)."""
from __future__ import annotations

import math
import re
from collections import Counter
from itertools import combinations

import networkx as nx

from . import entities as ent
from . import shannon

MODES = ("weight", "entities", "characters", "words")
W, H, MARGIN = 1000, 620, 70


def _node_counts(text: str, mode: str, own: list) -> tuple:
    """(counts, kinds, sentence_sets): which things become nodes and in which sentences each occurs."""
    sents = shannon.sentences(text)
    if mode in ("entities", "characters"):
        names = ent.find(text)
        keep = {n: v for n, v in names.items() if mode == "entities" or v["kind"] == "person"}
        occ = {n: {i for i, s in enumerate(sents) if n in s} for n in keep}
        counts = Counter({n: max(len(occ[n]), keep[n]["count"]) for n in keep if occ[n]})
        return counts, {n: keep[n]["kind"] for n in counts}, {n: occ[n] for n in counts}
    words = [shannon.tokens(s) for s in sents]
    counts = Counter(w for ws in words for w in ws)
    if mode == "words":
        wanted = {re.sub(r"\s+", " ", w.strip().lower()) for w in own if w.strip()}
        counts = Counter({w: counts[w] for w in wanted if counts[w]})
    occ = {w: {i for i, ws in enumerate(words) if w in ws} for w in counts}
    return counts, {w: "word" for w in counts}, occ


def build(text: str, mode: str = "weight", own_words: list | None = None, top: int = 24) -> dict:
    """Returns {"mode","nodes","edges","diversity","width","height","note"}; nodes carry x, y, r for drawing."""
    mode = mode if mode in MODES else "weight"
    top = max(6, min(int(top), 40))
    text = (text or "")[:80_000]
    div = shannon.diversity(Counter(shannon.tokens(text)))
    out = {"mode": mode, "nodes": [], "edges": [], "diversity": div, "width": W, "height": H, "note": ""}
    counts, kinds, occ = _node_counts(text, mode, own_words or [])
    if not counts:
        out["note"] = {"weight": "There is not enough text to map yet.", "words": "None of your words appear in the report text.",
                       "entities": "No names were found: names need capital letters.", "characters": "No people were found: try entities or your own words."}[mode]
        return out
    contrib = shannon.contributions(counts)
    chosen = [n for n, _ in sorted(contrib.items(), key=lambda kv: (-kv[1], kv[0]))[:top]]
    g = nx.Graph()
    for n in chosen:
        g.add_node(n)
    for a, b in combinations(chosen, 2):
        shared = len(occ[a] & occ[b])
        if shared:
            g.add_edge(a, b, weight=shared)
    deg = dict(g.degree(weight="weight"))
    top_c, top_d = max(contrib[n] for n in chosen) or 1.0, max(deg.values() or [0]) or 1.0
    weight = {n: round(0.6 * contrib[n] / top_c + 0.4 * deg.get(n, 0) / top_d, 4) for n in chosen}
    groups = {}
    if g.number_of_edges():
        for i, comm in enumerate(nx.algorithms.community.greedy_modularity_communities(g, weight="weight")):
            for n in comm:
                groups[n] = i
    pos = nx.spring_layout(g, seed=7, weight="weight", k=1.4 / math.sqrt(max(len(chosen), 1))) if len(chosen) > 1 else {chosen[0]: (0.0, 0.0)}
    xs, ys = [p[0] for p in pos.values()], [p[1] for p in pos.values()]
    span = lambda v: (max(v) - min(v)) or 1.0  # noqa: E731
    for n in chosen:
        out["nodes"].append({"id": n, "label": n, "kind": kinds[n], "count": counts[n], "weight": weight[n], "shannon": round(contrib[n], 4), "degree": deg.get(n, 0),
                             "group": groups.get(n, 0) % 6, "r": round(7 + 24 * weight[n], 1),
                             "x": round(MARGIN + (pos[n][0] - min(xs)) / span(xs) * (W - 2 * MARGIN), 1) if len(chosen) > 1 else W / 2,
                             "y": round(MARGIN + (pos[n][1] - min(ys)) / span(ys) * (H - 2 * MARGIN), 1) if len(chosen) > 1 else H / 2})
    out["nodes"].sort(key=lambda n: -n["weight"])
    out["edges"] = [{"a": a, "b": b, "weight": d["weight"]} for a, b, d in g.edges(data=True)]
    index = {n["id"]: n for n in out["nodes"]}
    for e in out["edges"]:
        e["x1"], e["y1"], e["x2"], e["y2"] = index[e["a"]]["x"], index[e["a"]]["y"], index[e["b"]]["x"], index[e["b"]]["y"]
    out["note"] = f"{len(out['nodes'])} nodes and {len(out['edges'])} links. Bigger circles carry more of the story's word diversity and connections."
    return out
