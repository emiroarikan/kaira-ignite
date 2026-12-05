"""The page's JavaScript must at least parse: one syntax error leaves the station screen blank ("reconnecting...")."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

PAGE = Path(__file__).resolve().parent.parent / "ui" / "static" / "index.html"


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_page_script_parses(tmp_path):
    js = "\n".join(re.findall(r"<script>(.*?)</script>", PAGE.read_text(), re.S))
    f = tmp_path / "page.js"
    f.write_text(js)
    r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
