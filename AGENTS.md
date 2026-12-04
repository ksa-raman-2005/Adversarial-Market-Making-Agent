# Project rules (always apply)
- Commit after every meaningful step.
- Update and commit HANDOFF.md every milestone and every ~30 minutes.
- `make run` must always build and finish in under 3 minutes; verify after each milestone.
- Pin every dependency (lockfile + pinned Docker base image). No hardcoded or lookup-table logic.
- Repo schema: README.md, SUBMISSION.md, Dockerfile, src/, tests/ (plus Makefile, lockfile, docs/, HANDOFF.md).
- Never push after the Sunday 3:00 PM IST internal freeze (hard cutoff 5:00 PM IST).
- On "SUMMARIZE NOW" or a quota warning: stop, update + commit HANDOFF.md, print done / half-done / next step.
