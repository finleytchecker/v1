# V1 decision log
Kept here because Brain 2.0 (on the Mac) was out of reach from the cloud session. Copy these in with Brain 2.0/bin/add.py.

## Phase 1 (2026-11-25)
- Project named **V1** (it was "Tremor" in the brief). It lives in its own repo for now and moves into Brain 2.0/projects later.
- Run logs go to one SQLite file (`runs/v1.sqlite`) with 4 tables: runs, rounds, mistakes, credits.
- A module's status is the status of its latest run: idle (never run), running, finished or failed.
- Compute time = the sum of each run's wall-clock time. Claude credits are entered by hand on the dashboard.
- Loop limits live in `config/settings.yaml`: max 10 rounds, stop after 3 rounds without improvement, 15% final hold-out that the loop never sees.
- Dashboard: Streamlit with a black background, white text, base font 22px, for reading on a phone.

## Test vault (2026-12-26)
- Every new hold-out test goes through `vault/`: answers are sealed (encrypted, key outside the repo at ~/.v1_vault/key) together with the model settings, before any training.
- Training runs inside `vault.training()`. Opening the locked answers, the key, or a raw label file registered for the test is blocked and logged; hold-out IDs found in the training set are logged too.
- A caught run is VOID: outputs go to `vault/quarantine/`, a line goes to `vault/ALERTS.md` and `vault/violations.jsonl`, and the test shows NEEDS_RERUN until a clean run scores it.
- Only `vault.score()` decrypts answers. It refuses changed settings, and only the first score of a sealed test counts as honest (`vault/ledger.jsonl`, committed).
- Limit: this detects cheating inside the guarded Python process. It does not stop a separate program; the encrypted file is useless without the key.
