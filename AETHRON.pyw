"""Starts AETHRON without a console window."""
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
if sys.stdout is None or sys.stderr is None:      # pythonw has no console
    import os
    sys.stdout = sys.stdout or open(os.devnull, "w")
    sys.stderr = sys.stderr or open(os.devnull, "w")

try:
    from aethron.app import main
    main()
except Exception:
    text = traceback.format_exc()
    try:
        from aethron.config import DATA
        (DATA / "crash.log").write_text(text, "utf-8")
        where = f"\n\nDetails: {DATA / 'crash.log'}"
    except Exception:
        where = ""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, "AETHRON could not start.\n\n" + text.strip().splitlines()[-1] + where, "AETHRON", 0x10)
    else:
        print(text, file=sys.stderr)
    sys.exit(1)
