"""化验台档案。"""
from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth import current_user, require_roles
from db import audit, connect, row_to_dict, rows_to_list

router = APIRouter(prefix="/api/labs", tags=["labs"])


class BenchBody(BaseModel):
    code: str = Field(min_length=2, max_length=32)
    name: str
    location: str
    instrument: str
    status: str = "idle"
    note: str = ""


@router.get("")
def list_benches(user=Depends(current_user)):
    with connect() as conn:
        rows = conn.execute("SELECT * FROM lab_benches ORDER BY id").fetchall()
        out = []
        for r in rows:
            item = row_to_dict(r)
            busy = conn.execute(
                "SELECT COUNT(*) c FROM assay_runs WHERE bench_id=? AND status='running'", (r["id"],)
            ).fetchone()["c"]
            pending = conn.execute(
                "SELECT COUNT(*) c FROM assay_runs WHERE bench_id=? AND status='pending'", (r["id"],)
            ).fetchone()["c"]
            # 化验台位交割：仅完结戳齐全的 completed 跑次算交割就绪。
            done_ready = conn.execute(
                "SELECT COUNT(*) c FROM assay_runs a JOIN assay_done_stamps st ON st.assay_run_id=a.id "
                "WHERE a.bench_id=? AND a.status='completed' AND st.finished_at IS NOT NULL",
                (r["id"],),
            ).fetchone()["c"]
            item["running_assays"] = busy
            item["pending_assays"] = pending
            item["done_ready_assays"] = done_ready
            item["delivery_state"] = "交接就绪" if done_ready else ("在检" if busy else "空闲")
            out.append(item)
        return out


@router.get("/{bench_id}")
def get_bench(bench_id: int, user=Depends(current_user)):
    with connect() as conn:
        row = conn.execute("SELECT * FROM lab_benches WHERE id=?", (bench_id,)).fetchone()
        if not row:
            raise HTTPException(404, "化验台不存在")
        return row_to_dict(row)


@router.post("")
def upsert_bench(body: BenchBody, user=Depends(require_roles("admin"))):
    with connect() as conn:
        ex = conn.execute("SELECT id FROM lab_benches WHERE code=?", (body.code,)).fetchone()
        if ex:
            conn.execute(
                "UPDATE lab_benches SET name=?, location=?, instrument=?, status=?, note=? WHERE id=?",
                (body.name, body.location, body.instrument, body.status, body.note, ex["id"]),
            )
            audit(conn, user["username"], "lab.update", body.code, body.name)
            conn.commit()
            return get_bench(ex["id"], user)
        cur = conn.execute(
            "INSERT INTO lab_benches(code,name,location,instrument,status,note) VALUES(?,?,?,?,?,?)",
            (body.code, body.name, body.location, body.instrument, body.status, body.note),
        )
        audit(conn, user["username"], "lab.create", body.code, body.name)
        conn.commit()
        return get_bench(cur.lastrowid, user)


@router.post("/{bench_id}/calibrate")
def mark_calibrating(bench_id: int, user=Depends(require_roles("admin", "assayer"))):
    with connect() as conn:
        row = conn.execute("SELECT * FROM lab_benches WHERE id=?", (bench_id,)).fetchone()
        if not row:
            raise HTTPException(404, "化验台不存在")
        conn.execute("UPDATE lab_benches SET status='calibrating' WHERE id=?", (bench_id,))
        audit(conn, user["username"], "lab.calibrate", row["code"], "进入标定")
        conn.commit()
        return get_bench(bench_id, user)


@router.get("/{bench_id}/handover")
def bench_handover(bench_id: int, user=Depends(current_user)):
    """化验台位交割：交班附跑次状态表，未 done 跑次列明禁证。"""
    with connect() as conn:
        bench = conn.execute("SELECT * FROM lab_benches WHERE id=?", (bench_id,)).fetchone()
        if not bench:
            raise HTTPException(404, "化验台不存在")
        runs = conn.execute(
            "SELECT a.id, a.code, a.status, a.finished_at, st.id stamp_id, "
            "(SELECT COUNT(*) FROM grade_certs g WHERE g.assay_run_id=a.id "
            " AND g.cert_kind='official' AND g.status='active') official_certs "
            "FROM assay_runs a LEFT JOIN assay_done_stamps st ON st.assay_run_id=a.id "
            "WHERE a.bench_id=? ORDER BY a.id DESC",
            (bench_id,),
        ).fetchall()
        table = []
        for r in runs:
            done = bool(r["stamp_id"] and r["status"] == "completed" and r["finished_at"] is not None)
            table.append(
                {
                    "assay_run_id": r["id"],
                    "run_code": r["code"],
                    "status": r["status"],
                    "run_done": done,
                    "official_certs": r["official_certs"],
                    "grade_allowed": done and r["official_certs"] == 0,
                    "note": "可出证" if done and r["official_certs"] == 0 else "跑次未 done/已出证，禁止出证",
                }
            )
        return {
            "bench": row_to_dict(bench),
            "runs": table,
            "pending_runs": [t["run_code"] for t in table if not t["run_done"]],
            "signed_at": time.time(),
            "signed_by": user["username"],
        }