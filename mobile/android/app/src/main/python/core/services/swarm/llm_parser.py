"""Mobile provider placeholder.

S4a only proves the agent_loop import chain. A real provider adapter is S4b;
calling this stub must fail loudly rather than pretending a model was called.
"""
from __future__ import annotations

MODEL = ""


class _Completions:
    def create(self, *args, **kwargs):
        raise RuntimeError("mobile provider not implemented")


class _Chat:
    completions = _Completions()


class _Client:
    chat = _Chat()


client = _Client()
