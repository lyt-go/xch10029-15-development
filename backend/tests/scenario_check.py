"""端到端核验：标段评审采用表 + 复核补报撤回 + 开工资格冻结。

运行（在 backend/ 目录）：
    WORKBENCH_DB=runtime/check.sqlite3 ./run.sh            # 另开终端
    python3 -I tests/scenario_check.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from _http import action, call, check, create, report  # noqa: E402


def main() -> None:
    print("== 1. 初始状态：两标段各有采用表，意见写明各自标段 ==")
    _, data = call("GET", "/section_review_adoption?size=50")
    for row in data["items"]:
        print(f"  采用表{row['id']} {row['标段编号']} 状态={row['status']} "
              f"意见={row['采用意见编号']} 版本={row['采用版本']} 失效范围={row['失效范围'] or '无'}")
    a1 = next(r for r in data["items"] if r["标段编号"] == "WT-285")
    a2 = next(r for r in data["items"] if r["标段编号"] == "WT-286")
    check("WT-285 已领 RV-640 采用表且已核发", a1["status"] == "已核发" and a1["采用意见编号"] == "RV-640")
    check("WT-286 已开工并锁定 RV-638/V1.0", a2["status"] == "已锁定" and a2["采用版本"] == "V1.0")

    print("== 2. 采纳意见不得跨标段/跨工程套用 ==")
    _, res = create("section_review_adoption", {
        "工程编号": "GC-2601", "标段编号": "WT-285", "采用意见编号": "RV-638",
        "登记人": "测试", "登记日期": "2026-12-04",
    })
    check("跨标段登记被拒绝", res["ok"] is False and "标段" in res["message"], res)
    _, res = create("section_review_adoption", {
        "工程编号": "GC-2601", "标段编号": "WT-285", "采用意见编号": "RV-999",
        "登记人": "测试", "登记日期": "2026-12-04",
    })
    check("不存在的意见编号被拒绝", res["ok"] is False, res)
    _, res = create("section_review_adoption", {
        "工程编号": "GC-9999", "标段编号": "WT-285", "采用意见编号": "RV-640",
        "登记人": "测试", "登记日期": "2026-12-04",
    })
    check("跨工程套用被拒绝", res["ok"] is False and "工程" in res["message"], res)

    print("== 3. 复核席补报 RV-641 出具：撤回 WT-285 共用出入口，独立排水段不撤回 ==")
    action("expert_review", 6, "组织评审")
    _, msg = action("expert_review", 6, "出具意见")
    print("  出具回执：", msg["message"])
    _, data = call("GET", "/section_review_adoption?size=50")
    a1 = next(r for r in data["items"] if r["标段编号"] == "WT-285")
    a2 = next(r for r in data["items"] if r["标段编号"] == "WT-286")
    check("WT-285 采用表退回待重新核定", a1["status"] == "待重新核定", a1["status"])
    check("失效范围仅共用出入口", a1["失效范围"] == "共用出入口", a1["失效范围"])
    check("失效依据登记为 RV-641", a1["失效依据编号"] == "RV-641")
    check("WT-286 已锁定版本不受补报影响", a2["status"] == "已锁定" and not a2.get("失效范围"))
    check("WT-286 不被他标段补报波及（无留痕）", not a2.get("补报留痕"), a2.get("补报留痕"))

    print("== 4. 逐标段查看开工资格 ==")
    _, trace = call("GET", "/cross/section-adoption/GC-2601/WT-285")
    for p in trace["逐部分结论"]:
        print(f"  {p['部分']}: {p['结论']}（{p['依据']}）")
    parts = {p["部分"]: p["结论"] for p in trace["逐部分结论"]}
    check("共用出入口授权已停止（待核）", parts.get("共用出入口") == "待核")
    check("独立排水段仍可办理", parts.get("独立排水段") == "可办理")
    check("争议挡墙无可用意见（待核）", parts.get("争议挡墙") == "待核")
    check("整标段开工资格为待核", trace["开工资格"] == "待核")
    check("不通过原因逐标段可见",
          any("共用出入口" in r for r in trace["不通过原因"])
          and any("争议挡墙" in r for r in trace["不通过原因"]), trace["不通过原因"])

    print("== 5. 未开工共用道路未重新核定前，开工登记被驳回 ==")
    _, res = action("engineering_treat", 4, "开工登记")
    print("  开工回执：", res["message"])
    check("WT-285 开工被驳回", res["ok"] is False)
    _, eng = call("GET", "/engineering_treat/4")
    check("工程记录留下未通过原因", "WT-285" in (eng.get("未通过原因") or ""), eng)
    check("工程记录未写入采用意见编号", not eng.get("采用意见编号"))

    print("== 6. 重新核定：争议未消，仍不通过 ==")
    _, res = action("section_review_adoption", 1, "重新核定")
    print("  核定回执：", res["message"])
    check("重新核定仍不通过", res["ok"] is False)
    _, data = call("GET", "/section_review_adoption/1")
    check("采用表置为不通过、原因留痕", data["status"] == "不通过" and data["未通过原因"])

    print("== 7. 已开工 WT-286 的意见版本（补签 RV-642 不替换）==")
    _, trace286 = call("GET", "/cross/section-adoption/GC-2601/WT-286")
    check("WT-286 仍采用 RV-638/V1.0", trace286["采用意见编号"] == "RV-638" and trace286["采用版本"] == "V1.0")
    check("WT-286 开工资格保持可办理", trace286["开工资格"] == "可办理")
    _, res = action("engineering_treat", 5, "开工登记")
    print("  重开原记录回执：", res["message"])
    check("重开原开工记录仍核对到锁定版本", res["ok"] and "RV-638" in res["message"])
    _, eng5 = call("GET", "/engineering_treat/5")
    check("工程记录冻结意见编号与版本", eng5["采用意见编号"] == "RV-638" and eng5["采用版本"] == "V1.0")
    check("RV-642 补签意见未替换开工版本",
          all(o["意见编号"] != "RV-642" or o["处置状态"] == "补签留痕" for o in trace286["标段意见清单"]))

    print("== 8. 争议裁定后新意见 RV-643 覆盖出入口与争议挡墙 ==")
    _, res = create("expert_review", {
        "意见编号": "RV-643", "意见版本": "V1.2", "工程编号": "GC-2601",
        "工程名称": "青坪岭滑坡治理工程", "标段编号": "WT-285", "关联隐患点": "HP-25006",
        "意见类型": "复核补报", "适用范围": "共用出入口、独立排水段、争议挡墙",
        "评审项目": "WT-285复核裁定", "评审专家": "复核席",
        "评审意见": "挡墙争议已裁定，恢复出入口授权，排水段维持原授权",
        "风险等级": "高", "处理建议": "按裁定方案施工",
        "评审日期": "2026-12-04", "记录人": "复核席",
    })
    new_id = res["entry"]["id"]
    action("expert_review", new_id, "组织评审")
    action("expert_review", new_id, "出具意见")
    _, res = create("section_review_adoption", {
        "工程编号": "GC-2601", "标段编号": "WT-285", "采用意见编号": "RV-643",
        "登记人": "李工", "登记日期": "2026-12-04",
    })
    check("新采用表登记成功（同工程同标段）", res["ok"], res)
    new_adopt = res["entry"]["id"]
    check("采用表自动快照版本 V1.2 与适用范围",
          res["entry"]["采用版本"] == "V1.2" and "争议挡墙" in res["entry"]["采用范围"])
    _, res = action("section_review_adoption", new_adopt, "核发采用表")
    check("核发通过", res["ok"], res["message"])

    print("== 9. WT-285 持新采用表办开工：核对通过并冻结真正采用的意见 ==")
    _, res = action("engineering_treat", 4, "开工登记")
    print("  开工回执：", res["message"])
    check("WT-285 开工通过", res["ok"] and res["entry"]["status"] == "施工中")
    check("工程记录保存真正采用的 RV-643/V1.2",
          res["entry"]["采用意见编号"] == "RV-643" and res["entry"]["采用版本"] == "V1.2")
    _, new_a = call("GET", f"/section_review_adoption/{new_adopt}")
    check("新采用表锁定开工版本", new_a["status"] == "已锁定")

    print("== 10. 开工后再出补报，不替换已冻结版本 ==")
    _, res = create("expert_review", {
        "意见编号": "RV-644", "意见版本": "V1.3", "工程编号": "GC-2601",
        "工程名称": "青坪岭滑坡治理工程", "标段编号": "WT-285", "关联隐患点": "HP-25006",
        "意见类型": "后期补签", "适用范围": "共用出入口",
        "评审项目": "WT-285工艺补充", "评审专家": "周研究员",
        "评审意见": "补充工艺说明", "风险等级": "高", "处理建议": "留痕",
        "评审日期": "2026-12-04", "记录人": "张地质",
    })
    rv644 = res["entry"]["id"]
    action("expert_review", rv644, "组织评审")
    action("expert_review", rv644, "出具意见")
    _, eng4 = call("GET", "/engineering_treat/4")
    check("开工记录仍冻结 RV-643/V1.2", eng4["采用意见编号"] == "RV-643" and eng4["采用版本"] == "V1.2")
    _, final_a = call("GET", f"/section_review_adoption/{new_adopt}")
    check("采用表仍锁定 V1.2 且无失效范围", final_a["status"] == "已锁定" and not final_a.get("失效范围"))

    print("== 11. 开工后同标段再出复核补报：锁定表留痕但版本与授权不变 ==")
    _, res = create("expert_review", {
        "意见编号": "RV-645", "意见版本": "V1.4", "工程编号": "GC-2601",
        "工程名称": "青坪岭滑坡治理工程", "标段编号": "WT-285", "关联隐患点": "HP-25006",
        "意见类型": "复核补报", "适用范围": "共用出入口", "撤回范围": "共用出入口",
        "评审项目": "WT-285开工后复核", "评审专家": "复核席",
        "评审意见": "出入口需复查，仅留痕不影响已开工授权",
        "风险等级": "高", "处理建议": "留痕备查",
        "评审日期": "2026-12-04", "记录人": "复核席",
    })
    rv645 = res["entry"]["id"]
    action("expert_review", rv645, "组织评审")
    action("expert_review", rv645, "出具意见")
    _, final_a = call("GET", f"/section_review_adoption/{new_adopt}")
    check("锁定状态与版本不变",
          final_a["status"] == "已锁定" and final_a["采用版本"] == "V1.2" and not final_a.get("失效范围"))
    check("补报在已开工记录留痕", any("RV-645" in t for t in final_a.get("补报留痕", [])), final_a.get("补报留痕"))
    _, trace285b = call("GET", "/cross/section-adoption/GC-2601/WT-285")
    check("已开工标段开工资格仍可办理", trace285b["开工资格"] == "可办理")

    report()


if __name__ == "__main__":
    main()
