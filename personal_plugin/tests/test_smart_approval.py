"""The verdict must fit after mandatory reasoning, while empty answers still escalate."""

from types import SimpleNamespace

import pytest


@pytest.mark.parametrize(("answer", "expected"), [("DENY", "deny"), ("", "escalate")])
def test_mandatory_reasoning_budget(monkeypatch, tmp_path, answer, expected):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    from agent import auxiliary_client
    from approval.smart import _smart_approve

    requests = []

    def mandatory_reasoning(**request):
        requests.append(request)
        # The provider cannot turn off reasoning and spends 128 tokens before its verdict.
        content = answer if request["max_tokens"] > 128 else ""
        choice = SimpleNamespace(message=SimpleNamespace(content=content), finish_reason="stop" if content else "length")
        return SimpleNamespace(choices=[choice])

    monkeypatch.setattr(auxiliary_client, "call_llm", mandatory_reasoning)
    assert _smart_approve("echo hello", "test") == expected
    assert len(requests) == 1 and requests[0]["max_tokens"] <= 512
