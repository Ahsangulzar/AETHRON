"""What AETHRON does on a Mac. Most of it runs on a real Mac only (GitHub's), the rest with stand-ins everywhere."""
import sys
import time
import types

import pytest

from aethron import system

ON_MAC = sys.platform == "darwin"
real = pytest.mark.skipif(not ON_MAC, reason="needs a Mac")


@pytest.fixture
def mac(monkeypatch):
    from aethron import mac as m
    return m


def test_words_of_the_user_never_become_script(mac, monkeypatch):
    seen = []
    monkeypatch.setattr(mac.subprocess, "run", lambda cmd, **k: seen.append(cmd) or types.SimpleNamespace(returncode=0, stdout="", stderr=""))
    monkeypatch.setattr(mac, "running", lambda: [types.SimpleNamespace(localizedName=lambda: "Safari")])
    evil = '" & (do shell script "echo hi") & "'
    assert mac.close_tab(evil) == "" and seen[0][-1] == evil and evil not in seen[0][2]


def test_a_missing_permission_is_explained(mac, monkeypatch):
    monkeypatch.setattr(mac.subprocess, "run", lambda cmd, **k: types.SimpleNamespace(returncode=1, stdout="", stderr="12:20: execution error: Not authorized to send Apple events to System Events. (-1743)"))
    with pytest.raises(ValueError, match="Privacy & Security"):
        mac.osa("x")


def test_shortcuts_become_mac_shortcuts(mac):
    assert [mac.combo(x) for x in ("ctrl+s", "Control + V", "ctrl+shift+t", "command+space", "alt+tab", "ctrl+left", "enter", "option+a")] == ["cmd+s", "cmd+v", "cmd+shift+t", "cmd+space", "alt+tab", "ctrl+left", "enter", "alt+a"]


def test_start_at_login(mac, monkeypatch, tmp_path):
    import plistlib
    f = tmp_path / "a/x.plist"
    monkeypatch.setattr(mac, "LAUNCH", f)
    mac.autostart(True, ["/usr/bin/open", "-a", "AETHRON.app", "--args", "--background"])
    d = plistlib.loads(f.read_bytes())
    assert d["RunAtLoad"] and d["ProgramArguments"][-1] == "--background"
    mac.autostart(False, [])
    assert not f.exists()


@real
def test_apps_and_name():
    names = {a["name"] for a in system.apps()}
    assert {"Safari", "Finder", "TextEdit"} <= names and system.OS_NAME.startswith("macOS ")
    assert system.find_app("notepad")["name"] == "TextEdit" and system.find_app("browser")["name"] == "Safari"


@real
def test_open_see_and_close_a_program():
    assert system.open_app("TextEdit") == "Opened TextEdit."
    end = time.time() + 40
    while time.time() < end and not system.mac._app("TextEdit"):
        time.sleep(.5)
    assert system.mac._app("TextEdit")
    assert isinstance(system.windows(), list) and "TextEdit" in system.window_action("textedit", "focus")
    assert system.close_app("textedit").startswith("Closed")
    assert "not open" in system.close_app("textedit")


@real
def test_volume_clipboard_and_screen():
    system.clipboard("Salam سلام 🙂")
    assert system.clipboard() == "Salam سلام 🙂"
    v = system.volume()
    assert set(v) == {"level", "muted"}
    rows = system.monitors()
    assert rows and rows[0]["width"] > 300
    assert system.screenshot(400).width == 400


@real
def test_events_can_be_made():
    c = system.mac.Controller()
    c._send(0, False, "ä")
    c._send(system.mac.NAMED["shift"], False)
    assert system.mac.idle() >= 0 and isinstance(system.mac.trusted(), bool)


@real
def test_the_window_in_front_is_read_or_explained():
    from aethron.hands import hands
    out = hands.look()
    assert out.startswith("Window in front") or "Privacy & Security" in out


@real
def test_speech_without_internet():
    from aethron.voice import Voice
    data, rate = Voice._sapi("Hello from the Mac", 0)
    assert rate == 22050 and len(data) > rate / 3 and abs(data).max() > .01


@real
def test_disk_and_firewall_answer():
    assert system.mac.disk_encrypted() in (True, False, None) and system.mac.firewall() in (True, False, None)


@real
def test_macos_is_asked_not_to_slow_it_down(mac):
    mac.awake()
    held = mac._busy
    mac.awake()
    assert held is not None and mac._busy is held


def test_certificates_when_python_has_none(monkeypatch):
    import os
    import ssl

    import aethron
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    monkeypatch.delenv("SSL_CERT_DIR", raising=False)
    monkeypatch.setattr(ssl, "get_default_verify_paths", lambda: types.SimpleNamespace(cafile="/there", capath=None))
    aethron._certificates()
    assert "SSL_CERT_FILE" not in os.environ
    monkeypatch.setattr(ssl, "get_default_verify_paths", lambda: types.SimpleNamespace(cafile=None, capath=None))
    aethron._certificates()
    made = os.environ.pop("SSL_CERT_FILE")
    assert made.endswith("cacert.pem") and ssl.create_default_context(cafile=made).cert_store_stats()["x509_ca"] > 50


def test_a_silent_microphone_opens_again_when_the_user_allowed_it(mac, monkeypatch):
    from aethron.voice import voice
    opened, answers = [], iter([None, None, True])
    monkeypatch.setattr(mac, "mic_allowed", lambda: next(answers))
    monkeypatch.setattr("aethron.voice.time.sleep", lambda s: None)
    monkeypatch.setattr(voice, "open_mic", lambda: opened.append(1))
    monkeypatch.setattr(voice, "stream", object())
    monkeypatch.setattr(voice, "heard_sound", False)
    monkeypatch.setattr(voice, "reopened", 0)
    voice._until_allowed()
    assert opened == [1]
    monkeypatch.setattr(voice, "reopened", 3)             # a microphone that is allowed and still silent is not opened for ever
    voice._until_allowed()
    assert opened == [1]


def test_start_at_login_goes_through_the_app(mac, monkeypatch, tmp_path):
    import plistlib
    monkeypatch.setattr(mac, "LAUNCH", tmp_path / "a/x.plist")
    monkeypatch.setattr(mac, "BUNDLE", tmp_path)
    mac.autostart(True, ["/py", "/AETHRON.pyw", "--background"])
    assert plistlib.loads((tmp_path / "a/x.plist").read_bytes())["ProgramArguments"] == ["/usr/bin/open", "-g", "-a", str(tmp_path), "--args", "--background"]


def test_the_launcher_runs_on_both_kinds_of_mac():
    import struct
    from pathlib import Path
    b = (Path(__file__).parent.parent / "aethron/mac_launcher").read_bytes()
    magic, n = struct.unpack(">II", b[:8])
    kinds = {struct.unpack(">I", b[8 + 20 * i:12 + 20 * i])[0] for i in range(n)}
    assert magic == 0xCAFEBABE and kinds == {0x01000007, 0x0100000C}
