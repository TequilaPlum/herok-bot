from datetime import datetime
from zoneinfo import ZoneInfo

from personal_pack.assistant.metrics import profile_counts


def test_counters_bound_time_and_never_return_payloads(tmp_path):
    (tmp_path / 'logs').mkdir()
    (tmp_path / 'logs/agent.log').write_text(
        '2026-12-14 14:00:00,124 API call #1: in=500 latency=90.0s\n'
        '2026-12-15 14:00:00,124 PRIVATE API call #2: in=100 latency=1.0s cache=70/100\n'
        '2026-12-15 14:02:00,124 prepared compaction: splice hit session=PRIVATE\n'
    )
    tz = ZoneInfo('Asia/Hong_Kong')
    got = profile_counts(tmp_path, datetime(2026, 12, 15, tzinfo=tz).timestamp(), tz)
    assert got['model_calls'] == got['splice'] == 1 and got['cached'] == 70
    assert got['model_p50_s'] == 1 and 'PRIVATE' not in str(got)
