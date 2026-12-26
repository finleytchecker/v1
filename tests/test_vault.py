import importlib
import json

import pandas as pd
import pytest


@pytest.fixture
def vault(tmp_path, monkeypatch):
    monkeypatch.setenv("V1_VAULT_KEY_FILE", str(tmp_path / "keydir" / "key"))
    import vault as v
    v = importlib.reload(v)
    for attr, sub in [("SEALED", "sealed"), ("LOCKED", "locked"), ("QUARANTINE", "q")]:
        monkeypatch.setattr(v, attr, tmp_path / sub)
    for attr, f in [("LEDGER", "ledger.jsonl"), ("VIOLATIONS", "viol.jsonl"), ("ALERTS", "ALERTS.md")]:
        monkeypatch.setattr(v, attr, tmp_path / f)
    return v


ANS = pd.DataFrame({"well": ["W9", "W9", "W8"], "label": [1, 0, 1]})
SET = {"model": "hgb", "seed": 0}
acc = lambda a, p: float((a["label"].values == p["label"].values).mean())


def test_clean_run_scores_honest(vault, tmp_path):
    vault.seal("t1", ANS, ["W9", "W8"], SET)
    blob = (tmp_path / "locked" / "t1.locked").read_bytes()
    assert b"W9" not in blob  # answers are encrypted at rest
    with vault.training("t1") as run:
        assert run.check_ids(["W1", "W2"])
    rec = vault.score(run, SET, ANS.assign(label=[1, 0, 0]), acc)
    assert rec["honest"] and abs(rec["score"] - 2 / 3) < 1e-9
    assert vault.status("t1") == "HONEST"


def test_opening_locked_answers_is_blocked_and_voids(vault, tmp_path):
    raw = tmp_path / "raw_labels.csv"; ANS.to_csv(raw, index=False)
    vault.seal("t2", ANS, ["W9", "W8"], SET, watch_paths=[raw])
    out = tmp_path / "model"; out.mkdir(); (out / "m.bin").write_text("x")
    with vault.training("t2", outputs=[out]) as run:
        with pytest.raises(vault.VaultViolation):
            open(raw).read()
    assert run.violations and (tmp_path / "ALERTS.md").exists()
    assert not out.exists() and any((tmp_path / "q").iterdir())  # quarantined
    with pytest.raises(vault.VaultViolation):
        vault.score(run, SET, ANS, acc)
    assert vault.status("t2") == "NEEDS_RERUN"
    with vault.training("t2") as run2:
        pass
    vault.score(run2, SET, ANS, acc)
    assert vault.status("t2") == "HONEST"


def test_test_ids_in_training_are_caught(vault):
    vault.seal("t3", ANS, ["W9", "W8"], SET)
    with vault.training("t3") as run:
        assert not run.check_ids(["W1", "W9"])
    assert vault.status("t3") == "NEEDS_RERUN"


def test_changed_settings_refused_and_rescore_flagged(vault):
    vault.seal("t4", ANS, ["W9"], SET)
    with vault.training("t4") as run:
        pass
    with pytest.raises(vault.VaultViolation):
        vault.score(run, {**SET, "seed": 1}, ANS, acc)
    vault.score(run, SET, ANS, acc)
    r2 = vault.score(run, SET, ANS, acc)
    assert not r2["honest"] and vault.status("t4") == "RESCORED"


def test_key_and_tampering(vault, tmp_path):
    vault.seal("t5", ANS, ["W9"], SET)
    with vault.training("t5") as run:
        with pytest.raises(vault.VaultViolation):
            open(tmp_path / "keydir" / "key").read()
    p = tmp_path / "locked" / "t5.locked"; p.write_bytes(p.read_bytes() + b"x")
    with vault.training("t5") as run2:
        pass
    with pytest.raises(vault.VaultViolation):
        vault.score(run2, SET, ANS, acc)
    with pytest.raises(FileExistsError):
        vault.seal("t5", ANS, ["W9"], SET)
