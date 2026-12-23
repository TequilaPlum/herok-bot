"""Conservative low-yield background preparation throttle for personal deployments.

Behaviour contracts for the ``personal-data/assistant-v1`` opt-in gate in
``agent/prepared_compaction.py``:

* non-personal deployments and unbound agents keep stock Hermes behaviour unchanged;
* profile scope is resolved from the bound profile / agent store (never raw env vars or globals),
  supporting both root personal homes and ``<root>/profiles/<name>`` while rejecting symlinks;
* below-threshold deferral fires only with ample headroom AND provably tiny old-message tokens /
  low optimistic net savings, never underestimating unpruned tool outputs and counting only new
  turns on iterative compactions;
* approaching or crossing ``threshold_tokens`` (or ``context_length``) always allows preparation;
* repeated identical calls skip re-planning and avoid repeated filesystem opt-in checks;
* foreground compaction, ready/splice/persistence, single-flight, and failure retry are preserved.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from agent import prepared_compaction as pc
from agent.context_compressor import COMPRESSED_SUMMARY_METADATA_KEY, SUMMARY_PREFIX, _SUMMARY_END_MARKER
from agent.model_metadata import estimate_messages_tokens_rough
from agent.runtime_scope import bind_profile_scope
from tests.agent.test_prepared_compaction import _StubCompressor, _agent, _compressor, _grow, _summary_row
from tests.fixtures.storage_seed import seed_session
from tests.gateway.fixtures.storage_handles import storage_handle


def _make_personal_root(root: Path) -> Path:
    marker_dir = root / "personal-data"
    marker_dir.mkdir(parents=True, exist_ok=True)
    (marker_dir / "assistant-v1").write_text("1\n", encoding="utf-8")
    return root


def _personal_compressor(
    *, threshold: int = 110_000, context_length: int = 200_000, tail_budget: int = 2_500,
    protect_first_n: int = 2, protect_last_n: int = 4, session_id: str = "S-PERS",
) -> _StubCompressor:
    cc = _compressor(enabled=True, session_id=session_id)
    cc.context_length = context_length
    cc.threshold_tokens = threshold
    cc.tail_token_budget = tail_budget
    cc.protect_first_n = protect_first_n
    cc.protect_last_n = protect_last_n
    return cc


def _low_yield_messages(*, middle_pairs: int = 2, middle_chars: int = 240, tail_pairs: int = 2, tail_chars: int = 2_400) -> list[dict]:
    """Transcript with a tiny summarizable middle and a full protected tail."""
    msgs: list[dict] = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "head-u0 " + "h" * 120},
        {"role": "assistant", "content": "head-a0 " + "h" * 120},
    ]
    for i in range(middle_pairs):
        msgs.append({"role": "user", "content": f"mid-u{i} " + "m" * middle_chars})
        msgs.append({"role": "assistant", "content": f"mid-a{i} " + "m" * middle_chars})
    for i in range(tail_pairs):
        msgs.append({"role": "user", "content": f"tail-u{i} " + "t" * tail_chars})
        msgs.append({"role": "assistant", "content": f"tail-a{i} " + "t" * tail_chars})
    return msgs


# --------------------------------------------------------------------------- opt-in & profile scope


def test_default_hermes_without_personal_marker_starts_pass_unchanged(tmp_path):
    stock_home = tmp_path / "stock-home"
    stock_home.mkdir()
    cc = _personal_compressor()
    msgs = _low_yield_messages()
    with bind_profile_scope(stock_home):
        thread = pc.maybe_prepare(_agent(cc, tokens=98_000), msgs, origin="tool-batch")
        assert thread is not None, "default Hermes must not defer"
        thread.join(5.0)
    assert [c["worker"] for c in cc.calls] == [True]
    assert cc.prepared_compaction._entry is not None


def test_unbound_agent_never_reads_hermes_home_env_for_opt_in(tmp_path, monkeypatch):
    personal_root = _make_personal_root(tmp_path / "personal-root")
    monkeypatch.setenv("HERMES_HOME", str(personal_root))
    cc = _personal_compressor()
    msgs = _low_yield_messages()
    # No bind_profile_scope and no session store: must fail closed and keep stock behaviour.
    thread = pc.maybe_prepare(_agent(cc, tokens=98_000), msgs, origin="tool-batch")
    assert thread is not None
    thread.join(5.0)
    assert [c["worker"] for c in cc.calls] == [True]


@pytest.mark.parametrize("layout", ["root", "named-profile"])
def test_personal_opt_in_defers_low_yield_pass_in_ample_headroom_band(tmp_path, layout):
    root = _make_personal_root(tmp_path / "personal-root")
    home = root if layout == "root" else root / "profiles" / "study-assistant"
    home.mkdir(parents=True, exist_ok=True)
    cc = _personal_compressor()
    msgs = _low_yield_messages()
    events = []
    with (
        bind_profile_scope(home),
        patch.object(pc, "_record", side_effect=lambda event, **dims: events.append((event, dims))),
    ):
        assert pc.maybe_prepare(_agent(cc, tokens=98_000), msgs, origin="tool-batch") is None
        assert pc.maybe_prepare(_agent(cc, tokens=98_000), msgs, origin="turn-end") is None
    assert cc.calls == []
    assert cc.prepared_compaction._entry is None
    assert cc.prepared_compaction._pending is None
    assert events == []


def test_multiplexed_profiles_isolate_personal_opt_in_without_env_leak(tmp_path, monkeypatch):
    personal_root = _make_personal_root(tmp_path / "personal-root")
    personal_bot = personal_root / "profiles" / "study"
    personal_bot.mkdir(parents=True)
    other_root = tmp_path / "other-root"
    other_bot = other_root / "profiles" / "work"
    other_bot.mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(personal_root))

    msgs = _low_yield_messages()
    cc_personal = _personal_compressor(session_id="S-P")
    with bind_profile_scope(personal_bot):
        assert pc.maybe_prepare(_agent(cc_personal, tokens=98_000), msgs, origin="tool-batch") is None
    assert cc_personal.calls == []

    cc_other = _personal_compressor(session_id="S-O")
    with bind_profile_scope(other_bot):
        thread = pc.maybe_prepare(_agent(cc_other, tokens=98_000), msgs, origin="tool-batch")
        assert thread is not None, "non-personal profile must ignore launch HERMES_HOME"
        thread.join(5.0)
    assert [c["worker"] for c in cc_other.calls] == [True]


def test_store_derived_profile_scope_enables_personal_deferral_without_contextvar(tmp_path):
    personal_root = _make_personal_root(tmp_path / "personal-root")
    db = storage_handle(personal_root)
    seed_session(db, "S-STORE", "cli")
    cc = _personal_compressor(session_id="S-STORE")
    cc.bind_session_state(db, "S-STORE", persistence=db)
    agent = _agent(cc, tokens=98_000)
    agent._session_db = db
    agent.persistence = db
    assert pc.maybe_prepare(agent, _low_yield_messages(), origin="tool-batch") is None
    assert cc.calls == []


@pytest.mark.parametrize("link_kind", ["marker", "personal-data", "profile-dir"])
def test_symlinked_opt_in_paths_are_rejected(tmp_path, link_kind):
    real_root = _make_personal_root(tmp_path / "real-root")
    target_root = tmp_path / f"target-{link_kind}"
    target_root.mkdir()
    if link_kind == "marker":
        (target_root / "personal-data").mkdir()
        (target_root / "personal-data" / "assistant-v1").symlink_to(real_root / "personal-data" / "assistant-v1")
        home = target_root
    elif link_kind == "personal-data":
        (target_root / "personal-data").symlink_to(real_root / "personal-data", target_is_directory=True)
        home = target_root
    else:
        profiles_dir = real_root / "profiles"
        profiles_dir.mkdir()
        external = tmp_path / "external-profile"
        external.mkdir()
        home = profiles_dir / "linked"
        home.symlink_to(external, target_is_directory=True)

    cc = _personal_compressor()
    with bind_profile_scope(home):
        thread = pc.maybe_prepare(_agent(cc, tokens=98_000), _low_yield_messages(), origin="tool-batch")
        assert thread is not None, "symlinked opt-in must fail closed to stock behaviour"
        thread.join(5.0)
    assert [c["worker"] for c in cc.calls] == [True]


# --------------------------------------------------------------------------- headroom & yield boundaries


@pytest.mark.parametrize("tokens", [103_401, 105_000, 110_000, 112_000], ids=[
    "just-past-defer-ceiling", "approaching-95pct", "at-threshold", "over-threshold",
])
def test_approaching_or_crossing_threshold_always_allows_preparation(tmp_path, tokens):
    root = _make_personal_root(tmp_path / "personal-root")
    cc = _personal_compressor(threshold=110_000)
    msgs = _low_yield_messages()
    with bind_profile_scope(root):
        thread = pc.maybe_prepare(_agent(cc, tokens=tokens), msgs, origin="tool-batch")
        assert thread is not None, f"tokens={tokens} must not defer"
        thread.join(5.0)
    assert [c["worker"] for c in cc.calls] == [True]
    assert cc.prepared_compaction._entry is not None


def test_worthwhile_candidate_window_runs_immediately_even_with_ample_headroom(tmp_path):
    root = _make_personal_root(tmp_path / "personal-root")
    cc = _personal_compressor(threshold=110_000)
    # 10 middle pairs x ~2,000 chars each -> > 10,000 candidate tokens (well above the 4,000 ceiling).
    msgs = _low_yield_messages(middle_pairs=10, middle_chars=2_000)
    with bind_profile_scope(root):
        thread = pc.maybe_prepare(_agent(cc, tokens=98_000), msgs, origin="tool-batch")
        assert thread is not None
        thread.join(5.0)
    assert [c["worker"] for c in cc.calls] == [True]


def test_tiny_threshold_never_defers_because_absolute_headroom_floor_binds(tmp_path):
    root = _make_personal_root(tmp_path / "personal-root")
    # 12% of 8,000 is 960 tokens (< 1,000 absolute min headroom floor): deferral is always off.
    cc = _personal_compressor(threshold=8_000, context_length=32_000, tail_budget=1_500)
    msgs = _low_yield_messages(middle_pairs=1, middle_chars=120, tail_pairs=4, tail_chars=2_000)
    band_floor = int(cc.threshold_tokens * (1 - pc.PREPARE_BAND_RATIO))
    with bind_profile_scope(root):
        thread = pc.maybe_prepare(_agent(cc, tokens=band_floor), msgs, origin="tool-batch")
        assert thread is not None
        thread.join(5.0)
    assert [c["worker"] for c in cc.calls] == [True]


def test_tight_context_length_blocks_deferral_even_if_threshold_exceeds_window(tmp_path):
    root = _make_personal_root(tmp_path / "personal-root")
    # Effective limit is min(threshold, context_length) = 100_000 -> headroom at 98_000 is only 2_000 < 6_600.
    cc = _personal_compressor(threshold=110_000, context_length=100_000)
    with bind_profile_scope(root):
        thread = pc.maybe_prepare(_agent(cc, tokens=98_000), _low_yield_messages(), origin="tool-batch")
        assert thread is not None
        thread.join(5.0)
    assert [c["worker"] for c in cc.calls] == [True]


def test_large_unpruned_tool_output_in_candidate_window_is_not_underestimated(tmp_path):
    root = _make_personal_root(tmp_path / "personal-root")
    cc = _personal_compressor(threshold=110_000)
    msgs = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "head-u0"},
        {"role": "assistant", "content": "head-a0"},
        {"role": "user", "content": "read big file"},
        {"role": "assistant", "content": "reading", "tool_calls": [{
            "id": "tc1", "type": "function", "function": {"name": "read_file", "arguments": '{"path":"a.txt"}'},
        }]},
        # ~5,500 tokens unpruned; Phase-1 pruning shrinks this to a short stub inside working[start:end].
        {"role": "tool", "tool_call_id": "tc1", "name": "read_file", "content": "line " * 4_400},
        {"role": "assistant", "content": "read it"},
    ]
    for i in range(2):
        msgs.append({"role": "user", "content": f"tail-u{i} " + "t" * 2_800})
        msgs.append({"role": "assistant", "content": f"tail-a{i} " + "t" * 2_800})

    working, pruned, start, end = cc._plan_compaction_window(msgs)
    assert pruned > 0 and start < end
    assert estimate_messages_tokens_rough(working[start:end]) < 1_000  # pruned view looks tiny
    assert estimate_messages_tokens_rough(msgs[start:end]) > 4_000  # real unpruned window is large

    with bind_profile_scope(root):
        thread = pc.maybe_prepare(_agent(cc, tokens=98_000), msgs, origin="tool-batch")
        assert thread is not None, "unpruned tool output represents real reclaimable tokens"
        thread.join(5.0)
    assert [c["worker"] for c in cc.calls] == [True]


def test_small_pruned_tool_output_still_defers_when_unpruned_window_is_tiny(tmp_path):
    root = _make_personal_root(tmp_path / "personal-root")
    cc = _personal_compressor(threshold=110_000)
    msgs = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "head-u0"},
        {"role": "assistant", "content": "head-a0"},
        {"role": "user", "content": "check status"},
        {"role": "assistant", "content": "checking", "tool_calls": [{
            "id": "tc1", "type": "function", "function": {"name": "terminal", "arguments": '{"command":"ls"}'},
        }]},
        # > _PRUNE_MIN_CHARS (200) so Phase-1 prunes it, yet still only ~100 tokens unpruned.
        {"role": "tool", "tool_call_id": "tc1", "name": "terminal", "content": "file.txt\n" * 40},
        {"role": "assistant", "content": "looks clean"},
    ]
    for i in range(2):
        msgs.append({"role": "user", "content": f"tail-u{i} " + "t" * 2_800})
        msgs.append({"role": "assistant", "content": f"tail-a{i} " + "t" * 2_800})

    _working, pruned, start, end = cc._plan_compaction_window(msgs)
    assert pruned > 0 and start < end and estimate_messages_tokens_rough(msgs[start:end]) < 1_000

    with bind_profile_scope(root):
        assert pc.maybe_prepare(_agent(cc, tokens=98_000), msgs, origin="tool-batch") is None
    assert cc.calls == []


def test_iterative_compaction_counts_only_new_turns_not_existing_handoff(tmp_path):
    root = _make_personal_root(tmp_path / "personal-root")
    cc = _personal_compressor(threshold=110_000)
    cc.compression_count = 1
    prior_body = "Prior checkpoint details. " * 400  # ~2,600 tokens already summarized
    cc._previous_summary = prior_body
    handoff = {
        "role": "user",
        "content": f"{SUMMARY_PREFIX}\n{prior_body}\n\n{_SUMMARY_END_MARKER}",
        COMPRESSED_SUMMARY_METADATA_KEY: True,
    }
    small_new_turns = [
        {"role": "system", "content": "sys"},
        handoff,
        {"role": "user", "content": "quick follow-up " + "q" * 200},
        {"role": "assistant", "content": "quick answer " + "a" * 200},
    ] + [
        {"role": "user" if i % 2 == 0 else "assistant", "content": f"tail-{i} " + "t" * 2_800}
        for i in range(4)
    ]

    with bind_profile_scope(root):
        assert pc.maybe_prepare(_agent(cc, tokens=98_000), small_new_turns, origin="tool-batch") is None
        assert cc.calls == []

        # Once new turns outside the prior handoff grow large, background prep must run.
        big_new_turns = [
            {"role": "system", "content": "sys"},
            handoff,
            *[
                {"role": "user" if i % 2 == 0 else "assistant", "content": f"new-{i} " + "n" * 2_000}
                for i in range(12)
            ],
            *[
                {"role": "user" if i % 2 == 0 else "assistant", "content": f"tail-{i} " + "t" * 2_800}
                for i in range(4)
            ],
        ]
        thread = pc.maybe_prepare(_agent(cc, tokens=98_000), big_new_turns, origin="tool-batch")
        assert thread is not None
        thread.join(5.0)
    assert [c["worker"] for c in cc.calls] == [True]


# --------------------------------------------------------------------------- no repeated estimation / no hot-path I/O


def test_repeat_deferred_calls_skip_replanning_and_avoid_repeated_opt_in_io(tmp_path, monkeypatch):
    root = _make_personal_root(tmp_path / "personal-root")
    cc = _personal_compressor(threshold=110_000)
    msgs = _low_yield_messages()
    plan_calls = 0
    real_plan = cc._plan_compaction_window

    def spy_plan(m):
        nonlocal plan_calls
        plan_calls += 1
        return real_plan(m)

    opt_in_checks = 0
    real_enabled = pc._personal_assistant_enabled

    def spy_enabled(home):
        nonlocal opt_in_checks
        opt_in_checks += 1
        return real_enabled(home)

    monkeypatch.setattr(cc, "_plan_compaction_window", spy_plan)
    monkeypatch.setattr(pc, "_personal_assistant_enabled", spy_enabled)

    with bind_profile_scope(root):
        # Outside the prepare band: zero planning and zero opt-in I/O.
        assert pc.maybe_prepare(_agent(cc, tokens=50_000), msgs, origin="tool-batch") is None
        assert plan_calls == 0 and opt_in_checks == 0

        # First call in deferral band: plans once, checks opt-in once, defers.
        assert pc.maybe_prepare(_agent(cc, tokens=98_000), msgs, origin="tool-batch") is None
        assert plan_calls == 1 and opt_in_checks == 1

        # Identical repeat call: O(1) short-circuit skips BOTH _plan_compaction_window and filesystem I/O.
        assert pc.maybe_prepare(_agent(cc, tokens=98_000), msgs, origin="turn-end") is None
        assert plan_calls == 1 and opt_in_checks == 1

        # New message appended while still low-yield: re-plans once, reuses cached opt-in (no new I/O).
        grown = msgs + [{"role": "user", "content": "another short turn"}]
        assert pc.maybe_prepare(_agent(cc, tokens=98_200), grown, origin="tool-batch") is None
        assert plan_calls == 2 and opt_in_checks == 1

        # Approaching threshold: skips deferral entirely and runs the pass without extra opt-in I/O.
        thread = pc.maybe_prepare(_agent(cc, tokens=105_000), grown, origin="tool-batch")
        assert thread is not None
        thread.join(5.0)
        assert opt_in_checks == 1
    assert [c["worker"] for c in cc.calls] == [True]


def test_in_place_window_growth_invalidates_deferred_snapshot(tmp_path):
    root = _make_personal_root(tmp_path / "personal-root")
    cc = _personal_compressor(threshold=110_000)
    msgs = _low_yield_messages()
    with bind_profile_scope(root):
        assert pc.maybe_prepare(_agent(cc, tokens=98_000), msgs, origin="tool-batch") is None
        assert cc.calls == []
        # Mutate a message inside the candidate window in place so it becomes large.
        msgs[3]["content"] = "expanded " + "x" * 20_000
        thread = pc.maybe_prepare(_agent(cc, tokens=98_000), msgs, origin="tool-batch")
        assert thread is not None
        thread.join(5.0)
    assert [c["worker"] for c in cc.calls] == [True]


# --------------------------------------------------------------------------- safety, splice, persistence, single-flight, retry


def test_deferral_preserves_foreground_compaction_when_threshold_is_crossed(tmp_path):
    root = _make_personal_root(tmp_path / "personal-root")
    cc = _personal_compressor(threshold=110_000)
    msgs = _low_yield_messages()
    with bind_profile_scope(root):
        assert pc.maybe_prepare(_agent(cc, tokens=98_000), msgs, origin="tool-batch") is None
        assert cc.calls == []
        compressed = cc.compress(msgs, current_tokens=cc.threshold_tokens + 1)
    assert [c["worker"] for c in cc.calls] == [False]
    assert "Summary v1" in _summary_row(compressed)["content"]
    assert cc.prepared_compaction._deferred is None


def test_deferral_preserves_ready_splice_and_saved_persistence(tmp_path):
    root = _make_personal_root(tmp_path / "personal-root")
    db = storage_handle(root)
    seed_session(db, "S-PERS-SAVE", "cli")
    msgs = _low_yield_messages(middle_pairs=10, middle_chars=2_000)

    first = _personal_compressor(threshold=110_000, session_id="S-PERS-SAVE")
    first.bind_session_state(db, "S-PERS-SAVE", persistence=db)
    with bind_profile_scope(root):
        thread = pc.maybe_prepare(_agent(first, tokens=98_000), msgs, origin="tool-batch")
        assert thread is not None
        thread.join(5.0)
        assert first.prepared_compaction._entry is not None
        # Save on close, restore on next compressor, and splice at compaction.
        pc.release_for_agent(_agent(first, tokens=98_000))
        assert db.sessions.get_model_config_value("S-PERS-SAVE", pc.SAVED_SUMMARY_KEY) is not None

        second = _personal_compressor(threshold=110_000, session_id="S-PERS-SAVE")
        second.bind_session_state(db, "S-PERS-SAVE", persistence=db)
        # Even at low tokens in the band, restoring the ready candidate wins over deferral and starts no new pass.
        assert pc.maybe_prepare(_agent(second, tokens=98_000), msgs, origin="tool-batch") is None
        assert second.prepared_compaction._entry is not None
        assert second.calls == []
        compressed = second.compress(_grow(msgs, 2), current_tokens=second.threshold_tokens + 1)
    assert second.calls == []
    assert "Summary v1" in _summary_row(compressed)["content"]


def test_single_flight_and_failure_retry_unchanged_under_personal_opt_in(tmp_path, monkeypatch):
    root = _make_personal_root(tmp_path / "personal-root")
    cc = _personal_compressor(threshold=110_000)
    msgs = _low_yield_messages(middle_pairs=10, middle_chars=2_000)

    # Single-flight: while one pass runs, a second call starts no parallel pass.
    cc.gate = threading.Event()
    with bind_profile_scope(root):
        running = pc.maybe_prepare(_agent(cc, tokens=98_000), msgs, origin="tool-batch")
        assert running is not None
        assert pc.maybe_prepare(_agent(cc, tokens=105_000), msgs, origin="turn-end") is None
        cc.gate.set()
        running.join(5.0)
    assert len(cc.calls) == 1

    # Failure backoff & retry: a failed pass backs off, then retries once the backoff clears.
    cc_retry = _personal_compressor(threshold=110_000, session_id="S-RETRY")
    attempts = []

    def flaky_summary(turns, focus_topic=None, **_):
        attempts.append(len(turns))
        if len(attempts) == 1:
            return None  # failed pass
        return cc_retry._with_summary_prefix(f"Recovered summary of {len(turns)} turns.")

    monkeypatch.setattr(cc_retry, "_generate_summary", flaky_summary)
    with bind_profile_scope(root):
        first_try = pc.maybe_prepare(_agent(cc_retry, tokens=105_000), msgs, origin="tool-batch")
        assert first_try is not None
        first_try.join(5.0)
        assert cc_retry.prepared_compaction._entry is None
        assert pc.maybe_prepare(_agent(cc_retry, tokens=105_000), msgs, origin="tool-batch") is None, "backed off"
        # Advance past retry backoff and verify retry succeeds.
        cc_retry.prepared_compaction._retry_after = time.monotonic() - 1.0
        second_try = pc.maybe_prepare(_agent(cc_retry, tokens=105_000), msgs, origin="tool-batch")
        assert second_try is not None
        second_try.join(5.0)
    assert len(attempts) == 2
    assert cc_retry.prepared_compaction._entry is not None
    assert "Recovered summary" in cc_retry.prepared_compaction._entry.summary
