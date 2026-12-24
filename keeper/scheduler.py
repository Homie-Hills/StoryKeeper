import time
import uuid
from datetime import datetime, timedelta

ACTIONS = ("start", "stop", "save", "restart", "backup", "command")


def next_run(job, now):
    """Compute from current host time. Missed jobs do not pile up."""
    if job["repeat"] == "interval":
        return now + 60 * job["minutes"]
    if job["repeat"] == "once":
        return datetime.fromisoformat(job["at"]).timestamp()
    local = datetime.fromtimestamp(now)
    h, m = map(int, job["at"].split(":"))
    target = local.replace(hour=h, minute=m, second=0, microsecond=0)
    for i in range(8):
        day = target + timedelta(days=i)
        if day.timestamp() > now and day.weekday() in job["days"]:
            return day.timestamp()
    raise ValueError("Select a day.")


def new_job(data):
    job = dict(
        id=data.get("id") or uuid.uuid4().hex,
        name=str(data["name"]).strip()[:85],
        action=data["action"],
        repeat=data["repeat"],
        at=str(data.get("at", "")),
        minutes=int(data.get("minutes") or 60),
        days=sorted(set(data.get("days", range(7)))),
        command=str(data.get("command", "")).strip(),
        enabled=bool(data.get("enabled", True)),
        result="",
    )
    if (
        not job["name"]
        or job["action"] not in ACTIONS
        or job["repeat"] not in ("once", "interval", "weekly")
    ):
        raise ValueError("Provide a name, action and frequency.")
    if job["action"] == "command" and (
        not job["command"] or len(job["command"]) > 4096
    ):
        raise ValueError("Provide up to 4,096 characters of console commands.")
    if job["repeat"] == "weekly" and (
        not job["days"] or not set(job["days"]) <= set(range(7))
    ):
        raise ValueError("Select at least one day.")
    if not 1 <= job["minutes"] <= 525600:
        raise ValueError("Invalid interval.")
    now = time.time()
    job["next"] = next_run(job, now)
    if job["next"] <= now and job["enabled"]:
        raise ValueError("Choose a future time on the host.")
    return job
