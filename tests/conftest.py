import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

os.environ["AETHRON_HOME"] = tempfile.mkdtemp(prefix="aethron-test-")
os.environ["AETHRON_NO_KEYRING"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402

if sys.platform == "darwin":        # as app.py does; otherwise the Mac wakes a program in the background late
    from aethron import mac  # noqa: E402
    mac.awake()

from aethron import tunnel  # noqa: E402


def _never(progress=None):
    raise ValueError("Tests never open a tunnel to the internet.")


tunnel.real_fetch, tunnel.fetch = tunnel.fetch, _never

PORT = 9917
SLOW = 6 if os.environ.get("CI") else 1      # shared computers of GitHub stall for seconds now and then


@pytest.fixture(scope="session", autouse=True)
def provider():
    p = subprocess.Popen([sys.executable, str(Path(__file__).parent / "mock_provider.py"), str(PORT)])
    for _ in range(50):
        try:
            urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{PORT}/v1/models")
            break
        except OSError:
            time.sleep(0.1)
    from aethron.config import settings
    settings.update({"custom_base": f"http://127.0.0.1:{PORT}/v1", "provider_order": ["custom"], "models": {"custom": "mock-large"},
                     "speak": "never", "sfx": False})
    yield
    p.kill()


@pytest.fixture(autouse=True)
def balanced():
    from aethron import approvals
    from aethron.config import settings
    from aethron.llm import llm
    settings.update({"access": "balanced", "models": {"custom": "mock-large"}})
    llm.cool.clear()
    approvals.pending.clear()
