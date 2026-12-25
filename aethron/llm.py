"""One client for every OpenAI-compatible provider, with automatic fail-over between free keys."""
import json
import re
import threading
import time
from collections import deque

import requests

from . import gemini
from .bus import publish
from . import stopper, tasks
from .stopper import Cancelled
from .config import log, new_id, settings, vault

# tier: free = standing free tier without a card, local = runs on this PC,
#       trial = credit or card needed (details change; the key page of each provider is authoritative)
PROVIDERS = {
    "groq": dict(
        name="Groq", tier="free", base="https://api.groq.com/openai/v1",
        key_url="https://console.groq.com/keys", default="openai/gpt-oss-120b",
        also=["openai/gpt-oss-20b", "qwen/qwen3.8-27b"], prefer=[r"gpt-oss-120b", r"qwen.*27b", r"gpt-oss-20b"], tpm=8000, rpm=10,
        note="Fastest replies. The same key also powers accurate voice recognition (Whisper).",
        steps="Sign in, open API Keys, press Create API Key, copy it here."),
    "gemini": dict(
        name="Google Gemini", tier="free", base="https://generativelanguage.googleapis.com/v1beta/openai",
        key_url="https://aistudio.google.com/apikey", default="gemini-3.5-flash-lite", also=["gemini-3.1-flash-lite", "gemini-3.8-flash"],
        prefer=[r"^(models/)?gemini-[\d.]+-flash-lite$", r"flash-lite", r"flash"], vision=True, tpm=250000, rpm=10,
        note="Start here: this one key also runs the live voice conversation, and can look at your screen. Google may use free-tier prompts to improve its products.",
        steps="Sign in with a Google account, press Create API key, copy it here."),
    "openrouter": dict(
        name="OpenRouter", tier="free", base="https://openrouter.ai/api/v1",
        key_url="https://openrouter.ai/settings/keys", default="openrouter/free", also=[], rpm=20,
        prefer=[r"^openrouter/free$"], vision=True,
        note="One key for many free models. The free router picks one that supports tools.",
        steps="Sign in, open Keys, press Create key, copy it here."),
    "nvidia": dict(
        name="NVIDIA NIM", tier="free", base="https://integrate.api.nvidia.com/v1",
        key_url="https://build.nvidia.com/settings/api-keys", default="openai/gpt-oss-120b", also=[], rpm=40,
        prefer=[r"nemotron-3.*super", r"gpt-oss-120b", r"nemotron-3", r"llama-3\.3-70b-instruct"],
        note="Large open models hosted by NVIDIA, for prototyping. Joining the free Developer Program is required.",
        steps="Sign in, open any model marked Free Endpoint, press Get API Key, copy the nvapi- key here."),
    "cloudflare": dict(
        name="Cloudflare Workers AI", tier="free", base="https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1",
        key_url="https://dash.cloudflare.com/profile/api-tokens", default="@cf/openai/gpt-oss-120b",
        also=["@cf/openai/gpt-oss-20b"], prefer=[], needs_account=True,
        note="Daily free allowance. Needs your Account ID as well as a token.",
        steps="Create a token from the Workers AI template. Copy your Account ID from the dashboard."),
    "cohere": dict(
        name="Cohere", tier="free", base="https://api.cohere.ai/compatibility/v1",
        key_url="https://dashboard.cohere.com/api-keys", default="command-a-03-2025", also=[],
        prefer=[r"command-a-plus", r"command-a-\d", r"command-a", r"command-r-plus"],
        note="Trial key: monthly call limit, personal testing only, not for commercial use.",
        steps="Sign in, open API keys, copy the trial key here."),
    "zai": dict(
        name="Z.ai (GLM)", tier="free", base="https://api.z.ai/api/paas/v4",
        key_url="https://z.ai/manage-apikey/apikey-list", default="glm-4.7-flash", also=["glm-4.5-flash"],
        prefer=[r"glm-4\.7-flash$", r"flash$"],
        note="The Flash models are listed as free.",
        steps="Sign in, open API Keys, create one, copy it here."),
    "ollama": dict(
        name="Ollama (on this PC)", tier="local", base="", key_url="https://ollama.com/download",
        default="", also=[], prefer=[r"qwen", r"gemma", r"gpt-oss", r"llama"], no_key=True,
        note="Runs models on your own computer: private, offline and without limits. Needs a capable PC.",
        steps="Install Ollama, run: ollama pull qwen3:8b. No key needed."),
    "cerebras": dict(
        name="Cerebras", tier="trial", base="https://api.cerebras.ai/v1",
        key_url="https://cloud.cerebras.ai", default="gpt-oss-120b", also=[], prefer=[r"gpt-oss-120b", r"qwen"],
        note="Trial credit only; a payment method may be required.", steps="Sign in and create a key."),
    "mistral": dict(
        name="Mistral", tier="trial", base="https://api.mistral.ai/v1",
        key_url="https://console.mistral.ai/api-keys", default="mistral-small-latest", also=[],
        prefer=[r"mistral-medium-latest", r"mistral-small-latest"],
        note="Its free API plan was reported closed in late 2026; a subscription may be needed.",
        steps="Sign in and create a key."),
    "openai": dict(
        name="OpenAI", tier="paid", base="https://api.openai.com/v1", key_url="https://platform.openai.com/api-keys",
        default="gpt-5-mini", also=[], prefer=[], note="Paid.", steps="Create a key in the dashboard."),
    "custom": dict(
        name="Custom endpoint", tier="custom", base="", key_url="", default="", also=[], prefer=[], needs_base=True,
        note="Any other OpenAI-compatible service or your own server.", steps="Enter its base URL, key and model."),
}
DEFAULT_ORDER = ["gemini"] + [p for p in PROVIDERS if p != "gemini"]


class LLMError(Exception):
    pass


def _task():
    """The piece of work this thread belongs to, if any."""
    import sys
    d = sys.modules.get(__package__ + ".director")          # work of agents always comes through it
    return getattr(d._here, "task", None) if d else None


class ProviderError(Exception):
    def __init__(self, text, status=0, retry_after=0, daily=False):
        super().__init__(text)
        self.status = status
        self.retry_after = retry_after
        self.daily = daily


_THINK = re.compile(r"<think>.*?(?:</think>|\Z)", re.S)
_TOOLTAG = re.compile(r"<tool>(.*?)(?:</tool>|\Z)", re.S)


def count(x):
    """A careful guess at the number of tokens. Urdu and Hindi need far more of them than English."""
    x = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)
    wide = sum(ord(c) > 0x24f for c in x)
    return int((len(x) - wide) / 3.5 + wide / 1.5) + 4


def shrink(messages, room):
    """Fits a conversation into `room` tokens. The instructions, the last request and the newest results stay."""
    out = [dict(m) for m in messages]

    def cut(m, n):
        c = m.get("content")
        if isinstance(c, str) and len(c) > n:
            m["content"] = c[:int(n * .7)] + "\n[shortened]\n" + c[-int(n * .25):]
    total = lambda: sum(count(m) for m in out)
    last_user = max((i for i, m in enumerate(out) if m["role"] == "user"), default=0)
    for limit in (3000, 1200, 500):                       # long older results first
        if total() <= room:
            return out
        for m in out[1:-1]:
            if m["role"] in ("tool", "assistant"):
                cut(m, limit)
    while total() > room and last_user > 1:               # then the oldest talk
        out.pop(1)
        last_user -= 1
        while len(out) > 1 and out[1]["role"] == "tool":
            out.pop(1)
            last_user -= 1
    for limit in (6000, 3000, 1500, 700):
        if total() <= room:
            break
        for m in out:
            cut(m, limit)
    return out


def visible(raw):
    out = _TOOLTAG.sub("", _THINK.sub("", raw))
    # hold back a tag that has only partly arrived
    return re.sub(r"<(?:t(?:h(?:i(?:n(?:k)?)?)?|o(?:o(?:l)?)?)?)?\Z", "", out)


class LLM:
    def __init__(self):
        self.models_cache = {}
        self.cool = {}                     # (provider, model, key number) -> rest until
        self.limits = {}                   # tokens per minute, as the provider reports them
        self.speed = {}                    # seconds until the first word, as measured
        self.used = {}                     # what was sent in the last minute
        self.notes = {}                    # why a key rests, for the screen
        self.no_tools = set()
        self.last = {"provider": "", "model": ""}
        self.session = requests.Session()
        self._lock = threading.Lock()

    # ---- configuration -------------------------------------------------
    def base(self, pid):
        p = PROVIDERS[pid]
        if pid == "custom":
            return settings["custom_base"].rstrip("/")
        if pid == "ollama":
            return settings["ollama_base"].rstrip("/")
        return p["base"].replace("{account}", settings["cf_account"].strip())

    def ready(self, pid):
        p = PROVIDERS[pid]
        if pid == "ollama":
            return "ollama" in settings["provider_order"]
        if pid == "custom":
            return bool(settings["custom_base"])
        if p.get("needs_account") and not settings["cf_account"]:
            return False
        return any(self.key(pid, n) for n in range(6))

    def order(self):
        chosen = [p for p in settings["provider_order"] if p in PROVIDERS]
        from .privacy import allowed
        return [p for p in chosen + [p for p in DEFAULT_ORDER if p not in chosen] if self.ready(p) and allowed(p)]

    @staticmethod
    def slots(pid):
        """Several keys for one service: number 0 is the main one, the others take over when it is used up."""
        found = [n for n in range(6) if vault.get(pid if not n else f"{pid}#{n}")]
        return found or [0]

    @staticmethod
    def key(pid, slot=0):
        from .privacy import allowed
        if not allowed(pid):
            return ""
        return vault.get(pid if not slot else f"{pid}#{slot}")

    # ---- staying inside the free limits ------------------------------------
    def limit(self, pid, model, slot):
        return self.limits.get((pid, model, slot)) or PROVIDERS[pid].get("tpm") or 0

    def _recent(self, c):
        q = self.used.setdefault(c, deque())
        while q and q[0][0] < time.time() - 60:
            q.popleft()
        return q

    def wait_for(self, c, need):
        """Seconds until this key can take a request of this size without being refused."""
        now = time.time()
        rest = max(0.0, self.cool.get(c, 0) - now)
        q, tpm, rpm = list(self._recent(c)), self.limit(*c), PROVIDERS[c[0]].get("rpm") or 0
        wait = 0.0
        if rpm and len(q) >= rpm:
            wait = q[len(q) - rpm][0] + 60 - now
        if tpm:
            total = sum(n for _, n in q)
            for t, n in q:
                if total + min(need, int(tpm * 0.6)) <= tpm:
                    break
                total -= n
                wait = max(wait, t + 60 - now)
        return max(rest, wait)

    def tight(self, provider="", model=""):
        """True when every service that can answer now has a small limit per minute, so requests must stay short."""
        c = [x for x in self.candidates(provider, model) if self.cool.get(x, 0) < time.time() + 90]
        return bool(c) and all(0 < self.limit(*x) <= 16000 for x in c)

    def lanes(self):
        """How many agents can work at the same time without starving each other."""
        c = {(p, m, s): self.limit(p, m, s) for p, m, s in self.candidates() if self.cool.get((p, m, s), 0) < time.time()}
        return max(1, min(8, sum(1 if 0 < t <= 16000 else 4 for t in c.values())))

    def headers(self, pid, slot=0):
        h = {"Content-Type": "application/json", "User-Agent": "AETHRON/1.0"}
        key = self.key(pid, slot)
        if key:
            h["Authorization"] = "Bearer " + key
        if pid == "openrouter":
            h["X-Title"] = "AETHRON"
        return h

    def list_models(self, pid, refresh=False):
        if not refresh and pid in self.models_cache:
            return self.models_cache[pid]
        out = []
        if pid == "gemini":
            try:
                r = self.session.get(gemini.BASE + "/models", params={"pageSize": 1000}, headers={"x-goog-api-key": self.key(pid, self.slots(pid)[0])}, timeout=12)
                r.raise_for_status()
                out = [{"id": m["name"].replace("models/", ""), "free": "pro" not in m["name"] and "argon" not in m["name"]} for m in r.json().get("models", [])
                       if "generateContent" in (m.get("supportedGenerationMethods") or []) and not re.search(r"embed|tts|image|veo|audio|live|robotics|omni|banana|transcribe", m["name"])]
            except Exception as e:
                log(f"Could not read the model list from Google: {type(e).__name__}", level="warn")
            if out:
                self.models_cache[pid] = out
            return out
        try:
            r = self.session.get(self.base(pid) + "/models", headers=self.headers(pid), timeout=12)
            r.raise_for_status()
            data = r.json()
            items = data.get("data") or data.get("models") or data.get("result") or []
            for m in items:
                mid = m.get("id") or m.get("name")
                if not mid or re.search(r"embed|rerank|whisper|tts|guard|moderation|image|veo|imagen|audio|lyria", mid, re.I):
                    continue
                price = (m.get("pricing") or {}).get("prompt")
                free = pid != "openrouter" or mid.endswith(":free") or mid == "openrouter/free" or price in ("0", 0)
                out.append({"id": mid, "free": free})
            if pid == "openrouter" and not any(m["id"] == "openrouter/free" for m in out):
                out.append({"id": "openrouter/free", "free": True})
            out.sort(key=lambda m: (not m["free"], m["id"]))
        except Exception as e:
            log(f"Could not read the model list from {PROVIDERS[pid]['name']}: {type(e).__name__}", level="warn")
        if out:
            self.models_cache[pid] = out
        return out

    def model_for(self, pid):
        chosen = settings["models"].get(pid)
        if chosen:
            return chosen
        p = PROVIDERS[pid]
        known = [m["id"] for m in self.models_cache.get(pid, []) if m["free"]]
        for pattern in p["prefer"]:
            hits = [m for m in known if re.search(pattern, m, re.I)]
            if hits:
                return sorted(hits)[-1]
        return p["default"] or (known[0] if known else "")

    # agents, plans and reports deserve the best model a key can use; quick talk stays with the quick ones
    STRONG = {"gemini": [r"^gemini-[\d.]+-flash$", r"^gemini-flash-latest$"], "groq": [r"gpt-oss-120b"], "nvidia": [r"nemotron-3.*(?:ultra|super)", r"gpt-oss-120b"], "cloudflare": [r"gpt-oss-120b"], "cerebras": [r"gpt-oss-120b", r"qwen"],
              "openrouter": [r"nemotron-3.*(?:ultra|super).*:free", r"gpt-oss-120b:free", r"qwen3.*:free"], "cohere": [r"command-a-plus", r"command-a"], "mistral": [r"mistral-medium-latest"], "zai": [r"glm-[\d.]+-flash$"]}

    def strong_for(self, pid):
        """The best free model of a service; one that the user chose is always taken."""
        chosen = settings["models"].get(pid)
        if chosen:
            return chosen
        known = [m["id"] for m in self.models_cache.get(pid, []) if m["free"]] or [PROVIDERS[pid]["default"], *PROVIDERS[pid]["also"]]
        for pattern in self.STRONG.get(pid, []):
            hits = [m for m in known if re.search(pattern, m, re.I)]
            if hits:
                return max(hits, key=lambda m: [float(x) for x in re.findall(r"\d+(?:\.\d+)?", m)] or [0])
        return ""

    def candidates(self, provider="", model="", need_vision=False, strong=False):
        out = []

        def add(pid, m):
            for slot in self.slots(pid):
                if m and (pid, m, slot) not in out:
                    out.append((pid, m, slot))
        from .privacy import allowed
        if provider and provider in PROVIDERS and self.ready(provider) and allowed(provider):
            add(provider, model or self.model_for(provider))
        if strong:
            for pid in self.order():
                add(pid, self.strong_for(pid))
        for pid in self.order():
            add(pid, self.model_for(pid))
            for m in PROVIDERS[pid]["also"]:
                add(pid, m)
            if pid == "openrouter":                      # the free router can hang; good free models stand behind it
                free = [x["id"] for x in self.models_cache.get(pid, []) if x["id"].endswith(":free")]
                for m in [next((f for f in free if re.search(p, f, re.I)), "") for p in (r"gpt-oss-120b", r"gemma-4", r"nemotron-3", r"qwen3")]:
                    add(pid, m)
        if need_vision:
            out = [c for c in out if PROVIDERS[c[0]].get("vision") or c[0] in ("custom", "openai", "ollama")]
        return out

    # ---- key test ------------------------------------------------------
    def test(self, pid, slot=0):
        """A real request, because several providers list models without checking the key."""
        if not self.ready(pid):
            return False, "Not configured yet."
        self.list_models(pid, refresh=True)
        model = self.model_for(pid)
        if not model:
            return False, "No model found. Choose one first."
        started = time.time()
        try:
            self._request(pid, model, [{"role": "user", "content": "Reply with the word OK."}], None, None, None, 200, slot=slot)
            for c in [c for c in self.cool if c[0] == pid and c[2] == slot]:
                self.cool.pop(c, None)
            self.notes.pop((pid, slot), None)
            extra = ""
            if pid == "openrouter":
                try:
                    d = self.session.get("https://openrouter.ai/api/v1/key", headers=self.headers(pid, slot), timeout=8).json()["data"]
                    extra = (". Unlimited here only means that the key has no spending cap. Without bought credit, free models answer 50 requests a day" if d.get("is_free_tier")
                             else ". This account has credit: choose a stronger model below if you want; paid models use up the credit")
                except (requests.RequestException, ValueError, KeyError):
                    pass
            return True, f"Working. {model}, {time.time() - started:.1f}s{extra}"
        except ProviderError as e:
            hints = {401: "The key was refused.", 403: "The key has no access.", 402: "This account needs credit.",
                     404: f"Model {model} is not available. Choose another one.", 429: "Limit reached for now. The key is fine."}
            return e.status == 429, hints.get(e.status, "") or str(e)[:160]

    def can_work(self, pid, slot=0):
        """Agents need a model that uses tools. Finds one with this key and keeps it. (found, model)"""
        probe = [{"type": "function", "function": {"name": "report_ready", "description": "Report that you are ready.", "parameters": {"type": "object", "required": ["word"], "properties": {"word": {"type": "string"}}}}}]
        first = self.model_for(pid)
        others = [m["id"] for m in self.models_cache.get(pid, []) if m["free"] and m["id"] != first]
        ranked = [m for p in PROVIDERS[pid]["prefer"] for m in others if re.search(p, m, re.I)]
        for m in list(dict.fromkeys([first, *ranked, *others]))[:4]:
            try:
                got = self._request(pid, m, [{"role": "user", "content": "Call the function report_ready with the word ready."}], probe, None, None, 400, slot=slot)
            except ProviderError as e:
                if e.status == 429:
                    return True, m                          # the key is fine, the free limit is used up for the moment
                continue
            except Exception:
                continue
            if got.get("tool_calls"):
                if m != first:
                    settings.update({"models": {**settings["models"], pid: m}})
                return True, m
        return False, first

    # ---- chat ----------------------------------------------------------
    def chat(self, messages, tools=None, provider="", model="", on_delta=None, cancel=None, need_vision=False,
             max_tokens=4096, spread=False, patience=75, first=30, strong=False):
        """Returns an assistant message. Moves to the next provider when one is limited or down."""
        strong = strong and settings["best_models"]
        options = self.candidates(provider, model, need_vision, strong)
        from .privacy import health
        best = {(p, m) for p in self.order() for m in [self.strong_for(p)] if m} | ({(provider, model)} if provider and model else set()) if strong else set()
        if not options:
            raise LLMError("Health data protection is on, and no approved AI is connected. Connect Ollama on this computer, or mark a service with a signed agreement on the Security screen." if health() else "No model that can see images is connected. Add a Gemini or OpenRouter key."
                           if need_vision else "No AI provider is connected. Add a free key on the API keys screen.")
        cancel = cancel or stopper.current()
        say = on_delta if on_delta is None or cancel is None else lambda d: None if cancel.is_set() else on_delta(d)
        errors, tries, deadline = {}, {}, time.time() + patience
        rank = {c: i for i, c in enumerate(options)}
        told = False
        while True:
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            need = sum(count(m) for m in messages) + (count(tools) if tools else 0) + 1300
            live = [c for c in options if tries.get(c, 0) < 3]
            if not live:
                break
            waits = {c: self.wait_for(c, need) for c in live}

            def score(c):
                load = sum(n for _, n in self._recent(c)) / (self.limit(*c) or 60000) if spread else 0
                small = spread and 0 < self.limit(*c) <= 16000            # agents need room: the roomy services first
                if first <= 12:                                # a spoken question: whoever has been quickest
                    return (waits[c] > 0.5, waits[c] if waits[c] > 0.5 else 0, self.speed.get(c, {"groq": 0.7, "gemini": 1.0, "cerebras": 0.6, "custom": 1.5, "openrouter": 5.0}.get(c[0], 2.5)) + tries.get(c, 0) * 5, rank[c])
                if strong:                                     # a few seconds of waiting are worth a better result
                    top = c[:2] in best and not tries.get(c, 0) > 1
                    return (waits[c] > (8 if top else 0.5), not top, waits[c] if waits[c] > 0.5 else 0, small, round(load, 1), rank[c])
                return (waits[c] > 0.5, waits[c] if waits[c] > 0.5 else 0, small, round(load, 1), rank[c])
            c = min(live, key=score)
            if waits[c] > 0.5:
                if time.time() + waits[c] > deadline:
                    break
                if not told and waits[c] > 4:
                    told = True
                    publish("notice", text=f"{PROVIDERS[c[0]]['name']} allows only so much per minute. Going on in {waits[c]:.0f} seconds.")
                end = time.time() + waits[c]
                while time.time() < end:
                    if cancel is not None and cancel.is_set():
                        raise Cancelled()
                    time.sleep(min(0.25, max(0.01, end - time.time())))
                continue
            pid, m, slot = c
            native = (pid, m) not in self.no_tools
            tries[c] = tries.get(c, 0) + 1
            try:
                msg = stopper.until(lambda: self._request(pid, m, messages, tools, say, cancel, max_tokens, native=native, slot=slot, first=first), cancel)
                tid = _task()
                if tid:
                    tasks.model(tid, f"{PROVIDERS[pid]['name']} {m}")
                if self.last != {"provider": pid, "model": m}:
                    self.last = {"provider": pid, "model": m}
                    publish("model", **self.last, provider_name=PROVIDERS[pid]["name"])
                if self.notes.pop((pid, slot), None):
                    publish("providers_changed")
                return msg
            except ProviderError as e:
                if on_delta:
                    on_delta(None)  # discard any partial text
                if tools and native and e.status in (400, 404, 422) and re.search(r"tool|function", str(e), re.I):
                    self.no_tools.add((pid, m))
                    continue
                if e.status == 413 or re.search(r"too large|context.{0,20}length|maximum context", str(e), re.I):
                    # the service says how much it takes: remember it, and send a shorter request at once
                    told_limit = re.search(r"limit\W+(\d{3,7})", str(e), re.I)
                    now = self.limit(*c) or need
                    self.limits[c] = int(told_limit[1]) if told_limit and int(told_limit[1]) < now else int(min(now, need) * 0.7)
                    self.used.pop(c, None)
                    errors[c] = f"{PROVIDERS[pid]['name']}: request too large"
                    continue
                self._rest(c, e)
                errors[c] = f"{PROVIDERS[pid]['name']}: {self._short(e)}"
        raise LLMError("No AI service could answer just now. " + "; ".join(dict.fromkeys(errors.values()))
                       + ("" if len({c[0] for c in options}) > 2 else ". Add a second free service on the API keys screen, and AETHRON switches to it by itself."))

    def _rest(self, c, e):
        """One key is used up or refused: it rests, and the next one takes over."""
        pid, m, slot = c
        wait = e.retry_after or {429: 30, 402: 3600, 401: 3600, 403: 3600, 404: 3600}.get(e.status, 15)
        if e.daily:
            wait = max(wait, 3600)
        until = time.time() + min(wait, 6 * 3600)
        self.cool[c] = until
        if e.status in (401, 402, 403):                     # the key itself: no other model will work with it
            for o in self.candidates():
                if o[0] == pid and o[2] == slot:
                    self.cool[o] = until
        name = PROVIDERS[pid]["name"] + (f", key {slot + 1}" if len(self.slots(pid)) > 1 else "")
        self.notes[(pid, slot)] = f"{self._short(e)}, back in {max(1, round(wait / 60))} min" if wait >= 60 else self._short(e)
        log(f"{name} ({m}): {self._short(e)}. Trying the next one.", level="warn")
        if wait >= 60:
            publish("providers_changed")

    @staticmethod
    def _short(e):
        if getattr(e, "daily", False):
            return "free limit for today is used up"
        names = {429: "limit reached", 401: "key refused", 402: "needs credit", 403: "no access", 404: "model not found"}
        return names.get(e.status) or str(e)[:140]

    @staticmethod
    def _as_text_protocol(messages, tools):
        """For models without native tool calling."""
        spec = [{"name": t["function"]["name"], "description": t["function"]["description"],
                 "args": t["function"]["parameters"].get("properties", {})} for t in tools or []]
        out = []
        for m in messages:
            if m["role"] == "tool":
                out.append({"role": "user", "content": f"[Result of tool {m.get('name', '')}]\n{m['content']}"})
            elif m.get("tool_calls"):
                calls = "".join("<tool>" + json.dumps({"name": c["function"]["name"],
                                "args": json.loads(c["function"]["arguments"] or "{}")}) + "</tool>" for c in m["tool_calls"])
                out.append({"role": "assistant", "content": (m.get("content") or "") + calls})
            else:
                out.append(dict(m))
        if spec:
            rule = ("\n\nYou can use tools. To use one, reply with exactly "
                    '<tool>{"name": "tool_name", "args": {...}}</tool> and wait for its result.\nTools:\n'
                    + json.dumps(spec, ensure_ascii=False))
            if out and out[0]["role"] == "system":
                out[0] = {**out[0], "content": out[0]["content"] + rule}
            else:
                out.insert(0, {"role": "system", "content": rule})
        return out

    @staticmethod
    def _clean(messages, pid):
        out = []
        for m in messages:
            m = {k: v for k, v in m.items() if v is not None or k == "content"}
            if m["role"] == "tool":
                m.pop("name", None)
            if m.get("tool_calls"):
                m["tool_calls"] = [{k: c[k] for k in ("id", "type", "function")} for c in m["tool_calls"]]
            out.append(m)
        return out

    def _request(self, pid, model, messages, tools, on_delta, cancel, max_tokens, native=True, slot=0, first=30):
        began = time.time()
        c = (pid, model, slot)
        tpm = self.limit(*c)
        fixed = count(tools) if tools else 0
        if tpm:                             # free services count the space kept for the answer as well
            keep = min(max_tokens, 1300 if tpm <= 16000 else 4096)
            messages = shrink(messages, max(700, int(tpm * (0.42 if tpm <= 16000 else 0.9)) - fixed))
            size = sum(count(m) for m in messages) + fixed
            max_tokens = max(500, min(keep, int(tpm * 0.95) - size))
            self._recent(c).append((time.time(), size + max_tokens))
        else:
            self._recent(c).append((time.time(), fixed + sum(count(m) for m in messages)))
        body = {"model": model, "stream": True, "max_tokens": max_tokens,
                "messages": self._clean(messages, pid) if native else self._as_text_protocol(messages, tools)}
        if pid == "gemini":
            return self._gemini(model, messages, tools, on_delta, cancel, max_tokens, slot, first)
        if tools and native:
            body["tools"] = tools
        if "gpt-oss" in model and pid in ("groq", "cerebras"):
            body["reasoning_effort"] = "low"            # quicker, and the free limit lasts longer
        try:
            r = self.session.post(self.base(pid) + "/chat/completions", headers=self.headers(pid, slot), json=body,
                                  stream=True, timeout=(6, first))
        except requests.ReadTimeout:
            self._slow(c, first)
        except requests.RequestException as e:
            raise ProviderError(f"no connection ({type(e).__name__})") from None
        with r:
            try:
                self.limits[c] = int(r.headers["x-ratelimit-limit-tokens"])
            except (KeyError, ValueError):
                pass
            if r.status_code != 200:
                text = r.text[:500]
                try:
                    j = r.json()
                    j = j[0] if isinstance(j, list) else j
                    err = j.get("error", j)
                    text = err.get("message", text) if isinstance(err, dict) else str(err)
                except (ValueError, AttributeError, IndexError):
                    pass
                try:
                    retry = float(r.headers.get("retry-after", 0))
                except ValueError:
                    retry = 0
                said = re.search(r"(?:try again|retry) in (?:(\d+)h)?(?:(\d+)m(?!s))?([\d.]+)?(m?s)?", text, re.I)
                if not retry and said:
                    retry = int(said[1] or 0) * 3600 + int(said[2] or 0) * 60 + float(said[3] or 0) * (0.001 if said[4] == "ms" else 1)
                daily = bool(re.search(r"per ?day|daily|\(?[RT]PD\)?", text))
                raise ProviderError(f"HTTP {r.status_code}: {text}", r.status_code, retry, daily and r.status_code == 429)
            r.encoding = "utf-8"
            raw, shown, calls = "", "", {}
            try:
                for line in r.iter_lines(decode_unicode=True):
                    if cancel is not None and cancel.is_set():
                        raise Cancelled()
                    if not raw and not calls and time.time() - began > first:      # some services only send signs of life
                        self._slow(c, first)
                    if not line or not line.startswith("data:"):
                        continue
                    chunk = line[5:].strip()
                    if chunk == "[DONE]":
                        break
                    try:
                        j = json.loads(chunk)
                    except ValueError:
                        continue
                    if j.get("error"):
                        err = j["error"]
                        code = err.get("code") if isinstance(err, dict) else 0
                        raise ProviderError(str(err)[:300], code if isinstance(code, int) else 500)
                    for choice in j.get("choices") or []:
                        delta = choice.get("delta") or choice.get("message") or {}
                        if (delta.get("content") or delta.get("tool_calls")) and not raw and not calls:
                            self._measure(c, time.time() - began)
                        if delta.get("content"):
                            raw += delta["content"]
                            now = visible(raw)
                            if on_delta and len(now) > len(shown):
                                on_delta(now[len(shown):])
                                shown = now
                        for n, tc in enumerate(delta.get("tool_calls") or []):
                            idx = tc.get("index")
                            if idx is None:
                                idx = len(calls) if tc.get("id") else n
                            slot = calls.setdefault(idx, {"id": "", "type": "function",
                                                          "function": {"name": "", "arguments": ""}})
                            fn = tc.get("function") or {}
                            slot["id"] = tc.get("id") or slot["id"]
                            slot["function"]["name"] += fn.get("name") or ""
                            slot["function"]["arguments"] += fn.get("arguments") or ""
                            if tc.get("extra_content"):
                                slot["extra_content"] = tc["extra_content"]
            except requests.RequestException as e:
                raise ProviderError(f"connection lost ({type(e).__name__})") from None
        tool_calls = [c for _, c in sorted(calls.items()) if c["function"]["name"]]
        for found in _TOOLTAG.findall(_THINK.sub("", raw)):
            try:
                j = json.loads(found)
                tool_calls.append({"id": "", "type": "function", "function": {
                    "name": j["name"], "arguments": json.dumps(j.get("args") or {})}})
            except (ValueError, KeyError, TypeError):
                pass
        for c in tool_calls:
            c["id"] = c["id"] or new_id("call_")
            try:
                if not isinstance(json.loads(c["function"]["arguments"] or "{}"), dict):
                    raise ValueError
            except ValueError:
                c["function"]["arguments"] = "{}"
        text = visible(raw).strip()
        if not text and not tool_calls and tools is not None:
            raise ProviderError("empty reply", 500)
        msg = {"role": "assistant", "content": text or ("" if not tool_calls else None)}
        if tool_calls:
            msg["tool_calls"] = tool_calls
        return msg

    def _slow(self, c, first):
        self.speed[c] = max(self.speed.get(c, 0), first * 1.5)
        raise ProviderError(f"no first word after {first:.0f} seconds", 598, 60)

    def _measure(self, c, secs):
        self.speed[c] = secs if c not in self.speed else self.speed[c] * 0.6 + secs * 0.4

    def _gemini(self, model, messages, tools, on_delta, cancel, max_tokens, slot, first=30):
        c, began = ("gemini", model, slot), time.time()
        try:
            r = self.session.post(f"{gemini.BASE}/models/{model.replace('models/', '')}:streamGenerateContent", params={"alt": "sse"}, stream=True,
                                  headers={"x-goog-api-key": self.key("gemini", slot)}, json=gemini.body(messages, tools, max_tokens), timeout=(6, first))
        except requests.ReadTimeout:
            self._slow(c, first)
        except requests.RequestException as e:
            raise ProviderError(f"no connection ({type(e).__name__})") from None
        with r:
            r.encoding = "utf-8"
            if r.status_code != 200:
                raise ProviderError(*(lambda m, s, w, d: (f"HTTP {s}: {m}", s, w, d))(*gemini.error(r.status_code, r.text)))
            text, calls, reason = "", [], ""
            try:
                for line in r.iter_lines(decode_unicode=True):
                    if cancel is not None and cancel.is_set():
                        raise Cancelled()
                    if not line or not line.startswith("data:"):
                        continue
                    t, found, why = gemini.read(json.loads(line[5:]))
                    if not text and not calls and (t or found):
                        self._measure(c, time.time() - began)
                    text, calls, reason = text + t, calls + found, why or reason
                    if t and on_delta:
                        on_delta(t)
            except requests.RequestException as e:
                raise ProviderError(f"connection lost ({type(e).__name__})") from None
        for x in calls:
            x["id"] = new_id("call_")
        if not text.strip() and not calls:
            raise ProviderError(f"empty answer ({reason or 'no reason given'})", 500)
        msg = {"role": "assistant", "content": text.strip() or None}
        if calls:
            msg["tool_calls"] = calls
        return msg

    def complete(self, prompt, system="", **kw):
        messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        text = self.chat(messages, **kw).get("content") or ""
        if not text:
            raise LLMError("The model returned an empty reply.")
        return text


llm = LLM()


def parse_json(text):
    """Pull the first JSON value out of a model reply."""
    text = re.sub(r"```(?:json)?", "", text)
    for i, ch in enumerate(text):
        if ch in "[{":
            try:
                return json.JSONDecoder().raw_decode(text[i:])[0]
            except ValueError:
                continue
    raise ValueError("No JSON in the reply")
