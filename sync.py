"""Shares state between PC fast mode and the GitHub schedule through the GitHub repo.

The PC pushes data/state.json (with a heartbeat) and data/events.jsonl every few minutes.
GitHub's scheduled runs see a fresh heartbeat and skip, so you never get double alerts.
Use a dedicated folder for fast mode: sync resets it to match GitHub before each push.
"""
import json
import logging
import os
import subprocess

log = logging.getLogger(__name__)


ROOT = None


def _git(*args, check=True):
    return subprocess.run(["git", *args], capture_output=True, text=True, check=check, cwd=ROOT).stdout


def _remote_file(rel):
    try:
        return _git("show", f"origin/main:{rel}")
    except subprocess.CalledProcessError:
        return ""


def sync(state_file, events_file, heartbeat):
    """Merge local and GitHub copies, then push. Returns the merged state (or None on failure)."""
    try:
        global ROOT
        ROOT = None
        root = ROOT = _git("rev-parse", "--show-toplevel").strip()
        rel_state = os.path.relpath(os.path.abspath(state_file), root).replace("\\", "/")
        rel_events = os.path.relpath(os.path.abspath(events_file), root).replace("\\", "/")
        local_state = json.loads(open(state_file, encoding="utf-8").read()) if os.path.exists(state_file) else {}
        local_events = open(events_file, encoding="utf-8").read() if os.path.exists(events_file) else ""

        _git("fetch", "--quiet", "origin", "main")
        remote_state = json.loads(_remote_file(rel_state) or "{}")
        remote_events = _remote_file(rel_events)

        seen = list(dict.fromkeys(remote_state.get("seen", []) + local_state.get("seen", [])))[-5000:]
        state = {**remote_state, **local_state, "seen": seen, "pc_heartbeat": heartbeat}
        lines, keys = [], set()
        for line in (remote_events + "\n" + local_events).splitlines():
            try:
                e = json.loads(line)
            except Exception:
                continue
            k = (e.get("id"), e.get("analyzed_at"))
            if k not in keys:
                keys.add(k)
                lines.append(line)
        lines.sort(key=lambda l: json.loads(l).get("analyzed_at", ""))

        _git("reset", "--quiet", "--hard", "origin/main")
        os.makedirs(os.path.dirname(os.path.abspath(state_file)), exist_ok=True)
        open(state_file, "w", encoding="utf-8").write(json.dumps(state, indent=2))
        open(events_file, "w", encoding="utf-8").write("".join(l + "\n" for l in lines))
        _git("add", rel_state, rel_events)
        if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT).returncode != 0:
            _git("commit", "--quiet", "-m", "PC fast mode: update state")
            _git("push", "--quiet", "origin", "HEAD:main")
        log.info("Synced with GitHub (%d seen, %d events).", len(seen), len(lines))
        return state
    except Exception as exc:
        log.warning("Sync with GitHub failed, will retry: %s", exc)
        return None
