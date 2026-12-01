"""品位证出具 — 化验跑次完结闸（oreassay-14）。"""
from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth import current_user, require_roles
from db import audit, begin_write, connect, row_to_dict, rows_to_list, record_change
from policies import (
    RUN_DONE_LOCK,
    claim_run_grade_lock,
    count_official_certs,
    official_cert_for_run,
    require_run_done,
    run_done_stamp,
)
from locks import release

router = APIRouter(prefix="/api/grades", tags=["grades"])

# 完结卯槽：本跑次完结闸只认「跑次 done + 完结戳」，不混退样复检开新跑次。
# 中控取舍（甲）：跑次未完结却出证，整笔拒写，证册正式行保持空白。


class GradeBody(BaseModel):
    code: str = Field(min_length=2, max_length=32)
    sample_id: int
    assay_run_id: int
    cu_grade: float = 0
    fe_grade: float = 0
    au_grade: float = 0
    note: str = ""


@router.get("")
def list_grades(user=Depends(current_user)):
    with connect() as conn:
        rows = conn.execute(
            "SELECT g.*, s.code sample_code, a.code run_code, a.status run_status, "
            "a.finished_at run_finished_at, st.id stamp_id, st.finished_at stamp_finished_at "
            "FROM grade_certs g "
            "JOIN sample_seals s ON s.id=g.sample_id "
            "LEFT JOIN assay_runs a ON a.id=g.assay_run_id "
            "LEFT JOIN assay_done_stamps st ON st.assay_run_id=g.assay_run_id "
            "ORDER BY g.id DESC"
        ).fetchall()
        out = rows_to_list(rows)
        for item in out:
            item["run_done"] = bool(
                item["stamp_id"]
                and item["run_status"] == "completed"
                and item["run_finished_at"] is not None
                and item["stamp_finished_at"] is not None
            )
        return out


@router.get("/stamps")
def list_done_stamps(user=Depends(current_user)):
    with connect() as conn:
        return rows_to_list(
            conn.execute("SELECT * FROM assay_done_stamps ORDER BY id DESC LIMIT 200").fetchall()
        )


@router.get("/{cert_id}")
def get_grade(cert_id: int, user=Depends(current_user)):
    with connect() as conn:
        row = conn.execute("SELECT * FROM grade_certs WHERE id=?", (cert_id,)).fetchone()
        if not row:
            raise HTTPException(404, "品位证不存在")
        data = row_to_dict(row)
        stamp = run_done_stamp(conn, row["assay_run_id"]) if row["assay_run_id"] else None
        run = (
            conn.execute("SELECT status, finished_at FROM assay_runs WHERE id=?", (row["assay_run_id"],)).fetchone()
            if row["assay_run_id"]
            else None
        )
        data["run_done"] = bool(
            stamp
            and run is not None
            and run["status"] == "completed"
            and run["finished_at"] is not None
            and stamp["finished_at"] is not None
        )
        return data


@router.post("/official")
def issue_grade_cert(body: GradeBody, user=Depends(require_roles("assayer", "admin"))):
    """化验跑次未完结禁止出证；未封样正式证零增。"""
    with connect() as conn:
        begin_write(conn)
        # 段序：先争用「跑次出证互斥」占位键，后核口径；败方只痕，证册不动。
        claim = claim_run_grade_lock(conn, user["username"])
        if claim == "lost":
            conn.commit()
            raise HTTPException(409, f"跑次出证互斥未中标：{RUN_DONE_LOCK} 被占用，正式证未写入")
        try:
            sample = conn.execute(
                "SELECT * FROM sample_seals WHERE id=?", (body.sample_id,)
            ).fetchone()
            if not sample:
                raise HTTPException(404, "矿样不存在")
            before = count_official_certs(conn)
            if sample["status"] != "sealed":
                after = count_official_certs(conn)
                if after != before:
                    raise HTTPException(500, "正式证计数异常")
                raise HTTPException(409, "须先封样冻结方可出具正式品位证")
            assay = conn.execute(
                "SELECT * FROM assay_runs WHERE id=?", (body.assay_run_id,)
            ).fetchone()
            if not assay or assay["sample_id"] != body.sample_id:
                raise HTTPException(404, "化验单与样品不匹配")
            # 跑次完结闸：未完成 ASY 不得触证。
            require_run_done(conn, body.assay_run_id)
            if official_cert_for_run(conn, body.assay_run_id):
                raise HTTPException(409, "该化验跑次已出正式证，不得重复出证")
            if conn.execute("SELECT id FROM grade_certs WHERE code=?", (body.code,)).fetchone():
                raise HTTPException(409, "证号重复")
            cu = body.cu_grade if body.cu_grade else (assay["cu_pct"] or 0)
            fe = body.fe_grade if body.fe_grade else (assay["fe_pct"] or 0)
            au = body.au_grade if body.au_grade else (assay["au_gpt"] or 0)
            cur = conn.execute(
                "INSERT INTO grade_certs(code,sample_id,assay_run_id,cert_kind,status,cu_grade,fe_grade,au_grade,"
                "issued_at,issued_by,note) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    body.code,
                    body.sample_id,
                    body.assay_run_id,
                    "official",
                    "active",
                    cu,
                    fe,
                    au,
                    time.time(),
                    user["username"],
                    body.note,
                ),
            )
            cid = cur.lastrowid
            after = count_official_certs(conn)
            if after != before + 1:
                raise HTTPException(500, "正式证写入失败")
            audit(
                conn,
                user["username"],
                "grade.official",
                body.code,
                f"Cu {cu}% · 跑次 {assay['code']} 完结戳联查",
            )
            record_change(conn, "grade_certs", cid, "cert_kind", "", "official", user["username"])
            record_change(
                conn,
                "grade_certs",
                cid,
                "assay_run_id",
                "",
                str(body.assay_run_id),
                user["username"],
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            if claim == "acquired":
                release(conn, RUN_DONE_LOCK, user["username"])
            conn.commit()
        return get_grade(cid, user)


@router.post("/shadow")
def draft_shadow_grade(body: GradeBody, user=Depends(require_roles("assayer", "admin"))):
    """影子草案（乙路）：出证意图只落影子证，正式证区零改，待跑次 done 后原子升正。"""
    with connect() as conn:
        begin_write(conn)
        if conn.execute("SELECT id FROM grade_certs WHERE code=?", (body.code,)).fetchone():
            conn.rollback()
            raise HTTPException(409, "证号重复")
        cur = conn.execute(
            "INSERT INTO grade_certs(code,sample_id,assay_run_id,cert_kind,status,cu_grade,fe_grade,au_grade,"
            "issued_at,issued_by,note) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (
                body.code,
                body.sample_id,
                body.assay_run_id,
                "shadow",
                "active",
                body.cu_grade,
                body.fe_grade,
                body.au_grade,
                time.time(),
                user["username"],
                body.note,
            ),
        )
        sid = cur.lastrowid
        audit(conn, user["username"], "grade.shadow", body.code, "影子证草案·正式区零改")
        conn.commit()
        return get_grade(sid, user)


@router.post("/{cert_id}/promote")
def promote_shadow_grade(cert_id: int, user=Depends(require_roles("assayer", "admin"))):
    """影子升正：仅当所绑跑次已 done（完结戳齐全）方可原子升正。"""
    with connect() as conn:
        begin_write(conn)
        shadow = conn.execute("SELECT * FROM grade_certs WHERE id=?", (cert_id,)).fetchone()
        if not shadow:
            conn.rollback()
            raise HTTPException(404, "品位证不存在")
        if shadow["cert_kind"] != "shadow":
            conn.rollback()
            raise HTTPException(409, "仅影子证草案可升正")
        if shadow["status"] != "active":
            conn.rollback()
            raise HTTPException(409, "影子证已失效")
        if not shadow["assay_run_id"]:
            conn.rollback()
            raise HTTPException(409, "影子证未绑化验跑次，无法升正")
        claim = claim_run_grade_lock(conn, user["username"])
        if claim == "lost":
            conn.commit()
            raise HTTPException(409, f"跑次出证互斥未中标：{RUN_DONE_LOCK} 被占用，正式证未升正")
        try:
            require_run_done(conn, shadow["assay_run_id"])
            if official_cert_for_run(conn, shadow["assay_run_id"]):
                raise HTTPException(409, "该化验跑次已出正式证，不得重复升正")
            sample = conn.execute(
                "SELECT * FROM sample_seals WHERE id=?", (shadow["sample_id"],)
            ).fetchone()
            if not sample or sample["status"] != "sealed":
                raise HTTPException(409, "须先封样冻结方可升正正式品位证")
            conn.execute(
                "UPDATE grade_certs SET cert_kind='official' WHERE id=?", (cert_id,)
            )
            record_change(
                conn, "grade_certs", cert_id, "cert_kind", "shadow", "official", user["username"]
            )
            audit(conn, user["username"], "grade.promote", shadow["code"], "影子升正·跑次完结戳联查")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            if claim == "acquired":
                release(conn, RUN_DONE_LOCK, user["username"])
            conn.commit()
        return get_grade(cert_id, user)
