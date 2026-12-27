"""Builds the one-file installer:  python packaging/make_single.py OUTPUT.py"""
import base64
import io
import sys
import textwrap
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from aethron import __version__  # noqa: E402

buf = io.BytesIO()
with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    for p in sorted(ROOT.rglob("*")):
        rel = p.relative_to(ROOT)
        if p.is_file() and rel.parts[0] in ("aethron", "AETHRON.pyw", "AETHRON_CONNECTOR.py", "requirements.txt", "requirements-extra.txt", "README.md", "OFFLINE VOICE.bat", "LICENSE-THIRD-PARTY.md") and "__pycache__" not in rel.parts:
            z.write(p, rel.as_posix())
data = "\n".join(textwrap.wrap(base64.b64encode(buf.getvalue()).decode(), 160))
text = (ROOT / "packaging" / "installer_template.py").read_text("utf-8").replace("@@VERSION@@", __version__).replace("@@DATA@@", data)
Path(sys.argv[1]).write_text(text, "utf-8")
print(sys.argv[1], len(text) // 1024, "KB")
