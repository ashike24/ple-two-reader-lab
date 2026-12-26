"""Unit tests: path extraction, units, ledger, deliverable checks, proxy, recorder."""
import asyncio, hashlib, http.server, io, json, os, re, shutil, subprocess, sys, threading, time, urllib.error, urllib.request, zipfile
import pytest
import delivery, ledger, modelproxy, units


# --- paths ---------------------------------------------------------------
@pytest.mark.parametrize("text,want", [
    ("Write your report to /app/output/report.md and stop.", ["/app/output/report.md"]),
    ("Package everything as `output/submission.zip`.", ["/app/output/submission.zip"]),
    ("Read `/app/files/spec.pdf` first.", []),
    ("The inputs are in /app/files/loads.csv. Save the design as /app/design.json.", ["/app/design.json"]),
    ("Produce `memo.docx`.", ["/app/memo.docx"]),
    ("Save `/app/x/submission/model.ifc`. The checker opens model.ifc.", ["/app/x/submission/model.ifc"]),
    ("Create results.json using data from /app/files/input.json", ["/app/results.json"]),
    ("See https://example.com/output/file.pdf for background.", []),
    ("Deliver the workbook ./out.xlsx", ["/app/out.xlsx"]),
])
def test_paths(text, want):
    assert delivery.required_paths(text, "/app") == want


def test_output_dirs():
    assert delivery.output_dirs("Put all files in /app/output/. Inputs: /app/files/", "/app") == ["/app/output"]


# --- units ---------------------------------------------------------------
@pytest.mark.parametrize("a,ua,b,ub,want", [
    (100, "gpm", 6.309, "L/s", True), (100, "gpm", 7, "L/s", False), (1, "kip", 1000, "lb", True),
    (68, "°F", 20, "°C", True), (10, "ΔF", 5.5556, "ΔC", True), ("1,200", "cfm", 1200, "CFM", True),
    ("40-60", "psi", [40, 60], "psi", True), ("40-60", "psi", 40, "psi", False), (5, "psf", 5, "ft", False),
    (5, "frobs", 5, "psi", None), (3, "MW", 3, "mW", False), (50, "%", 0.5, "", True),
    ("Type 316L", "", "type 316l", "", True), (-20, "degC", -4, "degF", True), (10, "sq ft", 0.929, "m²", True),
])
def test_same_value(a, ua, b, ub, want):
    assert units.same_value(a, ua, b, ub) is want


def test_numbers_and_text():
    assert units.numbers("40 – 60") == [40, 60] and units.numbers("-5 to 3") == [-5, 3]
    assert not units.is_numeric("ASTM A653") and units.is_numeric("<= 5")


# --- ledger --------------------------------------------------------------
def R(req, value=None, u="", d="max", cases=(), src="spec.pdf", clause="1", **k):
    return ledger.row(dict(requirement=req, value=value, units=u, direction=d, cases=list(cases), source=src, clause=clause, **k))


def test_extract_json():
    assert ledger.extract_json('Sure:\n```json\n{"rows": []}\n```') == {"rows": []}
    assert ledger.extract_json('x [1] then {"rows": [{"a": 1}]} end') == {"rows": [{"a": 1}]}
    assert ledger.extract_json("no json") is None and ledger.extract_json("") is None


def test_agreed_across_units():
    e = ledger.compare([R("Pipe velocity shall not exceed limit", 5, "ft/s")], [R("Maximum pipe velocity limit", 1.524, "m/s")])
    assert [x["status"] for x in e] == ["agreed"]


@pytest.mark.parametrize("change,field", [
    (dict(value=8), "value"), (dict(d="min"), "direction"), (dict(cases=["flushing"]), "cases"),
    (dict(src="addendum.pdf"), "source"), (dict(superseded=True), "superseded")])
def test_difference(change, field):
    kw = dict(value=5, u="ft/s"); kw.update(change)
    e = ledger.compare([R("Pipe velocity limit", 5, "ft/s")], [R("Pipe velocity limit", **kw)])
    assert e[0]["status"] == "differs" and field in e[0]["differs"]


def test_missing_rows_and_extra_pairs():
    a, b = [R("Pipe velocity limit", 5, "ft/s"), R("Deck gage thickness", 20)], [R("Pipe velocity limit", 5, "ft/s"), R("Fire rating of wall", 2, "h")]
    assert sorted(x["status"] for x in ledger.compare(a, b)) == ["agreed", "only_a", "only_b"]
    assert len(ledger.compare(a, b, [(1, 1)])) == 2


def test_unresolved_keeps_both_readings():
    e = ledger.compare([R("Pipe velocity limit", 5, "ft/s")], [R("Pipe velocity limit", 8, "ft/s")])
    out = ledger.merge(e, False)
    assert [r["value"] for r in out] == [5, 8] and all("satisfy both" in r["note"] for r in out)


def test_rulings():
    e = ledger.compare([R("Pipe velocity limit", 5, "ft/s")], [R("Pipe velocity limit", 8, "ft/s")])
    ledger.rule(e, {"rulings": [{"id": "R001", "ruling": "neither"}]})
    assert len(ledger.merge(e, False)) == 2  # no quote, so nothing is dropped
    ledger.rule(e, {"rulings": [{"id": "R001", "ruling": "b", "quote": "8 ft/s", "location": "3.2"}]})
    assert [r["value"] for r in ledger.merge(e, False)] == [8]
    ledger.rule(e, "garbage"); ledger.rule(e, None)


def test_margin_only_on_calculated_limits():
    rows = [R("Velocity limit", 10, "ft/s", basis="calculated"), R("Chiller count", 4, d="equal", basis="fixed"), R("Row spacing", 4, "ft", d="min", basis="fixed")]
    out = ledger.merge(ledger.compare(rows, rows), True)
    assert [r.get("design_target") for r in out] == [9.8, None, None]
    d = ledger.merge(ledger.compare(rows[:1], [R("Velocity limit", 8, "ft/s", basis="calculated")]), True)
    assert [r["design_target"] for r in d] == [9.5, 7.6]
    n = {"basis": "calculated", "direction": "max", "value": -20, "agreement": "agreed"}
    ledger.add_target(n); assert n["design_target"] == -20.4


def test_superseded_rows_are_left_out():
    r = R("Old limit", 5, superseded=True)
    assert ledger.merge(ledger.compare([r], [r]), False) == []


def test_parse_bad_rows():
    assert ledger.parse('[{"requirement": ""}, 5, {"requirement": "x", "cases": null}]')[0][0]["requirement"] == "x"
    assert ledger.parse("sorry") == ([], [])


# --- deliverable checks --------------------------------------------------
def zipped(files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, d in files.items(): z.writestr(n, d)
    return b.getvalue()


@pytest.mark.parametrize("name,data,ok", [
    ("a.json", b'{"a":1}', True), ("a.json", b'{"a":', False), ("a.md", b"  \n", False), ("a.md", b"x", True),
    ("a.zip", zipped({"a.txt": "x"}), True), ("a.zip", zipped({}), False), ("a.zip", b"PK nope", False),
    ("a.zip", zipped({"d.json": "{"}), False), ("a.docx", zipped({"word/document.xml": "<x/>"}), True),
    ("a.docx", zipped({"a": "x"}), False), ("a.py", b"x = 1", True), ("a.py", b"def f(:", False),
    ("a.pdf", b"%PDF-1.7 ... %%EOF", True), ("a.pdf", b"%PDF-1.7 ...", False),
    ("a.ifc", b"ISO-10303-21;\nEND-ISO-10303-21;", True), ("a.ifc", b"ISO-10303-21;", False), ("a.csv", b",\n,", False)])
def test_problem(name, data, ok):
    assert (delivery.problem(name, data) is None) is ok


class LocalSession:
    """Runs guard commands in a local folder through bash."""
    def __init__(self, wd, instruction): self.workdir, self.instruction = wd, instruction
    async def exec(self, command, timeout_sec=120):
        p = subprocess.run([shutil.which("bash"), "-c", command], cwd=self.workdir, capture_output=True, text=True)
        return {"exit_code": p.returncode, "output": p.stdout + p.stderr}
    async def read_result(self, path):
        import base64
        try: d = open(path, "rb").read()
        except OSError as e: return {"ok": False, "error": str(e)}
        return {"ok": True, "truncated": False, "content_b64": base64.b64encode(d).decode()}


@pytest.mark.skipif(os.name == "nt", reason="needs Linux paths")
def test_guard(tmp_path):
    wd, f = str(tmp_path), tmp_path / "output" / "d.json"
    s = LocalSession(wd, f"Write the design to {f}")
    async def go():
        g = delivery.Guard(s, "trhtest" + str(os.getpid())); await g.start()
        assert "does not exist" in (await g.problems())[0]
        f.parent.mkdir(); f.write_text('{"v":1}'); await g.backup()
        assert await g.problems() == []
        f.write_text('{"v":'); assert "does not open" in (await g.problems())[0]
        await g.backup(); assert await g.restore() == [str(f)]
        assert f.read_text() == '{"v":1}'
        f.unlink(); await g.restore(); assert f.exists()
        seen = await g.snapshot(); f.write_text('{"v":9}')           # a reader misbehaves
        assert await g.undo(seen) == [str(f)] and f.read_text() == '{"v":1}'
        seen = await g.snapshot(); f.unlink(); await g.undo(seen); assert f.exists()
        store = g.store; await g.clean(); assert not os.path.exists(store)
        assert sorted(p.name for p in f.parent.iterdir()) == ["d.json"]  # nothing of ours left behind
    asyncio.run(go())


@pytest.mark.skipif(os.name == "nt", reason="needs Linux paths")
def test_guard_unchanged_input_and_no_named_file(tmp_path):
    f = tmp_path / "output" / "d.json"; f.parent.mkdir(); f.write_text("{}")
    async def go():
        g = delivery.Guard(LocalSession(str(tmp_path), f"Update and save {f}"), "trhu" + str(os.getpid())); await g.start()
        assert "not been changed" in (await g.problems())[0]; await g.clean()
        g = delivery.Guard(LocalSession(str(tmp_path), "Answer the client."), "trhv" + str(os.getpid())); await g.start()
        assert g.paths == [] and "No deliverable" in (await g.problems())[0]
        (tmp_path / "memo.md").write_text("hi"); assert await g.problems() == []; await g.clean()
    asyncio.run(go())


# --- proxy ---------------------------------------------------------------
def violation(q, v): return json.dumps({"error": {"code": 429, "message": "Quota exceeded", "details": [{"violations": [{"quotaId": q, "quotaValue": v}]}, {"retryDelay": "0.1s"}]}}).encode()
MIN, DAY, TPM = violation("GenerateRequestsPerMinutePerProjectPerModel-FreeTier", "1000"), violation("GenerateRequestsPerDayPerProjectPerModel-FreeTier", "20"), violation("GenerateContentInputTokensPerModelPerMinute-FreeTier", "250000")


class Upstream:
    def __init__(self, script):
        self.script, self.bodies = list(script), []
        up = self
        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                up.bodies.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                code, data = up.script.pop(0) if len(up.script) > 1 else up.script[0]
                self.send_response(code); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
            def log_message(self, *a): pass
        self.s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.s.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.s.server_address[1]}"


def post(url):
    try:
        r = urllib.request.urlopen(urllib.request.Request(url + "/v1beta/m:x", data=b'{"contents":[]}', headers={"Content-Type": "application/json"}), timeout=30)
        return r.status, r.read()
    except urllib.error.HTTPError as e: return e.code, e.read()


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(threading.Event, "wait", (lambda real: lambda self, t=None: real(self, None if t is None else min(t, 0.05)))(threading.Event.wait))


def test_proxy_waits_out_minute_limit_and_5xx():
    up = Upstream([(429, MIN), (503, b"{}"), (200, b"hello")])
    with modelproxy.ModelProxy(up.url, "high") as p:
        assert post(p.url) == (200, b"hello") and p.rpm == 1000 and not p.daily.is_set()
    assert up.bodies[0]["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "high"}


def test_proxy_daily_and_token_limit_and_400():
    up = Upstream([(429, DAY)])
    with modelproxy.ModelProxy(up.url) as p:
        assert post(p.url)[0] == 429 and p.daily.is_set()
        assert post(p.url)[0] == 429 and len(up.bodies) == 1  # no further calls
    with modelproxy.ModelProxy(Upstream([(429, TPM)]).url) as p:
        code, body = post(p.url)
        assert code == 400 and re.search(r"input token count.*exceeds the maximum", body.decode())
    up = Upstream([(400, b'{"error":{}}')])
    with modelproxy.ModelProxy(up.url) as p:
        assert post(p.url)[0] == 400 and len(up.bodies) == 1
