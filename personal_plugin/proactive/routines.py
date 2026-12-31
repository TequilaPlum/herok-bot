"""Bind an explicitly enabled routine only to the profile that owns it."""

from ..storage import profile_name, shared_root
from .inbox import Center


def list_routines(services):
    home = services.profile_home
    jobs = {job.name: job for job in services.cron.list()}
    templates = Center(shared_root(home)).routines()
    for routine in templates:
        owner = routine["bot"] == profile_name(home)
        job = jobs.get(routine["title"]) if owner else None
        routine["state"] = job.state if job else ("template" if owner else "other_profile")
        routine["next_run_at"] = job.next_run_at if job else None
        if job and job.last_run_at:
            routine["last_run_at"] = job.last_run_at
            routine["last_result"] = job.last_status
    return templates


def update_routine(services, key, enabled=None, schedule=None):
    home = services.profile_home
    center = Center(shared_root(home))
    template = next((row for row in center.routines() if row["id"] == key), None)
    if not template:
        raise LookupError("Unknown routine")
    if template["bot"] != profile_name(home):
        raise ValueError("Select the routine's owner with ?profile=" + template["bot"])
    cron = services.cron
    name = template["title"]
    desired = enabled if enabled is not None else template["enabled"]
    timing = schedule if schedule is not None else template["schedule"]
    if not cron.preview_next_run(timing):
        raise ValueError("Schedule has no future occurrence")
    if desired:
        job = cron.ensure_named(name, timing, name, deliver="bot-chat")
        if schedule is not None and schedule != job.schedule:
            job = cron.update(job.id, schedule=timing)
        if job.state == "paused":
            cron.resume(job.id)
    else:
        for job in cron.list():
            if job.name == name and job.state == "scheduled":
                cron.pause(job.id)
    center.edit(key, enabled=desired, schedule=timing)
    return next(row for row in list_routines(services) if row["id"] == key)
