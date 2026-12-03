"""The caveats the blog post makes must stay on the tool, and no em or en
dash may reach a reader (page text, tooltips, export)."""

import ast
from io import BytesIO
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import load_workbook

from app import data, layout
from app.export import generate_workbook
from tests.test_exec_content import AS_OF, _text, _voids_frame
from tests.test_export import PARAMS, _addresses, _voids

APP = Path(__file__).resolve().parent.parent / "app"


def test_hero_states_basis_denominator_share_and_seeding():
    text = _text(layout.build_hero(_voids_frame(), AS_OF, None, 200))
    assert "smaller wholesale amount" in text
    assert "checked 200 authorized item-store pairs; the 4 voids are 2.0%" in text
    assert "$32.3M in annual retail scan sales" in text
    assert "Every void in this dataset was planted on purpose" in text


def test_base_line_published_default_view():
    line = layout.base_line(145, 9176, 731_202)
    assert "9,176" in line and "1.6%" in line and "2.3%" in line


def test_pairs_checked_counts_only_authorizations_in_force(monkeypatch):
    auth = pd.DataFrame({
        "sku": ["A", "A", "A"], "store_id": ["1", "2", "3"],
        "authorized_date": pd.to_datetime(["2025-01-01", "2025-01-01", "2026-01-01"]),
        "deauthorized_date": pd.to_datetime([None, "2025-06-01", None]),
    })
    scans = pd.DataFrame({"week_ending": [AS_OF]})
    monkeypatch.setattr(data, "_load_frames", lambda: {"auth": auth, "scans": scans})
    assert data.pairs_checked() == 1


def test_export_carries_caveats_and_no_dashes():
    wb = load_workbook(BytesIO(generate_workbook(_voids(), _addresses(), None, PARAMS)))
    text = "\n".join(
        str(c.value) for ws in wb for r in ws.iter_rows() for c in r if c.value is not None
    )
    assert "judgment, not measured rates" in text
    assert "smaller wholesale amount" in text
    assert "—" not in text and "–" not in text


@pytest.mark.parametrize("path", sorted(APP.rglob("*.py")), ids=lambda p: p.name)
def test_no_em_or_en_dash_in_rendered_strings(path):
    """Every string constant except docstrings and log messages."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    skip = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            skip.add(id(node.value))
        if isinstance(node, ast.Call) and getattr(getattr(node.func, "value", None), "id", "") == "logger":
            skip.update(id(n) for n in ast.walk(node))
    bad = [
        n.value for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, str)
        and id(n) not in skip
        and ("—" in n.value or "–" in n.value) and "<style>" not in n.value
    ]
    assert not bad, bad


def test_loading_overlay_text_has_no_dashes():
    import re
    from app import app as app_module
    visible = re.sub(r"(?s)<style>.*?</style>|<script.*?</script>", "", app_module._LOADING_OVERLAY)
    assert "—" not in visible and "–" not in visible
