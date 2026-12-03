"""Headless smoke test of the Streamlit dashboard (every tab renders without an exception)."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app" / "dashboard.py"


@pytest.mark.skipif(not (ROOT / "samples" / "industries49_returns.csv").exists(), reason="sample data missing")
def test_dashboard_renders_industry_sample():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(APP), default_timeout=600)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert len(at.tabs) == 8
    titles = [t.value for t in at.title]
    assert "Hidden Factor Detector" in titles


@pytest.mark.skipif(not (ROOT / "data" / "samples_local" / "sp500_stocks_returns.csv").exists(),
                    reason="local S&P sample not built")
def test_dashboard_renders_stock_sample():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(APP), default_timeout=900)
    at.run()
    at.sidebar.radio[0].set_value("Sample: 20 S&P 500 stocks (local)").run()
    assert not at.exception, [e.value for e in at.exception]
