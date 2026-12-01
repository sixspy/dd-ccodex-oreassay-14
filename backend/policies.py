"""业务写路径策略 — 封样、品位证、扣湿、交割、发运。"""
from __future__ import annotations

import os
import sqlite3
import time

from fastapi import HTTPException

from locks import holder_of, try_acquire


def require_lot_open(conn: sqlite3.Connection, lot_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM ore_lots WHERE id=?", (lot_id,)).fetchone()
    if not row:
        raise HTTPException(404, "矿批不存在")
    if row["status"] not in ("open", "assaying", "settling"):
        raise HTTPException(409, f"矿批状态为 {row['status']}，不可继续取样封样")
    return row


def require_sample_sealed(conn: sqlite3.Connection, sample_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM sample_seals WHERE id=?", (sample_id,)).fetchone()
    if not row:
        raise HTTPException(404, "矿样不存在")
    if row["status"] != "sealed":
        raise HTTPException(409, "须先封样冻结方可出具正式品位证")
    return row


def count_official_certs(conn: sqlite3.Connection) -> int:
    return conn.execute(
        "SELECT COUNT(*) c FROM grade_certs WHERE cert_kind='official' AND status='active'"
    ).fetchone()["c"]


RUN_DONE_LOCK = "跑次出证互斥"


def run_done_stamp(conn: sqlite3.Connection, assay_run_id: int) -> sqlite3.Row | None:
    """化验跑次完结戳：须已写 finished_at，且戳值与之双写一致。"""
    return conn.execute(
        "SELECT * FROM assay_done_stamps WHERE assay_run_id=? ORDER BY id DESC LIMIT 1",
        (assay_run_id,),
    ).fetchone()


def require_run_done(conn: sqlite3.Connection, assay_run_id: int) -> sqlite3.Row:
    """跑次完结闸：未 done 不得触证。"""
    run = conn.execute("SELECT * FROM assay_runs WHERE id=?", (assay_run_id,)).fetchone()
    if not run:
        raise HTTPException(404, "化验跑次不存在")
    if run["status"] in ("pending", "running"):
        raise HTTPException(409, f"化验跑次 {run['code']} 未完结（{run['status']}），禁止出证")
    if run["status"] != "completed":
        raise HTTPException(409, f"化验跑次 {run['code']} 状态为 {run['status']}，禁止出证")
    stamp = run_done_stamp(conn, assay_run_id)
    if not stamp:
        raise HTTPException(409, f"化验跑次 {run['code']} 缺完结戳，禁止出证")
    if run["finished_at"] is None or float(stamp["finished_at"]) != float(run["finished_at"]):
        raise HTTPException(409, f"化验跑次 {run['code']} 完结戳与跑次记录不一致，禁止出证")
    return stamp


def official_cert_for_run(conn: sqlite3.Connection, assay_run_id: int) -> sqlite3.Row | None:
    """一跑次一正式证：同跑次已有 active 正式证则不得再出。"""
    return conn.execute(
        "SELECT * FROM grade_certs WHERE assay_run_id=? AND cert_kind='official' AND status='active' "
        "ORDER BY id DESC LIMIT 1",
        (assay_run_id,),
    ).fetchone()


def require_moisture_locked(conn: sqlite3.Connection, lot_id: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM moisture_cuts WHERE lot_id=? AND status='locked' ORDER BY id DESC LIMIT 1",
        (lot_id,),
    ).fetchone()
    if not row:
        raise HTTPException(409, "须先锁定扣湿系数方可回写交割吨位")
    return row


def require_official_grade(conn: sqlite3.Connection, lot_id: int) -> sqlite3.Row:
    row = conn.execute(
        """
        SELECT gc.* FROM grade_certs gc
        JOIN sample_seals ss ON ss.id = gc.sample_id
        WHERE ss.lot_id=? AND gc.cert_kind='official' AND gc.status='active'
        ORDER BY gc.id DESC LIMIT 1
        """,
        (lot_id,),
    ).fetchone()
    if not row:
        raise HTTPException(409, "须有有效正式品位证方可交割")
    return row


def require_settle_posted(conn: sqlite3.Connection, lot_id: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM settle_tonnes WHERE lot_id=? AND status='posted' ORDER BY id DESC LIMIT 1",
        (lot_id,),
    ).fetchone()
    if not row:
        raise HTTPException(409, "须先回写交割吨位方可发运放行")
    return row


def guard_write_path(
    conn: sqlite3.Connection,
    resource_key: str,
    holder: str,
    *,
    mandatory: bool = True,
) -> None:
    """争用关键写路径时尝试持有化验台锁。"""
    if not try_acquire(conn, resource_key, holder, "写路径守卫"):
        if mandatory:
            raise HTTPException(409, f"写路径资源被占用：{resource_key}")


def run_grade_lock_holder(conn: sqlite3.Connection) -> str | None:
    return holder_of(conn, RUN_DONE_LOCK)


def claim_run_grade_lock(conn: sqlite3.Connection, holder: str) -> str:
    """争用「跑次出证互斥」占位键。

    返回 `acquired`（本次新占位）/ `reentrant`（本就由本人持有）/ `lost`（败方只痕）。
    """
    if run_grade_lock_holder(conn) == holder:
        return "reentrant"
    if try_acquire(conn, RUN_DONE_LOCK, holder, "跑次出证互斥占位"):
        return "acquired"
    conn.execute(
        "INSERT INTO lock_events(code,resource_key,holder,action,reason,created_at) "
        "VALUES(?,?,?,?,?,?)",
        (
            f"LKQ-{int(time.time() * 1000) % 10_000_000:07d}-{os.urandom(2).hex()}",
            RUN_DONE_LOCK,
            holder,
            "contend_lost",
            "跑次出证互斥争用未中标",
            time.time(),
        ),
    )
    return "lost"