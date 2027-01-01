"""Mind maps, concept trees, flowcharts and related-concept extraction.

The deterministic outline/flowchart extractors work offline; when Gemini is connected the
outline is upgraded by an AI pass and falls back to deterministic extraction on any error.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter

from .textutils import strip_markdown

STOPWORDS = set("""a an the and or but if then than so of to in on for with as by at from is are was were be been being
this that these those it its their his her our your my we you they he she i not no do does did have has had will would
can could should may might about into over under between during before after while which who whom whose what when where
why how also such very more most much many some any each other there here just only own same too use used using
chapter lesson unit slide""".split())

MINDMAP_PROMPT = (
    "You are Sifra, a visual study designer. Turn the material below into a clear mind map outline.\n"
    "Return ONLY Markdown in this exact shape:\n"
    "# Central topic\n"
    "## Main branch\n"
    "### Sub-branch\n"
    "- short leaf concept\n"
    "- another leaf concept\n"
    "## Another main branch\n"
    "- leaf concept\n\n"
    "Rules: 4-7 main branches, each with 2-4 children or leaves; every label is 2-7 words; keep facts faithful to "
    "the material; no extra commentary outside the outline.\n\nMATERIAL:\n"
)


# ------------------------------------------------------------------ tree helpers
def node(name: str, children: list[dict] | None = None) -> dict:
    return {"name": _clean_label(name), "children": children or []}


def _clean_label(text: str, limit: int = 80) -> str:
    clean = re.sub(r"\s+", " ", strip_markdown(str(text or ""))).strip(" -:•\t")
    clean = re.sub(r"^(?:[-*+]|\d+[.)])\s*", "", clean)
    clean = clean.rstrip(".;,")
    if len(clean) > limit:
        clean = clean[: limit - 1].rstrip() + "…"
    return clean or "Topic"


def _child(parent: dict, name: str) -> dict:
    n = node(name)
    parent["children"].append(n)
    return n


def count_nodes(tree: dict) -> int:
    return 1 + sum(count_nodes(c) for c in tree.get("children", []))


def outline_from_markdown(markdown: str, default_title: str = "Mind map") -> dict:
    """Build a tree from Markdown headings and nested bullets."""
    root = node(default_title)
    root["children"] = []
    has_title = False
    stack: list[tuple[int, dict]] = [(0, root)]
    for raw in str(markdown or "").replace("\r\n", "\n").splitlines():
        if not raw.strip() or raw.strip().startswith("```"):
            continue
        heading = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", raw.strip())
        bullet = re.match(r"^(\s*)(?:[-*+]|\d+[.)])\s+(.+?)\s*$", raw)
        if heading:
            level = len(heading.group(1))
            label = _clean_label(heading.group(2))
            if level == 1:
                root["name"] = label
                root["children"] = []
                stack = [(0, root)]
                has_title = True
                continue
            depth = level - 1
            while len(stack) > 1 and stack[-1][0] >= depth:
                stack.pop()
            parent = stack[-1][1]
            n = _child(parent, label)
            stack.append((depth, n))
        elif bullet:
            indent = len(bullet.group(1).replace("\t", "  "))
            depth = 2 + indent // 2
            while len(stack) > 1 and stack[-1][0] >= depth:
                stack.pop()
            parent = stack[-1][1]
            label = _clean_label(bullet.group(2))
            if not label:
                continue
            n = _child(parent, label)
            stack.append((depth, n))
    if not has_title and not root["children"] and markdown.strip():
        root["name"] = _clean_label(markdown.strip().splitlines()[0], 60)
    return root


def outline_from_text(text: str, title: str = "Mind map") -> dict:
    """Deterministic fallback: headings when present, otherwise paragraph/sentence clusters."""
    md = str(text or "").strip()
    if re.search(r"^#{1,3}\s+", md, re.M) or re.search(r"^\s*[-*+]\s+", md, re.M):
        tree = outline_from_markdown(md, default_title=title)
        if tree.get("children"):
            return tree
    plain = re.sub(r"\s+", " ", strip_markdown(md)).strip()
    if not plain:
        return node(title, [])
    root = node(title)
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", plain) if len(s.strip()) > 25]
    if not sentences:
        sentences = [p.strip() for p in md.splitlines() if p.strip()][:5] or [plain[:120]]
    # Group sentences into branches of three; each branch is a short phrase + leaf sentences.
    branch_size = 3
    for i in range(0, min(len(sentences), 21), branch_size):
        group = sentences[i:i + branch_size]
        words = [w for w in re.findall(r"[A-Za-z][A-Za-z'-]+", group[0]) if w.lower() not in STOPWORDS]
        branch_name = " ".join(words[:4]).title() if words else f"Part {i // branch_size + 1}"
        branch = _child(root, branch_name or f"Part {i // branch_size + 1}")
        for sent in group:
            _child(branch, _clean_label(sent, 72))
    return root


def outline_with_ai(engine, text: str, title: str = "Mind map") -> tuple[dict, str]:
    """Use Gemini for a richer outline when connected; returns (tree, method)."""
    fallback = outline_from_text(text, title)
    if engine is None or not getattr(engine, "generation_configured", False) or not str(text or "").strip():
        return fallback, "offline"
    try:
        raw = engine.chat([{"role": "user", "content": MINDMAP_PROMPT + str(text)[:28_000]}], context="")
        # The model may wrap the outline in a code fence.
        raw = re.sub(r"^```(?:markdown|md)?\s*|\s*```$", "", (raw or "").strip(), flags=re.I)
        tree = outline_from_markdown(raw, default_title=title)
        if tree.get("children") and len(tree["children"]) >= 2:
            return tree, "ai"
    except Exception:
        pass
    return fallback, "offline"


def outline_to_markdown(tree: dict, level: int = 0) -> str:
    lines: list[str] = []
    if level == 0:
        lines.append(f"# {tree.get('name', 'Mind map')}")
    else:
        if level <= 2:
            lines.append(f"{'#' * (level + 1)} {tree.get('name', '')}")
        else:
            lines.append(f"{'  ' * max(0, level - 3)}- {tree.get('name', '')}")
    for child in tree.get("children", []):
        child_md = outline_to_markdown(child, level + 1)
        if child_md:
            lines.append(child_md)
    return "\n".join(x for x in lines if x)


def tree_to_edges(tree: dict) -> list[tuple[str, str]]:
    edges: list[tuple[str, str]] = []
    for child in tree.get("children", []):
        edges.append((tree.get("name", ""), child.get("name", "")))
        edges.extend(tree_to_edges(child))
    return edges


# ------------------------------------------------------------------ visualisation
PALETTES = {
    "light": {"bg": "#FFFFFF", "edge": "#CBD6EC", "root": "#132E63", "d1": "#3F5BD9", "d2": "#F2A91A",
              "d3": "#5E7BE8", "text": "#0B1B3A", "label": "#0B1B3A"},
    "dark": {"bg": "#0E1730", "edge": "#2C3D68", "root": "#F2A91A", "d1": "#7E96FF", "d2": "#4CC79C",
             "d3": "#F5B83D", "text": "#EAF0FF", "label": "#EAF0FF"},
}


def _layout(tree: dict) -> tuple[list[dict], list[tuple[int, int]]]:
    nodes: list[dict] = []
    edges: list[tuple[int, int]] = []
    max_depth = 0

    def build(n: dict, depth: int, parent: int | None) -> int:
        nonlocal max_depth
        idx = len(nodes)
        nodes.append({"name": n.get("name", ""), "depth": depth, "parent": parent})
        max_depth = max(max_depth, depth)
        if parent is not None:
            edges.append((parent, idx))
        for c in n.get("children", []):
            build(c, depth + 1, idx)
        return idx

    build(tree, 0, None)
    angle = {0: 0.0}
    cursor = [0.0]
    max_depth = max(1, max_depth)

    def span(i: int) -> int:
        ch = [j for j in range(len(nodes)) if nodes[j]["parent"] == i]
        if not ch:
            return 1
        return sum(span(c) for c in ch)

    total_leaves = max(1, span(0))

    def assign(i: int) -> float:
        ch = [j for j in range(len(nodes)) if nodes[j]["parent"] == i]
        if not ch:
            leaves = max(1, span(i))
            angle[i] = -math.pi / 2 + 2 * math.pi * (cursor[0] + leaves / 2) / total_leaves
            cursor[0] += leaves
            return angle[i]
        vals = [assign(c) for c in ch]
        # circular mean of children angles
        sx = sum(math.cos(v) for v in vals)
        sy = sum(math.sin(v) for v in vals)
        angle[i] = math.atan2(sy, sx) if (abs(sx) + abs(sy)) > 1e-9 else vals[0]
        return angle[i]

    assign(0)
    radius_step = 3.6 / max_depth
    for i, n in enumerate(nodes):
        r = n["depth"] * radius_step
        a = angle.get(i, 0.0)
        n["x"] = r * math.cos(a)
        n["y"] = r * math.sin(a)
    return nodes, edges


def mindmap_figure(tree: dict, theme: str = "light"):
    """Build an interactive Plotly radial mind map (no extra system dependencies)."""
    import plotly.graph_objects as go

    pal = PALETTES.get(theme, PALETTES["light"])
    nodes, edges = _layout(tree)
    fig = go.Figure()
    ex, ey = [], []
    for a, b in edges:
        ex += [nodes[a]["x"], nodes[b]["x"], None]
        ey += [nodes[a]["y"], nodes[b]["y"], None]
    fig.add_trace(go.Scatter(x=ex, y=ey, mode="lines", line=dict(color=pal["edge"], width=2),
                             hoverinfo="skip", showlegend=False))
    colors_by_depth = [pal["root"], pal["d1"], pal["d2"], pal["d3"]]
    for depth in sorted({n["depth"] for n in nodes}):
        xs = [n["x"] for n in nodes if n["depth"] == depth]
        ys = [n["y"] for n in nodes if n["depth"] == depth]
        names = [n["name"] for n in nodes if n["depth"] == depth]
        size = 34 if depth == 0 else (20 if depth == 1 else 13)
        color = colors_by_depth[min(depth, len(colors_by_depth) - 1)]
        fig.add_trace(go.Scatter(
            x=xs, y=ys, mode="markers+text", name=f"Level {depth}",
            text=[(n[:30] + "…" if len(n) > 30 else n) for n in names],
            textposition="bottom center" if depth <= 1 else "top center",
            textfont=dict(size=13 if depth <= 1 else 10, color=pal["label"], family="Inter, Segoe UI, sans-serif"),
            hovertext=names, hoverinfo="text", marker=dict(size=size, color=color,
                                                          line=dict(width=2, color=pal["bg"])),
            showlegend=False, cliponaxis=False,
        ))
    fig.update_layout(
        height=620, margin=dict(l=20, r=20, t=24, b=24), paper_bgcolor=pal["bg"], plot_bgcolor=pal["bg"],
        xaxis=dict(visible=False), yaxis=dict(visible=False, scaleanchor="x", scaleratio=1),
        hovermode="closest", dragmode="pan",
    )
    pad = 1.2
    xs_all = [n["x"] for n in nodes]
    ys_all = [n["y"] for n in nodes]
    if xs_all:
        fig.update_xaxes(range=[min(xs_all) - pad, max(xs_all) + pad])
        fig.update_yaxes(range=[min(ys_all) - pad, max(ys_all) + pad])
    return fig


# ------------------------------------------------------------------ flowcharts
def extract_flow_steps(text: str, limit: int = 8) -> list[str]:
    """Pull ordered steps (numbered/bulleted process lines) from the source, else use key sentences."""
    steps: list[str] = []
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        m = re.match(r"^(?:\d+[.)]|step\s+\d+[:.)-]?|(?:first|then|next|finally|after that|second|third)[,:]?)\s*(.+)$",
                     line, re.I)
        if m:
            label = _clean_label(m.group(1), 72)
            if len(label) > 3 and label not in steps:
                steps.append(label)
        if len(steps) >= limit:
            return steps
    if len(steps) >= 2:
        return steps
    plain = re.sub(r"\s+", " ", strip_markdown(text or "")).strip()
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", plain) if len(s.strip()) > 20]
    for sent in sentences[:limit]:
        label = _clean_label(sent, 72)
        if label not in steps:
            steps.append(label)
    if not steps:
        # Fall back to main branches of the outline.
        tree = outline_from_text(text or "")
        steps = [_clean_label(c.get("name", ""), 72) for c in tree.get("children", [])][:limit]
    return steps[:limit]


def flowchart_mermaid(steps: list[str], direction: str = "TD") -> str:
    safe = [_clean_label(s, 64).replace('"', "'") for s in steps if _clean_label(s, 64)]
    if not safe:
        return f"flowchart {direction}\n  A[Add material to build a flowchart]"
    lines = [f"flowchart {direction}"]
    for i, step in enumerate(safe):
        lines.append(f'  S{i}["{i + 1}. {step}"]')
    for i in range(len(safe) - 1):
        lines.append(f"  S{i} --> S{i + 1}")
    return "\n".join(lines)


def flowchart_figure(steps: list[str], theme: str = "light"):
    """Plotly flow diagram laid out in rows of three connected boxes."""
    import plotly.graph_objects as go

    pal = PALETTES.get(theme, PALETTES["light"])
    clean = [_clean_label(s, 54) for s in steps if _clean_label(s, 54)][:9] or ["No steps found"]
    per_row = 3
    fig = go.Figure()
    fig.update_xaxes(visible=False, range=[0, per_row])
    fig.update_yaxes(visible=False, range=[0, math.ceil(len(clean) / per_row) + 0.1])
    rows = math.ceil(len(clean) / per_row)
    for i, step in enumerate(clean):
        row = i // per_row
        col = i % per_row
        x = col + 0.5
        y = rows - row - 0.5
        fill = pal["root"] if i == 0 else (pal["d2"] if i == len(clean) - 1 else pal["d1"])
        fig.add_shape(type="rect", x0=col + 0.06, x1=col + 0.94, y0=y - 0.34, y1=y + 0.34,
                      line=dict(color=fill, width=0), fillcolor=fill, opacity=0.95)
        fig.add_annotation(x=x, y=y, text=f"<b>{i + 1}.</b> {step}", showarrow=False,
                           font=dict(color="#FFFFFF", size=11, family="Inter, Segoe UI, sans-serif"),
                           align="center", width=190)
        if i < len(clean) - 1:
            ncol = (i + 1) % per_row
            nrow = (i + 1) // per_row
            nx = ncol + 0.5
            ny = rows - nrow - 0.5
            if ncol != 0:
                fig.add_annotation(x=nx, y=ny, ax=x, ay=y, xref="x", yref="y", axref="x", ayref="y",
                                   showarrow=True, arrowhead=3, arrowsize=1.2, arrowwidth=2,
                                   arrowcolor=pal["edge"], text="")
            else:
                # wrap to next row: draw arrow from current right edge to next row start
                fig.add_annotation(x=nx - 0.3, y=ny + 0.35, ax=col + 0.94, ay=y,
                                   xref="x", yref="y", axref="x", ayref="y",
                                   showarrow=True, arrowhead=3, arrowsize=1.2, arrowwidth=2,
                                   arrowcolor=pal["edge"], text="")
    fig.update_layout(height=max(240, 170 * rows), margin=dict(l=12, r=12, t=14, b=14),
                      paper_bgcolor=pal["bg"], plot_bgcolor=pal["bg"], showlegend=False)
    return fig


# ------------------------------------------------------------------ related concepts
def related_concepts(text: str, limit: int = 12) -> list[str]:
    """Frequent meaningful terms and phrases, returned as related-concept chips."""
    plain = strip_markdown(str(text or ""))
    words = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z'-]{2,}", plain)]
    words = [w for w in words if w not in STOPWORDS and len(w) > 2]
    counts = Counter(words)
    terms: list[str] = []
    # Prefer meaningful bigrams that occur at least twice.
    bigrams = Counter()
    for a, b in zip(words, words[1:]):
        if a != b and not a.isdigit() and not b.isdigit():
            bigrams[f"{a} {b}"] += 1
    for phrase, n in bigrams.most_common(limit):
        if n >= 2 and len(phrase) > 6:
            terms.append(phrase)
    for word, n in counts.most_common(limit * 2):
        if len(terms) >= limit:
            break
        if word in terms or any(word in t.split() for t in terms):
            continue
        terms.append(word)
    return sorted(dict.fromkeys(terms), key=lambda t: terms.index(t))[:limit]


def mindmap_markdown(tree: dict, related: list[str] | None = None, steps: list[str] | None = None) -> str:
    parts = [outline_to_markdown(tree)]
    if related:
        parts.append("\n## Related concepts\n" + ", ".join(related))
    if steps:
        parts.append("\n## Flowchart\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1)))
    return "\n".join(parts).strip() + "\n"


def mindmap_json(tree: dict, related: list[str] | None = None, steps: list[str] | None = None) -> str:
    return json.dumps({"tree": tree, "related_concepts": related or [], "flowchart": steps or []},
                      ensure_ascii=False, indent=2)
