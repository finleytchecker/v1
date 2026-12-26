"""Test vault: keeps hold-out answers locked away and records whether a test was honest.

How it works
------------
1. seal(): the answer labels for a hold-out test are encrypted with a key kept OUTSIDE the repo
   (~/.v1_vault/key, or $V1_VAULT_KEY_FILE). The repo only keeps a manifest: hashes of the test IDs
   (wells, sites, days), a hash of the encrypted file, and a hash of the model settings that were
   written down before the test.
2. training(): a guard around model building. While it is active, Python's audit hook watches
   every file open. Opening the locked answers, the key, or any raw label source registered for the
   test is BLOCKED and logged as a violation.
   check_ids() compares the training IDs against the sealed test IDs (by hash): any overlap is a
   violation too.
3. score(): the only code that decrypts the answers. It refuses to run if the guarded run had a
   violation, or if the settings differ from the ones sealed beforehand. Every score is appended to
   vault/ledger.jsonl, which is committed to git, so a score can't be quietly re-done.
4. A violation voids the run: it is written to vault/violations.jsonl and vault/ALERTS.md, the run's
   outputs are moved to vault/quarantine/, and the test is marked NEEDS_RERUN until a clean run
   scores it.

This DETECTS cheating; it does not make cheating impossible. It catches code in the guarded Python
process. A separate program could still read the encrypted file, but without the key it holds only
noise, and the key never lives in the repo.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import sys
import time
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
SEALED = ROOT / "sealed"
LEDGER = ROOT / "ledger.jsonl"
VIOLATIONS = ROOT / "violations.jsonl"
ALERTS = ROOT / "ALERTS.md"
QUARANTINE = ROOT / "quarantine"
LOCKED = REPO / "data" / "vault"  # encrypted answers; data/ is gitignored


class VaultViolation(PermissionError):
    pass


# ---------- small helpers ----------
def _key_file() -> Path:
    return Path(os.environ.get("V1_VAULT_KEY_FILE", Path.home() / ".v1_vault" / "key"))


def _key() -> bytes:
    from cryptography.fernet import Fernet
    kf = _key_file()
    if not kf.exists():
        kf.parent.mkdir(parents=True, exist_ok=True)
        kf.write_bytes(Fernet.generate_key())
        os.chmod(kf, 0o600)
    return kf.read_bytes()


def _h(x) -> str:
    if not isinstance(x, (bytes, bytearray)):
        x = json.dumps(x, sort_keys=True, default=str).encode()
    return hashlib.sha256(x).hexdigest()


def _id_hash(name: str, i) -> str:
    return _h(f"{name}|{i}".encode())


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _append(path: Path, rec: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as f:
        f.write(json.dumps(rec, sort_keys=True) + "\n")


def _manifest(name: str) -> dict:
    p = SEALED / f"{name}.json"
    if not p.exists():
        raise KeyError(f"no sealed test called {name!r}")
    return json.loads(p.read_text())


def _rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


# ---------- 1. seal ----------
def seal(name: str, answers, test_ids, settings: dict, watch_paths=(), note: str = "") -> dict:
    """Lock a hold-out test. answers: a pandas DataFrame (or anything JSON-able) holding the true
    labels. test_ids: the wells/sites/days that make up the hold-out. settings: the model settings,
    fixed now, before any score. watch_paths: raw files that contain these answers (for example the
    original label CSV); opening them during training counts as cheating."""
    from cryptography.fernet import Fernet
    if (SEALED / f"{name}.json").exists():
        raise FileExistsError(f"{name!r} is already sealed; seal a new name instead of re-sealing")
    if hasattr(answers, "to_parquet"):
        buf = io.BytesIO(); answers.to_pickle(buf, compression=None); raw = b"pd:" + buf.getvalue()
    else:
        raw = b"js:" + json.dumps(answers, default=str).encode()
    blob = Fernet(_key()).encrypt(raw)
    LOCKED.mkdir(parents=True, exist_ok=True)
    (LOCKED / f"{name}.locked").write_bytes(blob)
    man = {
        "name": name, "sealed_at": _now(), "note": note,
        "test_id_hashes": sorted(_id_hash(name, i) for i in test_ids),
        "n_test_ids": len(set(test_ids)),
        "locked_sha256": _h(blob),
        "settings_sha256": _h(settings), "settings": settings,
        "watch_paths": [str(Path(p).resolve()) for p in watch_paths],
    }
    SEALED.mkdir(parents=True, exist_ok=True)
    (SEALED / f"{name}.json").write_text(json.dumps(man, indent=1, sort_keys=True))
    _append(LEDGER, {"t": _now(), "test": name, "event": "SEALED", "settings_sha256": man["settings_sha256"]})
    return man


# ---------- 2. guarded training ----------
_ACTIVE: list = []  # stack of running guards


def _protected(man: dict) -> list[str]:
    return [str((LOCKED).resolve()), str(_key_file().resolve().parent)] + man["watch_paths"]


def _audit(event, args):
    if event != "open" or not _ACTIVE or not args:
        return
    p = args[0]
    if not isinstance(p, (str, bytes, os.PathLike)):
        return
    try:
        p = os.path.realpath(os.fsdecode(p))
    except Exception:
        return
    g = _ACTIVE[-1]
    for bad in g["protected"]:
        if p == bad or p.startswith(bad.rstrip(os.sep) + os.sep):
            g["run"].violation(f"opened locked file during training: {p}")
            raise VaultViolation(f"vault: {p} is locked during training of {g['run'].name!r}")


_HOOKED = False


class Run:
    def __init__(self, name: str, outputs=()):
        self.name, self.outputs = name, [Path(o) for o in outputs]
        self.man = _manifest(name)
        self.violations: list[str] = []
        self.id = f"{name}-{int(time.time()*1000)}"

    def violation(self, why: str):
        self.violations.append(why)
        rec = {"t": _now(), "test": self.name, "run": self.id, "why": why}
        _append(VIOLATIONS, rec)
        _append(LEDGER, {**rec, "event": "VIOLATION"})
        new = not ALERTS.exists()
        with open(ALERTS, "a") as f:
            if new:
                f.write("# Vault alerts: runs caught touching locked answers\n\n")
            f.write(f"- **{rec['t']}** `{self.name}` run `{self.id}`: {why}. Result VOID, re-run needed.\n")

    def check_ids(self, train_ids):
        """Call with every ID used for training (wells, sites, days...)."""
        sealed = set(self.man["test_id_hashes"])
        leaked = sorted({str(i) for i in train_ids if _id_hash(self.name, i) in sealed})
        if leaked:
            self.violation(f"{len(leaked)} hold-out IDs found in the training set: {leaked[:10]}")
        return not leaked


@contextmanager
def training(name: str, outputs=()):
    """with vault.training("kgs_core_v3", outputs=[model_dir]) as run:
           run.check_ids(train_wells); fit the model here"""
    global _HOOKED
    if not _HOOKED:
        sys.addaudithook(_audit); _HOOKED = True
    run = Run(name, outputs)
    _ACTIVE.append({"run": run, "protected": _protected(run.man)})
    _append(LEDGER, {"t": _now(), "test": name, "run": run.id, "event": "TRAINING_START"})
    try:
        yield run
    finally:
        _ACTIVE.pop()
        if run.violations:
            q = QUARANTINE / run.id
            for o in run.outputs:
                if o.exists():
                    q.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(o), q / o.name)
            _append(LEDGER, {"t": _now(), "test": name, "run": run.id, "event": "VOID",
                             "quarantined": str(q) if run.outputs else None})
        else:
            _append(LEDGER, {"t": _now(), "test": name, "run": run.id, "event": "TRAINING_CLEAN"})


# ---------- 3. scoring ----------
def _unlock(name: str):
    from cryptography.fernet import Fernet
    man = _manifest(name)
    blob = (LOCKED / f"{name}.locked").read_bytes()
    if _h(blob) != man["locked_sha256"]:
        raise VaultViolation(f"locked answers for {name!r} were changed after sealing")
    raw = Fernet(_key()).decrypt(blob)
    if raw[:3] == b"pd:":
        import pandas as pd
        return pd.read_pickle(io.BytesIO(raw[3:]), compression=None)
    return json.loads(raw[3:])


def score(run: Run, settings: dict, predictions, metric):
    """metric(answers, predictions) -> float. Only here are the answers decrypted."""
    if _ACTIVE:
        raise VaultViolation("score() called inside training(); finish training first")
    if run.violations:
        raise VaultViolation(f"run {run.id} broke the vault rules; result VOID, re-run needed")
    man = run.man
    if _h(settings) != man["settings_sha256"]:
        _append(LEDGER, {"t": _now(), "test": run.name, "run": run.id, "event": "REFUSED",
                         "why": "settings differ from the sealed ones"})
        raise VaultViolation("settings differ from the ones sealed before the test (post-hoc tuning)")
    pred_hash = _h(predictions.to_csv(index=False).encode() if hasattr(predictions, "to_csv") else predictions)
    prior = [r for r in _rows(LEDGER) if r.get("test") == run.name and r.get("event") == "SCORED"]
    value = float(metric(_unlock(run.name), predictions))
    rec = {"t": _now(), "test": run.name, "run": run.id, "event": "SCORED", "score": value,
           "settings_sha256": man["settings_sha256"], "predictions_sha256": pred_hash,
           "attempt": len(prior) + 1, "honest": len(prior) == 0}
    _append(LEDGER, rec)
    return rec


# ---------- 4. status ----------
def status(name: str) -> str:
    """HONEST (first clean score), RESCORED (scored more than once: only attempt 1 counts),
    NEEDS_RERUN (last run was void), SEALED (not scored yet)."""
    ev = [r for r in _rows(LEDGER) if r.get("test") == name]
    last_void = max((i for i, r in enumerate(ev) if r["event"] == "VOID"), default=-1)
    scores = [i for i, r in enumerate(ev) if r["event"] == "SCORED"]
    if last_void > max(scores, default=-1):
        return "NEEDS_RERUN"
    if not scores:
        return "SEALED"
    return "HONEST" if len(scores) == 1 else "RESCORED"


def report() -> str:
    lines = []
    for p in sorted(SEALED.glob("*.json")):
        n = p.stem
        ev = [r for r in _rows(LEDGER) if r.get("test") == n]
        first = next((r for r in ev if r["event"] == "SCORED"), None)
        nv = sum(r["event"] == "VIOLATION" for r in ev)
        lines.append(f"{n}: {status(n)}" + (f", honest score {first['score']:.3f}" if first else "")
                     + (f", {nv} violation(s) caught" if nv else ""))
    return "\n".join(lines) or "no sealed tests"


if __name__ == "__main__":
    print(report())
