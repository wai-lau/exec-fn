"""/graph's serve-time render: what survives the drops, and what a render pass costs.

A small made-up graph.html stands in for graphify's. The live app is not touched.
"""
import asyncio
import ctypes
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
for _k in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_k, "test")  # read at import by auth/routers

import graph_scrub  # noqa: E402
import routes_graph  # noqa: E402

KEPT = [f"keep{i}" for i in range(6)]
# One node per reason to drop it, each wired to a kept one so that only its own
# test can remove it.
DROPPED = {
    "api_auth_rationale_47": {},
    "long": {"label": "a label well over twenty characters"},
    "book": {"source_file": "api/tarot/book/cards.py"},
    "heartbeat": {"label": "Moltbook()"},
    "test": {"source_file": "tests/test_x.py"},
    "doc": {"source_file": "docs/x.md"},
    "imported": {"source_file": ""},
    "library": {"label": "BaseModel"},
}


def _node(nid, **over):
    return {"id": nid, "label": nid[:12], "source_file": "api/x.py", "file_type": "code",
            "community": 1, "degree": 9, "color": {"background": "#111111"}, **over}


@pytest.fixture
def artifact(tmp_path, monkeypatch):
    nodes = [_node(k) for k in KEPT] + [_node(k, **v) for k, v in DROPPED.items()]
    edges = [{"from": a, "to": b} for a, b in zip(KEPT, KEPT[1:])]
    edges += [{"from": KEPT[0], "to": k} for k in DROPPED]
    legend = [{"cid": 1, "label": "one", "count": len(nodes), "color": "#111111"}]
    html = tmp_path / "graph.html"
    html.write_text(
        "<html><head></head><body><div id=\"stats\"></div><script>\n"
        f"const RAW_NODES = {json.dumps(nodes)};\n"
        f"const RAW_EDGES = {json.dumps(edges)};\n"
        f"const LEGEND = {json.dumps(legend)};\n"
        "</script></body></html>")
    monkeypatch.setattr(routes_graph, "_GRAPH_HTML", html)
    monkeypatch.setattr(routes_graph, "_CACHE", {})
    monkeypatch.setattr(routes_graph, "_CACHE_KEY", None)
    monkeypatch.setattr(routes_graph, "_CACHE_LOCK", asyncio.Lock())
    monkeypatch.setattr(routes_graph, "_PAYLOADS", {})
    return html


@pytest.fixture
def calls(monkeypatch):
    """How often each expensive step ran: a whole render, and a JSON rewrite."""
    seen = {"render": 0, "prune": 0}

    def count(name, module, attr):
        real = getattr(module, attr)

        def counted(*a, **k):
            seen[name] += 1
            return real(*a, **k)
        monkeypatch.setattr(module, attr, counted)
    count("render", routes_graph, "_merge_graph_communities")
    count("prune", graph_scrub, "_prune_graph_nodes")
    return seen


def _all_variants():
    async def go():
        return {(g, lite): await routes_graph._cached(g, lite)
                for g in (False, True) for lite in (False, True)}
    return asyncio.run(go())


def _warm(monkeypatch, *between):
    """Run the warm loop, calling one of `between` in each sleep, then stop it."""
    steps = iter(between)

    async def fake_sleep(_s):
        step = next(steps, None)
        if step is None:
            raise asyncio.CancelledError
        step()
    monkeypatch.setattr(routes_graph.asyncio, "sleep", fake_sleep)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(routes_graph.run_graph_warm_loop())


def test_only_the_unwanted_nodes_are_dropped(artifact):
    _all_variants()
    for payload in routes_graph._PAYLOADS.values():
        nodes = graph_scrub._read_array(payload, "RAW_NODES")
        assert [n["id"] for n in nodes] == KEPT
        assert len(graph_scrub._read_array(payload, "RAW_EDGES")) == len(KEPT) - 1


def test_four_variants_cost_two_renders_with_one_node_drop_each(artifact, calls):
    _all_variants()
    # Per render: the unwanted nodes, the orphans, the small islands.
    assert calls == {"render": 2, "prune": 6}


def test_the_two_tiers_differ_only_by_the_nav(artifact):
    pages = _all_variants()
    for lite in (False, True):
        owner, guest = pages[False, lite], pages[True, lite]
        assert owner[1] != guest[1]
        # The owner's nav brings a script, deferred like every other one here.
        cut = [page.replace(routes_graph._defer_scripts(
                   routes_graph._build_nav("graph", guest=tier)), "NAV")
               for tier, (page, _etag) in ((False, owner), (True, guest))]
        assert cut[0] == cut[1] and cut[0].count("NAV") == 1


def test_the_warm_loop_renders_again_when_only_the_layout_changes(artifact, calls, monkeypatch):
    baked = artifact.parent / "graph-layout.json"
    renders = []

    def bake():
        renders.append(calls["render"])
        baked.write_text("{}")

    _warm(monkeypatch, bake, lambda: renders.append(calls["render"]),
          lambda: renders.append(calls["render"]))
    first, after_bake, unchanged = renders
    assert after_bake == 2 * first and unchanged == after_bake


class _Libc:
    """A C library that has malloc_trim, and counts its calls."""

    def __init__(self):
        self.trims = []

    def malloc_trim(self, pad):
        self.trims.append(pad)
        return 1


def test_a_render_pass_returns_its_memory_once(artifact, monkeypatch):
    libc, seen = _Libc(), []
    monkeypatch.setattr(ctypes, "CDLL", lambda _name: libc)

    def look():
        seen.append(len(libc.trims))

    def rebuild():
        look()
        artifact.write_text(artifact.read_text() + "\n")
    _warm(monkeypatch, rebuild, look, look)
    assert seen == [1, 2, 2], "one per pass that rendered, none on an unchanged graph"


@pytest.mark.parametrize("libc", [OSError("no libc.so.6"), object()])
def test_a_system_without_malloc_trim_still_warms(artifact, calls, monkeypatch, libc):
    def load(_name):
        if isinstance(libc, OSError):
            raise libc
        return libc
    monkeypatch.setattr(ctypes, "CDLL", load)
    renders = []
    _warm(monkeypatch, lambda: renders.append(calls["render"]),
          lambda: renders.append(calls["render"]))
    assert renders == [2, 2], "a failed trim must not make the loop render again"
