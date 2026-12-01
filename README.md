# 矿样化验封批台（oreassay）

## 领域

- **所属领域**：其它垂类行业
- **子方向**：矿业资源化验交割
- **产品名**：矿样化验封批台

## 业务骨架（一句话）

矿批取样后须先封样冻结，才能出具正式品位证并回写交割吨位；未封样则正式品位证与交割吨位零增；扣湿锁定后才能发运放行。

## H3 写路径备择（出题用）

1. **封样→品位证**：未封样整笔拒写正式证 vs 只落影子品位草案待封样后原子升正  
2. **扣湿→交割吨**：缺扣湿锁整笔拒写交割吨 vs 影子吨位草案  
3. **退样复检**：同事务作废正式证并开复检 vs 影子作废草案  

## 主链路：化验跑次未完成禁止出证（oreassay-14）

- **跑次完结戳**：化验台完成签字（`POST /api/assays/{id}/complete`）时，同事务写入 `assay_runs.finished_at` 与 `assay_done_stamps` 完结戳；两者须双写联查一致。
- **跑次出证闸**：`POST /api/grades/official` 只接受「跑次 completed + 完结戳齐全 + 戳与跑次记录一致」；pending/running、缺戳、戳不一致一律整笔拒写，证册正式行零增。
- **甲路（取舍落地）**：跑次未完结却出证整笔拒写，证册正式行保持空白，不留半成品证、不留审计/变更痕迹。
- **乙路（影子草案）**：`POST /api/grades/shadow` 出证意图只落影子证，正式证区零改；跑次 done 后 `POST /api/grades/{id}/promote` 原子升正，同样受完结闸约束。
- **一跑次一正式证**：同跑次已有 active 正式证时不得再出或再升正。
- **并发占位键「跑次出证互斥」**：出证先争用占位键，后核口径；败方只写 `contend_lost` 痕迹，证册不动。双会话对打挂点名 `race_assay_done_grade`。
- **总览齐套口径**：`/api/dashboard` 拆出 `official_certs_unfinished_run`（未完跑次证）与 `official_certs_certified`；前者非零时 `cert_bundle_ok=false`，不得假绿。
- **化验台位交割**：`GET /api/labs/{id}/handover` 附跑次状态表，未完跑次点名禁证。
- **联查**：`GET /api/audit/grade-runs` 按正式证逐张核对跑次完结戳；`GET /api/grades/stamps` 列完结戳。
- **边界**：本闸只认本跑次 done，不混退样复检开新跑次；退样作废走 `POST /api/rejects` 原路径。

## 技术栈

FastAPI + Vue3 CDN SPA + SQLite，单服务 Docker 交付。

## 本地开发

```powershell
cd projects/21-oreassay
pip install -r requirements.txt
$env:PYTHONPATH="backend"
python -m uvicorn app:app --app-dir backend --reload --port 8000
```

浏览器打开 `http://127.0.0.1:12224/`。

## 测试

```powershell
cd projects/21-oreassay
$env:PYTHONPATH="backend"
python -m pytest
```

- `pytest.ini` 收集 `test_*.py` 与 `feat_*.py`。
- 跑次出证闸三档：`tests/feat_assay_done_write.py`（未完跑次整笔拒写）、`tests/feat_assay_done_mirage.py`（总览假绿）、`tests/feat_assay_done_race.py`（跑次出证互斥对打，挂点名 `race_assay_done_grade`）。

## Docker 一键起

```powershell
cd projects/21-oreassay
docker compose up -d --build
```

- 服务名：`oreassay`
- 端口：`12240:8000`
- 健康检查：`GET /api/health`

## 登录账号

| 用户 | 密码 | 角色 |
|------|------|------|
| admin | admin123 | 主任 |
| assayer | assay123 | 化验员 |
| viewer | viewer123 | 只读 |

## 后端模块

`auth`, `db`, `models`, `locks`, `policies`, `mine_svc`, `lots_svc`, `samples_svc`, `assays_svc`, `grades_svc`, `moisture_svc`, `settle_svc`, `rejects_svc`, `ship_svc`, `labs_svc`, `dashboard_svc`, `history_svc`, `audit_svc`, `stubs_svc`

## 前端视图

总览、矿山、矿批、封样、化验、品位证、扣湿、交割吨、退样复检、发运、化验台、沿革、空桩

## 主表

mines, ore_lots, sample_seals, assay_runs, grade_certs, moisture_cuts, settle_tonnes, reject_reasays, ship_releases, lab_benches, audit_logs, lock_events, change_history, assay_done_stamps

## 空桩（501）

- `satellite_grade_bridge` 卫星快检品位桥
- `customs_manifest_bridge` 海关舱单桥

## 行数自检

```powershell
python scripts/count_loc.py
```

业务源码（py+js+html+css，不含 scripts/vendor）须 ≥3000 行。