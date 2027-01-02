"""Two-way sync between ESPHome's /config git repository and GitHub.

The ESPHome dashboard commits every YAML edit to the repository in /config.
This loop pushes those commits, and merges what was merged on GitHub back
into /config. It never flashes a device, never commits loose files, and never
force-pushes. When both sides changed the same lines it leaves /config as it
is and reports a conflict (docs/apps/esphome.md, "Sync with GitHub").

/config can be written by firmware builds, so nothing in its .git/config
decides where this pushes or which hooks run: the URL, the ssh command and the
hooks path all come from here.
"""

import http.server
import os
import subprocess
import sys
import threading
import time

REPO_DIR = os.environ.get("SYNC_DIR", "/config")
REMOTE = os.environ["SYNC_REMOTE"]
BRANCH = os.environ.get("SYNC_BRANCH", "main")
PERIOD = int(os.environ.get("SYNC_PERIOD_SECONDS", "60"))
TRACKING = f"refs/remotes/github/{BRANCH}"

GIT = [
    "git",
    "--no-optional-locks",
    "-c", f"safe.directory={REPO_DIR}",
    "-c", "core.hooksPath=/dev/null",
    "-c", "core.fsmonitor=false",
    "-c", "core.fileMode=false",
    "-c", "commit.gpgsign=false",
    "-c", "gc.autoDetach=false",
    "-c", "maintenance.autoDetach=false",
    "-c", "user.name=ESPHome git sync",
    "-c", "user.email=esphome-git-sync@localhost",
    "-C", REPO_DIR,
]


class SyncError(Exception):
    """The sync could not finish; the next run tries again."""


class Conflict(SyncError):
    """Both sides changed the same lines; a person has to decide."""


def git(*args, ok=(0,)):
    """Run git, and raise SyncError unless it exits with a code in ok."""
    try:
        result = subprocess.run(
            [*GIT, *args], capture_output=True, text=True, timeout=120, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SyncError(f"git {args[0]}: {type(exc).__name__}") from exc
    if result.returncode not in ok:
        # stderr only: stdout can hold device config.
        raise SyncError(f"git {args[0]} exited {result.returncode}: {result.stderr.strip()}")
    return result


def rev(ref):
    return git("rev-parse", "--verify", f"{ref}^{{commit}}").stdout.strip()


def is_ancestor(old, new):
    return git("merge-base", "--is-ancestor", old, new, ok=(0, 1)).returncode == 0


def sync_once():
    """Bring both sides level. Return a line to log, or None if nothing moved."""
    head_ref = git("symbolic-ref", "--short", "HEAD").stdout.strip()
    if head_ref != BRANCH:
        raise SyncError(f"/config is on branch {head_ref}, not {BRANCH}")
    git_dir = git("rev-parse", "--absolute-git-dir").stdout.strip()
    if os.path.exists(os.path.join(git_dir, "MERGE_HEAD")):
        raise Conflict("a merge someone started in /config is not finished")

    git("fetch", "--no-tags", REMOTE, f"+refs/heads/{BRANCH}:{TRACKING}")
    local, remote = rev("HEAD"), rev(TRACKING)
    if local == remote:
        return None

    if not is_ancestor(remote, local):
        if not is_ancestor(local, remote):
            # Try the merge in the object store first, so that a conflict
            # never writes markers into a file the dashboard is showing.
            trial = git("merge-tree", "--write-tree", "--name-only", "--no-messages",
                        local, remote, ok=(0, 1))
            if trial.returncode == 1:
                files = ", ".join(trial.stdout.splitlines()[1:])
                raise Conflict(f"changed here and on GitHub: {files}")
        try:
            # git refuses, and changes nothing, if this would overwrite an
            # edit that the dashboard has not committed yet.
            git("merge", "--no-edit", "--no-verify", "--no-autostash", remote)
        except SyncError:
            git("merge", "--abort", ok=(0, 128))
            raise
        merged = rev("HEAD")
        if merged == remote:
            return f"updated /config to {remote[:9]}"
        local = merged

    git("push", REMOTE, f"{local}:refs/heads/{BRANCH}")
    return f"pushed {local[:9]}"


def uncommitted():
    return len(git("status", "--porcelain", "--untracked-files=normal").stdout.splitlines())


STATE = {"success": 0, "conflict": 0, "last_success": time.time(), "uncommitted": 0}

METRICS = (
    ("success", "esphome_git_sync_success", "1 if the last sync finished"),
    ("conflict", "esphome_git_sync_conflict", "1 if a person has to resolve a conflict"),
    ("last_success", "esphome_git_sync_last_success_timestamp_seconds",
     "Time of the last finished sync, or of the start if there was none"),
    ("uncommitted", "esphome_git_sync_uncommitted_files",
     "Files in /config that the dashboard has not committed"),
)


class MetricsHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/metrics":
            self.send_error(404)
            return
        body = "".join(
            f"# HELP {name} {text}\n# TYPE {name} gauge\n{name} {STATE[key]}\n"
            for key, name, text in METRICS
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def run_once():
    try:
        line = sync_once()
        STATE.update(success=1, conflict=0, last_success=time.time())
        if line:
            print(line, flush=True)
    except SyncError as exc:
        kind = "conflict" if isinstance(exc, Conflict) else "failed"
        STATE.update(success=0, conflict=int(isinstance(exc, Conflict)))
        print(f"{kind}: {exc}", file=sys.stderr, flush=True)
    try:
        STATE["uncommitted"] = uncommitted()
    except SyncError as exc:
        print(f"failed: {exc}", file=sys.stderr, flush=True)


def main():
    address = (os.environ.get("METRICS_HOST", "127.0.0.1"), int(os.environ.get("METRICS_PORT", "9102")))
    server = http.server.ThreadingHTTPServer(address, MetricsHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    while True:
        run_once()
        time.sleep(PERIOD)


if __name__ == "__main__":
    main()
