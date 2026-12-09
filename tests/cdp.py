"""The headless driver for the page tests: it lives in the package now (``chartlab/browser.py``, round 6), because the
alert pictures use it too. This module re-exports it, so the tests keep ``from cdp import Browser, edge_path``."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))   # the folder that CONTAINS chartlab

from chartlab.browser import (CDPError, Browser, browser_name, edge_path, find_browser,  # noqa: E402,F401
                              EDGE_PATHS, CHROME_PATHS)
