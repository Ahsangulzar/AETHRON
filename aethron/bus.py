"""Event bus and the assistant state shown by the core."""
import contextlib
import threading
import time

_subs = []
_lock = threading.Lock()


def subscribe(fn):
    with _lock:
        _subs.append(fn)
    return fn


def publish(kind, **data):
    event = {"type": kind, "ts": time.time(), **data}
    for fn in list(_subs):
        try:
            fn(event)
        except Exception:  # a broken listener must never stop the sender
            pass
    return event


class CoreState:
    """The core never pretends: its state is derived from what is running now."""

    PRIORITY = ["error", "speaking", "listening", "executing", "thinking"]

    def __init__(self):
        self._held = {}
        self._lock = threading.Lock()
        self.online = False
        self.current = "offline"
        self.detail = ""

    def _derive(self):
        for name in self.PRIORITY:
            if self._held.get(name):
                return name
        return "idle" if self.online else "offline"

    def _emit(self, detail=None):
        new = self._derive()
        if new != self.current or detail is not None:
            self.current = new
            self.detail = detail or ""
            publish("state", state=new, detail=self.detail)

    @contextlib.contextmanager
    def hold(self, name, detail=""):
        with self._lock:
            self._held[name] = self._held.get(name, 0) + 1
            self._emit(detail)
        try:
            yield
        finally:
            with self._lock:
                self._held[name] -= 1
                self._emit()

    def set_online(self, online):
        with self._lock:
            self.online = bool(online)
            self._emit()

    def flash_error(self, detail, seconds=4):
        def run():
            with self.hold("error", detail):
                time.sleep(seconds)
        threading.Thread(target=run, daemon=True).start()


core = CoreState()
