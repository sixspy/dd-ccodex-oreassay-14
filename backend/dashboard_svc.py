"""化验台总览。"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from auth import current_user
from db import PRODUCT_META, connect
from models import H3_CANDIDATES, SKELETON

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("")
def dashboard(user=Depends(current_user)):
    with connect() as conn:
        def c(sql: str, args=()) -> int:
            return conn.execute(sql, args).fetchone()[0]

        lots_by = {
            r["status"]: r["c"]
            for r in conn.execute("SELECT status, COUNT(*) c FROM ore_lots GROUP BY status").fetchall()
        }
        samples_sealed = c("SELECT COUNT(*) FROM sample_seals WHERE status='sealed'")
        samples_draft = c("SELECT COUNT(*) FROM sample_seals WHERE status='draft'")
        official_certs = c(
            "SELECT COUNT(*) FROM grade_certs WHERE cert_kind='official' AND status='active'"
        )
        # 未完跑次证：正式证所绑跑次缺完结戳或未 done —— 不得计入齐套。
        official_orphans = c(
            "SELECT COUNT(*) FROM grade_certs g LEFT JOIN assay_runs a ON a.id=g.assay_run_id "
            "LEFT JOIN assay_done_stamps st ON st.assay_run_id=g.assay_run_id "
            "WHERE g.cert_kind='official' AND g.status='active' AND ("
            "g.assay_run_id IS NULL OR a.status!='completed' OR st.id IS NULL "
            "OR a.finished_at IS NULL OR st.finished_at IS NULL)"
        )
        official_certified = official_certs - official_orphans
        moisture_locked = c("SELECT COUNT(*) FROM moisture_cuts WHERE status='locked'")
        settle_posted = c("SELECT COUNT(*) FROM settle_tonnes WHERE status='posted'")
        ship_released = c("SELECT COUNT(*) FROM ship_releases WHERE status='released'")
        pending_assay = c("SELECT COUNT(*) FROM assay_runs WHERE status='running'")
        assay_by = {
            r["status"]: r["c"]
            for r in conn.execute(
                "SELECT status, COUNT(*) c FROM assay_runs GROUP BY status"
            ).fetchall()
        }
        run_done = c(
            "SELECT COUNT(*) FROM assay_runs a JOIN assay_done_stamps st ON st.assay_run_id=a.id "
            "WHERE a.status='completed' AND st.finished_at IS NOT NULL"
        )
        run_blocked = c(
            "SELECT COUNT(*) FROM assay_runs WHERE status IN ('pending','running')"
        )
        return {
            "product": PRODUCT_META["name"],
            "domain": PRODUCT_META["domain"],
            "sub": PRODUCT_META["sub"],
            "skeleton": SKELETON,
            "h3_candidates": list(H3_CANDIDATES),
            "mines": c("SELECT COUNT(*) FROM mines"),
            "ore_lots": c("SELECT COUNT(*) FROM ore_lots"),
            "lots_by_status": lots_by,
            "samples_sealed": samples_sealed,
            "samples_draft": samples_draft,
            "official_grade_certs": official_certs,
            "official_certs_certified": official_certified,
            "official_certs_unfinished_run": official_orphans,
            "cert_bundle_ok": official_certs > 0 and official_orphans == 0,
            "assay_by_status": assay_by,
            "assay_run_done": run_done,
            "assay_run_blocked_grade": run_blocked,
            "moisture_locked": moisture_locked,
            "settle_posted": settle_posted,
            "ship_released": ship_released,
            "assay_running": pending_assay,
            "open_rejects": c("SELECT COUNT(*) FROM reject_reasays WHERE status='open'"),
            "lab_benches": c("SELECT COUNT(*) FROM lab_benches"),
        }