"""What you see while an agent uses the computer: a ring and a name at the mouse pointer, and a small panel with Stop.

Runs as its own small program:  python -m aethron.overlay   (one JSON message per line in, one word per line out)"""
import json
import queue
import sys
import threading
import tkinter as tk

WIN = sys.platform == "win32"
KEY = "#010203"                  # this colour is see-through on Windows


def through(win, click=False):
    """Never takes the focus; the ring also lets every click pass."""
    if not WIN:
        return
    import ctypes
    u = ctypes.windll.user32
    win.update_idletasks()
    h = ctypes.c_void_p(u.GetAncestor(ctypes.c_void_p(win.winfo_id()), 2))
    style = u.GetWindowLongW(h, -20) | 0x08000000 | 0x80 | 0x8 | (0x20 | 0x80000 if click else 0)
    u.SetWindowLongW(h, -20, style)


class Overlay:
    def __init__(self):
        if WIN:
            import ctypes
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
            except OSError:
                pass
        self.root = tk.Tk()
        self.k = max(1.0, self.root.winfo_fpixels("1i") / 96)
        self.root.withdraw()
        self.inbox, self.pulse, self.on, self.color, self.name = queue.Queue(), 0.0, False, "#39e6a4", ""
        self._ring()
        self._panel()
        threading.Thread(target=self._read, daemon=True).start()
        self.root.after(15, self._tick)

    def _window(self, bg):
        w = tk.Toplevel(self.root, bg=bg)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.withdraw()
        return w

    def _ring(self):
        self.ring = self._window(KEY)
        if WIN:
            self.ring.attributes("-transparentcolor", KEY)
        self.rw, self.rh = int(230 * self.k), int(96 * self.k)
        self.c = tk.Canvas(self.ring, width=self.rw, height=self.rh, bg=KEY, highlightthickness=0)
        self.c.pack()
        through(self.ring, True)

    def _panel(self):
        k = self.k
        p = self.panel = self._window("#0a1a33")
        self.pw = int(400 * k)
        f = tk.Frame(p, bg="#050d1c", padx=int(16 * k), pady=int(12 * k))
        f.pack(padx=1, pady=1, fill="both", expand=True)
        top = tk.Frame(f, bg="#050d1c")
        top.pack(fill="x")
        self.dot = tk.Canvas(top, width=int(12 * k), height=int(12 * k), bg="#050d1c", highlightthickness=0)
        self.dot.pack(side="left", padx=(0, int(8 * k)))
        self.title = tk.Label(top, bg="#050d1c", fg="#eaf6ff", font=("Segoe UI Semibold", 12), anchor="w")
        self.title.pack(side="left", fill="x", expand=True)
        self.text = tk.Label(f, bg="#050d1c", fg="#9dbbd6", font=("Segoe UI", 11), anchor="w", justify="left", wraplength=int(364 * k))
        self.text.pack(fill="x", pady=(int(4 * k), int(10 * k)))
        self.row = tk.Frame(f, bg="#050d1c")
        self.row.pack(fill="x")
        self.b = {}
        for id_, label, bg, fg in (("allow", "Allow", "#4fe3ff", "#02101f"), ("deny", "Don't allow", "#12305a", "#eaf6ff"), ("stop", "Stop", "#7a1f2b", "#ffffff"), ("open", "Open AETHRON", "#12305a", "#eaf6ff")):
            self.b[id_] = tk.Button(self.row, text=label, bg=bg, fg=fg, activebackground=bg, activeforeground=fg, relief="flat", bd=0, padx=int(14 * k), pady=int(5 * k),
                                    font=("Segoe UI Semibold", 10), cursor="hand2", command=lambda i=id_: self.say(i))
        self.ask = ""
        through(p)

    def say(self, word):
        print(word + (" " + self.ask if word in ("allow", "deny") else ""), flush=True)
        if word in ("allow", "deny"):
            self.ask = ""
            self.buttons("stop", "open")

    def buttons(self, *ids):
        for b in self.b.values():
            b.pack_forget()
        for i in ids:
            self.b[i].pack(side="left", padx=(0, int(8 * self.k)))

    def _read(self):
        for line in sys.stdin:
            try:
                self.inbox.put(json.loads(line))
            except ValueError:
                pass
        self.inbox.put({"quit": True})

    def _tick(self):
        while not self.inbox.empty():
            self._do(self.inbox.get())
        if self.on:
            x, y = self.root.winfo_pointerxy()
            m = int(40 * self.k)
            self.ring.geometry(f"+{x - m}+{y - m}")
            self._draw()
        self.root.after(15, self._tick)

    def _do(self, m):
        if m.get("quit"):
            return self.root.destroy()
        if "color" in m:
            self.color, self.name = m["color"], m.get("name", "")
            self.dot.delete("all")
            s = int(11 * self.k)
            self.dot.create_oval(1, 1, s, s, fill=self.color, outline="")
        if m.get("title"):
            self.title.configure(text=m["title"][:52])
        if "text" in m:
            self.text.configure(text=m["text"][:170])
        if m.get("click"):
            self.pulse = 1.0
        if "ring" in m:
            self.on = m["ring"] and sys.platform != "darwin"      # a Mac window cannot let clicks through, so the ring would catch them
            self.ring.deiconify() if self.on else self.ring.withdraw()
        if m.get("ask"):
            self.ask = m["ask"]
            self.buttons("allow", "deny")
        elif m.get("buttons"):
            self.buttons(*m["buttons"])
        if "show" in m:
            if m["show"]:
                self.panel.update_idletasks()
                h = self.panel.winfo_reqheight()
                sw, sh = self.panel.winfo_screenwidth(), self.panel.winfo_screenheight()
                self.panel.geometry(f"{self.pw}x{h}+{sw - self.pw - int(22 * self.k)}+{sh - h - int(66 * self.k)}")
                self.panel.deiconify()
                self.panel.lift()
            else:
                self.panel.withdraw()

    def _draw(self):
        c, k = self.c, self.k
        c.delete("all")
        o, r = 40 * k, 20 * k
        c.create_oval(o - r, o - r, o + r, o + r, outline=self.color, width=3 * k)
        if self.pulse > 0:
            q = r + (1 - self.pulse) * 18 * k
            c.create_oval(o - q, o - q, o + q, o + q, outline="#ffffff", width=max(1, 4 * self.pulse * k))
            self.pulse -= 0.06
        if self.name:
            t = c.create_text(o + 34 * k, o + 24 * k, text=self.name, anchor="w", fill="#02101f", font=("Segoe UI Semibold", 11))
            x0, y0, x1, y1 = c.bbox(t)
            c.create_rectangle(x0 - 8 * k, y0 - 3 * k, x1 + 8 * k, y1 + 3 * k, fill=self.color, outline="")
            c.tag_raise(t)


if __name__ == "__main__":
    Overlay().root.mainloop()
