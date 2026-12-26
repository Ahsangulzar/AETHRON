"""One tab for one thing, and closing closes that tab only."""
import time

import pytest

from aethron import commands, system
from aethron.tabs import browser_of, key_of, page_of, tabs


class Desk:
    """A desktop with a browser whose tabs can be opened, chosen and closed."""

    def __init__(self):
        self.chrome = ["Inbox - Gmail", "My bank"]
        self.at, self.top, self.killed, self.opened, self.keys = 0, 1, [], [], []
        self.apps = {2: "Untitled - Notepad", 3: "AETHRON"}

    def windows(self):
        rows = [{"hwnd": 1, "title": self.chrome[self.at] + " - Google Chrome"}] if self.chrome else []
        rows += [{"hwnd": k, "title": v} for k, v in self.apps.items()]
        return sorted(rows, key=lambda w: w["hwnd"] != self.top)

    def open(self, title):
        self.chrome.append(title)
        self.at, self.top = len(self.chrome) - 1, 1

    def select(self, hwnd, name):
        for i, t in enumerate(self.chrome):
            if name in t.lower():
                self.at = i
                return True
        return False

    def press(self, combo):
        self.keys.append(combo)
        if combo == "ctrl+w" and self.top == 1:
            self.chrome.pop(self.at)
            self.at = 0


@pytest.fixture
def desk(monkeypatch):
    d = Desk()
    monkeypatch.setattr(system, "windows", d.windows)
    monkeypatch.setattr(system, "front_window", lambda: d.windows()[0])
    monkeypatch.setattr(system, "bring_front", lambda h: setattr(d, "top", h))
    monkeypatch.setattr(system, "press_keys", d.press)
    monkeypatch.setattr(system, "MAC", False)          # a Mac closes tabs in its own way, see test_mac.py
    monkeypatch.setattr(tabs, "_select", d.select)
    tabs.items.clear()
    yield d
    tabs.items.clear()


def seen(what, title):
    it = tabs.opening(what)
    it.update(title=title, hwnd=1, at=time.time() - 60)


def test_names():
    assert browser_of("Report - Personal - Microsoft\u200b Edge") == "microsoft edge" and page_of("Report - Personal - Microsoft\u200b Edge") == "Report"
    assert page_of("(3) Inbox - Gmail - Google Chrome") == "Inbox - Gmail"
    assert key_of("https://www.Example.com/a/") == key_of("http://example.com/a#top") != key_of("https://example.com/b")


def test_the_same_page_is_not_opened_twice(desk):
    desk.open("Leads.html")
    seen("https://x.pk/leads", "Leads.html")
    desk.at = 0
    assert "already open" in tabs.reuse("https://x.pk/leads") and desk.chrome[desk.at] == "Leads.html" and len(desk.chrome) == 3
    assert tabs.reuse("https://x.pk/other") == ""


def test_a_closed_page_is_opened_again(desk):
    seen("https://x.pk/leads", "Leads.html")
    assert tabs.reuse("https://x.pk/leads") == ""


def test_a_changed_file_is_refreshed_in_its_tab(desk):
    desk.open("Report")
    seen("C:/w/report.html", "Report")
    tabs.reuse("C:\\w\\report.html", changed=time.time())
    assert desk.keys == ["f5"] and len(desk.chrome) == 3


def test_closing_closes_only_that_tab(desk):
    desk.open("Lofi music - YouTube")
    assert "stay open" in tabs.close("youtube")
    assert desk.chrome == ["Inbox - Gmail", "My bank"]


def test_close_chrome_leaves_the_users_tabs(desk):
    desk.open("Leads.html")
    seen("https://x.pk/leads", "Leads.html")
    assert "Leads.html" in system.close_app("chrome") and desk.chrome == ["Inbox - Gmail", "My bank"]
    out = system.close_app("chrome.exe")
    assert "leave yours alone" in out and len(desk.chrome) == 2


def test_nothing_is_closed_when_the_name_is_unknown(desk):
    assert tabs.close("netflix") == "" and tabs.close("") == "" and not desk.keys


def test_a_program_window_is_not_a_tab(desk):
    assert tabs.close("notepad") == "" and not desk.keys


TWO = [dict(left=-1920, top=0, width=1920, height=1080, n=1, main=False), dict(left=0, top=0, width=1366, height=768, n=2, main=True)]


@pytest.mark.parametrize("which,left", [("second", -1920), ("doosri", -1920), ("main", 0), ("laptop", 0), ("left", -1920), ("right", 0), ("other", -1920), ("1", 0)])
def test_which_screen(which, left):
    assert system.pick_monitor(which, TWO)["left"] == left


def test_screens_and_places():
    assert system.monitor_at(-500, 300, TWO) is TWO[0] and system.monitor_at(700, 5000, TWO) is TWO[1]
    with pytest.raises(ValueError, match="2 screens"):
        system.pick_monitor("7", TWO)


def test_work_goes_to_the_other_screen(monkeypatch):
    from aethron.hands import Hands
    where = {1: TWO[1], 5: TWO[1]}
    moved = []
    monkeypatch.setattr(system, "windows", lambda: [{"hwnd": 1, "title": "AETHRON"}, {"hwnd": 5, "title": "Word"}])
    monkeypatch.setattr(system, "monitor_of", lambda h, rows=None: where[h])
    monkeypatch.setattr(system, "is_minimized", lambda h: False)
    monkeypatch.setattr(system, "move_to_monitor", lambda h, m: moved.append((h, m["left"])))
    Hands._share(1, TWO)
    assert moved == [(5, -1920)]


@pytest.mark.parametrize("text,ok", [("close youtube tab", 1), ("ye tab band karo", 1), ("close all of chrome", 1), ("poora chrome band karo", 1), ("move word to the second screen", 1),
                                     ("chrome ko doosri screen par le jao", 1), ("kitni screens lagi hain", 1), ("close chrome", 1)])
def test_words(text, ok):
    assert commands.known(text)
