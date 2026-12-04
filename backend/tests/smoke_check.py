"""通用端点与既有模块回归冒烟测试。

运行（在 backend/ 目录，另开终端启动服务）：
    python3 -I tests/smoke_check.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from _http import call, check, report  # noqa: E402

MODULES = [
    "hazard_point", "monitor_device", "displacement_data", "rainfall_record",
    "patrol_route", "site_inspect", "emergency_plan", "evacuation_drill",
    "early_warning", "relocate_record", "geology_survey", "expert_review",
    "engineering_treat", "section_review_adoption", "fund_allocate",
    "drone_survey", "satellite_insar", "public_education", "duty_schedule",
]


def main() -> None:
    print("== A. 19 个模块列表接口结构一致 ==")
    for module in MODULES:
        code, data = call("GET", f"/{module}?size=5")
        check(f"{module} 分页结构", code == 200 and {"items", "total", "page", "size"} <= set(data), data)

    print("== B. 新模块字段筛选 ==")
    code, data = call("GET", "/section_review_adoption?标段编号=WT-285")
    check("按标段筛选只返回 WT-285",
          code == 200 and data["total"] == 1 and data["items"][0]["标段编号"] == "WT-285", data)
    code, data = call("GET", "/expert_review?意见类型=复核补报")
    check("按意见类型筛选补报意见",
          code == 200 and data["total"] >= 1 and all(r["意见类型"] == "复核补报" for r in data["items"]), data)

    print("== C. CSV 导出 ==")
    for module in ("expert_review", "engineering_treat", "section_review_adoption"):
        code, data = call("GET", f"/{module}/export", raw=True)
        text = data.decode()
        check(f"{module} 导出 CSV", code == 200 and text.startswith("﻿") and "id" in text.splitlines()[0], text[:60])

    print("== D. 跨模块链路端点 ==")
    code, data = call("GET", "/cross/survey-review-treat")
    check("既有调查-评审-治理链路可用", code == 200 and data["total"] >= 1)
    code, data = call("GET", "/cross/section-adoption?project=GC-2601")
    check("按工程聚合标段采用链路", code == 200 and data["total"] == 2, {i["标段编号"] for i in data["items"]})
    code, data = call("GET", "/cross/section-adoption/GC-2601/WT-286")
    check("单标段详情", code == 200 and data["采用意见编号"] == "RV-638")
    code, data = call("GET", "/cross/section-adoption/GC-9999/WT-1")
    check("无采用表返回 404", code == 404, data)

    print("== E. 校验与未知模块 ==")
    code, data = call("POST", "/section_review_adoption", {"values": {"工程编号": "GC-2601"}})
    check("缺必填字段被拒绝", data["ok"] is False and "采用意见编号" in data["message"], data)
    code, data = call("GET", "/not_a_module")
    check("未知模块 404", code == 404, data)

    print("== F. 既有模块动作回归（修复 ok 未定义 bug）==")
    code, data = call("POST", "/duty_schedule/1/actions", {"action": "安排值班"})
    check("值班安排动作正常返回 ok=true", code == 200 and data["ok"] is True and data["entry"] is not None, data)
    code, data = call("POST", "/expert_review/999/actions", {"action": "出具意见"})
    check("不存在记录动作返回 ok=false", code == 200 and data["ok"] is False and data["entry"] is None, data)
    code, data = call("POST", "/engineering_treat/2/actions", {"action": "不存在的动作"})
    check("非法动作返回 ok=false", data["ok"] is False, data)

    report()


if __name__ == "__main__":
    main()
