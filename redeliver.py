"""Redeliver: replay the App's missed webhook deliveries and rerun runs that failed in setup."""

import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

API = "https://api.github.com"
WINDOW = timedelta(hours=2)
# each below its 10, 10, 20 or 40 minute gap, runs don't start exactly 10 minutes apart
WAITS = tuple(timedelta(minutes=wait) for wait in (0, 5, 15, 35))
NEXT_PAGE = re.compile(r'<([^>]+)>;\s*rel="next"')
RERUN_WAIT = timedelta(minutes=10)
SETUP_STEP = re.compile(
    r"Set up job$|(Check out|Find the commits|Get|Install|Look up|Prepare|Wait for) ")
MODEL_STEPS = {"Review", "Check the fixes", "Find the cause in the logs", "Explain the failure",
               "Pick the labels"}


def part(data):
    """Encode bytes as a JWT part: base64url without padding."""
    return base64.urlsafe_b64encode(data).rstrip(b"=")


def app_jwt(client_id, key, now):
    """Sign a GitHub App JWT that lasts nine minutes, with openssl."""
    claims = json.dumps({"iat": now - 60, "exp": now + 540, "iss": client_id}).encode()
    signed = part(b'{"alg":"RS256","typ":"JWT"}') + b"." + part(claims)
    with tempfile.NamedTemporaryFile("w") as pem:
        pem.write(key)
        pem.flush()
        signature = subprocess.run(["openssl", "dgst", "-sha256", "-sign", pem.name],
                                   input=signed, capture_output=True, check=True).stdout
    return (signed + b"." + part(signature)).decode()


def call(method, url, token):
    """Call the GitHub API; return the decoded JSON and the next page's URL or None."""
    req = urllib.request.Request(
        url if url.startswith("http") else API + url, method=method,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "kodi-review"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = resp.read()
        link = NEXT_PAGE.search(resp.headers.get("Link") or "")
    return (json.loads(data) if data else None), (link[1] if link else None)


def delivered(item):
    """Return the time GitHub made a delivery attempt."""
    return datetime.fromisoformat(item["delivered_at"].replace("Z", "+00:00"))


def recent(token, since):
    """Return the App's delivery attempts made since a time, newest first."""
    found, url = [], "/app/hook/deliveries?per_page=100"
    while url:
        page, url = call("GET", url, token)
        found += page or []
        if not page or delivered(page[-1]) < since:
            break
    return [item for item in found if delivered(item) >= since]


def undelivered(attempts, now):
    """Return the newest attempt of each event first sent in the list, none 2xx, due a replay."""
    events = {}
    for item in attempts:
        events.setdefault(item["guid"], []).append(item)
    owed = []
    for tries in events.values():
        if (any(200 <= (t.get("status_code") or 0) < 300 for t in tries)
                or all(t.get("redelivery") for t in tries) or len(tries) > len(WAITS)):
            continue
        newest = max(tries, key=delivered)
        if now - delivered(newest) >= WAITS[len(tries) - 1]:
            owed.append(newest)
    return owed


def failed_once(runs, now):
    """Return first tries that failed a wait ago, unless a later run has the same title."""
    ended = f"{now - RERUN_WAIT:%Y-%m-%dT%H:%M:%SZ}"
    latest = {run["display_title"]: run for run in sorted(runs, key=lambda run: run["created_at"])}
    return [run for run in latest.values() if run["conclusion"] == "failure"
            and run["run_attempt"] == 1 and run["updated_at"] <= ended]


def used_model(job):
    """Whether a job got as far as its model step."""
    return any(step["name"] in MODEL_STEPS and step["conclusion"] in ("success", "failure")
               for step in job["steps"])


def failed_in_setup(jobs):
    """Whether every failed job stopped in its setup, with no model work or post to repeat."""
    failed = [job for job in jobs if job["conclusion"] == "failure"]
    if not failed:
        return False
    for job in failed:
        broke = next((step["name"] for step in job["steps"] if step["conclusion"] == "failure"), "")
        if not SETUP_STEP.match(broke) or used_model(job):
            return False
    # a rerun repeats the jobs that follow a failed one, finished ones included
    ended = min(job["completed_at"] for job in failed)
    return not any(job["conclusion"] == "success" and job["started_at"] >= ended
                   and (used_model(job) or job["name"].endswith("post")) for job in jobs)


def rerun(now):
    """Rerun the failed jobs of recent runs that failed in setup, or list the runs on a dry run."""
    token, actions = os.environ["GH_TOKEN"], f"/repos/{os.environ['GITHUB_REPOSITORY']}/actions"
    since = f"{now - WINDOW:%Y-%m-%dT%H:%M:%SZ}"
    listed, _ = call("GET", f"{actions}/workflows/review.yml/runs?branch=main&per_page=100"
                     f"&created=%3E%3D{since}", token)
    runs = (listed or {}).get("workflow_runs", [])
    failed = failed_once(runs, now)
    print(f"{len(runs)} runs since {since}, {len(failed)} failed once")
    for run in failed:
        listed, _ = call("GET", f"{actions}/runs/{run['id']}/jobs?per_page=100", token)
        what = f"{run['display_title']}: {run['html_url']}"
        if not failed_in_setup((listed or {}).get("jobs", [])):
            print(f"left alone {what}")
        elif os.environ.get("DRY_RUN") == "true":
            print(f"would rerun {what}")
        else:
            call("POST", f"{actions}/runs/{run['id']}/rerun-failed-jobs", token)
            print(f"rerun {what}")


def replay(now):
    """Replay recent events owed a retry, or list them on a dry run; exit 1 if a replay fails."""
    token = app_jwt(os.environ["APP_CLIENT_ID"], os.environ["APP_KEY"], int(now.timestamp()))
    since = now - WINDOW
    attempts = recent(token, since)
    owed = undelivered(attempts, now)
    print(f"{len(attempts)} delivery attempts since {since:%H:%M} UTC, {len(owed)} to replay")
    errors = 0
    for item in owed:
        tries = sum(1 for a in attempts if a["guid"] == item["guid"])
        what = (f"{item['guid']} {item['event']}.{item.get('action') or '-'} after {tries} "
                f"tries, last {item.get('status_code')} {item.get('status')}")
        if os.environ.get("DRY_RUN") == "true":
            print(f"would replay {what}")
            continue
        try:
            call("POST", f"/app/hook/deliveries/{item['id']}/attempts", token)
            print(f"replayed {what}")
        except urllib.error.URLError as err:
            print(f"could not replay {what}: {err}")
            errors += 1
    if errors:
        sys.exit(f"{errors} replays could not start")


if __name__ == "__main__":
    {"deliveries": replay, "runs": rerun}[sys.argv[1]](datetime.now(timezone.utc))
