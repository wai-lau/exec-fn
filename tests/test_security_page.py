"""/security: what the page draws from made-up traffic numbers (no site, no log files)."""
import importlib.util
import re
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "security_page", Path(__file__).resolve().parents[1] / "api" / "security.py")
security = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(security)

DATA = {"web": {"top_404": [["/wp-login.php", 40], ["/<b>.env", 10]]},
        "geo": {"geo": [{"lat": 45, "lon": -73, "total": 9, "ssh": 5, "web": 4}],
                "cc_map": {"CA": "Canada"}, "country": [["CA", 200], ["US", 50]],
                "asn": [["AS1 Example Net", 7]]}}


def test_chart_labels_are_page_text_not_part_of_a_drawing():
    """Text inside an SVG shrinks with it: on a phone these labels were 5 to 9px tall."""
    page = security.render_security(DATA)
    drawings = "".join(re.findall(r"<svg.*?</svg>", page, re.S))
    for words in ("Canada", "AS1 Example Net", "/wp-login.php", "SSH login bots", "200"):
        assert words in page and words not in drawings, words


def test_bars_are_sized_against_the_largest_and_labels_are_escaped():
    page = security.render_security(DATA)
    assert re.findall(r"--w:([\d.]+)", page) == ["1.0000", "0.2500", "1.0000", "1.0000", "0.2500"]
    assert "/&lt;b&gt;.env" in page and "<b>" not in page


def test_no_data_says_so():
    assert "Telemetry not generated yet" in security.render_security({})
