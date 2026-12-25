"""Agents finish what they are given, even when a tool fails and the model would rather apologize."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from conftest import SLOW

from aethron import brain as B, makers, tasks, tools, web
from aethron.agents import agents
from aethron.config import WORKSPACE, settings, store, vault
from aethron.llm import PROVIDERS, llm
from aethron.missions import missions
from aethron.teams import teams

SORRY = ("I apologize, but I am currently experiencing temporary issues with my search tools. Regarding WhatsApp, I do not have direct integration. "
         "Would you like me to try searching again once my connection is stable?")


def call(name, **args):
    return {"role": "assistant", "content": None, "tool_calls": [{"id": name, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}


def test_the_lead_task_of_the_screenshot(monkeypatch):
    """Search is down and the model gives up at first. It must go on, deliver a sheet and send it."""
    monkeypatch.setattr(web, "search", lambda *a: (_ for _ in ()).throw(ValueError("No search service answers")))
    monkeypatch.setattr(makers, "businesses", lambda *a: [{"name": f"Shop {i}", "phone": f"+92 300 {i:07}", "type": "restaurant", "address": "Lahore", "website": "", "social": "none listed", "email": ""} for i in range(25)])
    sent = []
    from aethron.phone import phone
    monkeypatch.setattr(phone, "send", lambda t: (sent.append(t), "Sent to the phone by WhatsApp.")[1])
    monkeypatch.setattr(phone, "send_file", lambda p: (sent.append(p.name), "File sent.")[1], raising=False)
    script = [call("web_search", query="leads"), {"role": "assistant", "content": SORRY},
              call("more_tools", areas=["make"]), call("find_businesses", kind="restaurant", city="Lahore", sheet="Leads"), call("send_to_phone", text="25 leads", file="Leads.xlsx"),
              {"role": "assistant", "content": "25 restaurants without a website are in Leads.xlsx, and the sheet is on your WhatsApp."}]
    seen = []

    def chat(messages, tools=None, *a, **k):
        if tools is None and "Was the task really carried out" in str(messages[-1]["content"]):
            bad = "apologize" in messages[-1]["content"]
            return {"content": json.dumps({"done": not bad, "missing": "the leads, the sheet and the message"})}
        if tools is None:
            return {"content": "Use find_businesses first when web_search fails."}
        seen.append(messages[-1])
        return script.pop(0)
    monkeypatch.setattr(llm, "chat", chat)
    out = B.run_agent(agents.get("atlas"), "get the leads who don't have websites, make a sheet and send me the numbers", threading.Event())
    assert "Leads.xlsx" in out and not script
    assert (WORKSPACE / "Leads.xlsx").exists() and "Leads.xlsx" in sent
    assert "different ones" in str([m for m in seen if m["role"] == "user"][-1]["content"]) or any("not finished" in str(m["content"]) for m in seen)
    assert tasks.listing()[0]["status"] == "done"
    end = time.time() + 5
    while time.time() < end and "find_businesses first" not in B.lessons(agents.get("atlas")):
        time.sleep(0.05)
    assert "find_businesses first" in B.agent_prompt(agents.get("atlas"))
    (WORKSPACE / "Leads.xlsx").unlink()


def test_work_that_cannot_be_done_is_not_called_finished(monkeypatch):
    monkeypatch.setattr(llm, "chat", lambda m, tools=None, *a, **k: {"role": "assistant", "content": SORRY} if tools else {"content": '{"done": false, "missing": "everything"}'})
    out = B.run_agent(agents.get("atlas"), "do it", threading.Event())
    assert out.startswith("NOT FINISHED") and tasks.listing()[0]["status"] == "partial"


class Hang(BaseHTTPRequestHandler):
    """Like a crowded free router: says it is working, for ever."""

    def log_message(self, *a):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers["content-length"]))
        self.send_response(200)
        self.end_headers()
        try:
            while True:
                self.wfile.write(b": OPENROUTER PROCESSING\n\n")
                self.wfile.flush()
                time.sleep(0.2)
        except OSError:
            pass


def test_a_hanging_service_is_left_at_once(monkeypatch):
    s = ThreadingHTTPServer(("127.0.0.1", 0), Hang)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setitem(PROVIDERS["openrouter"], "base", f"http://127.0.0.1:{s.server_port}")
    vault.set("openrouter", "k")
    monkeypatch.setattr(llm, "order", lambda: ["openrouter", "custom"])
    llm.cool.clear()
    llm.speed.clear()
    t = time.time()
    assert "weekly report" in llm.chat([{"role": "user", "content": "hi"}], first=2)["content"]
    first = time.time() - t
    t = time.time()
    llm.chat([{"role": "user", "content": "hi"}], first=2)
    vault.set("openrouter", "")
    llm.speed.clear()
    assert first < 5 * SLOW and time.time() - t < 2.5 * SLOW           # the next question does not even try it


def test_teams(monkeypatch):
    t = teams.from_template("Social Media")
    assert agents.get("pixel")["role"] == "Post design" and teams.find("social media team")["id"] == t["id"]
    got = []
    monkeypatch.setattr(missions, "start", lambda goal, team=None, **k: (got.append((goal, team["name"])), {"team_name": team["name"], "title": goal})[1])
    assert B.brain._team("team Social Media: Post About Eid") and got == [("Post About Eid", "Social Media")]
    from aethron import api
    job = api.team_work(t["id"], "weekly plan", "2099-01-01 09:00", "weekly")
    assert job["text"] == "team Social Media: weekly plan" and job["action"] == "run"
    api.scheduler.delete(job["id"])
    teams.delete(t["id"])


def test_interrupted_work_goes_on(monkeypatch):
    m = {"id": "m_x", "kind": "mission", "title": "Plan", "goal": "g", "status": "stopped", "report": "", "error": "", "created": time.time(), "ended": 0,
         "steps": [{"id": "1", "agent": "atlas", "title": "a", "task": "a", "needs": [], "status": "done", "result": "A"}, {"id": "2", "agent": "quill", "title": "b", "task": "b", "needs": ["1"], "status": "stopped", "result": ""}]}
    store.save_doc("mission", "m_x", m)
    assert "continue the last work" in B.recent_work()
    ran = []
    from aethron import missions as M
    monkeypatch.setattr(M, "run_agent", lambda a, t, c, i, ctx: (ran.append(t), "B")[1])
    monkeypatch.setattr(llm, "complete", lambda *a, **k: "final")
    missions.resume()
    end = time.time() + 6
    while store.doc("m_x")["status"] != "done" and time.time() < end:
        time.sleep(0.05)
    assert ran == ["b"] and store.doc("m_x")["report"] == "final"
    store.del_doc("m_x")


@pytest.mark.parametrize("name", ["make_sheet", "design_picture", "edit_video", "send_to_phone", "give_team_work", "browser_upload", "wait_for_user"])
def test_tools_are_there(name):
    assert name in tools.TOOLS and settings["show_mouse"]


def test_documents_of_every_kind_can_be_read(tmp_path, monkeypatch):
    import zipfile

    from openpyxl import Workbook

    from aethron.config import WORKSPACE
    folder = WORKSPACE / "Files"
    folder.mkdir(exist_ok=True)
    book = Workbook()
    book.active.append(["Name", "Fee"])
    book.active.append(["Sana", 4500])
    book.save(folder / "fees.xlsx")
    with zipfile.ZipFile(folder / "a.docx", "w") as z:
        z.writestr("word/document.xml", "<w:p><w:t>Terms &amp; dates</w:t></w:p>")
    stream = b"BT /F1 24 Tf 50 700 Td (Admission open now for all) Tj ET"
    objs = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>", b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>", b"<</Length %d>>stream\n%s\nendstream" % (len(stream), stream), b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    pdf, at = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        at.append(len(pdf))
        pdf += b"%d 0 obj%s\nendobj\n" % (i, o)
    pdf += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % a for a in at) + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (len(pdf))
    (folder / "a.pdf").write_bytes(pdf)
    (folder / "long.txt").write_text("a" * 20000 + "the end", "utf-8")
    read = tools.TOOLS["read_file"]["fn"]
    assert "Sana\t4500" in read(path="Files/fees.xlsx") and "Terms & dates" in read(path="Files/a.docx") and "Admission open now" in read(path="Files/a.pdf")
    assert "Part 1 of 2" in read(path="Files/long.txt") and "the end" in read(path="Files/long.txt", part=2)


def test_files_given_with_a_command_reach_the_brain(monkeypatch):
    from aethron import api
    from aethron.config import WORKSPACE
    said = []
    monkeypatch.setattr(api.brain, "ask", lambda text, source: said.append(text))
    (WORKSPACE / "Files").mkdir(exist_ok=True)
    (WORKSPACE / "Files" / "plan.txt").write_text("x", "utf-8")
    api.ask("Summarise this", ["Files/plan.txt"])
    api.ask("", ["Files/plan.txt"])
    assert said[0] == "Summarise this\n\nAttached: Files/plan.txt" and said[1].endswith("Attached: Files/plan.txt") and "tell me" in said[1]
    for bad in ("../settings.json", "Files/gone.txt"):
        with pytest.raises(ValueError):
            api.ask("read", [bad])
