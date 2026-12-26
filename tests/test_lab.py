"""The queue: quota stops stay pending, failures stop after three tries."""
import datetime as dt, json
import lab

SHA = "a" * 40


def q(): 
    x = {"items": [], "quota_day": {}}; lab.add(x, "t1, t2", "base", 1, SHA, "gemini/m"); return x


def test_add_is_idempotent():
    x = q(); lab.add(x, "t1", "base", 1, SHA, "gemini/m"); assert [i["id"] for i in x["items"]] == ["t1__base__m__r1", "t2__base__m__r1"]


def test_quota_day_skips_only_that_model():
    x = q(); lab.add(x, "t1", "base", 1, SHA, "gemini/n"); x["quota_day"]["gemini/m"] = "2026-12-27"
    assert lab.next_item(x, "2026-12-27")["model"] == "gemini/n" and lab.next_item(x, "2026-12-28")["model"] == "gemini/m"


def test_pacific_day():
    d = lambda h: lab.pacific_day(dt.datetime(2026, 12, 27, h, 30, tzinfo=dt.timezone.utc)); assert (d(7), d(8)) == ("2026-12-26", "2026-12-27")


def make(tmp_path, log, measured=True):
    a = tmp_path / "attempt1/jobs/dev/t1__x/agent"; a.mkdir(parents=True); (a / "two-reader.txt").write_text(log)
    (tmp_path / "results.json").write_text(json.dumps({"judge_model": "j", "date": "d", "tasks": [{"id": "t1", "measured": measured, "score": .4, "reward": .4, "status": "ok", "seconds": 5, "tokens": {}}]}))
    return lab.record(q()["items"][0], tmp_path)


def test_record_done(tmp_path):
    s, r = make(tmp_path, 'harness: TRH_PHASE {"phase": "worker", "calls": 3}\nharness: TRH_TOTAL {"calls": 3}\n')
    assert s == "done" and r["score"] == .4 and r["phases"][0]["calls"] == 3 and r["total"] == {"calls": 3}


def test_record_quota_is_not_a_score(tmp_path): assert make(tmp_path, "harness: TRH_QUOTA_DAILY\n") == ("quota", {})
def test_record_unmeasured(tmp_path): assert make(tmp_path, "", False)[0] == "error"
