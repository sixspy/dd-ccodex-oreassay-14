"""oreassay-14 · 完结卯槽 ①：化验跑次未完成禁止出证（甲路径整笔拒写）。

失败测甲：pending/running 跑次仍可出正式证 → 证册正式行增。
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PYTHONPATH", str(ROOT / "backend"))

import db as dbmod

_TO_DB = ROOT / "data" / "test_assay_done.db"
dbmod.DB_PATH = _TO_DB
if _TO_DB.exists():
    _TO_DB.unlink()

from app import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    """独占库文件：各模块前先切库，收尾恢复，避免与既有冒烟套件串库。"""
    prev = dbmod.DB_PATH
    dbmod.DB_PATH = _TO_DB
    if _TO_DB.exists():
        _TO_DB.unlink()
    dbmod.init_db()
    try:
        with TestClient(app) as c:
            yield c
    finally:
        dbmod.DB_PATH = prev


def _h(client, user="assayer", password="assay123"):
    r = client.post("/api/auth/login", json={"username": user, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _official_active(client, h):
    rows = client.get("/api/grades", headers=h).json()
    return [g for g in rows if g["cert_kind"] == "official" and g["status"] == "active"]


def _evidence(client, h, code):
    with dbmod.connect() as conn:
        row = conn.execute("SELECT * FROM grade_certs WHERE code=?", (code,)).fetchone()
        stamps = conn.execute(
            "SELECT * FROM audit_logs WHERE action='grade.official' AND target=?", (code,)
        ).fetchall()
        changes = conn.execute(
            "SELECT * FROM change_history WHERE entity_type='grade_certs' AND field_name='cert_kind' "
            "AND new_value='official' AND entity_id IN "
            "(SELECT id FROM grade_certs WHERE code=?)",
            (code,),
        ).fetchall()
    return {"row": dbmod.row_to_dict(row) if row else None, "audits": len(stamps), "changes": len(changes)}


@pytest.mark.parametrize(
    "sample_id,run_id,run_status",
    [
        (6, 4, "running"),   # ASY-FE-104 在检
        (6, 99, None),       # 不存在的跑次
    ],
)
def test_pending_or_running_run_refused(client, sample_id, run_id, run_status):
    """未完成 ASY 不得触证：整笔拒写，正式行零增，无审计/变更痕迹。"""
    h = _h(client)
    code = f"GC-DONE-FAIL-{int(time.time() * 1000)}"
    before = len(_official_active(client, h))
    r = client.post(
        "/api/grades/official",
        headers=h,
        json={"code": code, "sample_id": sample_id, "assay_run_id": run_id, "cu_grade": 20.0},
    )
    assert r.status_code in (404, 409), r.text
    after = len(_official_active(client, h))
    assert after == before, "未完跑次出证导致正式证行增加"
    ev = _evidence(client, h, code)
    assert ev["row"] is None, "拒写却落了证行（半成品证）"
    assert ev["audits"] == 0 and ev["changes"] == 0, "拒写却留出证痕迹"


def test_pending_run_with_unsealed_sample_still_refused(client):
    """样本未封样亦不得借跑次未完出正式证（双闸独立）。"""
    h = _h(client)
    code = f"GC-DONE-FAIL2-{int(time.time() * 1000)}"
    before = len(_official_active(client, h))
    r = client.post(
        "/api/grades/official",
        headers=h,
        json={"code": code, "sample_id": 2, "assay_run_id": 5, "cu_grade": 21.0},
    )
    assert r.status_code == 409, r.text
    assert len(_official_active(client, h)) == before
    assert _evidence(client, h, code)["row"] is None


def test_completed_run_without_stamp_refused(client):
    """completed 但缺完结戳的跑次同样禁证（完结戳与证册双写联查）。"""
    h = _h(client)
    with dbmod.connect() as conn:
        conn.execute(
            "UPDATE assay_runs SET status='completed', cu_pct=1.0, finished_at=NULL WHERE id=4"
        )
        conn.commit()
    code = f"GC-DONE-NOSTAMP-{int(time.time() * 1000)}"
    before = len(_official_active(client, h))
    r = client.post(
        "/api/grades/official",
        headers=h,
        json={"code": code, "sample_id": 6, "assay_run_id": 4, "cu_grade": 1.0},
    )
    assert r.status_code == 409, r.text
    assert len(_official_active(client, h)) == before
    assert _evidence(client, h, code)["row"] is None


def test_done_run_issues_exactly_one_official(client):
    """跑次 done 后可出证，且同跑次二次出证拒绝。"""
    h = _h(client)
    run = client.post(
        "/api/assays",
        headers=h,
        json={"code": f"ASY-DONE-{int(time.time() * 1000)}", "sample_id": 6, "bench_id": 3},
    )
    assert run.status_code == 200, run.text
    rid = run.json()["id"]
    done = client.post(
        f"/api/assays/{rid}/complete",
        headers=h,
        json={"cu_pct": 19.5, "fe_pct": 14.2},
    )
    assert done.status_code == 200, done.text
    stamp = client.get(f"/api/assays/{rid}/stamp", headers=h)
    assert stamp.status_code == 200, stamp.text
    assert stamp.json()["assay_run_id"] == rid
    assert stamp.json()["finished_at"] == done.json()["finished_at"]

    code = f"GC-DONE-OK-{int(time.time() * 1000)}"
    before = len(_official_active(client, h))
    r = client.post(
        "/api/grades/official",
        headers=h,
        json={"code": code, "sample_id": 6, "assay_run_id": rid},
    )
    assert r.status_code == 200, r.text
    assert r.json()["run_done"] is True
    assert len(_official_active(client, h)) == before + 1

    dup = client.post(
        "/api/grades/official",
        headers=h,
        json={"code": code + "-X", "sample_id": 6, "assay_run_id": rid},
    )
    assert dup.status_code == 409, dup.text
    assert len(_official_active(client, h)) == before + 1

    audit = client.get("/api/audit/grade-runs", headers=h).json()
    mine = [a for a in audit if a["cert_code"] == code]
    assert mine and mine[0]["run_done"] is True and mine[0]["verdict"] == "联查通过"
