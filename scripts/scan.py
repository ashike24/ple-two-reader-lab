"""Looks for secrets and private emails in a repo's files and full history. Prints names, never values."""
import os, re, subprocess, sys
bad = 0
for repo in sys.argv[1:]:
    g = lambda *a: subprocess.run(["git", "-C", repo, *a], capture_output=True).stdout
    blobs = {l.split(b" ")[0]: l.split(b" ", 1)[-1] for l in g("rev-list", "--objects", "--all").splitlines()}
    texts = [(n, g("cat-file", "-p", h.decode())) for h, n in blobs.items()] + [("(commit log)", g("log", "--all", "--format=%an %ae %cn %ce %B"))]
    tests = {k: re.escape(os.environ[k].encode()) for k in ("GEMINI_API_KEY", "HF_TOKEN") if os.environ.get(k)}
    tests |= {"key pattern": rb"AIza[0-9A-Za-z_\-]{35}|hf_[A-Za-z0-9]{30,}|gh[opsu]_[A-Za-z0-9]{30,}|-----BEGIN [A-Z ]*PRIVATE KEY", "email": rb"[\w.]*ashik[\w.]*@(gmail|iitk)[\w.]*"}
    for name, data in texts:
        for k, pat in tests.items():
            if re.search(pat, data): bad += 1; print("FOUND", k, "in", repo, name.decode("utf-8", "replace"))
    print(repo, "scanned", len(texts), "objects")
sys.exit(bool(bad))
