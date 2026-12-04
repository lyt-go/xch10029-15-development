"""专家评审领域服务。

评审意见按"工程+标段"写明适用范围，采纳动作不在本模块批量处理：
分标段采纳统一走标段评审采用表（section_review_adoption）。

复核席可对未开工标段补报意见（意见类型=复核补报）。补报意见出具时，
联动撤回其写明工程/标段内未开工采用表的共用出入口授权；独立排水段等
不在撤回范围内的部分继续有效。已开工标段锁定的版本不受补报影响。

注意：store 的一次 edit 事务只回写一个模块，跨模块联动必须在主事务
提交后另开 section_review_adoption 事务执行，否则修改不会落库。
"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.services.section_review_adoption import apply_supplement_withdrawal
from app.store import store


class ExpertReviewService(BaseModuleService):
    MODULE = "expert_review"
    ENTITY = "评审意见"
    OPERATION_TERM = "组织评审"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "意见编号", "意见版本", "工程编号", "工程名称", "标段编号", "关联隐患点",
        "意见类型", "适用范围", "撤回范围", "处置状态",
        "评审项目", "评审专家", "评审意见", "风险等级", "处理建议",
        "评审日期", "记录人", "备注说明",
    ]
    REQUIRED_FIELDS = ["评审项目", "评审专家", "评审意见"]
    STATUS_ORDER = ["待评审", "评审中", "已出具", "已采纳", "有争议"]
    ACTION_RULES = {"组织评审": "评审中", "出具意见": "已出具", "采纳建议": "已采纳", "记录争议": "有争议"}
    NEGATIVE_ACTIONS = []

    def run_action(self, entry_id: int, action: str):
        entry, message = super().run_action(entry_id, action)
        if entry is None or action != "出具意见":
            return entry, message
        if str(entry.get("意见类型") or "").strip() != "复核补报":
            return entry, message

        # 主事务已提交；另开采用表事务执行撤回联动。
        with store.edit("section_review_adoption"):
            opinion = store.find(self.MODULE, entry_id)
            affected = apply_supplement_withdrawal(opinion)
            if not affected:
                return entry, message + "；撤回范围内没有未开工采用表受影响"
            reopened = sorted({a.get("标段编号") for a in affected if a.get("status") == "待重新核定"})
            locked = sorted({a.get("标段编号") for a in affected if a.get("status") == "已锁定"})
        notes = []
        if reopened:
            notes.append(f"未开工标段 {'、'.join(reopened)} 的采用表退回重新核定，共用出入口停止开工授权")
        if locked:
            notes.append(f"已开工标段 {'、'.join(locked)} 沿用锁定版本，补报不替换")
        return entry, message + "；" + "；".join(notes)

    def _run_action(self, entry_id: int, action: str):
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        if action == "出具意见" and str(entry.get("意见类型") or "").strip() == "复核补报":
            entry["处置状态"] = "补报已生效"

        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"
