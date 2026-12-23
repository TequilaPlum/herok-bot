"""The smart-approval guardian asks for its verdict with thinking off, unless the operator chose,
while keeping a bounded output budget with headroom for always-thinking models.

A reasoning model left at full thinking can burn the entire output budget on hidden reasoning and
return nothing (a press reviewer's local Qwen 27B returned 45 empty verdicts out of 45 under the
old 16-token cap). With thinking off, managed llama-server answers ``APPROVE`` in 4 tokens; models
that cannot disable thinking (such as Gemini 4, which floors at ``thinkingLevel="low"`` with
hidden thoughts) still bill hidden thoughts against ``max_tokens`` and need bounded headroom to
emit the one-word verdict in a single round trip without ballooning to the model ceiling.
"""

import logging
from unittest.mock import MagicMock, patch

import pytest

from agent import auxiliary_client
from agent.gemini_model_family import (
    GEMINI_DEFAULT_MAX_OUTPUT_TOKENS,
    build_gemini_thinking_config,
    effective_gemini_max_output_tokens,
)
from approval.smart import _smart_approve

LOCAL = "http://127.0.0.1:18434/v1"


def _reply(text):
    return MagicMock(choices=[MagicMock(message=MagicMock(content=text))])


def _verdict_wire(task_config):
    """The request the guardian's verdict call puts on the wire to a local llama-server."""
    with patch("agent.auxiliary_task_config._get_auxiliary_task_config", return_value=task_config), \
            patch.object(auxiliary_client, "_get_auxiliary_task_config", return_value=task_config), \
            patch("agent.auxiliary_client.call_llm", return_value=_reply("APPROVE")) as call_llm:
        assert _smart_approve("python -c \"print('hi')\"", "script execution via -c flag") == "approve"
        sent = call_llm.call_args.kwargs
        return auxiliary_client._build_call_kwargs(
            provider="custom", model="qwen", messages=sent["messages"], temperature=sent["temperature"],
            max_tokens=sent["max_tokens"], extra_body=auxiliary_client._get_task_extra_body("approval"),
            reasoning_config=sent["reasoning_config"], base_url=LOCAL, task="approval")


def test_verdict_goes_out_with_thinking_off():
    assert _verdict_wire({})["reasoning_effort"] == "none"


@pytest.mark.parametrize("task_config", [
    {"reasoning_effort": "high"},
    {"extra_body": {"reasoning": {"enabled": True, "effort": "high"}}},
])
def test_operator_reasoning_setting_wins(task_config):
    assert _verdict_wire(task_config)["reasoning_effort"] == "high"


def test_gemini4_always_thinking_verdict_has_bounded_headroom():
    """Gemini 4 floors a thinking-off request at low hidden thinking and keeps the caller's
    explicit max_tokens literal (includeThoughts=False skips the 65k ceiling bump). The
    guardian's budget must leave room for low hidden thinking while staying strictly bounded."""
    with patch("agent.auxiliary_task_config._get_auxiliary_task_config", return_value={}), \
            patch("agent.auxiliary_client.call_llm", return_value=_reply("APPROVE")) as call_llm:
        assert _smart_approve("python -c \"print('hi')\"", "script execution via -c flag") == "approve"
        sent = call_llm.call_args.kwargs

    thinking_config = build_gemini_thinking_config("gemini-4-hydrogen", sent["reasoning_config"])
    assert thinking_config == {"includeThoughts": False, "thinkingLevel": "low"}

    effective_cap = effective_gemini_max_output_tokens(sent["max_tokens"], thinking_config)
    assert effective_cap == sent["max_tokens"]
    assert 256 <= effective_cap <= 1024
    assert effective_cap < GEMINI_DEFAULT_MAX_OUTPUT_TOKENS


@pytest.mark.parametrize(("model_reply", "expected_verdict"), [
    ("APPROVE", "approve"),
    ("DENY", "deny"),
    ("ESCALATE", "escalate"),
])
def test_always_thinking_model_resolves_verdict_in_single_call(model_reply, expected_verdict):
    """A model that spends hidden reasoning tokens before its one-word verdict must return its
    verdict in a single call rather than starving at a tiny cap and escalating."""
    hidden_thinking_tokens = 128

    def _thinking_model(**kwargs):
        budget = kwargs.get("max_tokens") or 0
        if budget <= hidden_thinking_tokens:
            return MagicMock(choices=[MagicMock(message=MagicMock(content=""), finish_reason="length")])
        return MagicMock(choices=[MagicMock(message=MagicMock(content=model_reply), finish_reason="stop")])

    with patch("agent.auxiliary_task_config._get_auxiliary_task_config", return_value={}), \
            patch("agent.auxiliary_client.call_llm", side_effect=_thinking_model) as call_llm:
        assert _smart_approve("python -c \"print('hi')\"", "script execution via -c flag") == expected_verdict
        assert call_llm.call_count == 1


def test_larger_budget_preserves_fail_closed_verdict_rules(caplog):
    """More output headroom must not relax strict one-word parsing or fail-closed human fallback."""
    prose_reply = MagicMock(choices=[MagicMock(
        message=MagicMock(content="This command only prints text, so APPROVE."),
        finish_reason="stop",
    )])
    empty_length_reply = MagicMock(choices=[MagicMock(
        message=MagicMock(content=""),
        finish_reason="length",
    )])

    with patch("agent.auxiliary_task_config._get_auxiliary_task_config", return_value={}):
        with patch("agent.auxiliary_client.call_llm", return_value=prose_reply):
            assert _smart_approve("python -c \"print('hi')\"", "script execution via -c flag") == "escalate"

        with caplog.at_level(logging.WARNING, logger="approval.gate"), \
                patch("agent.auxiliary_client.call_llm", return_value=empty_length_reply):
            assert _smart_approve("rm -rf /", "recursive delete") == "escalate"
        assert any("empty answer" in record.getMessage() and "length" in record.getMessage()
                   for record in caplog.records)

        caplog.clear()
        with caplog.at_level(logging.WARNING, logger="approval.gate"), \
                patch("agent.auxiliary_client.call_llm", side_effect=TimeoutError("stalled")):
            assert _smart_approve("rm -rf /", "recursive delete") == "escalate"
        assert any("LLM call failed" in record.getMessage() for record in caplog.records)
