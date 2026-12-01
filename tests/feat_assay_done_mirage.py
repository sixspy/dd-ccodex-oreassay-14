"""oreassay-14 · 完结卯槽 ②：总览不得把未完跑次证当齐套假绿（乙路径影子草案）。

失败测乙：总览把未完跑次正式证计入齐套 → cert_bundle_ok 假绿。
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

_TO_DB = ROOT / "data" / "test_assay_done_mirage.db"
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


def test_shadow_keeps_official_zone_zero(client):
    """乙路径：出证意图只落影子证草案，正式证区零改。"""
    h = _h(client)
    official_before = client.get("/api/dashboard", headers=h).json()["official_grade_certs"]
    shadow = client.post(
        "/api/grades/shadow",
        headers=h,
        json={
            "code": f"GC-SHADOW-{int(time.time() * 1000)}",
            "sample_id": 2,
            "assay_run_id": 5,
            "cu_grade": 21.8,
            "fe_grade": 17.5,
        },
    )
    assert shadow.status_code == 200, shadow.text
    assert shadow.json()["cert_kind"] == "shadow"
    assert shadow.json()["run_done"] is False
    official_after = client.get("/api/dashboard", headers=h).json()["official_grade_certs"]
    assert official_after == official_before, "影子草案改动了正式证区"


def test_promote_shadow_blocked_until_run_done(client):
    """影子升正：跑次未 done 原子升正须拒，正式区零改。"""
    h = _h(client)
    scode = f"GC-SHADOW-P-{int(time.time() * 1000)}"
    shadow = client.post(
        "/api/grades/shadow",
        headers=h,
        json={"code": scode, "sample_id": 2, "assay_run_id": 5, "cu_grade": 21.8},
    ).json()
    before = client.get("/api/dashboard", headers=h).json()["official_grade_certs"]
    r = client.post(f"/api/grades/{shadow['id']}/promote", headers=h)
    assert r.status_code == 409, r.text
    assert client.get("/api/dashboard", headers=h).json()["official_grade_certs"] == before
    row = [g for g in client.get("/api/grades", headers=h).json() if g["id"] == shadow["id"]][0]
    assert row["cert_kind"] == "shadow", "升正被拒却改了证种"


def test_dashboard_flags_unfinished_run_cert_as_not_bundle(client):
    """总览假绿：未完跑次正式证不得计入齐套，必报预警。"""
    h = _h(client)
    # 制造一张「completed 但无完结戳」的跑次，并违规直插正式证模拟历史脏数据。
    with dbmod.connect() as conn:
        conn.execute(
            "UPDATE assay_runs SET status='completed', cu_pct=9.9, finished_at=NULL WHERE id=4"
        )
        conn.execute(
            "INSERT INTO grade_certs(code,sample_id,assay_run_id,cert_kind,status,cu_grade,"
            "fe_grade,au_grade,issued_at,issued_by,note) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (f"GC-STALE-{int(time.time() * 1000)}", 6, 4, "official", "active", 9.9, 0, 0, time.time(), "admin", "脏数据"),
        )
        conn.commit()
    d = client.get("/api/dashboard", headers=h).json()
    assert d["official_certs_unfinished_run"] >= 1, "未完跑次证未被识别"
    assert d["cert_bundle_ok"] is False, "总览把未完跑次证当齐套假绿"
    assert d["official_grade_certs"] > d["official_certs_certified"]


def test_dashboard_bundle_ok_when_all_runs_done(client):
    """干净库：正式证全部绑完结戳时齐套为真。"""
    h = _h(client)
    with dbmod.connect() as conn:
        conn.execute("DELETE FROM grade_certs WHERE code LIKE 'GC-STALE-%'")
        conn.execute("UPDATE assay_runs SET status='running', finished_at=NULL WHERE id=4")
        conn.commit()
    d = client.get("/api/dashboard", headers=h).json()
    assert d["official_certs_unfinished_run"] == 0
    assert d["cert_bundle_ok"] is True
    assert d["assay_run_blocked_grade"] >= 1
