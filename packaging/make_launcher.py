"""Builds aethron/mac_launcher from mac_launcher.c for Intel and Apple Macs, on any system. Needs: pip install ziglang"""
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
parts = []
with tempfile.TemporaryDirectory() as d:
    for target, cpu, sub in (("x86_64-macos.12.0", 0x01000007, 3), ("aarch64-macos.12.0", 0x0100000C, 0)):
        out = Path(d) / target
        subprocess.run([sys.executable, "-m", "ziglang", "cc", "-target", target, "-Os", "-Wall", "-Wextra", "-s", "-o", out, HERE / "mac_launcher.c"], check=True)
        parts.append((cpu, sub, out.read_bytes()))
head, body, at = struct.pack(">II", 0xCAFEBABE, len(parts)), b"", 1 << 14
for cpu, sub, b in parts:
    head += struct.pack(">IIIII", cpu, sub, at, len(b), 14)
    body += b.ljust((len(b) + 0x3FFF) & ~0x3FFF, b"\0")
    at = (1 << 14) + len(body)
(HERE.parent / "aethron" / "mac_launcher").write_bytes(head.ljust(1 << 14, b"\0") + body[:len(body) - ((-len(parts[-1][2])) & 0x3FFF)])
