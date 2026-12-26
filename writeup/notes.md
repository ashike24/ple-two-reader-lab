# Facts for the Writeup (each one observed in this project)
- Free tier, one project: gemini-4-hydrogen allows 5 requests/min and 20 requests/day (429 quotaIds, 2026-12-26). gemini-3.5-flash-lite allows 15/min.
- Pi 1.1.0 lists "quota exceeded" as non-retryable (pi-ai/dist/utils/retry.js), so one per-minute 429 ends a run. The harness's proxy waits instead.
- First attempt at read-only readers failed: not registering the write/edit tools exposed Pi's built-in ones. The end-to-end test caught it; --exclude-tools fixed it.
- "MW" and "mW" compared equal until a unit test caught it.
- Judge: the entry's own model (JUDGE_* unset), so rubric scores are not comparable with the official judge.
- No dev-task score exists yet.
