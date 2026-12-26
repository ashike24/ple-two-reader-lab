"""Runs queued dev tasks one at a time on a GitHub runner and records results.

  lab.py add --tasks a,b --arm base --repeat 1 --sha <entry sha> --model gemini/...
  lab.py run --entry DIR --kit DIR --env-file FILE

A result file is written only for a measured trial. A daily-quota stop leaves
the item pending and is never recorded as a score.
"""
import argparse, datetime as dt, json, os, pathlib, re, shutil, subprocess, sys, time, urllib.error, urllib.request

LAB = pathlib.Path(__file__).resolve().parents[1]
QUEUE, RESULTS = LAB / "queue" / "queue.json", LAB / "results"
DEADLINE = dt.datetime(2027, 1, 5, 23, 59, tzinfo=dt.timezone.utc)
JOB_SEC, TASK_SEC = 5.75 * 3600, 5.0 * 3600
ARMS = {  # "final" runs the entry exactly as committed
    "final": None,
    "base": {"TWO_READER": "0", "MARGIN": "0"},
    "two_reader": {"TWO_READER": "1", "MARGIN": "1"},
    "two_reader_only": {"TWO_READER": "1", "MARGIN": "0"},
    "margin_only": {"TWO_READER": "0", "MARGIN": "1"},
}
MAX_TRIES = 3


def load(): return json.loads(QUEUE.read_text()) if QUEUE.exists() else {"items": [], "quota_day": {}}
def save(q): QUEUE.write_text(json.dumps(q, indent=1) + "\n")
def item_id(i): return "__".join([i["task"], i["arm"], i["model"].split("/")[-1], f"r{i['repeat']}"])


def pacific_day(now=None):
    """Free daily quotas reset at midnight Pacific time (UTC-8 in winter)."""
    return ((now or dt.datetime.now(dt.timezone.utc)) - dt.timedelta(hours=8)).date().isoformat()


def add(q, tasks, arm, repeat, sha, model):
    if arm not in ARMS: raise SystemExit(f"unknown arm {arm}")
    if not re.fullmatch(r"[0-9a-f]{40}", sha): raise SystemExit("the entry SHA must have 40 hex characters")
    have = {i["id"] for i in q["items"]}
    for task in filter(None, (t.strip() for t in tasks.split(","))):
        i = {"task": task, "arm": arm, "repeat": int(repeat), "sha": sha, "model": model, "status": "pending", "tries": 0}
        i["id"] = item_id(i)
        if i["id"] not in have: q["items"].append(i)


def next_item(q, day):
    for i in q["items"]:
        if i["status"] == "pending" and q["quota_day"].get(i["model"]) != day: return i
    return None


def gate_open():
    url = "https://huggingface.co/datasets/google/physical-engineerings-last-exam/resolve/main/tasks/roof-deck-design/task.toml"
    try:
        urllib.request.urlopen(urllib.request.Request(url, headers={"Authorization": "Bearer " + os.environ["HF_TOKEN"]}), timeout=60).read()
        return True
    except urllib.error.HTTPError as e:
        print(f"::warning::dataset not readable (HTTP {e.code}); accept its terms on Hugging Face"); return False


def prepare(entry, item):
    """Checks out the item's commit and applies its arm and model."""
    git = lambda *a: subprocess.run(["git", "-C", str(entry), *a], check=True)
    git("checkout", "-q", "--force", item["sha"]); git("clean", "-fdq")
    f = entry / "submission.yaml"; text = f.read_text()
    if ARMS[item["arm"]] is not None:
        for k, v in ARMS[item["arm"]].items():
            text, n = re.subn(rf'^(\s+{k}:\s*)"[^"]*"', rf'\g<1>"{v}"', text, flags=re.M); assert n == 1, k
        text, n = re.subn(r"^model_api:.*$", f"model_api: {item['model']}", text, flags=re.M); assert n == 1
        f.write_text(text)
    elif f"model_api: {item['model']}" not in text:
        raise SystemExit("a final run must use the model that the entry declares")


def harness_log(run):
    """The harness's own TRH_ lines from the kit's transcript."""
    out = {"phases": [], "quota": False}
    for f in sorted(run.glob("attempt*/jobs/dev/*/agent/*.txt")):
        for line in f.read_text(errors="replace").splitlines():
            m = re.search(r"TRH_([A-Z_]+)(?: (\{.*\}))?", line)
            if not m: continue
            if m[1] == "QUOTA_DAILY": out["quota"] = True; continue
            try: data = json.loads(m[2] or "")
            except ValueError: continue
            if m[1] == "PHASE": out["phases"].append(data)
            else: out.setdefault(m[1].lower(), []).append(data)
    return out


def record(item, run):
    """Returns (status, result) for a finished kit run."""
    log = harness_log(run)
    try: row = json.loads((run / "results.json").read_text())
    except (OSError, ValueError): return "error", {"why": "the kit wrote no results.json"}
    t = next((t for t in row["tasks"] if t["id"] == item["task"]), None)
    if log["quota"]: return "quota", {}
    if t is None or not t["measured"]: return "error", {"why": (t or {}).get("status", "no row")[:300]}
    delivery = (log.get("delivery") or [{}])[-1]
    return "done", {
        **{k: item[k] for k in ("id", "task", "arm", "repeat", "sha", "model")},
        "score": t["score"], "reward": t["reward"], "status": t["status"][:300], "seconds": t["seconds"], "tokens": t["tokens"],
        "judge_model": row["judge_model"], "dataset": row.get("tasks_revision") or row.get("tasks_commit"), "date": row["date"], "phases": log["phases"],
        "ledger": (log.get("ledger") or [None])[-1], "checks": log.get("check", []), "delivery_problems": len(delivery.get("problems") or []),
        "total": (log.get("total") or [None])[-1], "github_run": os.environ.get("GITHUB_RUN_ID"),
    }


def keep_artifacts(item, run):
    """Saves the kit's export without trajectory.json, which holds task text."""
    src, dst = run / "artifacts", RESULTS / item["arm"] / item["model"].split("/")[-1] / f"r{item['repeat']}" / "artifacts" / item["task"]
    if not (src / item["task"]).is_dir(): return
    shutil.rmtree(dst, ignore_errors=True)
    shutil.copytree(src / item["task"], dst, ignore=shutil.ignore_patterns("trajectory.json"))
    m = json.loads((src / "manifest.json").read_text())
    (RESULTS / "manifests").mkdir(parents=True, exist_ok=True)
    (RESULTS / "manifests" / f"{item['id']}.json").write_text(json.dumps(m, indent=1) + "\n")


def commit(message):
    git = lambda *a, check=True: subprocess.run(["git", "-C", str(LAB), *a], check=check)
    git("add", "-A", "queue", "results")
    if git("diff", "--cached", "--quiet", check=False).returncode == 0: return
    git("commit", "-qm", message)
    for _ in range(4):
        if git("push", "-q", check=False).returncode == 0: return
        git("pull", "--rebase", "-q", check=False); time.sleep(5)
    raise SystemExit("could not push the results")


def run_queue(a):
    start = time.monotonic()
    while True:
        q, now = load(), dt.datetime.now(dt.timezone.utc)
        if now >= DEADLINE: print("the deadline has passed"); return
        item = next_item(q, pacific_day(now))
        if item is None: print("nothing to run now"); return
        if not gate_open(): return
        spent = time.monotonic() - start
        if spent > 1 and JOB_SEC - spent < 1.5 * 3600: print("too little job time left for another task"); return
        prepare(a.entry, item)
        out = pathlib.Path(os.environ.get("RUNNER_TEMP", "/tmp")) / f"run-{item['id']}-{item['tries']}"
        print(f"::group::{item['id']}", flush=True)
        # The kit's output holds no key values. Its run folder is never uploaded.
        cmd = ["uv", "run", "python", "eval/run.py", str(a.entry), "--env-file", str(a.env_file), "--tasks", item["task"], "--trials", "1", "--attempts", "1", "--no-export", "--out", str(out)]
        try: subprocess.run(cmd, cwd=a.kit, timeout=min(TASK_SEC, JOB_SEC - spent), check=False)
        except subprocess.TimeoutExpired: print("stopped at the job's time limit")
        print("::endgroup::", flush=True)
        status, result = record(item, out)
        if status == "done":
            item["status"] = "done"
            RESULTS.mkdir(exist_ok=True)
            (RESULTS / f"{item['id']}.json").write_text(json.dumps(result, indent=1) + "\n")
            keep_artifacts(item, out)
        elif status == "quota":
            q["quota_day"][item["model"]] = pacific_day(); item["note"] = "daily quota reached; will run again"
            item["quota_stops"] = item.get("quota_stops", 0) + 1
        else:
            item["tries"] += 1; item["note"] = result["why"]
            if item["tries"] >= MAX_TRIES: item["status"] = "failed"
        save(q); commit(f"{item['id']}: {status}")
        print(f"::notice::{item['id']}: {status} {result.get('score', '')}")
        shutil.rmtree(out, ignore_errors=True)
        subprocess.run("docker container prune -f >/dev/null; docker network prune -f >/dev/null", shell=True, check=False)


def main():
    p = argparse.ArgumentParser(); s = p.add_subparsers(dest="cmd", required=True)
    x = s.add_parser("add")
    for n in ("tasks", "arm", "repeat", "sha", "model"): x.add_argument("--" + n, required=True)
    x = s.add_parser("run")
    for n in ("entry", "kit", "env-file"): x.add_argument("--" + n, type=pathlib.Path, required=True)
    a = p.parse_args()
    if a.cmd == "add":
        q = load(); add(q, a.tasks, a.arm, a.repeat, a.sha, a.model); save(q)
    else: run_queue(a)


if __name__ == "__main__": main()
