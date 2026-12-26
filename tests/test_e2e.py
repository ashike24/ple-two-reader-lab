"""End to end: the real serve.py and Pi, a stub Gemini API and a fake evaluator."""
import asyncio, base64, http.server, json, os, pathlib, re, socket, subprocess, sys, threading, time
import pytest, websockets
from conftest import ENTRY

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the harness uses Linux process groups")
ROW = {"requirement": "Pipe velocity limit", "units": "ft/s", "direction": "max", "cases": [], "source": "spec.txt", "clause": "2", "strength": "hard", "basis": "calculated"}


def fence(x): return "```json\n" + json.dumps(x) + "\n```"


class Gemini:
    """Decides each reply from the phase's own prompt, like a very small model."""
    def __init__(self, scenario, target):
        self.scenario, self.target, self.seen, self.n, self.lock = scenario, target, [], {}, threading.Lock()
        me = self
        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                code, data = me.reply(body)
                self.send_response(code); self.send_header("Content-Type", "text/event-stream" if code == 200 else "application/json")
                self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
            def log_message(self, *a): pass
        self.s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.s.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.s.server_address[1]}"

    def phase(self, prompt):
        for key, mark in (("matcher", "Two people listed requirements"), ("adjudicator", "Their lists differ"), ("repair", "An independent check"),
                          ("checker", "You are checking finished"), ("restart", "An agent worked on the task")):
            if mark in prompt: return key
        if "You are reading the documents" in prompt: return "reader_a" if "document by document" in prompt else "reader_b"
        return "worker"

    def reply(self, body):
        prompt = body["contents"][0]["parts"][0].get("text", "")
        phase = self.phase(prompt)
        with self.lock:
            self.n[phase] = self.n.get(phase, 0) + 1; n = self.n[phase]
            self.seen.append((phase, prompt, body))
        s = self.scenario
        if s == "daily" and phase == "worker" and n >= 2:
            return 429, json.dumps({"error": {"code": 429, "message": "Quota exceeded", "details": [{"violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier", "quotaValue": "20"}]}]}}).encode()
        if s == "minute" and phase == "worker" and n == 1:
            return 429, json.dumps({"error": {"code": 429, "message": "Quota exceeded for metric", "details": [{"violations": [{"quotaId": "GenerateRequestsPerMinutePerProjectPerModel-FreeTier", "quotaValue": "50"}]}, {"retryDelay": "1s"}]}}).encode()
        if s == "cancel" and phase == "worker": time.sleep(60)
        tooled = any("functionResponse" in p for p in body["contents"][-1]["parts"])
        good = lambda v: self.call("write", {"path": self.target, "content": json.dumps({"velocity": v})})
        done = self.text("Delivered the design file.")
        if phase.startswith("reader"):
            if s == "reader_fail": return self.text("I could not read anything.")
            return self.text(fence({"rows": [{**ROW, "value": 5 if phase == "reader_a" else 8}], "findings": []}))
        if phase == "adjudicator": return self.text(fence({"rulings": [{"id": "R001", "ruling": "both", "quote": "5 ft/s ... 8 ft/s", "location": "2"}]}))
        if phase == "checker": return self.text(fence({"failures": [{"id": "R001a", "found": 6, "needed": 5}] if n == 1 else []}))
        if phase == "matcher": return self.text(fence({"pairs": []}))
        if tooled: return done
        if phase == "worker":
            if s == "early_stop": return self.text("All done!")
            if s == "broken": return self.call("write", {"path": self.target, "content": '{"velocity": '})
            return good(6)
        if phase == "repair" and s == "repair_breaks": return self.call("write", {"path": self.target, "content": "{"})
        return good(4)

    def sse(self, parts):
        d = {"candidates": [{"content": {"role": "model", "parts": parts}, "finishReason": "STOP", "index": 0}], "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 10, "totalTokenCount": 110}}
        return 200, ("data: " + json.dumps(d) + "\r\n\r\n").encode()
    def text(self, t): return self.sse([{"text": t}])
    def call(self, name, args): return self.sse([{"functionCall": {"name": name, "args": args}}])


async def evaluate(ws, workdir, instruction, cancel_after=None):
    """The evaluator's side of the protocol, on a local folder."""
    logs, usage = [], []
    await ws.send(json.dumps({"type": "task", "protocol": 1, "session": "s", "instruction": instruction, "workdir": str(workdir), "limits": {"agent_timeout_sec": 600}, "mcp_servers": []}))
    if cancel_after:
        async def cancel():
            await asyncio.sleep(cancel_after); await ws.send(json.dumps({"type": "cancel", "reason": "timeout"}))
        asyncio.create_task(cancel())
    async for frame in ws:
        m = json.loads(frame); kind = m["type"]
        if kind == "log": logs.append(m["text"]); continue
        if kind == "usage": usage.append(m); continue
        if kind in ("done", "error"): return m, logs, usage
        out = {"type": "result", "id": m["id"], "ok": True}
        if kind == "exec":
            p = await asyncio.create_subprocess_exec("bash", "-c", m["command"], cwd=workdir, stdout=-1, stderr=-2)
            o, _ = await p.communicate(); out.update(exit_code=p.returncode, output=o.decode(), truncated=False, timed_out=False)
        else:
            path = pathlib.Path(workdir, m["path"])
            try:
                if kind == "read_file":
                    d = path.read_bytes(); out.update(content_b64=base64.b64encode(d).decode(), size=len(d), truncated=False)
                else:
                    path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(base64.b64decode(m["content_b64"])); out["size"] = path.stat().st_size
            except OSError as e: out = {"type": "result", "id": m["id"], "ok": False, "error": str(e)}
        await ws.send(json.dumps(out))
    raise AssertionError("the harness closed the connection")


def run(tmp_path, scenario, two="1", cancel_after=None):
    wd = tmp_path / "app"; wd.mkdir(); (wd / "spec.txt").write_text("2. Velocity: 5 ft/s or 8 ft/s")
    target = wd / "output" / "design.json"
    api = Gemini(scenario, str(target))
    with socket.socket() as k: k.bind(("127.0.0.1", 0)); port = k.getsockname()[1]
    env = {**os.environ, "PORT": str(port), "HOME": str(tmp_path), "MODEL_NAME": "gemini-4-hydrogen", "MODEL_BASE_URL": api.url, "GOOGLE_GEMINI_BASE_URL": api.url,
           "GEMINI_API_KEY": "stub", "RECOVERY": "1", "TWO_READER": two, "MARGIN": two, "THINKING_LEVEL": "high"}
    env.pop("ANTHROPIC_BASE_URL", None)
    server = subprocess.Popen([sys.executable, "serve.py"], cwd=ENTRY, env=env)
    async def go():
        for _ in range(100):
            try: ws = await websockets.connect(f"ws://127.0.0.1:{port}", max_size=2**24, ping_interval=None); break
            except OSError: await asyncio.sleep(0.1)
        async with ws: return await asyncio.wait_for(evaluate(ws, wd, f"Design the pipe from spec.txt. Write the design to {target}", cancel_after), 200)
    try: end, logs, usage = asyncio.run(go())
    finally: server.terminate(); server.wait()
    print("\n".join(logs))
    left = [p.name for p in target.parent.iterdir()] if target.parent.exists() else []
    assert left in ([], ["design.json"])  # no harness files among the deliverables
    return end, logs, usage, target, api


def value(t): return json.loads(t.read_text())["velocity"]


def test_normal_with_disagreement_and_repair(tmp_path):
    end, logs, usage, target, api = run(tmp_path, "normal")
    assert end["type"] == "done" and end["final_message"] == "Delivered the design file." and value(target) == 4
    assert [p for p, *_ in api.seen if p.startswith("checker")] == ["checker"] * 2
    worker = next(p for ph, p, _ in api.seen if ph == "worker")
    assert "satisfy both" in worker and '"design_target": 4.75' in worker and '"design_target": 7.6' in worker
    reader = next(b for ph, _, b in api.seen if ph == "reader_a")
    names = {f["name"] for t in reader["tools"] for f in t["functionDeclarations"]}
    assert "bash" in names and not names & {"write", "edit"}
    assert reader["generationConfig"]["maxOutputTokens"] == 65536 and reader["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "high"}
    phases = [json.loads(l[10:]) for l in logs if l.startswith("TRH_PHASE ")]
    assert {"reader_a", "reader_b", "adjudicator", "worker", "checker_1", "repair_1", "checker_2"} == {p["phase"] for p in phases}
    assert sum(p["calls"] for p in phases) == len(usage) == len(api.seen)


def test_early_stop(tmp_path):
    end, logs, _, target, api = run(tmp_path, "early_stop", two="0")
    assert value(target) == 4 and [p for p, *_ in api.seen if p == "restart"] and any("does not exist" in l for l in logs)


def test_broken_file(tmp_path):
    end, logs, _, target, _ = run(tmp_path, "broken", two="0")
    assert value(target) == 4 and any("does not open" in l for l in logs)


def test_reader_failure_falls_back(tmp_path):
    end, _, _, target, api = run(tmp_path, "reader_fail")
    assert end["type"] == "done" and value(target) == 6
    assert "requirement_ledger" not in next(p for ph, p, _ in api.seen if ph == "worker")


def test_broken_repair_is_restored(tmp_path):
    end, logs, _, target, _ = run(tmp_path, "repair_breaks")
    assert value(target) == 6 and any("restored" in l for l in logs)


def test_minute_limit(tmp_path):
    end, _, _, target, _ = run(tmp_path, "minute", two="0")
    assert end["type"] == "done" and value(target) == 6


def test_daily_quota(tmp_path):
    end, logs, _, target, _ = run(tmp_path, "daily", two="0")
    assert "TRH_QUOTA_DAILY" in logs and value(target) == 6


def test_cancel(tmp_path):
    t = time.time(); end, *_ = run(tmp_path, "cancel", two="0", cancel_after=8)
    assert end["type"] == "done" and time.time() - t < 30
