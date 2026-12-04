"""工程治理领域服务。

施工启动（开工登记）时必须核对标段评审采用表：
- 通过则保存真正采用的意见编号与版本快照，工程进入施工中；
- 争议项没有可用意见、或授权已被补报撤回且未重新核定时，拒绝开工，
  并把未通过标段及逐部分原因回写到工程记录，原因逐标段可见；
- 已开工后补签/补报的意见不替换已冻结的评审版本，重新打开原记录
  仍能核对当时采用的版本。

store 的一次 edit 事务只回写一个模块，因此工程记录状态在本模块事务内
更新，采用表的锁定/驳回在另开的 section_review_adoption 事务中落库。
"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.services.section_review_adoption import evaluate_section
from app.store import store


class EngineeringTreatService(BaseModuleService):
    MODULE = "engineering_treat"
    ENTITY = "治理工程"
    OPERATION_TERM = "批准立项"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "工程编号", "工程名称", "标段编号", "关联隐患点",
        "工程类型", "承建单位", "工程进度", "投资金额", "监理单位",
        "采用表编号", "采用意见编号", "采用版本", "开工日期", "未通过原因", "备注说明",
    ]
    REQUIRED_FIELDS = ["关联隐患点", "工程类型", "承建单位"]
    STATUS_ORDER = ["待立项", "施工中", "已竣工", "验收中", "已验收"]
    ACTION_RULES = {"批准立项": "施工中", "开工登记": "已竣工", "竣工登记": "验收中", "验收通过": "已验收"}
    NEGATIVE_ACTIONS = []

    def run_action(self, entry_id: int, action: str):
        if action != "开工登记":
            return super().run_action(entry_id, action)

        # 事务一：在工程模块内完成采用表核对与工程记录更新（只读采用表模块）。
        # 跨模块副作用 id 用局部变量传递，绝不挂到 entry 上随事务写进数据库。
        side: dict[str, object] = {}
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            result_entry, message = self._start_construction(entry, side)
        if result_entry is None:
            return None, message

        # 事务二：工程记录已提交，再在采用表模块落库锁定/驳回（避免嵌套写事务）。
        with store.edit("section_review_adoption"):
            adoption_id = side.get("lock_adoption")
            if adoption_id is not None:
                adoption = store.find("section_review_adoption", adoption_id)
                if adoption is not None and adoption["status"] == "已核发":
                    adoption["status"] = "已锁定"
                    adoption["核定结论"] = "已开工"
                    adoption["未通过原因"] = ""
                    adoption["pending"] = False
            reject_adoption_id = side.get("reject_adoption")
            if reject_adoption_id is not None:
                adoption = store.find("section_review_adoption", reject_adoption_id)
                if adoption is not None and adoption["status"] == "已核发":
                    adoption["status"] = "不通过"
                    adoption["abnormal"] = True
                    adoption["核定结论"] = "不通过"
                    adoption["未通过原因"] = "；".join(side.get("reject_reasons", []))
        return result_entry, message

    def _run_action(self, entry_id: int, action: str):
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"

    def _select_adoption(self, project: str, section: str):
        """按工程+标段选择用于开工核对的采用表。

        已锁定优先（重新打开原开工记录）；否则取最新一张已核发采用表
        （旧表被补报撤回后，重新核定会核发新表）；再退而取最新记录给出
        明确的驳回原因。
        """
        rows = [
            row for row in store.rows("section_review_adoption")
            if str(row.get("工程编号") or "").strip() == project
            and str(row.get("标段编号") or "").strip() == section
        ]
        if not rows:
            return None
        locked = [row for row in rows if row["status"] == "已锁定"]
        if locked:
            return max(locked, key=lambda row: row["id"])
        issued = [row for row in rows if row["status"] == "已核发"]
        if issued:
            return max(issued, key=lambda row: row["id"])
        return max(rows, key=lambda row: row["id"])

    def _start_construction(self, entry: dict, side: dict):
        """开工核对：按工程+标段找到采用表，逐部分判定资格。"""
        project = str(entry.get("工程编号") or "").strip()
        section = str(entry.get("标段编号") or "").strip()

        adoption = self._select_adoption(project, section)
        if adoption is None:
            entry["未通过原因"] = f"标段{section}尚未领取标段评审采用表，不能开工"
            return None, f"开工被驳回：{entry['未通过原因']}"

        if adoption["status"] == "已锁定":
            # 重新打开原开工记录：版本早已冻结，继续沿用，不被后续补签意见替换。
            return (
                entry,
                f"标段{section}已开工，沿用锁定版本{adoption.get('采用版本')}"
                f"（意见{adoption.get('采用意见编号')}），补签意见不替换",
            )

        if adoption["status"] != "已核发":
            reason = f"标段{section}采用表状态为{adoption['status']}，不能开工"
            entry["未通过原因"] = reason
            return None, f"开工被驳回：{reason}"

        eligible, parts, reasons = evaluate_section(adoption)
        if not eligible:
            # 逐标段、逐部分把"待核/不通过"的原因留在工程记录；
            # 采用表的状态改由外层第二个事务落库，避免嵌套写事务。
            side["reject_adoption"] = adoption["id"]
            side["reject_reasons"] = reasons
            entry["未通过原因"] = f"标段{section}：" + "；".join(reasons)
            detail = "；".join(
                f"{p['部分']}({p['结论']}-{p['依据']})" for p in parts if p["结论"] != "可办理"
            )
            return None, f"开工被驳回：标段{section}存在无可用意见的争议项——{detail or '；'.join(reasons)}"

        # 通过：冻结真正采用的意见编号与版本；采用表锁定放到外层独立事务。
        entry["采用表编号"] = f"section_review_adoption-{adoption['id']}"
        entry["采用意见编号"] = adoption.get("采用意见编号")
        entry["采用版本"] = adoption.get("采用版本")
        entry["未通过原因"] = ""
        entry["status"] = "施工中"
        entry["pending"] = True
        entry["abnormal"] = False
        entry["开工日期"] = entry.get("开工日期") or "2026-12-04"
        side["lock_adoption"] = adoption["id"]
        return entry, (
            f"标段{section}开工核对通过，已采用意见{entry['采用意见编号']}"
            f"（版本{entry['采用版本']}），版本随开工记录冻结"
        )
