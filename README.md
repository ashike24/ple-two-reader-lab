# ple-two-reader-lab

Tests, workflows, results and plots for [ple-two-reader](https://github.com/ashike24/ple-two-reader), an entry for the PLE harness competition.

- `scripts/lab.py` runs queued dev tasks one at a time on GitHub Actions and records scores, times and token counts in `results/`.
- A run that stops on the free daily quota stays pending in `queue/queue.json`. It is not recorded as a score.
- Task files and raw logs are not stored here. Exported artifacts are stored without `trajectory.json`.
