"""Behavior contracts for the study-assistant course timeliness index and turn notes."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import date, datetime, timezone, UTC
from pathlib import Path

import pytest

from personal_pack.assistant.course_index import course_note, load_course_facts, sync_course_index


def _write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')


@pytest.fixture
def study_env(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path / 'hermes_root'
    study = root / 'profiles' / 'study-assistant'
    (study / 'pass-all-exams' / 'courses').mkdir(parents=True)
    (root / 'profiles' / 'fitness-coach').mkdir(parents=True)
    return root, study


def test_dated_completed_exam_records_override_old_plans_not_pending_work(study_env):
    _, study = study_env
    _write_json(study / 'pass-all-exams/courses/cs302/state.json', {
        'exam_status': 'COMPLETED — 2026-12-08 (周二) 18:30–20:30 HKT （用户 2026-12-14 确认已考完，等出分）',
        'final_plan_2026-12-13': 'Final exam 2026-12-09',
        'assignments': [{'workflow_state': 'unsubmitted'}],
    })
    _write_json(study / 'pass-all-exams/courses/cs202/state.json', {
        'exam_next': '2026-12-12 14:00 HKT (Saturday) — COMPLETED. Paper submitted 2026-12-12 16:16 HKT',
        'exam_confirmed_2026-12-12': 'Final exam 2026-12-12',
    })
    facts = {f.code: f for f in load_course_facts(study)}
    assert facts['CS302'].status in {'exam_done', 'final_done'}
    assert facts['CS302'].exam_date == '2026-12-08'
    assert facts['CS302'].pending_count == 1
    assert facts['CS202'].status == 'final_done'


def test_only_study_assistant_and_on_demand_trigger(study_env: tuple[Path, Path]) -> None:
    root, study = study_env
    fitness = root / 'profiles' / 'fitness-coach'
    _write_json(
        study / 'pass-all-exams/courses/cs101/state.json',
        {'exam_confirmed': 'Final Exam 2026-12-18 14:00-16:00'},
    )
    _write_json(
        fitness / 'pass-all-exams/courses/cs101/state.json',
        {'exam_confirmed': 'Final Exam 2026-12-18 14:00-16:00'},
    )
    now = date(2026, 12, 15)

    assert course_note(root, '期末考试安排', 't1', now=now) == ''
    assert course_note(fitness, '期末考试安排', 't2', now=now) == ''
    assert course_note(Path('relative/study-assistant'), '期末考试安排', 't3', now=now) == ''

    # Casual follow-ups, pure derivation steps, and preference commands stay silent.
    assert course_note(study, '你好', 't4', now=now) == ''
    assert course_note(study, '继续往下讲这步求导', 't5', now=now) == ''
    assert course_note(study, '以后简短回答', 't6', now=now) == ''

    note = course_note(study, '接下来还有哪些期末考', 't7', now=now)
    assert '2026-12-15' in note
    assert '覆盖系统提示' in note
    assert 'CS101 2026-12-18 期末已确认' in note
    assert course_note(study, '接下来还有哪些期末考', 't7', now=now) == note


def test_real_world_state_formats_and_latest_evidence_precedence(study_env: tuple[Path, Path]) -> None:
    _, study = study_env
    courses = study / 'pass-all-exams' / 'courses'

    # Latest verified evidence (12-14 > 12-12 > 12-04 > undated) wins; "Formula sheet done" is not exam done.
    _write_json(
        courses / 'cs101' / 'state.json',
        {
            'exam_confirmed': 'Final Exam: 2026-12-16 09:30',
            'final_exam_facts_2026-12-04': {'date': '2026-12-17', 'status': 'tentative'},
            'exam_confirmed_2026-12-12': {
                'date': '2026-12-19',
                'source': 'AIMS',
                'venue': 'HALL LT-1',
                'note': 'Formula sheet done',
            },
            'exam_venue_confirmed_2026-12-14': '[2026-12-14] Final Exam 2026-12-19 14:00-16:00, HALL B204, Seat B19',
        },
    )

    # End-Term in exam_done must NOT mark final exam or course as completed.
    _write_json(
        courses / 'cs202' / 'state.json',
        {
            'exam_next': 'End-Term Test 2026-12-03',
            'exam_done': 'End-Term Test completed on 2026-12-03',
            'exam_status': 'End-Term finished',
        },
    )

    # Bare boolean exam_done without final evidence must NOT fabricate final completion; coursework final != exam.
    _write_json(
        courses / 'cs401' / 'state.json',
        {
            'exam_done': True,
            'exam_next': '2026-12-20',
            'notes': 'Final Project Report due 2026-12-22',
        },
    )

    # final_exam_slot_YYYYMMDD string + exam_done_YYYYMMDD dict resolves to explicit final_done.
    _write_json(
        courses / 'cs301' / 'state.json',
        {
            'final_exam_slot_20261206': '10 Dec 2026 09:30-11:30, Multi-purpose Hall',
            'exam_done_20261210': {'date': '2026-12-10', 'status': 'completed', 'score': '91/100'},
        },
    )

    # Past scheduled final without any completion record is expired_unconfirmed, NOT completed.
    _write_json(
        courses / 'cs402' / 'state.json',
        {
            'final_exam_slot_20261206': '2026-12-11 14:00-16:00',
        },
    )

    now = date(2026, 12, 15)
    by_code = {f.code: f for f in load_course_facts(study, now=now)}

    assert by_code['CS101'].status == 'final_confirmed'
    assert by_code['CS101'].exam_date == '2026-12-19'
    assert by_code['CS101'].verified_at == '2026-12-14'

    assert by_code['CS202'].status == 'unknown'
    assert by_code['CS202'].exam_date is None

    assert by_code['CS401'].status == 'unknown'
    assert by_code['CS401'].exam_date is None

    assert by_code['CS301'].status == 'final_done'
    assert by_code['CS301'].exam_date == '2026-12-10'

    assert by_code['CS402'].status == 'final_confirmed'
    assert by_code['CS402'].exam_date == '2026-12-11'


def test_expired_excluded_by_default_unsubmitted_never_hidden_and_history_query(
    study_env: tuple[Path, Path],
) -> None:
    _, study = study_env
    courses = study / 'pass-all-exams' / 'courses'

    # Upcoming final exam
    _write_json(
        courses / 'cs101' / 'state.json',
        {'exam_confirmed_2026-12-12': {'date': '2026-12-18', 'source': 'AIMS', 'venue': 'Hall'}},
    )
    # Past exam with NO completion record and NO pending work -> excluded by default
    _write_json(
        courses / 'cs402' / 'state.json',
        {'final_exam_facts_2026-12-04': {'date': '2026-12-11', 'status': 'scheduled'}},
    )
    # Completed final exam BUT still has an unsubmitted report -> unsubmitted work MUST NOT be hidden!
    _write_json(
        courses / 'cs201' / 'state.json',
        {
            'final_exam_slot_20261206': '2026-12-10 09:30-11:30',
            'exam_done_20261210': {'date': '2026-12-10', 'exam': 'Final Exam', 'status': 'done'},
            'assignments': [
                {'title': 'Lab 1', 'workflow_state': 'graded', 'score': 95},
                {'title': 'Final Experiment Report', 'workflow_state': 'unsubmitted', 'due_at': '2026-12-17T23:59:00+08:00'},
            ],
        },
    )
    # Course with missing state.json -> unknown, never fabricated
    (courses / 'cs999').mkdir(parents=True)

    now = date(2026, 12, 15)
    default_note = course_note(study, '看看这周考试安排和待交任务', 'turn-default', now=now)
    assert 'CS101 2026-12-18 考试已确认' in default_note
    assert 'CS201 未交1项(截止2026-12-17)' in default_note
    assert '2026-12-10' not in default_note
    assert 'CS402' not in default_note
    assert 'CS999' not in default_note
    assert '排除过期考试' in default_note

    # Explicitly naming an unknown course warns against fabrication instead of guessing
    unknown_note = course_note(study, 'CS999 什么时候期末考', 'turn-unknown', now=now)
    assert 'CS999 暂无已核对期末记录' in unknown_note
    assert '勿编造' in unknown_note

    # Explicit history query reveals past exams with accurate distinction between completed vs merely expired
    history_note = course_note(study, '查一下历史考试和之前已考记录', 'turn-history', now=now)
    assert 'CS402 2026-12-11 期末日期已过(未确认已考)' in history_note
    assert 'CS201 2026-12-10 期末已完成+未交1项(截止2026-12-17)' in history_note
    assert 'CS101 2026-12-18 考试已确认' in history_note


def test_hkt_utc8_midnight_boundary_and_privacy_redaction(study_env: tuple[Path, Path]) -> None:
    root, study = study_env
    courses = study / 'pass-all-exams' / 'courses'
    _write_json(
        courses / 'cs101' / 'state.json',
        {
            'exam_venue_confirmed_2026-12-13': (
                'Confirmed on 2026-12-13: Final Exam 2026-12-14 19:00-21:00 '
                'at HALL-B204 Seat A-28, Student ID 00001234'
            ),
            'grades': {'midterm': '88/100', 'letter': 'A+', 'gpa': '3.92'},
            'announcement_raw': 'LONG_VERBATIM_SECRET_ANNOUNCEMENT_BODY_DO_NOT_INJECT',
        },
    )
    _write_json(
        courses / 'cs301' / 'state.json',
        {
            'exam_confirmed': 'Final Exam 2026-12-15 09:30-11:30, Seat C07, Score 93/100',
        },
    )

    # 2026-12-14 16:30 UTC == 2026-12-15 00:30 HKT (UTC+8): Dec 14 exam is already expired, Dec 15 is today!
    utc_moment = datetime(2026, 12, 14, 16, 30, tzinfo=UTC)
    sync_res = sync_course_index(root, apply=True, now=utc_moment)
    assert sync_res['as_of'] == '2026-12-15'
    assert sync_res['buckets']['expired_unconfirmed'] == ['CS101']
    assert sync_res['buckets']['upcoming_exam'] == ['CS301']

    note = course_note(study, '今天考哪门', 'turn-hkt', now=utc_moment)
    assert '当前东八区日期：2026-12-15' in note
    assert 'CS301 2026-12-15 今日期末已确认' in note
    assert 'CS101' not in note

    hist = course_note(study, '查所有历史考试记录', 'turn-hkt-hist', now=utc_moment)
    index_raw = (study / 'personal-data' / 'course-index.json').read_text(encoding='utf-8')
    for forbidden in ('A-28', 'C07', 'Seat', 'HALL', 'B204', '00001234', '88/100', '93/100', 'A+', '3.92', 'LONG_VERBATIM'):
        assert forbidden not in note
        assert forbidden not in hist
        assert forbidden not in index_raw


def test_cli_apply_idempotency_read_only_sources_and_rollback(study_env: tuple[Path, Path]) -> None:
    root, study = study_env
    state_file = study / 'pass-all-exams/courses/cs101/state.json'
    initial_payload = {'final_exam_facts_2026-12-04': {'date': '2026-12-18', 'status': 'confirmed'}}
    _write_json(state_file, initial_payload)
    before_bytes = state_file.read_bytes()

    # Dry-run writes nothing at all.
    dry = subprocess.run(
        [sys.executable, '-m', 'personal_pack.assistant.course_index', '--root', str(root)],
        capture_output=True, text=True, check=True, timeout=15,
    )
    dry_out = json.loads(dry.stdout)
    assert dry_out['changed'] is True and dry_out['applied'] is False
    assert not (study / 'personal-data').exists()
    assert not (root / 'personal-data').exists()

    # First --apply writes ONLY to study-assistant/personal-data.
    first = subprocess.run(
        [sys.executable, '-m', 'personal_pack.assistant.course_index', '--root', str(root), '--apply'],
        capture_output=True, text=True, check=True, timeout=15,
    )
    first_out = json.loads(first.stdout)
    index_path = study / 'personal-data' / 'course-index.json'
    prev_path = study / 'personal-data' / 'course-index.prev.json'
    assert first_out['applied'] is True and first_out['changed'] is True
    assert index_path.is_file()
    assert not prev_path.exists()
    assert not (root / 'personal-data').exists()
    assert state_file.read_bytes() == before_bytes

    # Immediate second --apply is idempotent (no rewrite, no bogus prev backup).
    second = subprocess.run(
        [sys.executable, '-m', 'personal_pack.assistant.course_index', '--root', str(root), '--apply'],
        capture_output=True, text=True, check=True, timeout=15,
    )
    second_out = json.loads(second.stdout)
    assert second_out['changed'] is False and second_out['applied'] is False
    assert not prev_path.exists()

    # Updating state.json creates a rollback backup on next --apply; live course_note sees updates immediately.
    _write_json(
        state_file,
        {
            'final_exam_facts_2026-12-04': {'date': '2026-12-18', 'status': 'confirmed'},
            'exam_confirmed_2026-12-14': {'date': '2026-12-20', 'source': 'AIMS'},
            'unsubmitted': ['Final Lab Report due 2026-12-21'],
        },
    )
    live_note = course_note(study, '看看考试安排', 'turn-live', now=date(2026, 12, 15))
    assert '2026-12-20' in live_note and '未交1项(截止2026-12-21)' in live_note

    third = subprocess.run(
        [sys.executable, '-m', 'personal_pack.assistant.course_index', '--root', str(root), '--apply'],
        capture_output=True, text=True, check=True, timeout=15,
    )
    assert json.loads(third.stdout)['applied'] is True
    assert prev_path.is_file()
    assert json.loads(index_path.read_text(encoding='utf-8'))['courses'][0]['exam_date'] == '2026-12-20'

    # --rollback --apply restores previous snapshot, and a second rollback clears the index cleanly.
    rb1 = subprocess.run(
        [sys.executable, '-m', 'personal_pack.assistant.course_index', '--root', str(root), '--rollback', '--apply'],
        capture_output=True, text=True, check=True, timeout=15,
    )
    assert json.loads(rb1.stdout)['action'] == 'rollback_restored'
    assert json.loads(index_path.read_text(encoding='utf-8'))['courses'][0]['exam_date'] == '2026-12-18'
    assert not prev_path.exists()

    rb2 = subprocess.run(
        [sys.executable, '-m', 'personal_pack.assistant.course_index', '--root', str(root), '--rollback', '--apply'],
        capture_output=True, text=True, check=True, timeout=15,
    )
    assert json.loads(rb2.stdout)['action'] == 'rollback_cleared'
    assert not index_path.exists()


def test_symlink_rejection_and_corrupt_data_recovery(study_env: tuple[Path, Path], tmp_path: Path) -> None:
    root, study = study_env
    courses = study / 'pass-all-exams' / 'courses'
    outside = tmp_path / 'outside_secret.json'
    _write_json(outside, {'exam_confirmed': 'Final Exam 2026-12-25'})

    # Symlinked course dir and symlinked state.json are never followed.
    external_dir = tmp_path / 'ext_course'
    external_dir.mkdir()
    _write_json(external_dir / 'state.json', {'exam_confirmed': 'Final Exam 2026-12-26'})
    (courses / 'ee7777').symlink_to(external_dir)

    (courses / 'cs888').mkdir()
    (courses / 'cs888' / 'state.json').symlink_to(outside)

    # Corrupt state.json and non-object JSON degrade to unknown without breaking healthy courses.
    (courses / 'cs403').mkdir()
    (courses / 'cs403' / 'state.json').write_text('{truncated json', encoding='utf-8')
    _write_json(courses / 'cs404' / 'state.json', ['not', 'an', 'object'])
    _write_json(courses / 'cs101' / 'state.json', {'exam_confirmed': 'Final Exam 2026-12-19'})

    now = date(2026, 12, 15)
    res = sync_course_index(root, apply=True, now=now)
    assert res['buckets']['upcoming_exam'] == ['CS101']
    assert set(res['buckets']['unknown']) == {'CS403', 'CS404', 'CS888'}

    # Corrupting course-index.json falls back cleanly to live state.json in course_note and heals on sync.
    index_path = study / 'personal-data' / 'course-index.json'
    index_path.write_text('{corrupt index', encoding='utf-8')
    note = course_note(study, '近期考试安排', 'turn-corrupt', now=now)
    assert 'CS101 2026-12-19 期末已确认' in note
    assert '2026-12-25' not in note and '2026-12-26' not in note

    healed = sync_course_index(root, apply=True, now=now)
    assert healed['applied'] is True
    assert not (study / 'personal-data' / 'course-index.prev.json').exists()

    # Symlink on personal-data index target refuses write in sync_course_index and never crashes course_note.
    index_path.unlink()
    index_path.symlink_to(outside)
    with pytest.raises(ValueError, match='symlink'):
        sync_course_index(root, apply=True, now=now)
    assert 'CS101 2026-12-19' in course_note(study, '近期考试安排', 'turn-link-guard', now=now)
    assert json.loads(outside.read_text(encoding='utf-8')) == {'exam_confirmed': 'Final Exam 2026-12-25'}


def test_production_sanitized_replay_on_2026_12_15(study_env: tuple[Path, Path]) -> None:
    root, study = study_env
    courses = study / 'pass-all-exams' / 'courses'

    # CS101: End-Term done + trailing "后续为 Final Exam（...待教务系统）" inside exam_done must NOT mark final_done;
    # exam_next + exam_venue_confirmed_2026-12-14 confirm Final Exam is on 2026-12-15 (today).
    _write_json(
        courses / 'cs101' / 'state.json',
        {
            'exam_done': 'End-Term Test 已于 2026-11-27 20:30 开考并结束；复习止于 5/26。后续为 Final Exam（含 L10，时间/考场待教务系统）',
            'exam_next': 'CS101 FINAL EXAM = 2026-12-15 (Tuesday), confirmed',
            'exam_venue_confirmed_2026-12-14': (
                '2026-12-15 (周二) 18:30–20:30 HKT @ XX（资料依据：用户 2026-12-14 核对 AIMS 考表提供）。2 小时闭卷。'
            ),
            'pending': ['M01-M06', 'L10 (Final scope)'],
        },
    )

    # CS301: exam_confirmed has both exam date (2026-12-17) and provenance date (2026-12-14 核对 AIMS);
    # `pending` holds review syllabus checkpoints, NEVER unsubmitted assignments.
    _write_json(
        courses / 'cs301' / 'state.json',
        {
            'exam_confirmed': '2026-12-17 (周四) 18:30–20:30 HKT @ XX（资料依据：用户 2026-12-14 核对 AIMS 考表提供）',
            'pending': ['W01-W07 (Wind)', 'P03-P18 (PV & Storage)', 'G01-G02 (Grid/Smart Grid)'],
        },
    )

    # Other courses with syllabus `pending` items (F13, P18, M01-M06) must also report pending_count == 0.
    _write_json(
        courses / 'ee5412' / 'state.json',
        {
            'final_exam_slot_20261206': '2026-12-10 09:30-11:30',
            'exam_done_20261210': {'date': '2026-12-10', 'exam': 'Final Exam', 'status': 'completed'},
            'pending': ['F13 (Test basics)', 'P18 (BGP forwarding)'],
        },
    )
    _write_json(
        courses / 'cs202' / 'state.json',
        {
            'exam_done': 'End-Term Test (2026-12-03) 已完成（不设 Final Exam）',
            'pending': ['M01-M06'],
        },
    )

    now = date(2026, 12, 15)
    res = sync_course_index(root, apply=True, now=now)
    by_code = {f.code: f for f in load_course_facts(study, now=now)}

    assert by_code['CS101'].status == 'final_confirmed'
    assert by_code['CS101'].exam_date == '2026-12-15'
    assert by_code['CS101'].verified_at == '2026-12-14'
    assert by_code['CS101'].pending_count == 0

    assert by_code['CS301'].status in ('exam_confirmed', 'final_confirmed')
    assert by_code['CS301'].exam_date == '2026-12-17'
    assert by_code['CS301'].verified_at == '2026-12-14'
    assert by_code['CS301'].pending_count == 0

    assert by_code['EE5412'].status == 'final_done'
    assert by_code['EE5412'].pending_count == 0
    assert by_code['CS202'].pending_count == 0
    assert res['buckets']['pending_work'] == []
    assert res['buckets']['upcoming_exam'] == ['CS101', 'CS301']

    note = course_note(study, '今天和接下来考哪几门？有什么未交吗？', 'turn-prod-1215', now=now)
    assert 'CS101 2026-12-15 今日期末已确认' in note
    assert 'CS301 2026-12-17' in note
    assert '2026-12-14' not in note
    assert '未交' not in note
    assert 'EE5412' not in note
    assert '@ XX' not in note

