"""An update starts with the data of an older version. A fresh folder never shows these faults, so this one is not fresh."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
OLD = [{"id": "sentinel", "name": "Sentinel", "role": "Computer control", "prompt": "You operate this computer: apps, windows, volume.", "tools": ["system"]},
       {"id": "pixel", "name": "Pixel", "role": "Post design", "prompt": "You design posts, stories, banners, posters and thumbnails with design_picture. Use large text.", "tools": ["make"]},
       {"id": "reel", "name": "Reel", "role": "Video editing", "prompt": "You edit videos with edit_video: cut the best parts, make them vertical.", "tools": ["make", "files"]},
       {"id": "ag_1", "name": "Mine", "role": "Own", "prompt": "My own words.", "tools": ["web"]}]


def start(home, code):
    return subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={**os.environ, "AETHRON_HOME": str(home), "AETHRON_NO_KEYRING": "1", "PYTHONDONTWRITEBYTECODE": "1"}, capture_output=True, text=True, timeout=90)


@pytest.mark.parametrize("first", ["api", "teams", "agents", "brain", "voice", "tools", "phone", "approvals", "creator"])
def test_it_starts_with_agents_saved_by_an_older_version(tmp_path, first):
    (tmp_path / "agents.json").write_text(json.dumps(OLD), "utf-8")
    r = start(tmp_path, f"import aethron.{first}; from aethron import api; from aethron.agents import agents; print({{a['id']: a['prompt'] for a in agents.items}})")
    assert not r.returncode, r.stderr[-800:]
    prompts = eval(r.stdout.strip().splitlines()[-1])
    assert "design_picture. Use large" not in prompts["pixel"] and "senior video editor" in prompts["reel"] and prompts["ag_1"] == "My own words."


@pytest.mark.parametrize("bad", ["", "{", "[]", "null", '[{"id": "x"}]', '[1, null, {"id": "a", "name": "A"}]', '{"a": 1}'])
def test_it_starts_with_a_damaged_agents_file(tmp_path, bad):
    (tmp_path / "agents.json").write_text(bad, "utf-8")
    r = start(tmp_path, "from aethron import api; from aethron.agents import agents; assert agents.active()")
    assert not r.returncode, r.stderr[-800:]
