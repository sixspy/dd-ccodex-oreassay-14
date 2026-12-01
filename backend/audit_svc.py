"""审计日志只读。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from auth import current_user
from db import connect, row_to_dict, rows_to_list

router = APIRouter(prefix="/api/audit", tags=["audit"])


@router.get("")
def list_audit(
    user=Depends(current_user),
    action: str | None = Query(None),
    limit: int = Query(200, le=500),
):
    with connect() as conn:
        q = "SELECT * FROM audit_logs WHERE 1=1"
        args: list = []
        if action:
            q += " AND action LIKE ?"
            args.append(f"%{action}%")
        q += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        return rows_to_list(conn.execute(q, args).fetchall())


@router.get("/grade-runs")
def grade_run_audit(user=Depends(current_user), limit: int = Query(200, le=500)):
    """跑次出证联查：每张正式证对应跑次的完结戳状态。"""
    with connect() as conn:
        rows = conn.execute(
            "SELECT g.id cert_id, g.code cert_code, g.status cert_status, g.issued_at, g.issued_by, "
            "a.id run_id, a.code run_code, a.status run_status, a.finished_at run_finished_at, "
            "st.id stamp_id, st.finished_at stamp_finished_at, st.signed_by stamp_signed_by "
            "FROM grade_certs g "
            "LEFT JOIN assay_runs a ON a.id=g.assay_run_id "
            "LEFT JOIN assay_done_stamps st ON st.assay_run_id=g.assay_run_id "
            "WHERE g.cert_kind='official' ORDER BY g.id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        out = []
        for r in rows:
            item = row_to_dict(r)
            item["run_done"] = bool(
                item["stamp_id"]
                and item["run_status"] == "completed"
                and item["run_finished_at"] is not None
                and item["stamp_finished_at"] is not None
            )
            item["stamp_matches"] = bool(
                item["run_finished_at"] is not None
                and item["stamp_finished_at"] is not None
                and abs(float(item["run_finished_at"]) - float(item["stamp_finished_at"])) < 1e-6
            )
            item["verdict"] = "联查通过" if item["run_done"] and item["stamp_matches"] else "未完跑次出证异常"
            out.append(item)
        return out