"""scripts/mutation-run.py: the breaks it makes, and the ones it leaves alone."""
import importlib.util
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parent.parent / "scripts" / "mutation-run.py"
_spec = importlib.util.spec_from_file_location("mutation_run", _PATH)
mutation_run = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mutation_run)


def _made(tmp_path, source):
    p = tmp_path / "x.py"
    p.write_text(source)
    return [b[6].decode() for b in mutation_run.breaks(p)]


@pytest.mark.parametrize("source, broken", [
    ("x = a < b\n", "x = (a <= b)\n"),
    ("x = a and b\n", "x = (a or b)\n"),
    ("x = not a\n", "x = (bool(a))\n"),
    ("x = True\n", "x = False\n"),
    ("x = 1\n", "x = 2\n"),
    ("x = 500\n", "x = 0\n"),
    ("save(a)\n", "pass\n"),
    ("def f():\n    return a\n", "def f():\n    return None\n"),
    ('x = "é", a == b\n', 'x = "é", (a != b)\n'),
])
def test_one_small_break_at_a_time(tmp_path, source, broken):
    assert _made(tmp_path, source) == [broken]


@pytest.mark.parametrize("source", [
    '"""a docstring"""\n', "log.warning(a)\n", "x: int\n", 'x = f"{a + b}"\n',
    'x = "a" + b\n', "x = get(a, timeout=5)\n", "def f():\n    return None\n",
    'if __name__ == "__main__":\n    main()\n',
])
def test_a_line_no_test_should_pin_is_left_alone(tmp_path, source):
    assert _made(tmp_path, source) == []


def test_a_line_run_only_at_import_gets_every_test_of_its_file():
    cover = {"1": [], "5": ["t::a"], "6": ["t::a", "t::b"]}
    assert mutation_run.tests_for(cover, 6, 6) == ["t::a", "t::b"]
    assert mutation_run.tests_for(cover, 1, 1) == ["t::a", "t::b"]
    assert mutation_run.tests_for(cover, 9, 9) == []
    # a file imported inside a test: the map names that test alone for the file's top lines
    cover["1"] = ["t::a"]
    assert mutation_run.tests_for(cover, 1, 1, in_function=False) == ["t::a", "t::b"]


def test_what_runs_at_import_is_told_from_what_a_call_runs(tmp_path):
    p = tmp_path / "m.py"
    p.write_text("A = 5\n\n\ndef f(x=3):\n    return x + 1\n\n\nclass C:\n    B = 2\n")
    assert mutation_run.function_lines(p) == {5}
