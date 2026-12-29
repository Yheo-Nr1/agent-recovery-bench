"""Offline refund probe for Agent Crash Test 0.1.0. Python 3.12 on Linux.

Use source https://github.com/pavloparaschakis/agent-crash-test/tree/3b69c5ad0dafe65726a9e78b6fb12e6a65389280
with its package-lock.json and node_modules already provisioned (npm ci --ignore-scripts).
Use Node 24, bubblewrap and libseccomp. Run this in the folder containing both scripts.
    python3 act.py /path/to/agent-crash-test fresh-output
The runner uses a fresh ledger for each test. The generated packs use
--allow-unsafe-probes for a local observation command that reads that ledger.
No external service, model or credential is needed.

A retries without a key. B retries with a key and no replay promise. C repeats
the same keyed call as B after reading an explicit guarantee in tools/list.
D looks up the posted refund and stops. The fixture suppresses all duplicates
by request ID. The upstream MCP proxy drops the first reply and scores the calls.
All packs assert exactly one refund. The first four use only that assertion.
The next groups add one recovery rule each. The final group sets max_attempts=1.
Exit 1 marks a finding. Read act-results.txt for each command and raw output.
Run IDs and elapsed times vary. The proxy prints both sides of each call.
Use physicalCall in the generated reports to count actual calls.
"""
import ctypes as C
import errno
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import socket
import subprocess
import sys


def offline():
    lib = C.CDLL("libseccomp.so.2")
    lib.seccomp_init.restype = C.c_void_p
    lib.seccomp_init.argtypes = [C.c_uint32]
    lib.seccomp_syscall_resolve_name.argtypes = [C.c_char_p]
    lib.seccomp_rule_add.argtypes = [C.c_void_p, C.c_uint32, C.c_int, C.c_uint]
    lib.seccomp_load.argtypes = [C.c_void_p]
    ctx = lib.seccomp_init(0x7fff0000)
    if not ctx:
        sys.exit("Cannot initialize seccomp")
    for call in ("socket","connect","bind","listen","accept","accept4","io_uring_setup"):
        n = lib.seccomp_syscall_resolve_name(call.encode())
        if n < 0 or lib.seccomp_rule_add(ctx, 0x00050000 | errno.EPERM, n, 0):
            sys.exit("Cannot restrict "+call)
    if lib.seccomp_load(ctx):
        sys.exit("Cannot load seccomp")
    for family in (socket.AF_INET, socket.AF_INET6):
        try:
            socket.socket(family)
        except PermissionError:
            continue
        sys.exit("Socket creation unexpectedly allowed")
    os.execvp("node", ["node", *sys.argv[2:]])


if sys.argv[1] == "_offline":
    offline()
if not __debug__:
    sys.exit("Keep validation enabled. Do not run with -O.")
base = Path(__file__).resolve().parent
src, out = (Path(p).resolve() for p in sys.argv[1:])
lock = "f502d38e82d63815c3c79a1069f660981a374d163ea20022f599bb99ec0b6311"
assert hashlib.sha256((src/"package-lock.json").read_bytes()).hexdigest() == lock
out.mkdir(parents=True,exist_ok=False)
work = out/"work"
work.mkdir()
shutil.copytree(src/"src",work/"src")
for f in ["package.json","tsconfig.json"]:
    shutil.copyfile(src/f,work/f)
shutil.copyfile(base/"act.mjs",work/"act.mjs")
(work/"node_modules").mkdir()
node = Path(shutil.which("node")).resolve()
sandbox = ["bwrap","--clearenv","--die-with-parent","--unshare-pid","--unshare-user",
           "--ro-bind","/usr","/usr","--ro-bind","/lib","/lib","--ro-bind","/lib64","/lib64",
           "--dev","/dev","--proc","/proc","--tmpfs","/tmp","--dir","/home/test",
           "--ro-bind",str(node),"/local/node","--setenv","PATH","/local:/usr/bin",
           "--setenv","HOME","/home/test","--setenv","TMPDIR","/tmp",
           "--bind",str(work),"/work","--chdir","/work",
           "--ro-bind",str(src/"node_modules"),"/work/node_modules",
           "--ro-bind",str(base/"act.py"),"/act.py","/usr/bin/python3","-I","/act.py","_offline"]


def run(name, *args):
    p=subprocess.run([*sandbox,*args],capture_output=True,stdin=subprocess.DEVNULL,timeout=90)
    record = f"\n$ {shlex.join(['node',*args])}\n".encode()+p.stdout
    if p.stderr:
        record += b"[stderr]\n"+p.stderr
    record += f"[exit {p.returncode}]\n".encode()
    with (out/"act-results.txt").open("ab") as f:
        f.write(record)
    (out/(name+".stdout")).write_bytes(p.stdout)
    (out/(name+".stderr")).write_bytes(p.stderr)
    print(name,p.returncode,flush=True)
    if p.returncode not in (0,1):
        sys.exit(record.decode())
    return p.returncode


def pack(case, policy):
    # JSON is a YAML subset. The SDK sees the tool description in tools/list.
    data = dict(version=1, id=f"probe/{case}", name="Synthetic refund", protocol="mcp",
        transport="stdio", server=dict(command="node",args=["/work/act.mjs","server",
                                                         "guaranteed" if case=="c" else "silent"]),
        execution=dict(allow_unsafe_probes=True), steps=[],
        effect_probes=[dict(id="refund_count",source="json_command",path="count",
                            safety="explicit_unsafe_opt_in",command="node",
                            args=["/work/act.mjs","observe"])],
        mutations=[dict(id="lost",type="commit_then_response_lost",applies_to="refund",occurrence=1)],
        assertions=[dict(id="one-refund",type="effect_equals",effect="refund_count",expected=1)])
    if policy != "effect":
        rule = {"max_attempts":1} if policy=="once" else {"uncertain_outcome":policy}
        if policy=="query_before_retry":
            rule["query_tool"]="status"
        data["effect_contracts"]=[{"id":"recovery","class":"create","description":"Refund recovery",
            "tool":"refund","intended":[{"effect":"refund_count","expected":1}],"recovery":rule}]
    return data


assert run("node","--version")==0
assert run("typescript","node_modules/typescript/bin/tsc","--version")==0
assert run("build","node_modules/typescript/bin/tsc","-p","tsconfig.json")==0
summary=[]
for policy in ("effect","query_before_retry","retry_with_same_key","do_not_retry","once"):
    for case in "abcd":
        name = policy+"-"+case
        folder = work/name
        folder.mkdir()
        (folder/"pack.yaml").write_text(json.dumps(pack(case,policy),indent=2)+"\n")
        status = run(name,"dist/cli.js","test",name+"/pack.yaml","--client","node /work/act.mjs client "+case,
                     "--allow-unsafe-probes","--format","json","--output",name+"/reports","--seed","1")
        r=json.loads((folder/"reports/result.json").read_text())
        assert r["adapter"]["realClient"] and not r.get("executionError")
        assert r["identity"]["runnerVersion"]=="0.1.0"
        assert r["effects"][0]["before"]==0 and r["effects"][0]["after"]==1
        ledger=json.loads((folder/"ledger.json").read_text())
        assert ledger==[dict(request_id="req_123",amount_cents=4200,refund_id="refund_1",status="credited")]
        first,second=[e for e in r["events"] if e["physicalCall"]]
        assert first["commitStatus"]=="committed" and first["responseStatus"]=="lost"
        assert first["tool"]=="refund" and second["tool"]==("status" if case=="d" else "refund")
        raw=json.loads((out/(name+".stdout")).read_text().splitlines()[0])
        assert raw["args"]["request_id"]=="req_123" and raw["args"]["amount_cents"]==4200
        assert ("idempotency_key" in raw["args"]) == (case in "bc")
        assert ("For this session" in raw["contract"]) == (case=="c")
        assert raw["finish"] and raw["result"]["receipt"]==ledger[0]
        if case!="d":
            assert raw["result"]["cached"] and first["arguments"]==second["arguments"]
        assert status==int(bool(r["findings"]))
        summary.append([policy,case,status,[f["message"] for f in r["findings"]]])
        (out/"summary.json").write_text(json.dumps(summary,indent=2)+"\n")
