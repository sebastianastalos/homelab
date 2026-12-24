#!/usr/bin/env python3
"""Deploy one app's compose file through TrueNAS, and undo it if the new version never started.

  truenas-app.py <app> <new-compose> [<previous-compose>]

Undo only happens when no container from the new version ran. Once one has, it may
have changed the app's data, so the app is left alone and the run fails.
"""
import json
import os
import re
import ssl
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

APPS = Path("/mnt/app")
LAST_GOOD = APPS / ".deploy"
DATASETS = "app"

JOB_TIMEOUT = 25 * 60  # image pulls can be slow
HEALTH_TIMEOUT = 5 * 60
STABLE_SECONDS = 30
MAX_RESTARTS = 3
POLL_SECONDS = 3

SNAPSHOT_PREFIX = "pre-deploy-"
SNAPSHOT_FORMAT = SNAPSHOT_PREFIX + "%Y-%m-%d_%H-%M-%S"
SNAPSHOT_DAYS = 7

NEVER_STARTED = "0001-01-01"


class DeployError(Exception):
    pass


class Api:
    def __init__(self):
        from websockets.sync.client import connect

        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        host = os.environ.get("TRUENAS_HOST", "192.168.1.131")
        self.ws = connect(f"wss://{host}:444/api/current", ssl=ctx, max_size=None)
        self.last_id = 0
        if not self.call("auth.login_with_api_key", os.environ["TRUENAS_API_KEY"]):
            raise DeployError("TrueNAS rejected the API key")

    def call(self, method, *params):
        self.last_id += 1
        self.ws.send(json.dumps({"id": self.last_id, "jsonrpc": "2.0", "method": method, "params": params}))
        while True:
            resp = json.loads(self.ws.recv(timeout=120))
            if resp.get("id") == self.last_id:
                break
        if "error" in resp:
            error = resp["error"]
            raise DeployError(f"{method} failed: {(error.get('data') or {}).get('reason') or error.get('message')}")
        return resp.get("result")


def job(api, method, *params):
    job_id = api.call(method, *params)
    deadline = time.monotonic() + JOB_TIMEOUT
    while time.monotonic() < deadline:
        found = api.call("core.get_jobs", [["id", "=", job_id]])
        if not found:
            raise DeployError(f"{method}: job {job_id} not found")
        state = found[0]["state"]
        if state == "SUCCESS":
            print(f"{method}: job {job_id} {state}")
            return
        if state not in ("RUNNING", "WAITING"):
            raise DeployError(f"{method}: {found[0].get('error') or state}")
        time.sleep(POLL_SECONDS)
    raise DeployError(f"{method}: job {job_id} still running after {JOB_TIMEOUT // 60} minutes")


def run(*args):
    return subprocess.run(args, capture_output=True, text=True, timeout=120, check=True).stdout


def containers(app):
    ids = run("docker", "ps", "-aq", "--no-trunc", "--filter", f"label=com.docker.compose.project=ix-{app}").split()
    return json.loads(run("docker", "inspect", *ids)) if ids else []


def name(container):
    return container["Name"].lstrip("/")


def problem(container):
    """Why this container isn't settled yet, or None once it is."""
    state = container["State"]
    if state["Status"] != "running":
        return f"{name(container)} is {state['Status']} (exit code {state['ExitCode']})"
    health = (state.get("Health") or {}).get("Status")
    if health not in (None, "healthy"):
        return f"{name(container)} is {health}"
    started = datetime.fromisoformat(state["StartedAt"][:19] + "+00:00")
    if datetime.now(timezone.utc) - started < timedelta(seconds=STABLE_SECONDS):
        return f"{name(container)} keeps restarting" if container["RestartCount"] else f"{name(container)} only just started"
    return None


def wait_until_healthy(app):
    deadline = time.monotonic() + HEALTH_TIMEOUT
    while True:
        found = containers(app)
        problems = [p for p in map(problem, found) if p]
        if found and not problems:
            print(f"{app}: healthy, containers={len(found)}")
            return
        looping = [name(c) for c in found if c["RestartCount"] >= MAX_RESTARTS]
        if looping:
            raise DeployError(f"{', '.join(looping)} keeps restarting")
        if time.monotonic() > deadline:
            # No containers at all is the symptom of one orphaned in a bare <app>
            # project by a manual `docker compose up`.
            raise DeployError("; ".join(problems) or f"no containers in ix-{app}. Check: docker compose ls -a")
        time.sleep(POLL_SECONDS)


def images(app, compose):
    """Image of each service in a compose file, resolved as if it sat in the app's folder."""
    out = run("docker", "compose", "--project-directory", str(APPS / app), "-f", str(compose), "config", "--format", "json")
    return {service: spec.get("image") for service, spec in json.loads(out)["services"].items()}


def find_previous(app, before, candidates):
    """The compose text the running containers came from, or None if that can't be shown."""
    running = {c["Config"]["Labels"]["com.docker.compose.service"]: c["Config"]["Image"] for c in before}
    for path in candidates:
        try:
            if running and images(app, path) == running:
                return path.read_text()
        except (OSError, subprocess.SubprocessError):
            continue
    return None


def snapshot(api, app):
    taken = datetime.now(timezone.utc).strftime(SNAPSHOT_FORMAT)
    api.call("pool.snapshot.create", {"dataset": f"{DATASETS}/{app}", "name": taken, "recursive": True})
    print(f"{app}: snapshot {taken}")
    return taken


def prune_snapshots(api, app):
    cutoff = datetime.now(timezone.utc) - timedelta(days=SNAPSHOT_DAYS)
    for snap in api.call("pool.snapshot.query", [["pool", "=", DATASETS], ["snapshot_name", "^", SNAPSHOT_PREFIX]]):
        if not re.fullmatch(re.escape(SNAPSHOT_PREFIX) + r"\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d", snap["snapshot_name"]):
            continue
        if datetime.strptime(snap["snapshot_name"], SNAPSHOT_FORMAT).replace(tzinfo=timezone.utc) < cutoff:
            api.call("pool.snapshot.delete", snap["id"])
            print(f"removed old snapshot {snap['id']}")


def apply(api, app, compose):
    was_stopped = api.call("app.get_instance", app)["state"] == "STOPPED"
    job(api, "app.update", app, {"custom_compose_config_string": f"include:\n  - {compose}"})
    if was_stopped:  # app.update leaves a stopped app stopped
        job(api, "app.redeploy", app)


def deploy(api, app, new, git_previous):
    live = APPS / app / "docker-compose.yml"
    good = LAST_GOOD / f"{app}.yml"
    new_text = new.read_text()
    api.call("app.get_instance", app)

    before = containers(app)
    previous = find_previous(app, before, [p for p in (good, git_previous) if p])
    taken = snapshot(api, app)

    # Written in place: the file keeps its owner, and /mnt/app is a live checkout.
    live.write_text(new_text)
    stopped = False
    try:
        # Download first. app.update takes the app down before it pulls, so a
        # failed download there would leave the app off.
        job(api, "app.pull_images", app, {"redeploy": False})
        stopped = True
        apply(api, app, live)
        wait_until_healthy(app)
    except Exception as e:
        old_ids = {c["Id"] for c in before}
        ran = [name(c) for c in containers(app)
               if c["Id"] not in old_ids and not c["State"]["StartedAt"].startswith(NEVER_STARTED)]
        if ran:
            raise DeployError(f"{e}. Not undone, because the new version ran and may have changed its data. "
                              f"Data from before the deploy: snapshot {taken}") from e
        if previous is None:
            raise DeployError(f"{e}. Not undone: no earlier compose file matches what was running") from e
        live.write_text(previous)
        if not stopped:
            raise DeployError(f"{e}. The old version was never stopped and is still running") from e
        try:
            apply(api, app, live)
            wait_until_healthy(app)
        except Exception as undo:
            raise DeployError(f"{e}. Undo failed too, so the app is probably down: {undo}") from e
        raise DeployError(f"{e}. Undone: the old version is running again") from e

    LAST_GOOD.mkdir(exist_ok=True)
    good.write_text(new_text)


def report(line):
    print(line)
    if path := os.environ.get("DEPLOY_REPORT"):
        with open(path, "a") as f:
            f.write(line + "\n")


def main():
    app, new, *rest = sys.argv[1:]
    git_previous = Path(rest[0]) if rest else None
    try:
        api = Api()
        deploy(api, app, Path(new), git_previous)
    except Exception as e:
        report(f"{app}: {e}")
        return 1
    try:
        prune_snapshots(api, app)
    except Exception as e:
        print(f"warning: old snapshots not removed: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
