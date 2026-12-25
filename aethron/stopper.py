"""One stop for everything. Every piece of work carries a token; Stop sets all of them at once, whoever started the work:
the chat, a mission, a team, the live conversation, a team call, a program or the mouse."""
import contextlib
import threading
import time
import weakref


class Cancelled(Exception):
    """The user pressed or said Stop."""

    def __init__(self, text="Stopped"):
        super().__init__(text)


class Token(threading.Event):
    pass


_here = threading.local()


def current():
    """The token of the work this thread belongs to, if any."""
    return getattr(_here, "token", None)


def check():
    t = current()
    if t is not None and t.is_set():
        raise Cancelled()


def pause(secs):
    """A wait that ends at once when Stop is pressed."""
    t = current()
    if t is None:
        time.sleep(secs)
    elif t.wait(secs):
        raise Cancelled()


def actor():
    """Which agent this thread works for."""
    return getattr(_here, "who", "")


@contextlib.contextmanager
def acting(who):
    old, _here.who = actor(), who
    try:
        yield
    finally:
        _here.who = old


@contextlib.contextmanager
def scope(token):
    old, _here.token = current(), token
    try:
        yield token
    finally:
        _here.token = old


def until(fn, token):
    """Runs fn, but never waits for it after Stop: a website or service that hangs is simply left behind."""
    if token is None:
        return fn()
    if token.is_set():
        raise Cancelled()
    box, done, who = [], threading.Event(), actor()

    def go():
        try:
            with scope(token), acting(who):
                box.append((True, fn()))
        except BaseException as e:
            box.append((False, e))
        done.set()
    threading.Thread(target=go, daemon=True, name="work").start()
    while not done.wait(0.04):
        if token.is_set():
            raise Cancelled()
    if token.is_set():
        raise Cancelled()
    ok, value = box[0]
    if ok:
        return value
    raise value


class Stopper:
    def __init__(self):
        self.lock, self.tokens = threading.Lock(), weakref.WeakSet()
        self.hooks, self.count, self.who = [], 0, ""

    def token(self):
        t = Token()
        with self.lock:
            self.tokens.add(t)
        return t

    def on_stop(self, fn):
        self.hooks.append(fn)
        return fn

    def everything(self, who="you"):
        """Returns how many jobs were running."""
        from . import tasks
        from .bus import publish
        from .config import log
        with self.lock:
            self.count, self.who = self.count + 1, who
            live = [t for t in self.tokens if not t.is_set()]
        n = len(tasks.running())
        for t in live:
            t.set()
        for fn in self.hooks:
            try:
                fn()
            except Exception as e:
                log(f"Stopping: {type(e).__name__}: {e}", level="warn")
        log(f"Stopped by {who}" + (f": {n} job{'s' if n > 1 else ''}" if n else ""))
        publish("stopped", count=n)
        return n


stopper = Stopper()
