"""Offline tests for replaying missed webhook deliveries and rerunning runs that failed in setup."""

import base64
import json
import re
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import redeliver

NOW = datetime(2026, 11, 16, 18, 0, tzinfo=timezone.utc)


def attempt(guid, minutes_ago, code, redelivery=False, number=0):
    """Return a delivery attempt as the App's delivery list gives it."""
    at = (NOW - timedelta(minutes=minutes_ago)).isoformat().replace("+00:00", "Z")
    return {"id": number or minutes_ago, "guid": guid, "delivered_at": at, "status_code": code,
            "status": "OK" if code == 202 else "failed", "redelivery": redelivery,
            "event": "pull_request", "action": "opened"}


class UndeliveredTests(unittest.TestCase):
    """Events a run replays and those it leaves alone."""

    def ids(self, *attempts):
        """Return the attempt ids undelivered picks, sorted."""
        return sorted(a["id"] for a in redeliver.undelivered(list(attempts), NOW))

    def test_a_failed_event_is_replayed_from_its_newest_attempt(self):
        """An event whose attempts all failed is replayed once, from its newest attempt."""
        self.assertEqual(self.ids(attempt("a", 30, 0)), [30])
        self.assertEqual(self.ids(attempt("a", 20, 502, redelivery=True), attempt("a", 30, 0)),
                         [20])

    def test_a_delivered_event_is_left_alone(self):
        """An event with any 2xx attempt is not replayed."""
        self.assertEqual(self.ids(attempt("a", 30, 202)), [])
        self.assertEqual(self.ids(attempt("a", 20, 202, redelivery=True), attempt("a", 30, 0)),
                         [])

    def test_replays_spread_out_and_stop(self):
        """Replays spread out to 10, 20, 40 and 80 minutes after the first try, then stop."""
        sent, replayed = [0], []
        for minute in range(10, 120, 10):
            tries = [attempt("a", minute - at, 0, redelivery=at > 0) for at in sent]
            if self.ids(*tries):
                sent.append(minute)
                replayed.append(minute)
        self.assertEqual(replayed, [10, 20, 40, 80])

    def test_an_event_first_sent_before_the_window_is_left_alone(self):
        """Replays alone in the list mean the event was first sent before the window."""
        self.assertEqual(self.ids(attempt("a", 20, 0, redelivery=True)), [])

    def test_events_are_judged_apart(self):
        """Each event is judged by its own attempts."""
        self.assertEqual(self.ids(attempt("a", 30, 0), attempt("b", 40, 202),
                                  attempt("c", 50, 401)), [30, 50])


class RecentTests(unittest.TestCase):
    """Reading the delivery list back to the window's start."""

    def test_pages_are_read_until_one_reaches_past_the_window(self):
        """Paging stops at the first page ending before the window and drops older attempts."""
        pages = {"/app/hook/deliveries?per_page=100": ([attempt("a", 10, 202),
                                                        attempt("b", 20, 0)], "page2"),
                 "page2": ([attempt("c", 100, 0), attempt("d", 200, 0)], "page3")}
        with mock.patch.object(redeliver, "call", side_effect=lambda *args: pages[args[1]]):
            found = redeliver.recent("token", NOW - timedelta(hours=2))
        self.assertEqual([a["guid"] for a in found], ["a", "b", "c"])


def review_run(number, minutes_ago, title="xbmc/xbmc#8 review", **fields):
    """Return a failed first try as the workflow's run list gives it, ended when it started."""
    at = f"{NOW - timedelta(minutes=minutes_ago):%Y-%m-%dT%H:%M:%SZ}"
    return {"id": number, "display_title": title, "conclusion": "failure", "run_attempt": 1,
            "created_at": at, "updated_at": at, "html_url": f"runs/{number}", **fields}


def job(*steps, conclusion="failure", name="review", minute=0):
    """Return a job as a run's job list gives it, lasting one minute."""
    return {"name": name, "conclusion": conclusion, "started_at": f"2026-11-16T17:{minute:02}:00Z",
            "completed_at": f"2026-11-16T17:{minute + 1:02}:00Z",
            "steps": [{"name": step, "conclusion": end} for step, end in steps]}


class FailedRunTests(unittest.TestCase):
    """Runs that are started again and those left alone."""

    def picked(self, *runs):
        """Return the ids of the runs picked for a rerun."""
        return [run["id"] for run in redeliver.failed_once(list(runs), NOW)]

    def test_a_first_failure_is_picked_after_the_wait(self):
        """A failed first try is picked ten minutes on, a second try or a success never."""
        self.assertEqual(self.picked(review_run(1, 10)), [1])
        self.assertEqual(self.picked(review_run(1, 9)), [])
        self.assertEqual(self.picked(review_run(1, 30, run_attempt=2)), [])
        self.assertEqual(self.picked(review_run(1, 30, conclusion="success")), [])

    def test_a_later_run_of_the_pull_request_takes_over(self):
        """A failure is left alone once the same pull request and mode ran again."""
        failed, later = review_run(1, 30), review_run(2, 5, conclusion=None)
        self.assertEqual(self.picked(later, failed), [])
        self.assertEqual(self.picked(dict(later, display_title="xbmc/xbmc#8 format"), failed), [1])

    def test_only_failures_in_setup_are_safe(self):
        """A failure outside setup or after the model started is left alone, with any beside it."""
        setup = job(("Set up job", "failure"), ("Review", "skipped"))
        unread = job(("Find the commits to review", "failure"), ("Review", "skipped"))
        waited = job(("Wait for the trigger check", "failure"))
        model = job(("Get the parts' results", "success"), ("Review", "failure"))
        kept = job(("Review", "success"),
                   ("Get the review job's files for the post job", "failure"))
        posted = job(("Get an App token", "success"), ("Post the review or the answer", "failure"))
        asked = job(("Check that this run was asked for", "failure"))
        fine = job(("Review", "success"), conclusion="success")
        for jobs, safe in (([setup], True), ([unread, fine], True), ([model], False),
                           ([kept], False), ([posted], False), ([asked, waited], False),
                           ([fine], False), ([job()], False)):
            self.assertIs(redeliver.failed_in_setup(jobs), safe, jobs)

    def test_work_done_after_a_failure_is_not_repeated(self):
        """A review or post run after a failed job rules a rerun out, one before it doesn't."""
        def ran(name, step, minute):
            return job((step, "success"), conclusion="success", name=name, minute=minute)
        team = job(("Look up who can write to the repository", "failure"), name="team")
        record = job(("Check out the review bot", "failure"), name="record", minute=8)
        whole = job(("Check out the pull request code", "failure"), name="whole / run", minute=8)
        for jobs, safe in (([team, ran("review", "Review", 2)], False),
                           ([team, ran("post", "Get an App token", 4)], False),
                           ([team, ran("unmark", "Remove the under review mark", 4)], True),
                           ([ran("post", "Get an App token", 4), record], True),
                           ([ran("part (1) / run", "Review", 2), whole], True)):
            self.assertIs(redeliver.failed_in_setup(jobs), safe, [j["name"] for j in jobs])

    def test_the_workflows_keep_setup_before_posts(self):
        """In the workflows each model step is known and no setup step follows a post."""
        found = set()
        for name in ("review.yml", "review-part.yml"):
            text = Path(__file__).parent.joinpath(".github", "workflows", name).read_text()
            for body in re.split(r"^  [a-z-]+:\n", text.split("\njobs:\n")[1], flags=re.M):
                steps = re.findall(r"^      - name: (.+)\n((?:(?!      - ).*\n)*)", body, re.M)
                found |= {step for step, rest in steps if "claude-code-action@" in rest}
                names = [step for step, _ in steps]
                posts = [i for i, step in enumerate(names) if step.startswith("Post ")]
                late = names[posts[0]:] if posts else []
                self.assertFalse([step for step in late if redeliver.SETUP_STEP.match(step)])
        self.assertEqual(found, redeliver.MODEL_STEPS)

    def rerun(self, dry_run):
        """Return the POSTs a run makes with one failure in setup and one of the model."""
        jobs = {"1": [job(("Set up job", "failure"))], "2": [job(("Review", "failure"))]}
        runs = [review_run(1, 20), review_run(2, 20, "xbmc/xbmc#9 review")]
        sent = []

        def call(method, url, _token):
            if method == "POST":
                sent.append(url)
                return None, None
            if "/jobs" in url:
                return {"jobs": jobs[url.split("/")[-2]]}, None
            self.assertIn("created=%3E%3D2026-11-16T16:00:00Z", url)
            return {"workflow_runs": runs}, None

        env = {"GH_TOKEN": "token", "GITHUB_REPOSITORY": "o/r", "DRY_RUN": dry_run}
        with (mock.patch.object(redeliver, "call", side_effect=call),
              mock.patch.dict("os.environ", env), mock.patch("builtins.print")):
            redeliver.rerun(NOW)
        return sent

    def test_failed_jobs_alone_are_rerun(self):
        """Only the run that failed in setup has its failed jobs rerun, none on a dry run."""
        self.assertEqual(self.rerun("false"), ["/repos/o/r/actions/runs/1/rerun-failed-jobs"])
        self.assertEqual(self.rerun("true"), [])


class JwtTests(unittest.TestCase):
    """The App JWT that openssl signs."""

    def test_the_jwt_carries_the_claims_and_a_valid_signature(self):
        """The claims name the App and the signature checks out against the key."""
        with tempfile.TemporaryDirectory() as folder:
            key, public = Path(folder, "key.pem"), Path(folder, "public.pem")
            subprocess.run(["openssl", "genrsa", "-out", str(key), "2048"], check=True,
                           capture_output=True)
            subprocess.run(["openssl", "rsa", "-in", str(key), "-pubout", "-out", str(public)],
                           check=True, capture_output=True)
            token = redeliver.app_jwt("Iv23test", key.read_text(), 1_000_000)
            head, claims, signature = token.split(".")

            def decoded(text):
                return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))

            self.assertEqual(json.loads(decoded(head)), {"alg": "RS256", "typ": "JWT"})
            self.assertEqual(json.loads(decoded(claims)),
                             {"iat": 999_940, "exp": 1_000_540, "iss": "Iv23test"})
            Path(folder, "signature").write_bytes(decoded(signature))
            check = subprocess.run(["openssl", "dgst", "-sha256", "-verify", str(public),
                                    "-signature", str(Path(folder, "signature"))],
                                   input=f"{head}.{claims}".encode(), capture_output=True)
            self.assertEqual(check.returncode, 0, check.stdout + check.stderr)


if __name__ == "__main__":
    unittest.main()
