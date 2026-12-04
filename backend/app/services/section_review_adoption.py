"""标段评审采用表领域服务。

专家评审没有"分标段意见的批量采纳"，采纳只能逐工程、逐标段在本表登记，
且只能采用意见编号写明的同一工程、同一标段的已核意见——不能因为同在一个
隐患点就跨标段套用。

本表同时承载开工资格的判定逻辑（evaluate_section），供工程治理开工登记调用：
- 争议项没有可用意见时，对应部分不通过，整标段不能开工；
- 已开工记录在开工瞬间冻结意见版本快照，之后补签/补报的意见不替换该版本；
- 未开工时若所采用意见被复核席补报撤回，采用表回到"待重新核定"。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store

# 复核补报意见可撤回的授权对象；独立排水段不在撤回范围内。
WITHDRAWABLE_PARTS = ("共用出入口",)


class SectionReviewAdoptionService(BaseModuleService):
    MODULE = "section_review_adoption"
    ENTITY = "标段评审采用表"
    OPERATION_TERM = "登记采用表"
    LIST_FIELDS = [
        "工程编号", "工程名称", "标段编号", "关联隐患点",
        "采用意见编号", "采用版本", "采用范围", "失效范围",
        "核定结论", "未通过原因", "登记人", "登记日期", "备注说明",
    ]
    REQUIRED_FIELDS = ["工程编号", "标段编号", "采用意见编号"]
    STATUS_ORDER = ["待核定", "已核发", "待重新核定", "已锁定", "不通过"]
    ACTION_RULES = {
        "核发采用表": "已核发",
        "重新核定": "已核发",
        "标记不通过": "不通过",
        "锁定开工版本": "已锁定",
    }
    NEGATIVE_ACTIONS = ["标记不通过"]

    # ------------------------------------------------------------------
    # 登记：采用意见只能作用于它写明的工程与标段，禁止跨隐患点/跨标段套用
    # ------------------------------------------------------------------
    def _create_entry(self, values: dict[str, Any]):
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing, None

        opinion = _find_opinion(str(values.get("采用意见编号") or "").strip())
        if opinion is None:
            return None, ["采用意见编号"], "采用意见编号在评审工作台中查无此意见，无法登记采用表"

        target_project = str(values.get("工程编号") or "").strip()
        target_section = str(values.get("标段编号") or "").strip()
        if str(opinion.get("工程编号") or "").strip() != target_project:
            return None, ["工程编号", "采用意见编号"], (
                f"采用意见{opinion['意见编号']}写明的工程为{opinion.get('工程编号')}，"
                f"与本表工程{target_project}不一致，不得跨工程套用"
            )
        if str(opinion.get("标段编号") or "").strip() != target_section:
            return None, ["标段编号", "采用意见编号"], (
                f"采用意见{opinion['意见编号']}写明的标段为{opinion.get('标段编号')}，"
                f"与本表标段{target_section}不一致，不得因同处一个隐患点而跨标段套用"
            )
        if opinion.get("status") not in ("已出具", "已采纳"):
            return None, ["采用意见编号"], (
                f"采用意见{opinion['意见编号']}当前状态为{opinion.get('status')}，尚不可采用"
            )

        rows = store.rows(self.MODULE)
        entry: dict[str, Any] = {
            "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
        }
        for field in self.LIST_FIELDS:
            entry[field] = values.get(field)
        # 登记时把意见版本与适用范围快照下来，避免日后补签意见改写历史采用关系。
        entry["工程名称"] = values.get("工程名称") or opinion.get("工程名称", "")
        entry["关联隐患点"] = values.get("关联隐患点") or opinion.get("关联隐患点", "")
        entry["采用版本"] = opinion.get("意见版本", "")
        entry["采用范围"] = opinion.get("适用范围", "")
        entry["失效范围"] = ""
        entry["核定结论"] = ""
        entry["未通过原因"] = ""
        entry["status"] = "待核定"
        entry["pending"] = True
        entry["abnormal"] = False
        rows.append(entry)
        return entry, [], None

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        if action == "核发采用表":
            if entry["status"] not in ("待核定", "待重新核定"):
                return None, f"采用表当前为{entry['status']}，不能核发"
            eligible, parts, reasons = evaluate_section(entry)
            if not eligible:
                entry["status"] = "不通过"
                entry["abnormal"] = True
                entry["核定结论"] = "不通过"
                entry["未通过原因"] = "；".join(reasons)
                return None, "存在无可用意见的争议项，采用表不予核发：" + "；".join(reasons)
            entry["status"] = "已核发"
            entry["核定结论"] = "可办理"
            entry["未通过原因"] = ""
            entry["pending"] = False
            entry["abnormal"] = False
            return entry, "采用表已核发，可用于开工核对"

        if action == "重新核定":
            if entry["status"] != "待重新核定":
                return None, f"采用表当前为{entry['status']}，无需重新核定"
            eligible, parts, reasons = evaluate_section(entry)
            if not eligible:
                entry["status"] = "不通过"
                entry["abnormal"] = True
                entry["核定结论"] = "不通过"
                entry["未通过原因"] = "；".join(reasons)
                return None, "重新核定仍不通过：" + "；".join(reasons)
            entry["status"] = "已核发"
            entry["核定结论"] = "可办理"
            entry["未通过原因"] = ""
            entry["pending"] = False
            entry["abnormal"] = False
            return entry, "重新核定通过，采用表恢复核发"

        if action == "锁定开工版本":
            if entry["status"] != "已核发":
                return None, f"采用表当前为{entry['status']}，只有已核发的采用表能锁定开工版本"
            eligible, parts, reasons = evaluate_section(entry)
            if not eligible:
                entry["status"] = "不通过"
                entry["abnormal"] = True
                entry["核定结论"] = "不通过"
                entry["未通过原因"] = "；".join(reasons)
                return None, "开工核对不通过：" + "；".join(reasons)
            entry["status"] = "已锁定"
            entry["核定结论"] = "已开工"
            entry["未通过原因"] = ""
            entry["pending"] = False
            return entry, "开工版本已锁定，后续补签意见不替换本版本"

        # 标记不通过
        entry["status"] = target
        entry["abnormal"] = True
        entry["核定结论"] = "待核"
        return entry, "采用表已标记不通过"


def _find_opinion(opinion_code: str) -> dict[str, Any] | None:
    """按意见编号（RV-xxx）查找专家评审意见。"""
    return next(
        (row for row in store.rows("expert_review")
         if str(row.get("意见编号") or "").strip() == opinion_code),
        None,
    )


def _split_parts(scope: Any) -> list[str]:
    text = str(scope or "").strip()
    if not text:
        return []
    for separator in ("、", "，", ",", "/"):
        text = text.replace(separator, "|")
    return [part.strip() for part in text.split("|") if part.strip()]


def evaluate_section(entry: dict[str, Any]) -> tuple[bool, list[dict[str, str]], list[str]]:
    """逐标段判定开工资格。

    返回 (是否可开工, 各部分结论, 不通过原因)。判定只认采用意见编号写明的
    工程与标段：同隐患点下其他标段的意见一律不可套用；争议项（有争议状态、
    且没有同标段已出具/已采纳意见覆盖）直接判不通过。
    """
    project = str(entry.get("工程编号") or "").strip()
    section = str(entry.get("标段编号") or "").strip()
    adopted = _find_opinion(str(entry.get("采用意见编号") or "").strip())

    # 同一工程、同一标段的全部评审意见（跨标段意见不进入候选）。
    scoped_opinions = [
        row for row in store.rows("expert_review")
        if str(row.get("工程编号") or "").strip() == project
        and str(row.get("标段编号") or "").strip() == section
    ]
    disputed = [
        row for row in scoped_opinions
        if row.get("status") == "有争议" and str(row.get("处置状态") or "").strip() != "已撤回"
    ]

    invalid_parts = _split_parts(entry.get("失效范围"))
    reasons: list[str] = []
    part_rows: list[dict[str, str]] = []

    if adopted is None:
        reasons.append(f"采用意见 {entry.get('采用意见编号')} 不存在，无可用评审意见")
        return False, part_rows, reasons

    usable_parts: list[str] = []
    for part in _split_parts(adopted.get("适用范围")):
        if part in invalid_parts:
            part_rows.append({"部分": part, "结论": "待核", "依据": f"授权已被{entry.get('失效依据编号') or '复核补报意见'}撤回"})
            reasons.append(f"{part}的开工授权已被撤回，须重新核定")
            continue
        part_rows.append({"部分": part, "结论": "可办理", "依据": str(adopted.get("意见编号"))})
        usable_parts.append(part)

    for row in disputed:
        for part in _split_parts(row.get("适用范围")):
            if part in usable_parts:
                continue  # 已有同标段可用意见覆盖该部分
            part_rows.append({
                "部分": part,
                "结论": "待核",
                "依据": f"争议意见{row.get('意见编号')}（{row.get('status')}）",
            })
            reasons.append(f"{part}对应评审意见{row.get('意见编号')}处于争议状态，没有可用意见，不能开工")

    if not usable_parts and not part_rows:
        reasons.append("采用意见未写明任何适用范围，无法核对开工内容")

    return not reasons, part_rows, reasons


def apply_supplement_withdrawal(opinion: dict[str, Any]) -> list[dict[str, Any]]:
    """复核席补报意见出具后联动采用表。

    只撤回补报意见明确写明的工程+标段、且属于可撤回范围（共用出入口）的授权；
    独立排水段不在撤回范围。已锁定（已开工）的采用表保留开工时冻结的版本，
    补报意见不替换、不撤回其授权；未开工的采用表回到"待重新核定"。
    """
    project = str(opinion.get("工程编号") or "").strip()
    section = str(opinion.get("标段编号") or "").strip()
    withdraw_parts = [
        part for part in _split_parts(opinion.get("撤回范围"))
        if part in WITHDRAWABLE_PARTS
    ]
    affected: list[dict[str, Any]] = []
    if not withdraw_parts:
        return affected

    for entry in store.rows("section_review_adoption"):
        if str(entry.get("工程编号") or "").strip() != project:
            continue
        if str(entry.get("标段编号") or "").strip() != section:
            # 同隐患点但不同标段：补报意见不跨标段生效。
            continue
        adopted_parts = _split_parts(entry.get("采用范围"))
        hit_parts = [part for part in withdraw_parts if part in adopted_parts]
        if not hit_parts:
            continue
        if entry["status"] == "已锁定":
            # 已开工记录：只留痕，不改版本、不停授权。
            entry.setdefault("补报留痕", []).append(
                f"{opinion.get('意见编号')}撤回{ '、'.join(hit_parts) }，但本标段已开工，沿用锁定版本{entry.get('采用版本')}"
            )
            affected.append(entry)
            continue
        existing_invalid = _split_parts(entry.get("失效范围"))
        merged = [part for part in existing_invalid]
        for part in hit_parts:
            if part not in merged:
                merged.append(part)
        entry["失效范围"] = "、".join(merged)
        entry["失效依据编号"] = opinion.get("意见编号")
        entry["status"] = "待重新核定"
        entry["核定结论"] = "待核"
        entry["pending"] = True
        entry["abnormal"] = True
        affected.append(entry)
    return affected
