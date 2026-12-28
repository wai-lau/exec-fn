#!/usr/bin/env python3
"""Mutation test of the site's Python: break it in one small way at a time and see which
breaks no test notices.

  python3 scripts/mutation-run.py map   --out DIR            which tests run which line
  python3 scripts/mutation-run.py run   --out DIR [--minutes 110] [--only api/hq.py] [--jobs 4]
  python3 scripts/mutation-run.py missed --out DIR           numbers of the missed breaks, by file
  python3 scripts/mutation-run.py show  api/hq.py 3,17,20    what those numbers are

Needs `pytest`, `coverage` and `pytest-cov` beside api/requirements.txt. Only tests that need no
running site take part (the others skip), so a line they never run is counted, not broken. Every
break is made in a copy of the tree under DIR. `run` appends each result to DIR/results.jsonl and
skips what is already there, so it can be stopped and started again. The numbers depend only on
the source file, so `show` explains a list made on another computer at the same commit.
"""
import argparse
import ast
import concurrent.futures as cf
import json
import os
import queue
import resource
import shutil
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ("api/*.py", "apps/noodle/api/**/*.py")
SKIP_FILES = {"api/gcal_auth.py"}          # asks questions in a terminal; never imported
TESTS = ("tests", "apps/noodle/tests")
LEAVE_OUT = {".git", "node_modules", ".venv", "__pycache__", "graphify-out", ".archaeology",
             ".exec-fn", ".pytest_cache", "spire", "sim", ".env", ".mates", "worktrees"}
NO_SITE = "http://127.0.0.1:9"             # nothing answers there: tests of the live site skip
QUIET = {"print", "debug", "info", "warning", "error", "exception", "log"}
DULL = {"timeout", "ttl", "interval", "delay", "exist_ok", "parents", "indent"}

SWAP = {ast.Eq: ast.NotEq, ast.NotEq: ast.Eq, ast.Lt: ast.LtE, ast.LtE: ast.Lt,
        ast.Gt: ast.GtE, ast.GtE: ast.Gt, ast.In: ast.NotIn, ast.NotIn: ast.In,
        ast.Is: ast.IsNot, ast.IsNot: ast.Is, ast.Add: ast.Sub, ast.Sub: ast.Add,
        ast.Mult: ast.FloorDiv, ast.Div: ast.Mult, ast.FloorDiv: ast.Mult, ast.Mod: ast.Mult,
        ast.And: ast.Or, ast.Or: ast.And}


# ── the breaks ───────────────────────────────────────────────────────────────

def _called(node):
    f = node.func
    return f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")


def _is_text(node):
    return isinstance(node, ast.JoinedStr) or (
        isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)))


def _compare(node):
    for i, op in enumerate(node.ops):
        if type(op) in SWAP:
            ops = [*node.ops]
            ops[i] = SWAP[type(op)]()
            yield "compare", f"({ast.unparse(ast.Compare(node.left, ops, node.comparators))})"


def _and_or(node):
    yield "and/or", f"({ast.unparse(ast.BoolOp(SWAP[type(node.op)](), node.values))})"


def _arithmetic(node):
    if type(node.op) in SWAP and not (_is_text(node.left) or _is_text(node.right)):
        new = ast.BinOp(node.left, SWAP[type(node.op)](), node.right)
        yield "arithmetic", f"({ast.unparse(new)})"


def _not(node):
    if isinstance(node.op, ast.Not):
        yield "drop not", f"(bool({ast.unparse(node.operand)}))"


def _constant(node):
    if isinstance(node.value, bool):
        yield "flip", str(not node.value)
    elif isinstance(node.value, int):
        yield "number", str(node.value + 1 if node.value < 3 else 0)


def _return(node):
    plain = isinstance(node.value, ast.Constant) and node.value.value in (None, True, False)
    if node.value is not None and not plain:
        yield "return nothing", "return None"


def _call(node):
    if isinstance(node.value, (ast.Call, ast.Await)):
        yield "drop call", "pass"


# {node type: every (what, new source) that breaks one such node}
BREAKS = {ast.Compare: _compare, ast.BoolOp: _and_or, ast.BinOp: _arithmetic, ast.UnaryOp: _not,
          ast.Constant: _constant, ast.Return: _return, ast.Expr: _call,
          ast.Break: lambda _n: [("break", "continue")],
          ast.Continue: lambda _n: [("continue", "break")]}


def _left_alone(node):
    """f-strings, docstrings, log lines and what runs only as a script."""
    if isinstance(node, (ast.JoinedStr, ast.Assert, ast.Import, ast.ImportFrom)):
        return True
    if isinstance(node, ast.If):
        return "__main__" in ast.unparse(node.test)
    if isinstance(node, ast.Expr):
        node = node.value.value if isinstance(node.value, ast.Await) else node.value
        if isinstance(node, ast.Constant):
            return True
    return isinstance(node, ast.Call) and _called(node) in QUIET


def _children(node):
    for name, value in ast.iter_fields(node):
        if name not in ("annotation", "returns", "type_params", "decorator_list"):
            for child in value if isinstance(value, list) else [value]:
                dull = isinstance(child, ast.keyword) and child.arg in DULL
                if isinstance(child, ast.AST) and not dull:
                    yield child


def _walk(node):
    """Every node worth breaking, in source order."""
    if _left_alone(node):
        return
    if hasattr(node, "lineno"):
        yield node
    for child in _children(node):
        yield from _walk(child)


def breaks(path):
    """[(number, first line, last line, what, old, new, whole new source)] of one file."""
    raw = path.read_bytes()
    starts = [0]
    for line in raw.splitlines(keepends=True):
        starts.append(starts[-1] + len(line))
    out = []
    for node in _walk(ast.parse(raw)):
        a = starts[node.lineno - 1] + node.col_offset
        b = starts[node.end_lineno - 1] + node.end_col_offset
        for what, new in BREAKS.get(type(node), lambda _n: ())(node):
            src = raw[:a] + new.encode() + raw[b:]
            try:
                compile(src, str(path), "exec")
            except SyntaxError:
                continue
            out.append((len(out), node.lineno, node.end_lineno, what, raw[a:b].decode(), new, src))
    return out


def sources(only=None):
    found = sorted(p for pat in SOURCES for p in ROOT.glob(pat))
    names = [str(p.relative_to(ROOT)) for p in found]
    return [n for n in names if n not in SKIP_FILES and (not only or n in only)]


# ── running tests in a copy ──────────────────────────────────────────────────

def copy_tree(to):
    if to.exists():
        shutil.rmtree(to)
    shutil.copytree(ROOT, to, symlinks=True,
                    ignore=lambda _d, names: [n for n in names if n in LEAVE_OUT])
    return to


def _limits():
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))     # a break can eat all memory


def pytest(tree, args, timeout, extra_env=None):
    """pytest's exit code in this copy, or None when it had to be stopped."""
    env = {k: v for k, v in os.environ.items() if not k.endswith(("_KEY", "_TOKEN", "_SECRET"))}
    env |= {"PYTHONDONTWRITEBYTECODE": "1", "SMOKE_BASE_URL": NO_SITE,
            "PYTHONHASHSEED": "0", **(extra_env or {})}
    cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-m", "not browser"]
    p = subprocess.Popen([*cmd, *args], cwd=tree, env=env, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, preexec_fn=_limits,
                         start_new_session=True)
    try:
        out, _ = p.communicate(timeout=timeout)
        return p.returncode, out
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, 9)
        p.communicate()
        return None, ""


def make_map(out):
    tree = copy_tree(out / "map")
    tests = [t for t in TESTS if (tree / t).is_dir()]
    t0 = time.time()
    code, text = pytest(tree, [*tests, "-rf", "--durations=0", "--durations-min=0.05",
                               "--cov=api", "--cov=apps/noodle/api",
                               "--cov-context=test", "--cov-report="], 1800)
    (out / "map.log").write_text(text)
    bad = sorted({ln.split(" ")[1] for ln in text.splitlines()
                  if ln.startswith(("FAILED ", "ERROR "))})
    import coverage
    data = coverage.CoverageData(str(tree / ".coverage"))
    data.read()
    lines = {}
    for name in sources():
        ctx = data.contexts_by_lineno(str(tree / name))
        lines[name] = {n: sorted({c.rsplit("|", 1)[0] for c in cs if c} - set(bad))
                       for n, cs in ctx.items()}
    (out / "map.json").write_text(json.dumps({"lines": lines, "bad": bad}))
    print(f"map: {time.time() - t0:.0f} s, pytest exit {code}; {text.strip().splitlines()[-1]}")
    print(f"left out because they fail here unbroken: {len(bad)}", *bad[:40], sep="\n  ")


def function_lines(path):
    """The lines inside a function. The rest of a file runs once, at import."""
    return {n for node in ast.walk(ast.parse(path.read_bytes()))
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            for n in range(node.body[0].lineno, node.end_lineno + 1)}


def tests_for(cover, first, last, in_function=True):
    """The tests that run these lines. A line run at import: every test of the module, for
    the map names only the test that happened to import it first."""
    hit = {t for n in range(first, last + 1) for t in cover.get(str(n), [])}
    ran = any(str(n) in cover for n in range(first, last + 1))
    if ran and not (hit and in_function):
        hit = {t for ts in cover.values() for t in ts}
    return sorted(hit)


def try_break(tree, name, brk, tests):
    path = tree / name
    keep = path.read_bytes()
    pick = tree / ".picked-tests"
    # one file per line of the argument file; many tests: name their files instead
    pick.write_text("\n".join(tests if len(tests) <= 150 else
                              sorted({t.split("::")[0] for t in tests})))
    path.write_bytes(brk[6])
    t0 = time.time()
    try:
        code, _ = pytest(tree, ["-x", "--no-header", "--tb=no", f"@{pick}"], 90)
    finally:
        path.write_bytes(keep)
    res = {0: "missed", 1: "caught", 2: "caught", None: "caught-slow"}.get(code, f"odd-{code}")
    return {"file": name, "n": brk[0], "what": brk[3], "res": res, "s": round(time.time() - t0, 1)}


def _to_do(out, only):
    """[(file, break, its tests)] not in results.jsonl yet; counts the lines no test runs."""
    cover = json.loads((out / "map.json").read_text())["lines"]
    log = out / "results.jsonl"
    rows = map(json.loads, log.read_text().splitlines()) if log.exists() else ()
    done = {(r["file"], r["n"]) for r in rows}
    todo, idle = [], Counter()
    for name in sources(only):
        inside = function_lines(ROOT / name)
        for brk in breaks(ROOT / name):
            tests = tests_for(cover[name], brk[1], brk[2], brk[1] in inside)
            if not tests:
                idle[name] += 1
            elif (name, brk[0]) not in done:
                todo.append((name, brk, tests))
    (out / "never-run.json").write_text(json.dumps(idle))
    print(f"to do {len(todo)}, done before {len(done)}, on lines no test runs {sum(idle.values())}",
          flush=True)
    return todo


def run(out, minutes, only, jobs):
    todo = _to_do(out, only)
    trees = queue.Queue()
    for i in range(jobs):
        trees.put(copy_tree(out / f"tree{i}"))
    stop = time.time() + minutes * 60

    def one(item):
        if time.time() > stop:
            return None
        tree = trees.get()
        try:
            return try_break(tree, *item)
        finally:
            trees.put(tree)

    t0, count = time.time(), Counter()
    with cf.ThreadPoolExecutor(jobs) as pool, (out / "results.jsonl").open("a") as f:
        for r in pool.map(one, todo):
            if r is None:
                count["left"] += 1
                continue
            f.write(json.dumps(r) + "\n")
            f.flush()
            count[r["res"]] += 1
            if sum(count.values()) % 100 == 0:
                print(f"{time.time() - t0:.0f} s", dict(count), flush=True)
    print(f"finished in {time.time() - t0:.0f} s:", dict(count))


# ── reading the result ───────────────────────────────────────────────────────

def missed(out):
    rows = [json.loads(x) for x in (out / "results.jsonl").read_text().splitlines()]
    idle = json.loads((out / "never-run.json").read_text())
    by = defaultdict(list)
    for r in rows:
        by[r["file"]].append(r)
    print("file | broken | missed | on lines no test runs | numbers of the missed")
    for name in sorted(set(by) | set(idle)):
        gone = sorted(r["n"] for r in by[name] if r["res"] == "missed")
        print(name, len(by[name]), len(gone), idle.get(name, 0), ",".join(map(str, gone)),
              sep=" | ")
    print("all:", dict(Counter(r["res"] for r in rows)), "never run:", sum(idle.values()))


def show(name, numbers):
    want = {int(n) for n in numbers.split(",")}
    for n, first, _last, what, old, new, _src in breaks(ROOT / name):
        if n in want:
            print(f"{n:4} {name}:{first} {what}: {' '.join(old.split())[:90]}  =>  {new[:90]}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("step", choices=("map", "run", "missed", "show"))
    ap.add_argument("what", nargs="*")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--minutes", type=float, default=110)
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 2)
    a = ap.parse_args()
    if a.step == "show":
        return show(*a.what)
    if not a.out:
        ap.error("--out DIR is needed, outside the repo")
    a.out = a.out.resolve()
    a.out.mkdir(parents=True, exist_ok=True)
    if a.step == "map":
        return make_map(a.out)
    if a.step == "run":
        return run(a.out, a.minutes, a.only, a.jobs)
    return missed(a.out)


if __name__ == "__main__":
    main()
