"""LLM backends behind one small interface.

    backend.generate(requests) -> list of completions, same order

A request is {"system": str, "user": str, "max_tokens": int}. Decoding is greedy
(temperature 0, fixed seed) so the same prompts give the same text. Every service
must still work when a completion is empty (the StubBackend returns only empty
strings), falling back to its rule-based result.

Backends:
  StubBackend    no model; local runs and tests
  VLLMBackend    the submission: vLLM on the T4, loaded once in a notebook setup cell
  OllamaBackend  development only: a local Ollama server on this machine
"""

import json
import os
import re
import sys
import time

SEED = 0


class StubBackend(object):
    name = "stub"

    def generate(self, requests):
        return ["" for _ in requests]


# Share of the T4's 15.36 GB that vLLM may reserve. The AWQ weights take about 5.7 GB and runtime
# overhead about 1.3 GB, which leaves about 2.5 GB of KV cache (Qwen3-8B: 0.14 MB per token, so
# about 17k tokens). The largest prompt measured on the samples is about 5k tokens with 900 out,
# and start()'s biggest batch about 24k tokens: vLLM queues what does not fit at once, so a
# smaller cache costs a little preparation time, never a failure. 0.88 reserved 13 GB.
GPU_MEMORY_UTILIZATION = float(os.environ.get("INTERVIEWER_GPU_MEMORY", "0.62"))


class VLLMBackend(object):
    """Qwen3 on vLLM. Thinking is switched off; float16 because the T4 has no bfloat16."""

    def __init__(self, model, max_model_len=8192, gpu_memory_utilization=GPU_MEMORY_UTILIZATION, max_num_seqs=16,
                 **kwargs):
        from vllm import LLM  # imported here so the package works without vllm installed
        self.name = "vllm:" + os.path.basename(model.rstrip("/"))
        self.llm = LLM(model=model, dtype="half", max_model_len=max_model_len, seed=SEED,
                       gpu_memory_utilization=gpu_memory_utilization, max_num_seqs=max_num_seqs,
                       # Off for reproducibility: reusing cached KV changes the floating-point path, so a
                       # warm cache can give slightly different text from a cold one for the same prompt.
                       enable_prefix_caching=False, **kwargs)

    def generate(self, requests):
        from vllm import SamplingParams
        if not requests:
            return []
        conversations = [_messages(r) for r in requests]
        # One SamplingParams per request keeps max_tokens per prompt; order is preserved by vLLM.
        params = [SamplingParams(temperature=0.0, top_p=1.0, seed=SEED, max_tokens=r.get("max_tokens", 512))
                  for r in requests]
        outputs = self.llm.chat(conversations, params, use_tqdm=False,
                                chat_template_kwargs={"enable_thinking": False})
        return [strip_thinking(o.outputs[0].text) for o in outputs]


class OllamaBackend(object):
    """Development backend: a local Ollama server (never used in the submission)."""

    def __init__(self, model="qwen3:4b", host="http://127.0.0.1:11434", num_ctx=8192):
        self.name = "ollama:" + model
        self.model, self.host, self.num_ctx = model, host.rstrip("/"), num_ctx

    def generate(self, requests):
        import urllib.request
        out = []
        for r in requests:
            body = {"model": self.model, "messages": _messages(r), "stream": False, "think": False,
                    "format": "json",
                    "options": {"temperature": 0, "seed": SEED, "num_predict": r.get("max_tokens", 512),
                                "num_ctx": self.num_ctx}}
            req = urllib.request.Request(self.host + "/api/chat", data=json.dumps(body).encode("utf-8"),
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=300) as resp:
                out.append(strip_thinking(json.loads(resp.read().decode("utf-8"))["message"]["content"]))
        return out


def _messages(request):
    return [{"role": "system", "content": request["system"]}, {"role": "user", "content": request["user"]}]


def strip_thinking(text):
    return re.sub(r"<think>.*?</think>", "", text or "", flags=re.DOTALL).strip()


def parse_json(text):
    """The first JSON object in a completion, or None. Tolerates code fences and text around it."""
    if not text:
        return None
    start = text.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
            elif ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        value = json.loads(text[start:i + 1])
                        return value if isinstance(value, dict) else None
                    except ValueError:
                        break
        start = text.find("{", start + 1)
    return None


class Timed(object):
    """Wraps a backend: logs call counts and times to stderr (for the latency report), turns a
    failure into empty completions, and enforces an optional deadline.

    With a deadline the call runs in a worker thread. If it is not done in time, the caller gets
    empty completions (its rule-based fallback answers) and the call finishes in the background;
    the next call first waits for it, so two generations never run on the model at once.
    """

    def __init__(self, backend):
        self.backend, self.name = backend, backend.name
        self.calls, self.seconds, self.late = 0, 0.0, 0
        self._running = None

    def _call(self, requests):
        try:
            return self.backend.generate(requests)
        except Exception as exc:  # a model failure must never stop an interview
            print("[llm] %s failed (%s: %s); using rule-based fallbacks" % (self.name, type(exc).__name__, exc),
                  file=sys.stderr)
            return ["" for _ in requests]

    def generate(self, requests, deadline=None):
        import threading
        t = time.time()
        if self._running is not None and self._running.is_alive():
            self._running.join(deadline)
            if self._running.is_alive():
                print("[llm] %s still busy with a late call; using rule-based fallbacks" % self.name, file=sys.stderr)
                return ["" for _ in requests]
        self._running = None
        if deadline is None:
            out = self._call(requests)
        else:
            box = {}
            worker = threading.Thread(target=lambda: box.setdefault("out", self._call(requests)), daemon=True)
            worker.start()
            worker.join(max(0.0, deadline - (time.time() - t)))
            if worker.is_alive():
                self._running = worker
                self.late += 1
                print("[llm] %s: no completion within %.0fs; using rule-based fallbacks" % (self.name, deadline),
                      file=sys.stderr)
                out = ["" for _ in requests]
            else:
                out = box.get("out") or ["" for _ in requests]
        dt = time.time() - t
        self.calls += 1
        self.seconds += dt
        print("[llm] %s: %d prompt(s) in %.2fs" % (self.name, len(requests), dt), file=sys.stderr)
        return out


def log_resources(label):
    """RAM and VRAM use, to stderr (inputs for the latency report).

    vLLM runs the model in a separate engine process, so RAM counts this process and its
    children, and VRAM is read from the driver (nvidia-smi) rather than from torch.
    """
    print("[resources] %s: %s" % (label, json.dumps(resources())), file=sys.stderr)


def resources():
    out = {}
    try:
        import resource
        out["peak_rss_self_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0)
        out["peak_rss_children_mb"] = round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024.0)
    except ImportError:
        pass
    try:
        import subprocess
        smi = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10)
        first = smi.stdout.decode().strip().split("\n")[0]
        used, total = [int(x) for x in first.split(",")]
        out["vram_used_mb"], out["vram_total_mb"] = used, total
    except Exception:
        pass
    return out


_DEFAULT = None


def from_env():
    """INTERVIEWER_BACKEND = stub (default) | ollama:<model> | vllm:<model path or id>."""
    spec = os.environ.get("INTERVIEWER_BACKEND", "stub")
    if spec.startswith("ollama:"):
        return OllamaBackend(spec.split(":", 1)[1])
    if spec.startswith("vllm:"):
        return VLLMBackend(spec.split(":", 1)[1])
    return StubBackend()


def default_backend():
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = Timed(from_env())
    return _DEFAULT


def set_default_backend(backend):
    global _DEFAULT
    _DEFAULT = backend if isinstance(backend, Timed) else Timed(backend)
