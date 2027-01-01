"""Run the bot's add-on check, and its AI review on request, on a local add-on before submitting."""

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

BOT = Path(__file__).resolve().parent
WORK = Path.home() / ".cache" / "kodi-review-preflight"
# kept in step with what kodi-release-tools' submit-addon.sh leaves out of a submission
DEV_EXCLUDES = (".github", ".gitignore", ".gitattributes", ".editorconfig", "docs", "DOCS",
                "typings", "tests", "README.md", "pyrightconfig.json", ".pre-commit-config.yaml",
                ".ruff.toml", "ruff.toml")
AGENT_CONFIG = (".claude", ".mcp.json", ".claude.json", ".gitmodules", ".ripgreprc", "CLAUDE.md",
                "CLAUDE.local.md", "AGENTS.md", ".husky")
NESTED_CONFIG = (".claude", "CLAUDE.md", "CLAUDE.local.md", "AGENTS.md")
ADDON_SCHEMA_DROPS = ("kodi22", "kodi22_reason", "tier", "tier_reason", "breaks", "stands",
                      "withdrawn", "doubts")
ADDON_ASIDE_DROPS = ("open_pr",)
ADDON_FINDING_DROPS = ("old_code",)
FINDING_SEVERITIES = ["Serious", "Moderate"]
ASIDE_SEVERITIES = ["Serious", "Moderate", "Minor"]
REVIEW_TIMEOUT = 3600
MODEL = r"^\s+MODEL: (\S+)$"
EFFORT = r"inputs\.effort \|\| '(\w+)'"


def say(text):
    """Print a progress line to stderr, keeping stdout for the results."""
    print(f">> {text}", file=sys.stderr, flush=True)


def git(*args, cwd=None):
    """Run git and return its output, raising on failure."""
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, check=True)
    return done.stdout.decode(errors="replace").strip()


def addon_facts(repo, ref):
    """Return id, version, name and news from the addon.xml at a ref of the add-on repo."""
    root = ET.fromstring(git("show", f"{ref}:addon.xml", cwd=repo))
    news = root.find(".//news")
    return {"id": root.get("id", ""), "version": root.get("version", ""),
            "name": root.get("name", ""),
            "news": (news.text or "").strip() if news is not None else ""}


def workflow_value(pattern):
    """Return the first group a pattern matches in the review workflow."""
    text = (BOT / ".github" / "workflows" / "review.yml").read_text()
    found = re.search(pattern, text, re.MULTILINE)
    if not found:
        raise SystemExit(f"review.yml no longer matches {pattern}")
    return found[1]


def addon_schema():
    """Return the review schema as an add-on rules review uses it, core-only fields left out."""
    schema = json.loads((BOT / "schema.json").read_text())
    for name in ADDON_SCHEMA_DROPS:
        schema["properties"].pop(name, None)
    schema["required"] = [r for r in schema["required"] if r not in ADDON_SCHEMA_DROPS]
    fields = schema["properties"]
    finding = fields["findings"]["items"]["properties"]
    finding["severity"]["enum"] = FINDING_SEVERITIES
    aside = fields["set_aside"]["items"]["properties"]
    aside["severity"]["enum"] = ASIDE_SEVERITIES
    for part, names in ((finding, ADDON_FINDING_DROPS), (aside, ADDON_ASIDE_DROPS)):
        for name in names:
            part.pop(name, None)
    fields["tip"] = json.loads((BOT / "tip.json").read_text())
    return schema


def kdk_python(kdkcheck):
    """Make or reuse a venv holding the vendored kdk wheel; return its python."""
    subprocess.run(["sha256sum", "-c", "--quiet", "SHA256SUMS"], cwd=BOT / "vendor", check=True)
    wheel = next((BOT / "vendor" / "kdk").glob("*.whl"))
    venv = WORK / f"kdk-{wheel.name.split('-')[1]}"
    if not (venv / "ready").exists():
        say(f"setting up kdk {wheel.name.split('-')[1]}")
        shutil.rmtree(venv, ignore_errors=True)
        subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
        pip = str(venv / "bin" / "pip")
        subprocess.run([pip, "install", "-q", kdkcheck.LXML], check=True)
        subprocess.run([pip, "install", "-q", "--no-index", "--no-deps", str(wheel)], check=True)
        (venv / "ready").touch()
    return venv / "bin" / "python"


def remove(path):
    """Remove a file or folder if it is there."""
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def build_submission(src, upstream, branch, repo, ref, folder, subject):
    """Build the submit tool's add-on commit on top of the branch; return base and head."""
    git("init", "-q", str(src))
    git("remote", "add", "origin", f"https://github.com/{upstream}.git", cwd=src)
    git("sparse-checkout", "set", folder, cwd=src)
    git("fetch", "-q", "--no-tags", "--depth=1", "--filter=blob:none", "origin", branch, cwd=src)
    base = git("rev-parse", "FETCH_HEAD", cwd=src)
    git("checkout", "-q", "--detach", base, cwd=src)
    target = src / folder
    remove(target)
    target.mkdir()
    archive = subprocess.run(["git", "archive", "--format=tar", ref], cwd=repo,
                             capture_output=True, check=True).stdout
    subprocess.run(["tar", "-x", "-C", str(target)], input=archive, check=True)
    for name in DEV_EXCLUDES:
        remove(target / name)
    git("add", "-A", "--", folder, cwd=src)
    git("-c", "user.name=preflight", "-c", "user.email=preflight@localhost",
        "-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-m", subject, cwd=src)
    return base, git("rev-parse", "HEAD", cwd=src)


def seed(scratch, src, head):
    """Seed the check's head clone with a link to the local repo, which GitHub never saw."""
    folder = scratch / "head"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f".git-{head[:12]}").symlink_to(src / ".git")


def indexes(addon, scratch):
    """Fill the scratch index folder, sharing today's downloads between runs."""
    day = WORK / f"index-{datetime.date.today()}"
    for old in WORK.glob("index-*"):
        if old != day:
            shutil.rmtree(old, ignore_errors=True)
    day.mkdir(parents=True, exist_ok=True)
    target = scratch / "index"
    target.mkdir(parents=True, exist_ok=True)
    for kept in day.glob("*.xml.gz"):
        os.link(kept, target / kept.name)
    addon.fetch_indexes(target)
    for got in target.glob("*.xml.gz"):
        if not (day / got.name).exists():
            os.link(got, day / got.name)


def run_check(addon, ws, src, base, head, pull):
    """Run the add-on check on the local head as the pull request the submit tool would open."""
    scratch = ws / "check"
    seed(scratch, src, head)
    indexes(addon, scratch)
    addon.check_sandbox(scratch / "probe")
    files = [{"filename": name} for name in git("diff", "--name-only", base, head, cwd=src).split()]
    commits = [{"sha": head, "commit": {"message": pull["commit"]}, "parents": [{"sha": base}]}]
    facts = addon.check_pull(scratch, pull, base, files, commits)
    facts["rules"] = addon.addon_rules(scratch)
    facts["checked"] = pull["checked"]
    (ws / "check.md").write_text(addon.report_text(facts))
    return facts


def strip_agent_config(src):
    """Strip agent config from the submission's files, as the review job does."""
    for name in AGENT_CONFIG:
        remove(src / name)
    for path in sorted(src.rglob("*"), reverse=True):
        if path.name in NESTED_CONFIG and ".git" not in path.relative_to(src).parts:
            remove(path)


def prepare_review(addon, ws, src, base, head, pull):
    """Prepare the review inputs as the review job does; return the prompt."""
    scratch = ws / "prep" / "addon"
    seed(scratch, src, head)
    indexes(addon, scratch)
    os.environ.update({"RUNNER_TEMP": str(ws / "prep"), "HEAD_SHA": head, "BASE_SHA": base,
                       "BASE_REF": pull["base"]["ref"], "ADDON_FOLDER": pull["folder"],
                       "MODE": "review"})
    strip_agent_config(src)
    run = src / ".kodi-review-run"
    run.mkdir()
    (run / "pr.json").write_text(json.dumps(
        {"number": 0, "title": pull["title"], "body": pull["body"], "commits": [pull["commit"]],
         "last_commit": str(datetime.date.today()), "author": pull["user"]["login"],
         "target": pull["base"]["ref"], "state": "open", "draft": False}, indent=1) + "\n")
    (run / "raw.diff").write_text(git("diff", base, head, "--", pull["folder"], cwd=src) + "\n")
    # the prep writes into the run folder of the working directory
    previous = Path.cwd()
    os.chdir(src)
    try:
        addon.cmd_prep()
    finally:
        os.chdir(previous)
    for path in run.iterdir():
        if path.is_file() and not path.stat().st_size and path.name != "new.diff":
            path.unlink()
    files = " ".join(sorted(p.name + "/" * p.is_dir() for p in run.iterdir()))
    preload = subprocess.run([sys.executable, str(BOT / "review.py"), "preload"], cwd=src,
                             capture_output=True, text=True, check=True).stdout
    return (f"{preload}\nReview the pull request in {os.environ['UPSTREAM']}.\n"
            "Follow the instructions in your system prompt. The prepared files in\n"
            f".kodi-review-run are: {files}. Return the result in the\n"
            "required structured format.")


def write_instructions(src, ws):
    """Write the instructions and facts the review job would read; return their file."""
    text = subprocess.run([sys.executable, str(BOT / "review.py"), "instructions", "review"],
                          cwd=src, capture_output=True, text=True, check=True).stdout
    facts = (src / ".kodi-review-run" / "knowledge.md").read_text()
    path = ws / "instructions.md"
    path.write_text(f"{text}\n<facts>\n{facts}\n</facts>\n")
    return path


def review_command(effort, instructions):
    """Return the claude command the review job runs, with no user settings, memory or hooks."""
    settings = {"autoMemoryEnabled": False,
                "permissions": {"blockReadsOutsideWorkingDirectories": True}}
    return ["claude", "-p", "--setting-sources", "", "--settings", json.dumps(settings),
            "--no-session-persistence", "--output-format", "json",
            "--model", workflow_value(MODEL), "--effort", effort,
            "--append-system-prompt-file", str(instructions),
            "--permission-mode", "dontAsk", "--exclude-dynamic-system-prompt-sections",
            "--tools", "Read,Grep,Glob",
            "--allowedTools", "Read(./**)", "Grep(./**)", "Glob(./**)",
            "--disallowedTools", "Bash,Edit,Write,MultiEdit,NotebookEdit,WebFetch,WebSearch",
            "--disallowedTools", "Read(//proc/**)", "Read(//sys/**)", "Read(~/.claude/**)",
            "--disallowedTools", "Read(./.git/**)",
            "--json-schema", json.dumps(addon_schema(), separators=(",", ":"))]


def run_review(addon, ws, src, base, head, pull, effort):
    """Run the AI review on inputs it prepares and print its summary comment."""
    prompt = prepare_review(addon, ws, src, base, head, pull)
    env = {k: v for k, v in os.environ.items() if k not in ("GH_TOKEN", "GITHUB_TOKEN")}
    env |= {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", "CLAUDE_CODE_PROMPT_CACHE_TTL": "5m"}
    say(f"reviewing at {effort} effort; this takes a while")
    done = subprocess.run(review_command(effort, write_instructions(src, ws)), input=prompt,
                          capture_output=True, text=True, cwd=src, env=env, timeout=REVIEW_TIMEOUT)
    (ws / "claude.json").write_text(done.stdout)
    try:
        result = json.loads(done.stdout).get("structured_output")
    except json.JSONDecodeError:
        result = None
    if not isinstance(result, dict):
        raise SystemExit(f"The review returned no result: {done.stderr.strip()[-2000:]}")
    run = src / ".kodi-review-run"
    (run / "result.json").write_text(json.dumps(result, indent=1) + "\n")
    (run / "status.json").write_text(json.dumps({"head": pull["ref"]}) + "\n")
    summary = subprocess.run(
        [sys.executable, str(BOT / "review.py"), "render", ".kodi-review-run/status.json",
         ".kodi-review-run/result.json"], cwd=src, capture_output=True, text=True, check=True,
        env=os.environ | {"MODEL": workflow_value(MODEL), "EFFORT": effort}).stdout
    (ws / "review.md").write_text(summary)
    print(summary)


def main():
    """Check an add-on as the bot would check its submission, then review it when asked."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path, help="the add-on's git repo")
    parser.add_argument("branch", help="the Kodi repo branch it goes to, such as piers")
    parser.add_argument("--ref", default="HEAD", help="the commit or tag to check (HEAD)")
    parser.add_argument("--review", action="store_true", help="run the AI review as well")
    parser.add_argument("--effort", default=workflow_value(EFFORT),
                        help="the review's effort, by default the review job's")
    args = parser.parse_args()
    repo = args.repo.resolve()
    facts = addon_facts(repo, args.ref)
    folder, version = facts["id"], facts["version"]
    upstream = "xbmc/repo-plugins" if folder.startswith("plugin.") else "xbmc/repo-scripts"
    token = os.environ.get("GH_TOKEN") or subprocess.run(
        ["gh", "auth", "token"], capture_output=True, text=True, check=True).stdout.strip()
    # the bot's modules read the target repo from the environment when imported
    os.environ.update({"GH_TOKEN": token, "REVIEW_REPO": upstream, "UPSTREAM": upstream})
    import addon
    import kdkcheck
    import review
    os.environ["KDK_PYTHON"] = str(kdk_python(kdkcheck))
    ws = WORK / f"{folder}-{version}"
    shutil.rmtree(ws, ignore_errors=True)
    ws.mkdir(parents=True)
    say(f"building {folder} {version} at {args.ref} on {upstream} {args.branch}")
    subject = f"[{folder}] {version}"
    base, head = build_submission(ws / "repo", upstream, args.branch, repo, args.ref, folder,
                                  subject)
    pull = {"number": 0, "title": f"[{folder}] v{version}", "commit": subject,
            "body": f"{facts['name']} {version}.\n\n{facts['news']}", "folder": folder,
            "user": {"login": review.request("GET", "/user")["login"]},
            "head": {"sha": head}, "base": {"ref": args.branch},
            "checked": f"{folder} at `{args.ref}`", "ref": args.ref}
    say("running the add-on check")
    try:
        checked = run_check(addon, ws, ws / "repo", base, head, pull)
    except addon.SkinError as err:
        raise SystemExit(f"The add-on check did not run: {err}") from err
    print(review.unlinked(addon.addon_text(checked)) + "\n")
    if args.review:
        run_review(addon, ws, ws / "repo", base, head, pull, args.effort)
    say(f"files in {ws}")


if __name__ == "__main__":
    main()
