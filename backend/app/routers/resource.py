"""统一资源接口：查询、导出、登记和动作按模块 key 分派到领域服务。
注意：跨模块聚合端点（/chain/*, /dashboard/*, /cross/*）必须在动态 /{module} 之前定义，
否则 FastAPI 会将 "chain"/"dashboard"/"cross" 当作 module 参数匹配。
"""
from __future__ import annotations

import csv
import io
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.schemas import ActionPayload, ActionResult, EntryPayload, PageResult
from app.services import service_for
from app.store import store

router = APIRouter(prefix="/api", tags=["业务资源"])


def require_service(module: str):
    service = service_for(module)
    if service is None:
        raise HTTPException(status_code=404, detail=f"未知业务模块：{module}")
    return service


# ═══════════════════════════════════════════════════════════════
# 跨模块聚合查询端点（必须在 /{module} 之前定义）
# ═══════════════════════════════════════════════════════════════

@router.get("/chain/hazard_point/{hazard_point_id}")
def cross_chain(hazard_point_id: str) -> dict[str, Any]:
    """围绕指定隐患点编号，聚合所有关联模块的数据链路。"""
    hp = None
    for row in store.rows("hazard_point"):
        if row.get("隐患点编号") == hazard_point_id:
            hp = row
            break
    if hp is None:
        raise HTTPException(status_code=404, detail=f"隐患点 {hazard_point_id} 不存在")
    chain = store.cross_module_chain(hazard_point_id)
    return {"hazard_point": hp, "related_data": chain}


@router.get("/dashboard/risk")
def risk_dashboard() -> dict[str, Any]:
    """跨模块风险聚合仪表板。"""
    return store.risk_dashboard()


@router.get("/dashboard/hazard-points")
def hazard_points_summary() -> dict[str, Any]:
    """隐患点全局汇总：列出所有隐患点及其关联模块统计。"""
    all_hp = store.rows("hazard_point")
    all_devices = store.rows("monitor_device")
    all_warnings = store.rows("early_warning")
    all_displacement = store.rows("displacement_data")
    all_relocate = store.rows("relocate_record")

    summary = []
    for hp in all_hp:
        hp_id = hp.get("隐患点编号", "")
        device_count = sum(1 for d in all_devices if d.get("关联隐患点") == hp_id)
        disp_count = sum(1 for d in all_displacement if d.get("关联隐患点") == hp_id)
        warning_count = sum(1 for w in all_warnings if w.get("隐患点") == hp_id)
        active_warnings = [
            w for w in all_warnings
            if w.get("隐患点") == hp_id and w.get("status") in ("已发布", "已研判")
        ]
        relocate = next(
            (r for r in all_relocate
             if r.get("隐患点") == hp_id and r.get("status") in ("搬迁中", "待搬迁")),
            None,
        )
        summary.append({
            "id": hp["id"],
            "编号": hp_id,
            "灾害类型": hp.get("灾害类型"),
            "地理位置": hp.get("地理位置"),
            "风险等级": hp.get("风险等级"),
            "状态": hp.get("status"),
            "关联设备数": device_count,
            "位移数据数": disp_count,
            "预警总次数": warning_count,
            "活跃预警数": len(active_warnings),
            "当前搬迁状态": relocate.get("status") if relocate else "无",
            "最高预警等级": active_warnings[0].get("预警等级") if active_warnings else "无",
        })
    return {"total": len(summary), "items": summary}


@router.get("/cross/device-displacement-warning")
def device_to_warning_chain() -> dict[str, Any]:
    """设备 → 位移 → 预警的数据链路聚合。"""
    all_warnings = store.rows("early_warning")
    all_displacement = store.rows("displacement_data")
    all_devices = store.rows("monitor_device")

    chains = []
    for w in all_warnings:
        chain_item: dict[str, Any] = {"warning": w, "trigger_data": None, "device": None}
        source = w.get("触发来源", "")
        data_id = w.get("触发数据ID", 0)
        if isinstance(data_id, str):
            try:
                data_id = int(data_id)
            except ValueError:
                data_id = 0

        if source == "displacement_data" and data_id:
            disp = next((d for d in all_displacement if d["id"] == data_id), None)
            if disp:
                chain_item["trigger_data"] = disp
                device_code = disp.get("关联设备", "")
                device = next((d for d in all_devices if d.get("设备编号") == device_code), None)
                if device:
                    chain_item["device"] = device
        elif source == "rainfall_record" and data_id:
            rain = next((r for r in store.rows("rainfall_record") if r["id"] == data_id), None)
            chain_item["trigger_data"] = rain
        elif source == "site_inspect" and data_id:
            inspect = next((s for s in store.rows("site_inspect") if s["id"] == data_id), None)
            chain_item["trigger_data"] = inspect
        chains.append(chain_item)
    return {"total": len(chains), "chains": chains}


@router.get("/cross/patrol-inspect-plan")
def patrol_to_inspect_to_plan() -> dict[str, Any]:
    """巡查路线 → 现场检查 → 应急方案的数据链路。"""
    all_patrol = store.rows("patrol_route")
    all_inspect = store.rows("site_inspect")
    all_plans = store.rows("emergency_plan")

    chains = []
    for patrol in all_patrol:
        route_name = patrol.get("路线名称", "")
        related_inspects = [s for s in all_inspect if s.get("关联巡查路线") == route_name]
        hp_id = patrol.get("途经隐患点", "")
        related_plans = [p for p in all_plans if p.get("关联隐患点") == hp_id]
        chains.append({
            "patrol_route": patrol,
            "site_inspects": related_inspects,
            "emergency_plans": related_plans,
            "inspect_count": len(related_inspects),
            "plan_count": len(related_plans),
        })
    return {"total": len(chains), "chains": chains}


@router.get("/cross/survey-review-treat")
def survey_to_review_to_treat() -> dict[str, Any]:
    """地质调查 → 专家评审 → 工程治理的数据链路。"""
    all_surveys = store.rows("geology_survey")
    all_reviews = store.rows("expert_review")
    all_treats = store.rows("engineering_treat")

    chains = []
    for survey in all_surveys:
        hp_id = survey.get("关联隐患点", "")
        related_reviews = [r for r in all_reviews if r.get("关联隐患点") == hp_id]
        related_treats = [t for t in all_treats if t.get("关联隐患点") == hp_id]
        if related_reviews or related_treats:
            chains.append({
                "survey": survey,
                "reviews": related_reviews,
                "treatments": related_treats,
                "review_count": len(related_reviews),
                "treat_count": len(related_treats),
            })
    return {"total": len(chains), "chains": chains}


@router.get("/cross/treat-fund")
def treat_to_fund() -> dict[str, Any]:
    """工程治理 → 资金拨付的数据链路。"""
    all_treats = store.rows("engineering_treat")
    all_funds = store.rows("fund_allocate")

    chains = []
    for treat in all_treats:
        treat_id = treat["id"]
        target = f"engineering_treat-{treat_id}"
        related_funds = [f for f in all_funds if f.get("关联工程") == target]
        chains.append({
            "treatment": treat,
            "funds": related_funds,
            "fund_count": len(related_funds),
            "total_allocated": sum(f.get("到账金额", 0) or 0 for f in related_funds),
        })
    return {"total": len(chains), "chains": chains}


@router.get("/cross/section-adoption")
def section_adoption_trace(project: str | None = Query(default=None), section: str | None = Query(default=None)) -> dict[str, Any]:
    """工程+标段维度的评审采用链路：采用表、逐部分开工资格、意见版本与撤回历史。

    工程列表与评审工作台按工程和标段关联；原因逐标段可见。
    """
    from app.services.section_review_adoption import evaluate_section

    adoption_rows = store.rows("section_review_adoption")
    if project:
        adoption_rows = [row for row in adoption_rows if str(row.get("工程编号")) == project]
    if section:
        adoption_rows = [row for row in adoption_rows if str(row.get("标段编号")) == section]

    # 同一工程+标段可能有多张采用表（撤回后重新核定会发新表），
    # 工作台按工程+标段关联，每组以最新一张为代表，历史表附在后面。
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in adoption_rows:
        groups.setdefault((str(row.get("工程编号")), str(row.get("标段编号"))), []).append(row)

    items: list[dict[str, Any]] = []
    for (project_code, section_code), group in groups.items():
        group.sort(key=lambda row: row["id"])
        adoption = group[-1]
        eligible, parts, reasons = evaluate_section(adoption)
        # 同工程+同标段的全部意见（跨标段意见不进入该标段视图）。
        opinions = [
            row for row in store.rows("expert_review")
            if str(row.get("工程编号")) == project_code
            and str(row.get("标段编号")) == section_code
        ]
        treat = next(
            (row for row in store.rows("engineering_treat")
             if str(row.get("工程编号")) == project_code
             and str(row.get("标段编号")) == section_code),
            None,
        )
        items.append({
            "工程编号": project_code,
            "工程名称": adoption.get("工程名称"),
            "标段编号": section_code,
            "关联隐患点": adoption.get("关联隐患点"),
            "采用表编号": f"section_review_adoption-{adoption['id']}",
            "采用表状态": adoption.get("status"),
            "采用意见编号": adoption.get("采用意见编号"),
            "采用版本": adoption.get("采用版本"),
            "采用范围": adoption.get("采用范围"),
            "失效范围": adoption.get("失效范围"),
            "失效依据编号": adoption.get("失效依据编号"),
            "核定结论": adoption.get("核定结论"),
            "未通过原因": adoption.get("未通过原因"),
            "开工资格": "可办理" if eligible else "待核",
            "逐部分结论": parts,
            "不通过原因": reasons,
            "补报留痕": adoption.get("补报留痕", []),
            "历史采用表": [
                {
                    "采用表编号": f"section_review_adoption-{row['id']}",
                    "状态": row.get("status"),
                    "采用意见编号": row.get("采用意见编号"),
                    "采用版本": row.get("采用版本"),
                    "失效范围": row.get("失效范围"),
                    "核定结论": row.get("核定结论"),
                    "未通过原因": row.get("未通过原因"),
                }
                for row in group
            ],
            "工程记录": None if treat is None else {
                "id": treat["id"],
                "状态": treat.get("status"),
                "采用意见编号": treat.get("采用意见编号"),
                "采用版本": treat.get("采用版本"),
                "开工日期": treat.get("开工日期"),
                "未通过原因": treat.get("未通过原因"),
            },
            "标段意见清单": [
                {
                    "意见编号": row.get("意见编号"),
                    "意见版本": row.get("意见版本"),
                    "意见类型": row.get("意见类型"),
                    "状态": row.get("status"),
                    "适用范围": row.get("适用范围"),
                    "撤回范围": row.get("撤回范围"),
                    "处置状态": row.get("处置状态"),
                    "评审日期": row.get("评审日期"),
                }
                for row in opinions
            ],
        })
    items.sort(key=lambda item: (item["工程编号"], item["标段编号"]))
    return {"total": len(items), "items": items}


@router.get("/cross/section-adoption/{project}/{section}")
def section_adoption_detail(project: str, section: str) -> dict[str, Any]:
    """单个工程+标段的采用核验详情，供工程治理开工核对与评审工作台跳转。"""
    result = section_adoption_trace(project=project, section=section)
    if not result["items"]:
        raise HTTPException(
            status_code=404,
            detail=f"工程{project}标段{section}没有标段评审采用表，不能开工",
        )
    return result["items"][0]


@router.get("/cross/warning-drill-education")
def warning_to_drill_to_education() -> dict[str, Any]:
    """预警 → 疏散演练 → 科普宣传的主动防御链路。"""
    all_warnings = store.rows("early_warning")
    all_drills = store.rows("evacuation_drill")
    all_education = store.rows("public_education")

    chains = []
    for w in all_warnings:
        hp_id = w.get("隐患点", "")
        related_drills = [d for d in all_drills if d.get("关联隐患点") == hp_id]
        related_edu = [e for e in all_education if e.get("关联隐患点") == hp_id]
        chains.append({
            "warning": w,
            "drills": related_drills,
            "education": related_edu,
            "drill_count": len(related_drills),
            "education_count": len(related_edu),
        })
    return {"total": len(chains), "chains": chains}


# ═══════════════════════════════════════════════════════════════
# 通用 CRUD 端点（动态 /{module} 路由）
# ═══════════════════════════════════════════════════════════════

@router.get("/{module}", response_model=PageResult[dict])
def list_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> PageResult[dict]:
    service = require_service(module)
    filters = {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in service.LIST_FIELDS and value.strip()
    }
    items, total = service.list_entries(
        filters=filters, keyword=keyword, status=status, page=page, size=size)
    return PageResult(items=items, total=total, page=page, size=size)


@router.get("/{module}/export")
def export_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> StreamingResponse:
    service = require_service(module)
    filters = {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in service.LIST_FIELDS and value.strip()
    }
    items, _ = service.list_entries(
        filters=filters, keyword=keyword, status=status, page=1, size=1_000_000)
    output = io.StringIO()
    output.write("\ufeff")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["id", *service.LIST_FIELDS, "status"])
    for item in items:
        values = [item.get("id"), *(item.get(field, "") for field in service.LIST_FIELDS),
                  item.get("status", "")]
        writer.writerow([
            "'" + str(value) if str(value or "").startswith(("=", "+", "-", "@")) else value
            for value in values
        ])
    return StreamingResponse(
        iter([output.getvalue()]), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{module}.csv"'},
    )


@router.get("/{module}/{entry_id}", response_model=dict)
def get_entry(module: str, entry_id: int) -> dict[str, Any]:
    service = require_service(module)
    entry = service.get_entry(entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"{service.ENTITY} {entry_id} 不存在或已归档")
    return entry


@router.post("/{module}", response_model=ActionResult)
def create_entry(module: str, payload: EntryPayload) -> ActionResult:
    service = require_service(module)
    entry, missing, error = service.create_entry(payload.values)
    if missing:
        return ActionResult(ok=False, message=error or f"缺少必填字段：{'、'.join(missing)}")
    return ActionResult(ok=True, message=f"{service.ENTITY}已登记", entry=entry)


@router.post("/{module}/{entry_id}/actions", response_model=ActionResult)
def run_action(module: str, entry_id: int, payload: ActionPayload) -> ActionResult:
    service = require_service(module)
    entry, message = service.run_action(entry_id, payload.action.strip())
    return ActionResult(ok=entry is not None, message=message, entry=entry)