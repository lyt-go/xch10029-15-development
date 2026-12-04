# 地质灾害隐患点管理系统

地质工程师、监测员和应急指挥员共同管理地质灾害隐患点巡查监测，记录变形数据和触发因素，核验预警等级后启动应急响应方案。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/SectionAdoptionView.vue  标段评审采用工作台
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              19个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   ├── app/services/section_review_adoption.py  标段采用与开工资格领域逻辑
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 隐患点登记 | `hazard_point` | 隐患点 | 隐患点编号、灾害类型、地理位置 |
| 监测设备 | `monitor_device` | 仪器档案 | 设备编号、设备类型、安装位置 |
| 位移监测 | `displacement_data` | 位移数据 | 关联设备、水平位移、垂直位移 |
| 降雨记录 | `rainfall_record` | 降雨数据 | 监测站点、小时雨量、日累计雨量 |
| 巡查路线 | `patrol_route` | 巡查方案 | 路线名称、途经隐患点、巡查周期 |
| 现场检查 | `site_inspect` | 检查记录 | 检查隐患点、检查项目、检查结果 |
| 应急方案 | `emergency_plan` | 应急预案 | 方案名称、适用灾种、响应级别 |
| 疏散演练 | `evacuation_drill` | 演练记录 | 演练方案、演练区域、参与人数 |
| 预警发布 | `early_warning` | 预警信息 | 预警编号、隐患点、预警等级 |
| 避让搬迁 | `relocate_record` | 搬迁档案 | 隐患点、受威胁户数、受威胁人数 |
| 地质调查 | `geology_survey` | 调查报告 | 调查区域、地层岩性、构造特征 |
| 专家评审 | `expert_review` | 评审意见 | 意见编号、工程编号、标段编号、意见类型、适用范围、撤回范围 |
| 工程治理 | `engineering_treat` | 治理工程 | 工程编号、标段编号、采用意见编号、采用版本、未通过原因 |
| 标段评审采用表 | `section_review_adoption` | 采用表 | 工程编号、标段编号、采用意见编号、采用版本、失效范围、核定结论 |
| 资金拨付 | `fund_allocate` | 资金台账 | 项目名称、资金来源、申请金额 |
| 无人机巡查 | `drone_survey` | 航拍任务 | 任务区域、飞行路线、拍摄分辨率 |
| 卫星InSAR | `satellite_insar` | 形变分析 | 分析区域、数据源、形变速率 |
| 科普宣传 | `public_education` | 宣传活动 | 活动主题、宣传形式、受众群体 |
| 值班安排 | `duty_schedule` | 值班记录 | 值班人员、值班时段、值班区域 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 标段评审采用规则

专家评审没有分标段意见的批量采纳，采纳逐工程、逐标段登记到「标段评审采用表」。

- **意见只作用于写明的工程与标段**：采用表登记时校验意见编号的工程编号、标段编号，
  跨工程、跨标段（含同在一个隐患点）一律拒绝，不能因同处一处隐患点而套用。
- **复核补报（意见类型=复核补报）出具时**：只撤回其写明工程+标段、且在撤回范围内
  （如共用出入口）的未开工采用表授权，独立排水段等不在撤回范围的部分继续可办；
  已开工（已锁定）采用表仅留痕，授权与版本不变。
- **开工资格**：工程治理「开工登记」按工程+标段选取最新有效采用表，逐部分判定。
  争议项没有同标段可用意见覆盖时整标段不予开工，未通过原因按标段、按施工部分
  写回工程记录与采用表（能办/待核逐标段可见）。
- **版本冻结**：开工通过即在工程记录保存真正采用的意见编号与版本快照、并锁定采用表；
  之后补签/补报的意见不替换已开工记录采用的评审版本，重新打开原记录仍能核对。
  未开工的共用道路授权被撤回后，采用表回到「待重新核定」，须重新核定才能再办开工。
- **关联查询**：`GET /api/cross/section-adoption` 与
  `GET /api/cross/section-adoption/{project}/{section}` 按工程和标段聚合采用表、
  逐部分资格、标段意见清单与采用表历史，供工程列表与评审工作台共用。
