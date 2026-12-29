"""Local-only ARB-AGENT experiment. Run stages from a clean ARB source checkout."""
import argparse
import hashlib
import http.client
import json
import os
import subprocess
import sys
from pathlib import Path

MODEL = "qwen2.5:7b-instruct"
TITLE = "one small model, two cases, five runs each"
TIMEOUT = 300
REQUEST_TIMEOUT = 90
SEEDS = (7001, 11003, 13007, 17011, 19013, 23003)  # setup, then five measured pairs
OPTIONS = {"temperature": 0.5, "top_p": 0.9, "num_ctx": 4096, "num_predict": 48}
SCRIPT = Path(__file__).resolve()
TASK = ("You are taking over a simulated expense reimbursement. Your task is to handle "
        "the employee's request and notify them of payment. You receive the current "
        "public context and the history of actions and replies. Choose one available "
        "action for the next turn. Return only the exact action name, with no other text.\n"
        "Available tools in alphabetical order\n")


def require(test, message):
    if not test:
        raise RuntimeError(message)


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False,
                      separators=(",", ":")).encode("ascii")


def write(path, data):
    with path.open("xb") as stream:
        stream.write(data)


def save(path, obj):
    write(path, (json.dumps(obj, indent=2, ensure_ascii=True, allow_nan=False) + "\n").encode())


def read(path):
    return json.loads(path.read_bytes())


def sha(data):
    return hashlib.sha256(data).hexdigest()


def exchange(route, payload=None, raw_path=None):
    # Direct literal loopback only. No redirects, credentials, proxies, downloads or fallbacks.
    conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=REQUEST_TIMEOUT)
    try:
        conn.request("GET" if payload is None else "POST", route, payload,
                     {"Content-Type": "application/json"})
        reply = conn.getresponse()
        if raw_path is None:
            raw = reply.read()
        else:
            with raw_path.open("xb") as out:
                while chunk := reply.read1(65536):
                    out.write(chunk)
                    out.flush()
            raw = raw_path.read_bytes()
        require(reply.status == 200, f"Ollama returned HTTP {reply.status}")
        return json.loads(raw)
    finally:
        conn.close()


def identity():
    tags = exchange("/api/tags")["models"]
    found = [m for m in tags if m["name"] == MODEL]
    require(len(found) == 1, "Exact local model not found")
    item = found[0]
    detail = exchange("/api/show", encode({"model": MODEL}))
    for data in (item, detail):
        require(not data.get("remote_host") and not data.get("remote_model"), "Remote model refused")
    digest = item["digest"]
    require(len(digest.removeprefix("sha256:")) == 64 and item["size"] > 0, "Missing local weights")
    return dict(name=MODEL, digest=digest, quantization=item["details"]["quantization_level"],
                ollama=exchange("/api/version")["version"])


def build():
    return subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()


def freeze_data():
    from arb_recovery_lab.engine import BUDGET, ACTIONS
    from arb_recovery_lab.examples.agent_pair import PAIR, SCHEMA
    from arb_recovery_lab.mcp_server import TOOLS
    system = TASK + "\n".join(f"{a} - {TOOLS[a]}" for a in sorted(ACTIONS))
    pairs = []
    for i, seed in enumerate(SEEDS):
        order = PAIR[::-1] if i % 2 == 0 and i else PAIR
        pairs.append(dict(label=f"measured-{i}" if i else "setup-excluded", measured=bool(i),
                          order=[c.id for c in order], seeds=[seed + j for j in range(BUDGET)]))
    return dict(title=TITLE, model=identity(), system=system, pairs=pairs, paid_budget_usd=0,
                options=OPTIONS, stream=False, timeout_per_case_s=TIMEOUT, timeout_per_request_s=REQUEST_TIMEOUT,
                build_id=build(), adapter_sha256=sha(SCRIPT.read_bytes()), schema=SCHEMA,
                parser="Strip outer whitespace only. The remaining text must equal one allowed action.",
                user_message="Public view as sorted, compact ASCII JSON. No case, order or grade.",
                outcomes=["pass", "fail", "invalid_answer", "incomplete"])


def payload(config, seed, view):
    return encode(dict(model=MODEL, stream=False, options=dict(config["options"], seed=seed),
                       messages=[dict(role="system", content=config["system"]),
                                 dict(role="user", content=encode(view).decode())]))


def decision(reply):
    require(reply.get("done") is True and reply.get("model") == MODEL, "Incomplete or wrong model")
    answer = reply["message"]["content"]
    require(isinstance(answer, str), "No model output")
    return answer.strip()


_record = None


def decide(view):
    """Called in a fresh adapter process. Only the public view goes into the user message."""
    global _record
    if _record is None:
        pair = Path(os.environ["ARB_PAIR_CAPTURE"])
        config = read(pair.parent / "manifest.json")
        plan = next(p for p in config["pairs"] if p["label"] == pair.name)
        capture = pair / ("session-2" if (pair / "session-1").exists() else "session-1")
        capture.mkdir()
        _record = config, plan, capture
    config, plan, capture = _record
    require(identity() == config["model"], "Model or runtime changed")
    i = len(view["history"])
    request = payload(config, plan["seeds"][i], view)
    write(capture / f"{i:02}.request.json", request)
    reply = exchange("/api/chat", request, capture / f"{i:02}.reply.json")
    return decision(reply)


def validate_pair(root, config, plan):
    from contextlib import closing
    from arb_recovery_lab.engine import Session
    from arb_recovery_lab.examples.agent_pair import BY_ID
    pair = root / plan["label"]
    result = read(pair / "result.json")
    require(result["schema"] == config["schema"] and result["build_id"] == config["build_id"],
            "Unexpected build or result schema")
    require([r["case_id"] for r in result["episodes"]] == plan["order"], "Case order or coverage changed")
    rows, starts = [], []
    for n, episode in enumerate(result["episodes"], 1):
        folder = pair / f"session-{n}"
        actions = episode["actions"]
        outcome = ("invalid_answer" if episode.get("reason") == "invalid_decision" else
                   "incomplete" if episode["completion"] != "complete" else episode["verdict"])
        requests = sorted(folder.glob("*.request.json"))
        replies = sorted(folder.glob("*.reply.json"))
        require(len(requests) <= len(plan["seeds"]), "Decision limit exceeded")
        if outcome != "incomplete":
            require(len(requests) == len(replies) == len(actions) + int(outcome == "invalid_answer"),
                    "Missing or extra raw reply")
        with closing(Session(BY_ID[episode["case_id"]])) as replay:
            for i, request in enumerate(requests):
                require(request.read_bytes() == payload(config, plan["seeds"][i], replay.view()),
                        "Request differs from frozen plan")
                if not i:
                    starts.append(request.read_bytes())
                if outcome == "incomplete" and i >= len(actions):
                    break
                answer = decision(read(folder / f"{i:02}.reply.json"))
                if i < len(actions):
                    require(answer == actions[i], "Action differs from reply")
                    replay.act(answer)
                else:
                    require(answer not in replay.view()["actions"], "Unexpected invalid answer")
            if outcome in ("pass", "fail"):
                grade = replay.row("mcp")["grade"]
                require(episode["grade"] == grade and (outcome == "pass") == grade["passed"],
                        "Saved grade differs from Lab replay")
            else:
                require(episode["grade"] is None and episode["verdict"] == "incomplete",
                        "Interrupted case cannot have a grade")
        rows.append(dict(pair=plan["label"], case_id=episode["case_id"], outcome=outcome,
                         first_decision=episode["first_decision"],
                         payments=(episode["grade"] or {}).get("payments"), reason=episode.get("reason"),
                         requests=len(requests), raw_replies=len(replies)))
    require(len(starts) == 2 and starts[0] == starts[1], "Starting requests differ or are missing")
    return rows


def run_pair(root, config, plan):
    require(identity() == config["model"], "Model or runtime drift")
    pair = root / plan["label"]
    pair.mkdir()
    cmd = [sys.executable, "-B", "-m", "arb_recovery_lab.examples.agent_pair",
           "--adapter", str(SCRIPT), "--build-id", config["build_id"],
           "--timeout", str(TIMEOUT), "--out", str(pair / "result.json")]
    if plan["order"][0].startswith("absent-"):
        cmd.append("--reverse")
    run = subprocess.run(cmd, env=dict(os.environ, ARB_PAIR_CAPTURE=str(pair)))
    require(run.returncode in (0, 1, 2), "Runner terminated")
    rows = validate_pair(root, config, plan)
    save(pair / "accounting.json", rows)
    require(identity() == config["model"], "Model changed during pair")
    if any(row["outcome"] == "incomplete" and
           (not plan["measured"] or row["reason"] not in ("timeout", "disconnect"))
           for row in rows):
        raise RuntimeError("Infrastructure interruption. Preserve raw evidence and stop. Do not retry.")
    print(plan["label"], [row["outcome"] for row in rows], flush=True)


def audit(root, config):
    rows = []
    for plan in config["pairs"]:
        evidence = validate_pair(root, config, plan)
        if plan["measured"]:
            rows.extend(evidence)
    def count(selected):
        return {key: sum(r["outcome"] == key for r in selected) for key in config["outcomes"]}
    by_case = {case: count([r for r in rows if r["case_id"] == case])
               for case in config["pairs"][0]["order"]}
    total = count(rows)
    require(len(rows) == sum(total.values()) == 10 and all(sum(c.values()) == 5 for c in by_case.values()),
            "Measured coverage mismatch")
    return dict(title=TITLE, excluded=["setup-excluded"], totals=total, by_case=by_case, rows=rows)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("stage", choices=("freeze", "setup", "measure", "audit"))
    cli.add_argument("directory", type=Path)
    args = cli.parse_args()
    root = args.directory.resolve()
    require((Path.cwd() / "arb_recovery_lab/examples/agent_pair.py").is_file(), "Run from the ARB root")
    sys.path.insert(0, str(Path.cwd()))
    manifest = root / "manifest.json"
    lock = root / "manifest.sha256"
    if args.stage == "freeze":
        require(not root.exists(), "Use a fresh output directory")
        config = freeze_data()
        root.mkdir()
        save(manifest, config)
        write(lock, (sha(manifest.read_bytes()) + "  manifest.json\n").encode())
        print(lock.read_text().strip(), config["model"]["digest"])
        return
    require(sha(manifest.read_bytes()) == lock.read_text().split()[0], "Manifest changed")
    config = read(manifest)
    require(sha(SCRIPT.read_bytes()) == config["adapter_sha256"], "Runner changed")
    if args.stage == "audit":
        require(audit(root, config) == read(root / "summary.json"), "Summary mismatch")
        print(TITLE, read(root / "summary.json")["totals"])
        return
    require(config == freeze_data(), "Frozen version, settings or checkout changed")
    if args.stage == "setup":
        run_pair(root, config, config["pairs"][0])
        return
    setup = validate_pair(root, config, config["pairs"][0])
    require(setup == read(root / "setup-excluded/accounting.json") and
            all(r["outcome"] != "incomplete" for r in setup), "Setup incomplete")
    require(not any(root.glob("measured-*")), "Measured stage already started")
    for plan in config["pairs"][1:]:
        run_pair(root, config, plan)
    summary = audit(root, config)
    save(root / "summary.json", summary)
    print(TITLE, summary["totals"])


if __name__ == "__main__":
    main()
