"""LLM backends behind one small interface.

`generate(prompts, max_tokens)` takes a list of prompts and returns a list of
completions in the same order. Decoding is greedy, so the same prompt gives the
same text. Every service must still work when a backend returns an empty string
(the StubBackend does exactly that), falling back to its deterministic result.

The vLLM backend is added in milestone 2 and is only used on the GPU machine.
"""


class StubBackend(object):
    """No model: used for local runs and tests. Services fall back to rule-based output."""

    name = "stub"

    def generate(self, prompts, max_tokens=256):
        return ["" for _ in prompts]


_DEFAULT = None


def default_backend():
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = StubBackend()
    return _DEFAULT


def set_default_backend(backend):
    global _DEFAULT
    _DEFAULT = backend
