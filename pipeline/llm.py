"""Calls to the language model through its command line program, on the usage of a subscription.

Nothing is paid: API credentials are taken out of the environment of every call, the sign-in must be
a subscription, and a run stops at its limit or if paid extra usage starts. Everything is logged, so
the same command started again goes on from where it stopped.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import shutil
import subprocess
import tempfile
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pipeline.common import ANNOTATION, SEED, read_jsonl, write_json

MODEL = "claude-sonnet-5-5"
EFFORTS = ["low", "medium", "high"]
RUNS = ANNOTATION / "llm_runs"
ATTEMPTS = 2  # an exercise without a valid answer is sent once more
WORKERS = 3
TIMEOUT = 900
MANY = (
    "\n\n# Form of the request\n\nEach request holds several exercises, unrelated to each other. Judge every one "
    "on its own, as if it were alone, and return exactly one entry for each, with its id."
)

Parse = Callable[[str, dict[str, Any]], str | None]
Call = Callable[[str, str, dict[str, Any], str], dict[str, Any]]


class Stopped(SystemExit):
    """The plan has no usage left, or something is wrong that a second try does not mend."""


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def request(system: str, user: str, schema: dict[str, Any], effort: str) -> dict[str, Any]:
    return {"system": system, "user": user, "schema": schema, "effort": effort}


def _environment() -> dict[str, str]:
    paid = ("ANTHROPIC_", "CLAUDE_CODE_USE_", "AWS_", "GOOGLE_")
    return {k: v for k, v in os.environ.items() if not k.upper().startswith(paid)}


def _program() -> str:
    found = shutil.which("claude")
    if not found:
        raise Stopped("the command `claude` was not found")
    # On Windows `claude` is a .cmd file, which would break the quotes of the JSON schema.
    exe = Path(found).parent / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
    return str(exe) if exe.exists() else found


def connect() -> Call:
    """The function that makes one call, after checking that the sign-in is a subscription."""
    program = _program()
    done = subprocess.run([program, "auth", "status"], capture_output=True, text=True, encoding="utf-8", env=_environment())
    try:
        status = json.loads(done.stdout)
    except json.JSONDecodeError:
        status = {}
    if not status.get("loggedIn") or status.get("authMethod") != "claude.ai":
        raise Stopped("the command `claude` is not signed in with a subscription: run it, then /login")

    def call(system: str, user: str, schema: dict[str, Any], effort: str) -> dict[str, Any]:
        with tempfile.TemporaryDirectory() as folder:  # empty, so that no project file reaches the prompt
            prompt = Path(folder) / "system.md"
            prompt.write_text(system, encoding="utf-8")
            command = [program, "-p", "--model", MODEL, "--effort", effort, "--restricted", "--tools", "", "--strict-mcp-config"]
            command += ["--no-session-persistence", "--system-prompt-file", str(prompt), "--json-schema", json.dumps(schema)]
            command += ["--output-format", "stream-json", "--verbose"]
            try:
                out = subprocess.run(
                    command, input=user, capture_output=True, text=True, encoding="utf-8", cwd=folder, env=_environment(), timeout=TIMEOUT
                )
            except subprocess.TimeoutExpired:
                return {"error": "timeout"}
        return read_events(out.stdout, out.stderr)

    return call


def read_events(stdout: str, stderr: str = "") -> dict[str, Any]:
    """What one call returned: {output, usage, list_price, limit}, or {error, limit}."""
    result, limit = None, {}
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "rate_limit_event":
            limit = event["rate_limit_info"]
        elif event.get("type") == "result":
            result = event
    if result is None:
        return {"error": (stderr.strip() or "no result")[-300:], "limit": limit}
    if result.get("is_error"):
        return {"error": str(result.get("result") or result.get("subtype"))[:300], "status": result.get("api_error_status"), "limit": limit}
    output = result.get("structured_output")
    if output is None:
        try:
            output = json.loads(result.get("result") or "")
        except json.JSONDecodeError:
            output = None
    return {"output": output, "usage": result.get("usage", {}), "list_price": result.get("total_cost_usd", 0.0), "limit": limit}


def _until(limit: dict[str, Any]) -> str:
    return f" It resets at {datetime.fromtimestamp(limit['resetsAt']):%d %b %H:%M}." if limit.get("resetsAt") else ""


def _send(call: Call, system: str, user: str, schema: dict[str, Any], effort: str, wait: float) -> dict[str, Any]:
    """One call, again after a pause when the service fails. The limits of the plan stop the run."""
    for pause in (wait, 4 * wait, None):
        answer = call(system, user, schema, effort)
        limit = answer.get("limit") or {}
        if limit.get("isUsingOverage"):
            raise Stopped("stopped: the plan has started to use paid extra usage.")
        if "error" not in answer:
            return answer
        if limit.get("status") == "rejected" or answer.get("status") == 429 or "limit" in answer["error"].lower():
            raise Stopped(f"stopped: the plan has no usage left for now.{_until(limit)} Start the same command again then; nothing is lost.")
        if pause is not None:
            time.sleep(pause)
    raise Stopped(f"stopped: {answer['error']}. Start the same command again; nothing is lost.")


def _groups(todo: list[str], requests: dict[str, dict[str, Any]], per_call: int) -> list[list[str]]:
    """Exercises that share the prompt and the schema, at most per_call together, in random order."""
    same: dict[str, list[str]] = {}
    for i in todo:
        r = requests[i]
        same.setdefault(json.dumps([r["system"], r["schema"], r["effort"]], sort_keys=True), []).append(i)
    out = []
    for ids in same.values():
        random.Random(SEED).shuffle(ids)
        out += [ids[k : k + per_call] for k in range(0, len(ids), per_call)]
    return out


def _compose(ids: list[str], requests: dict[str, dict[str, Any]], per_call: int) -> tuple[str, str, dict[str, Any]]:
    first = requests[ids[0]]
    if per_call == 1:
        return first["system"], first["user"], first["schema"]
    entry = {**first["schema"], "properties": {"id": {"type": "string", "enum": ids}, **first["schema"]["properties"]}}
    entry["required"] = ["id", *first["schema"]["required"]]
    schema = {"type": "object", "properties": {"answers": {"type": "array", "items": entry}}, "required": ["answers"], "additionalProperties": False}
    user = "\n\n".join(f'<exercise id="{i}">\n{requests[i]["user"]}\n</exercise>' for i in ids)
    return first["system"] + MANY, user, schema


def _read(ids: list[str], output: Any, check: Parse, per_call: int) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    """(valid answers, reason for each exercise without one)."""
    if not isinstance(output, dict):
        return {}, dict.fromkeys(ids, "invalid JSON")
    if per_call == 1:
        found = {ids[0]: [output]}
    else:
        found = {}
        for entry in output.get("answers") or []:
            if isinstance(entry, dict):
                found.setdefault(entry.get("id"), []).append({k: v for k, v in entry.items() if k != "id"})
    good, bad = {}, {}
    for i in ids:
        values = found.get(i, [])
        reason = "no answer" if not values else "several answers" if len(values) > 1 else check(i, values[0])
        if reason:
            bad[i] = reason
        else:
            good[i] = values[0]
    return good, bad


def estimate(requests: dict[str, dict[str, Any]], output_tokens: int, per_call: int) -> str:
    """The size of a run: about 2.5 characters a token."""
    groups = _groups(list(requests), requests, per_call)
    chars = sum(len(requests[g[0]]["system"]) + sum(len(requests[i]["user"]) for i in g) for g in groups)
    return (
        f"{len(requests)} requests to {MODEL} in {len(groups)} calls: about {chars / 2.5e6:.2f}M tokens in and "
        f"{len(requests) * output_tokens / 1e6:.2f}M out, on the usage of the subscription (0 $)"
    )


def run(
    call: Call | None, requests: dict[str, dict[str, Any]], check: Parse, log: Path, per_call: int, wait: float = 30
) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    """Send every request, and once more those without a valid answer. Returns the answers and, for
    the rest, the last reason of failure. Without `call` nothing is sent: only the log is read."""
    state = log.with_suffix(".state.json")
    fingerprint = sha256(json.dumps([requests, per_call, MODEL], sort_keys=True, ensure_ascii=False))
    if state.exists() and json.loads(state.read_text(encoding="utf-8"))["requests"] != fingerprint:
        raise SystemExit(f"{log.stem} was started with other requests; use a new --run-id")
    write_json(state, {"requests": fingerprint})
    answers: dict[str, dict[str, Any]] = {}
    failures = dict.fromkeys(requests, "not sent")
    tries: Counter = Counter()

    def note(ids: list[str], output: Any) -> dict[str, str]:
        good, bad = _read(ids, output, check, per_call)
        answers.update(good)
        failures.update(bad)
        tries.update(ids)
        for i in good:
            failures.pop(i, None)
        return bad

    for record in read_jsonl(log) if log.exists() else []:
        note(record["ids"], record["output"])
    if call is None:
        return answers, failures

    def one(ids: list[str]) -> tuple[list[str], dict[str, Any]]:
        system, user, schema = _compose(ids, requests, per_call)
        answer = _send(call, system, user, schema, requests[ids[0]]["effort"], wait)
        return ids, {"prompt_sha256": sha256(system + "\n" + user), "system_sha256": sha256(system), **answer}

    while todo := [i for i in requests if i in failures and tries[i] < ATTEMPTS]:
        attempt = min(tries[i] for i in todo)
        groups = _groups([i for i in todo if tries[i] == attempt], requests, per_call)
        print(f"attempt {attempt + 1}: {len(groups)} calls", flush=True)
        for start in range(0, len(groups), WORKERS):
            with ThreadPoolExecutor(WORKERS) as pool:
                jobs = [pool.submit(one, g) for g in groups[start : start + WORKERS]]
            stopped = None
            for job in jobs:  # the calls that did end are kept even when another one hit the limit
                if job.exception():
                    stopped = job.exception()
                    continue
                ids, answer = job.result()
                bad = note(ids, answer["output"])
                record = {
                    "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "attempt": attempt + 1,
                    "model": MODEL,
                    "effort": requests[ids[0]]["effort"],
                    "ids": ids,
                    "problems": bad,
                    **answer,
                }
                with log.open("a", encoding="utf-8", newline="\n") as fh:
                    fh.write(json.dumps(record, ensure_ascii=False) + "\n")
            if stopped:
                raise stopped
            if (start // WORKERS) % 10 == 9:
                used = (record.get("limit") or {}).get("unifiedWindows", {})
                print(f"  {len(answers)} of {len(requests)} done; plan used: " + ", ".join(f"{k} {v['utilization']:.0%}" for k, v in used.items()), flush=True)
    return answers, failures
