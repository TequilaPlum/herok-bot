#!/usr/bin/env python3
"""Canvas LMS proactive checker with local diffing for the Study Assistant bot.

Reads CANVAS_BASE_URL and CANVAS_API_TOKEN from environment (or profile .env).
Prioritizes the user's 5 core Semester A courses (configurable via CANVAS_CORE_COURSES)
and stores seen announcement/grade/assignment snapshots in <HERMES_HOME>/canvas_state.json
so cron routines only alert when something actually changed or a deadline is near.
"""

from __future__ import annotations

import argparse
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

HKT = timezone(timedelta(hours=8))
DEFAULT_CORE_COURSES: set[str] = set()


def _load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


def _api_get(base_url: str, token: str, path: str, params: dict[str, Any] | None = None) -> Any:
    url = f"{base_url.rstrip('/')}/api/v1{path}"
    if params:
        query = urllib.parse.urlencode(params, doseq=True)
        url = f"{url}?{query}"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "User-Agent": "HermesStudyAssistant/1.1",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _fmt_hkt(iso_str: str | None) -> str:
    if not iso_str:
        return "无截止时间"
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00")).astimezone(HKT)
        return dt.strftime("%Y-%m-%d %H:%M (HKT)")
    except ValueError:
        return iso_str


def main() -> int:
    parser = argparse.ArgumentParser(description="Check Canvas LMS updates with diff state.")
    parser.add_argument("--state-file", default="", help="Path to state JSON cache.")
    parser.add_argument("--hours", type=int, default=96, help="Deadline warning horizon in hours.")
    parser.add_argument("--all", action="store_true", help="Print full snapshot even if unchanged.")
    parser.add_argument("--include-non-core", action="store_true", help="Also scan non-core courses.")
    args = parser.parse_args()

    hermes_home = Path(os.environ.get("HERMES_HOME", Path.home() / ".hermes")).expanduser()
    _load_dotenv(hermes_home / ".env")
    _load_dotenv(Path.home() / ".hermes" / ".env")

    base_url = os.environ.get("CANVAS_BASE_URL", "").strip()
    token = os.environ.get("CANVAS_API_TOKEN", "").strip()
    if not base_url or not token:
        print(
            json.dumps(
                {
                    "status": "unconfigured",
                    "message": "未配置 CANVAS_BASE_URL 或 CANVAS_API_TOKEN。",
                },
                ensure_ascii=False,
            )
        )
        return 0

    raw_core = os.environ.get("CANVAS_CORE_COURSES", "").strip()
    core_ids = {x.strip() for x in raw_core.split(",") if x.strip()} if raw_core else DEFAULT_CORE_COURSES

    state_path = Path(args.state_file) if args.state_file else hermes_home / "canvas_state.json"
    prev: dict[str, Any] = {}
    if state_path.is_file():
        try:
            prev = json.loads(state_path.read_text(encoding="utf-8"))
        except Exception:
            prev = {}

    seen_announcements = set(prev.get("announcements", []))
    prev_scores: dict[str, Any] = prev.get("scores", {})

    try:
        me = _api_get(base_url, token, "/users/self")
        courses = _api_get(base_url, token, "/courses", {"enrollment_state": "active", "per_page": 50})
    except urllib.error.URLError as exc:
        print(json.dumps({"status": "error", "message": f"Canvas API 请求失败: {exc}"}, ensure_ascii=False))
        return 1

    active_courses = [c for c in courses if isinstance(c, dict) and c.get("id") and c.get("name")]
    if not args.include_non_core:
        filtered = [c for c in active_courses if str(c["id"]) in core_ids]
        target_courses = filtered if filtered else active_courses
    else:
        target_courses = active_courses

    course_map = {c["id"]: c.get("course_code") or c["name"] for c in target_courses}

    new_announcements = []
    if target_courses:
        context_codes = [f"course_{cid}" for cid in course_map]
        try:
            anns = _api_get(
                base_url,
                token,
                "/announcements",
                {
                    "context_codes[]": context_codes,
                    "start_date": (datetime.now(timezone.utc) - timedelta(days=14)).strftime("%Y-%m-%d"),
                    "per_page": 30,
                },
            )
            for ann in anns:
                aid = str(ann.get("id"))
                if args.all or aid not in seen_announcements:
                    cid = int(str(ann.get("context_code", "course_0")).replace("course_", "") or 0)
                    new_announcements.append(
                        {
                            "id": aid,
                            "course": course_map.get(cid, ann.get("context_code")),
                            "title": ann.get("title"),
                            "posted_at": _fmt_hkt(ann.get("posted_at")),
                            "url": ann.get("html_url"),
                            "message_excerpt": (ann.get("message") or "")[:600],
                        }
                    )
                seen_announcements.add(aid)
        except Exception:
            pass

    now_utc = datetime.now(timezone.utc)
    horizon = now_utc + timedelta(hours=args.hours)
    upcoming_deadlines = []
    new_grades = []

    for cid, cname in course_map.items():
        try:
            assignments = _api_get(
                base_url,
                token,
                f"/courses/{cid}/assignments",
                {"include[]": ["submission"], "per_page": 60},
            )
        except Exception:
            continue

        for asg in assignments:
            aid = str(asg.get("id"))
            name = asg.get("name", "")
            due_at = asg.get("due_at")
            points = asg.get("points_possible")
            sub = asg.get("submission") or {}
            score = sub.get("score")
            workflow = sub.get("workflow_state")

            if due_at:
                try:
                    due_dt = datetime.fromisoformat(due_at.replace("Z", "+00:00"))
                    if now_utc <= due_dt <= horizon and workflow not in {"submitted", "graded"}:
                        hours_left = round((due_dt - now_utc).total_seconds() / 3600, 1)
                        upcoming_deadlines.append(
                            {
                                "course": cname,
                                "assignment_id": aid,
                                "title": name,
                                "due_at": _fmt_hkt(due_at),
                                "hours_left": hours_left,
                                "workflow_state": workflow,
                                "url": asg.get("html_url"),
                            }
                        )
                except ValueError:
                    pass

            if score is not None:
                key = f"{cid}:{aid}"
                if args.all or prev_scores.get(key) != score:
                    ratio = (score / points) if (points and points > 0) else None
                    new_grades.append(
                        {
                            "course": cname,
                            "assignment_id": aid,
                            "title": name,
                            "score": score,
                            "points_possible": points,
                            "low_score_warning": bool(ratio is not None and ratio < 0.6),
                            "graded_at": _fmt_hkt(sub.get("graded_at")),
                            "url": asg.get("html_url"),
                        }
                    )
                prev_scores[key] = score

    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(
        json.dumps(
            {
                "updated_at": datetime.now(HKT).isoformat(),
                "announcements": sorted(seen_announcements)[-300:],
                "scores": prev_scores,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    has_updates = bool(new_announcements or new_grades or upcoming_deadlines)
    print(
        json.dumps(
            {
                "status": "ok",
                "user": {"id": me.get("id"), "name": me.get("name")},
                "has_updates": has_updates,
                "checked_at": datetime.now(HKT).strftime("%Y-%m-%d %H:%M (HKT)"),
                "core_courses": [{"id": cid, "name": cname} for cid, cname in course_map.items()],
                "new_announcements": new_announcements,
                "new_grades": new_grades,
                "upcoming_deadlines": sorted(upcoming_deadlines, key=lambda x: x["hours_left"]),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
