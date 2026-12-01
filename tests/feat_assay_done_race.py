"""oreassay-14 · 完结卯槽 ③：双会话对打 race_assay_done_grade。

争用占位键「跑次出证互斥」：败方只痕，证册不动；未完结跑次双抢不得双成。
"""
from __future__ import annotations

import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PYTHONPATH", str(ROOT / "backend"))

import db as dbmod

_TO_DB = ROOT / "data" / "test_assay_done_race.db"
dbmod.DB_PATH = _TO_DB
if _TO_DB.exists():
    _TO_DB.unlink()

from app import app  # noqa: E402

LOCK_KEY = "跑次出证互斥"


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


def _official_count():
    with dbmod.connect() as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM grade_certs WHERE cert_kind='official' AND status='active'"
        ).fetchone()[0]


def _force_release(key: str) -> None:
    with dbmod.connect() as conn:
        conn.execute(
            "INSERT INTO lock_events(code,resource_key,holder,action,reason,created_at) "
            "VALUES(?,?,?,?,?,?)",
            (f"LKR-RACE-{os.urandom(4).hex()}", key, "race-fixture", "release", "", time.time()),
        )
        conn.commit()


def _contention_rows():
    with dbmod.connect() as conn:
        return conn.execute(
            "SELECT * FROM lock_events WHERE action='contend_lost' ORDER BY id DESC"
        ).fetchall()


def _make_done_run(client, h) -> int:
    run = client.post(
        "/api/assays",
        headers=h,
        json={"code": f"ASY-RACE-{int(time.time() * 1000)}", "sample_id": 6, "bench_id": 3},
    )
    assert run.status_code == 200, run.text
    rid = run.json()["id"]
    done = client.post(f"/api/assays/{rid}/complete", headers=h, json={"cu_pct": 18.8, "fe_pct": 13.1})
    assert done.status_code == 200, done.text
    return rid


def test_race_assay_done_grade_lock_held_by_other(client):
    """持有者占位时出证：整笔拒写，证册不动，败方留痕。"""
    h_assayer = _h(client)
    h_admin = _h(client, "admin", "admin123")
    _force_release(LOCK_KEY)
    rid = _make_done_run(client, h_assayer)

    got = client.post("/api/locks/acquire", headers=h_admin, json={"resource_key": LOCK_KEY, "reason": "双会话对打"})
    assert got.status_code == 200, got.text
    before = _official_count()
    lost_before = len(_contention_rows())

    r = client.post(
        "/api/grades/official",
        headers=h_assayer,
        json={"code": f"GC-RACE-HELD-{int(time.time() * 1000)}", "sample_id": 6, "assay_run_id": rid},
    )
    assert r.status_code == 409, r.text
    assert "跑次出证互斥" in r.text
    assert _official_count() == before, "争用败方改动了证册"
    rows = _contention_rows()
    assert len(rows) == lost_before + 1
    assert rows[0]["resource_key"] == LOCK_KEY
    assert rows[0]["holder"] == "assayer"

    # 败阵只痕：无正式证审计、无 official 变更
    with dbmod.connect() as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM audit_logs WHERE action='grade.official' AND detail LIKE '%跑次%' "
            "AND target LIKE 'GC-RACE-HELD-%'"
        ).fetchone()[0] == 0

    client.post("/api/locks/release", headers=h_admin, json={"resource_key": LOCK_KEY})


def test_race_assay_done_grade_two_sessions_double_issue(client):
    """双会话同跑次双抢出证：只许单成，正式证恰增一张。"""
    h1 = _h(client)
    h2 = _h(client, "admin", "admin123")
    _force_release(LOCK_KEY)
    rid = _make_done_run(client, h1)
    before = _official_count()
    code1 = f"GC-RACE-A-{int(time.time() * 1000)}"
    code2 = f"GC-RACE-B-{int(time.time() * 1000)}"

    def shoot(h, code):
        return client.post(
            "/api/grades/official",
            headers=h,
            json={"code": code, "sample_id": 6, "assay_run_id": rid},
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(shoot, h1, code1)
        f2 = pool.submit(shoot, h2, code2)
        codes = sorted([f1.result(), f2.result()])

    assert codes.count(200) == 1, f"跑次出证互斥无锁双成：{codes}"
    assert _official_count() == before + 1
    with dbmod.connect() as conn:
        stamped = conn.execute(
            "SELECT COUNT(*) FROM grade_certs g JOIN assay_done_stamps st ON st.assay_run_id=g.assay_run_id "
            "WHERE g.assay_run_id=? AND g.cert_kind='official' AND g.status='active' AND st.finished_at IS NOT NULL",
            (rid,),
        ).fetchone()[0]
    assert stamped == 1, "正式证未与完结戳双写联查"


def test_race_assay_done_grade_pending_run_double_shoot(client):
    """未完跑次双抢：两边都不得落正式证。"""
    h1 = _h(client)
    h2 = _h(client, "admin", "admin123")
    _force_release(LOCK_KEY)
    before = _official_count()

    def shoot(h, tag):
        return client.post(
            "/api/grades/official",
            headers=h,
            json={"code": f"GC-RACE-P-{tag}-{int(time.time() * 1000)}", "sample_id": 6, "assay_run_id": 4},
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(shoot, h1, "A")
        f2 = pool.submit(shoot, h2, "B")
        codes = sorted([f1.result(), f2.result()])

    assert codes == [409, 409], f"未完跑次双抢出现成功：{codes}"
    assert _official_count() == before
