"""Inspect live stores and runtime evidence, including missing or unhealthy services."""

import sqlite3

from ..connectors.cache import MediaCache
from ..memory.distill_state import status as distill_status
from ..memory.event_bus import EventBus
from ..storage import profile_name, shared_root
from ..studio.forge import list_bots
from .inbox import Center
from .push import push_status


def health_lamps(home, services=None):
    root = shared_root(home)
    center = Center(root)

    def push():
        count = push_status(root)["subscriptions"]
        with center.connect() as db:
            last = db.execute(
                "SELECT push_status FROM inbox WHERE push_status!='silent' ORDER BY id DESC LIMIT 1"
            ).fetchone()
        if count and last and last[0] == "error":
            return "error", "Last push failed. Check subscriptions and send a test."
        return (
            ("ok", f"VAPID configured, {count} active subscriptions")
            if count
            else ("warn", "0 push subscriptions registered. Enable notifications.")
        )

    def cron():
        jobs = services.cron.list() if services else ()
        if any(j.state == "error" or j.last_status == "error" for j in jobs):
            return "error", "Check failed scheduled jobs."
        if any(j.state == "scheduled" for j in jobs):
            return "ok", f"{len(jobs)} plugin jobs registered"
        return "warn", "No scheduled plugin jobs. Check routine registration."

    def count(db, table):
        with db.connect() as conn:
            total = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        return "ok", f"{total} stored records"

    def review():
        seen = services.state.get("review_seen") if services else None
        if seen:
            return "ok", f"Automatic skill review skipped at {seen}"
        return "warn", "No review receipt yet. Check the next automatic review."

    def connectors():
        active = [s for s in MediaCache(root).subscriptions(profile_name(home)) if s["enabled"]]
        message = f"{len(active)} 个启用的订阅"
        errors = [s for s in active if s["last_error_code"]]
        if errors:
            issue = next((s for s in errors if s["last_error_code"] == "auth_expired"), errors[0])
            return "warn", message + " · " + issue["last_error_action"]
        return "ok", message

    def distiller():
        data = distill_status(home)
        if not data["last_status"]:
            return "warn", "尚未运行"
        level = "error" if data["last_status"] == "error" else "ok"
        return level, data["last_summary"]

    checks = {
        "distiller": distiller,
        "connectors": connectors,
        "cron": cron,
        "push": push,
        "review": review,
        "event_bus": lambda: count(EventBus(root), "team_events"),
        "inbox": lambda: count(center, "inbox"),
        "studio": lambda: ("ok", f"{len(list_bots(home))} profiles"),
    }
    lamps = {}
    for name, check in checks.items():
        try:
            status, message = check()
        except (OSError, sqlite3.Error, ValueError, RuntimeError, KeyError, TypeError):
            status, message = "error", f"Check {name} configuration and storage permissions."
        lamps[name] = {"status": status, "message": message}
    return lamps
