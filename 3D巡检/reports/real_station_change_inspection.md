# 真实工位点云变化巡检：数据标注修正、真实工位接入准备与验收报告

> **与第六轮的关系**：本报告对应第五轮的双期变化巡检与真实工位接入准备；第六轮起默认入口为「固定工位检修区占用巡检」，复用本报告的三期采集模板与 manifest 校验，并新增工位检修区配置、空置基准/阈值版本与现场六类对照验收流程。真实工位导入、配置与现场验收步骤请参见 `reports/occupancy_operation_guide.md`，第六轮交付结果见 `reports/occupancy_pilot.md`。

> **数据性质与验收口径（请先阅读）**
>
> 本仓库当前**没有同一工位的真实独立复扫（T1/T2）数据**：现有 IRIS-v2 LiDAR 与 VGGT 资产来自同一次真实单期采集，只能作“同一期几何对照”，不能作为现场双期变化验收。`toolbox-station-01` 的 `T0/T1/T2/T3` 为**合成移位样例**（程序化生成点云与照片，非实测复扫，`synthetic: true`），仅用于流程演示、阈值标定与回归测试。
>
> 因此本报告将结果分为两类严格区分：
>
> - **合成测试结果**：已完成端到端验收（T1 静止误报、T2 合成移位检测、T3 遮挡待复核、正式阈值保存、复核/配对/历史重开）。
> - **真实工位验收结果**：**待验收**（缺少真实独立复扫 T0/T1/T2 三期数据）。已交付三期数据目录、文件清单、模板、导入校验脚本与界面“待补采真实复扫”提示；真实工位残差、真实静止误报、真实旧址/新址检出与真实处理耗时待数据到位后按同一流程补跑。
>
> 无独立现场测量，**不报告真实定位或位移误差**；系统给出的位移为两个候选区域中心坐标差（系统估计值），已明确标注“不是独立测量误差”。

## 1. 一、数据来源标注修正

### 1.1 “合成移位样例”命名统一

- 界面：采集卡片/下拉选项/演示按钮/结果标签/历史列表/左下角数据属性统一显示“合成移位样例（非实测复扫）”；T2 不再出现“真实变化样例”。
- 样例生成脚本 `scripts/generate_change_demo_data.py`：T2 照片标题改为“T2 合成移位样例 · 工具箱移到 B”，T2 采集标签改为“T2 合成移位样例 · 工具箱移到 B”，source 改为“合成移位样例（程序化生成点云，非实测复扫）”，照片已重新生成（PNG 标注同步更新）。
- 采集清单 `data/changes/registry.json`：合成工位/采集 `source` 统一为“合成移位样例（程序化生成点云，非实测复扫）”；原有 T0/T1/T2/T3 点云文件与采集 ID 保留，PLY 修改时间未改变，既有历史运行去重键保持有效。
- 报告：`reports/change_inspection.md` 中“T2 工具箱移位（真实变化样例）”已改为“T2 工具箱移位（合成移位样例）”。

### 1.2 采集卡片、比对结果与导出报告的数据来源字段

- 采集卡片（基准期/复扫期/上传登记）显示：
  - 采集 ID、**工位编号**、**采集时间**、**数据来源**；
  - **设备类型**、**是否独立复扫**（是/否及原因）、采集批次号；
  - 坐标系、单位、点数、现场原图/合成样例照片。
- 比对结果栏显示：**比对类型**（合成移位样例 / 同一期几何对照 / 现场双期比对）、工位编号、是否独立复扫、基准期/复扫期数据来源与采集时间、采集照片与证据。
- 导出报告 `data/changes/runs/<run_id>/change_report.json` 与 `GET /api/changes/runs/{run_id}/report` 新增/统一补齐以下字段（历史旧运行在读取/同步时也会补齐并回写）：
  - `comparison` / `comparison_kind` / `comparison_label` / `independent_rescan`
  - `station_id` / `station_name`
  - `baseline_capture` / `rescan_capture`：`id/station_id/period/label/acquired_at/source/dataset/device_type/independent_rescan/synthetic/coordinate_system/units/point_cloud/photos`
  - `applied_params` / `station_formal_params` / `threshold_calibration`
  - `synthetic`、`status_note`
- 巡检记录 `inspections.details`（`layer='change'`）同步保存 `comparison*`、`independent_rescan`、两期采集摘要（含来源/时间/工位/独立复扫/设备类型/照片）、`station_id` 等。

### 1.3 比对类型判定规则（后端 `comparison_classification`，前后端共用）

| 条件 | 比对类型 | 说明 |
| --- | --- | --- |
| 任一方为合成数据（工位或采集 `synthetic=true`） | **合成移位样例** | 仅用于流程演示与阈值回归，不代表现场变化 |
| 同一工位、两次均非合成、复扫期 `independent_rescan=true`，且采集批次号/采集时间不同、点云文件不同 | **现场双期比对** | 只有满足该条件才允许显示“现场双期比对” |
| 其余真实数据（如同一期 LiDAR vs VGGT、复用同一文件/同一采集批次、非独立复扫） | **同一期几何对照** | 仅用于几何/重建对照，不作为真实变化验收 |

- 预检告警同步调整：`synthetic_test_data`（合成移位样例）、`same_period_geometry`（同一期几何对照）、`pending_real_rescan`（待补采真实复扫）；不再使用旧 `same_period_real_assets`。
- 独立复扫硬校验：`independent_rescan=true` 的采集若复用已有采集的点云文件会报 `duplicate_rescan_source`；若采集批次号/时间与已有采集相同会报 `not_independent_rescan`，导入与预检均拒绝。
- 原有合成样例、既有历史运行、巡检记录与证据均保留（本次没有清空历史）。

## 2. 二、真实工位三期数据接入准备（当前状态：待补采真实复扫）

### 2.1 三期采集目录与所需文件

已创建真实工位模板目录 `data/changes/stations/real-station-01/` 并登记工位 `real-station-01`（`real_rescan_pending=true`，界面显示“待补采真实复扫”）：

```
data/changes/stations/real-station-01/
├── manifest.json                     # 三期采集清单（填写后运行导入脚本）
├── manifest.template.json            # 清单模板
├── README.md                         # 目录说明与文件清单
├── T0_baseline/
│   ├── pointcloud.ply                # T0 基准期米制点云（工具箱在 A）
│   ├── README.txt
│   └── photos/                       # T0 现场原图（至少 1 张）
├── T1_static_rescan/
│   ├── pointcloud.ply                # T1 静止复扫米制点云（独立重新采集）
│   ├── README.txt
│   └── photos/                       # T1 现场原图（至少 1 张）
└── T2_change_rescan/
    ├── pointcloud.ply                # T2 变化复扫米制点云（独立重新采集，工具箱移到 B）
    ├── README.txt
    ├── photos/                       # T2 现场原图（至少 1 张，建议含 A/B 前后照片）
    └── field_measurement.json        # 可选：独立现场测量记录
```

所需文件清单（同时由界面“待补采真实复扫”区块与 `registry.json` 的 `required_files` 展示）：

1. `T0_baseline/pointcloud.ply` 与 `T0_baseline/photos/*.jpg|png`（至少 1 张）
2. `T1_static_rescan/pointcloud.ply` 与 `T1_static_rescan/photos/*.jpg|png`（至少 1 张）
3. `T2_change_rescan/pointcloud.ply` 与 `T2_change_rescan/photos/*.jpg|png`（至少 1 张）
4. `manifest.json`（填写工位配置与三期采集元数据：采集时间、设备类型、数据来源、独立采集批次号、坐标系、单位、固定参考区、共同 ROI、排除区、相机位姿/遮挡区、可选变换/现场测量）
5. `README.md` / `manifest.template.json`

### 2.2 导入与验证流程

- 脚本：`scripts/prepare_real_change_station.py`
  - `python scripts/prepare_real_change_station.py --prepare`：创建上述目录/模板并登记待补采工位（幂等）。
  - `python scripts/prepare_real_change_station.py --manifest data/changes/stations/real-station-01/manifest.json`：校验并导入登记。
- 校验项（任一不通过则拒绝并列出具体字段/原因，原始文件不修改不删除）：
  - 工位信息完整、单位为米、共同 ROI 6 个数、固定参考区 ≥1、变化排除区 ≥1；
  - 必须 T0/T1/T2 三期齐全；每期必须有标签、采集时间、数据来源、设备类型、坐标系、米制单位、有效点云、至少 1 张现场照片；
  - T0 `independent_rescan=false`；T1/T2 `independent_rescan=true` 且有独立采集批次号；
  - 点云文件必须位于 `data/` 内、可读、非空、无 NaN/Inf；
  - 三期点云内容摘要（SHA1）互不相同；照片集合摘要互不相同；T1/T2 采集时间不能与 T0 完全相同；采集批次号不能重复——禁止同一批照片重新裁切或复用点云冒充独立复扫。
- 页面侧导入入口同步增强：`POST /api/changes/captures/upload` 表单新增设备类型、独立复扫标记、采集批次号、可选现场证据照片（多文件，保存至 `data/changes/photos/`）；登记逻辑同样拒绝复用文件/批次。
- 当前界面状态：`iris2-zoneA-valve` 与 `real-station-01` 均显示“待补采真实复扫”；`real-station-01` 无可用采集时“开始两期比对”禁用，并展示上述所需文件清单与三期采集计划。`iris2-zoneA-valve` 的 LiDAR vs VGGT 预检/结果标为“同一期几何对照”。

## 3. 三、配准、正式阈值与变化检测（合成测试流程）

### 3.1 固定参考区与配准验证（合成工位）

- 固定参考区（5 处，参与配准质量验证）：地面固定参考区、后墙固定参考区、左侧墙固定参考区、右侧固定支架、左侧固定立柱。
- 排除区：工具箱可能变化区域 `[-0.95, 0, -0.05] – [0.8, 0.48, 0.65]`；与参考区重叠部分自动剔除，并在报告中注明“重叠部分已剔除出配准参考”。
- 模型：预配准米制输入（`pre_registered`）计算固定参考区最近邻残差；可选 `refine` 在固定参考区（排除变化区）做点到面 ICP 刚体精修；残差 P90 > 0.05 m 判 `review_required` 并把候选置为待复核。
- 共同范围：`[-1.7, 0, -1.3, 1.65, 1.9, 1.2]`，同时覆盖两期点云；未覆盖时结构化失败（`roi_not_covered_baseline/rescan`）。

### 3.2 正式阈值的标定与保存

- 流程：先跑 **T0 对 T1（静止对照）**，记录固定参考区残差与静止误报，再把该组参数保存为工位正式阈值；随后 **T0 对 T2（合成移位样例）** 沿用同一组参数。
- 新增接口/按钮：`POST /api/changes/stations/{station_id}/thresholds`（请求 `{source_run_id}`）；结果区按钮“保存当前参数为正式阈值（T0→T1 标定）”。保存后在 `registry.json` 的工位条目写入 `formal_params` 与 `threshold_calibration`（来源运行、参数、配准残差、固定参考区/排除区、静止误报区域数、耗时等），并在界面结果区显示“正式阈值（T0→T1 标定）”。选择工位时优先加载已保存正式阈值。
- 本次实测标定（合成移位样例，`toolbox-station-01`，来源运行 `ChangeRun-20261215083536-de8062`）：

| 项目 | 实测值 |
| --- | --- |
| 正式阈值 `voxel_mm / tolerance_mm / min_voxels` | **20 mm / 60 mm / 8 体素** |
| 配准模式 / 质量阈值 | `pre_registered` / P90 ≤ 0.05 m |
| 固定参考区配准残差（中位 / P90 / RMSE / 最大 / inlier 比例） | **0.01161 m / 0.02162 m / 0.01439 m / 0.05455 m / 0.9997** |
| T1 静止误报区域数 | **0 处**（新增 0 / 消失 0） |
| T1 处理耗时 | 602.3 ms |
| T0→T2 是否沿用同一组参数 | 是（20 mm / 60 mm / 8 体素） |

> 以上阈值与残差来自**合成移位样例**，仅证明流程与标定保存可用，不代表真实现场阈值；真实工位接入后须以真实 T0→T1 数据重新标定并保存。

## 4. 四、合成测试结果（端到端浏览器验收）

- 验收脚本：`scripts/verify_change_demo.py`（无头 Chrome + CDP，1600×1000，`http://127.0.0.1:8000/`）；结果文件 `data/verification/change/acceptance_result.json`。
- 端到端结果：**`ok=true`，控制台错误 0、未捕获异常 0、失败 HTTP 响应 0**。
- 后端测试：`backend/tests/test_change.py` **19 项通过**（新增比对分类、待补采工位、同批告警、独立复扫去重、正式阈值保存、真实三期清单校验与导入等）；全套 `python -m unittest discover -s backend\tests -t .` **64 项通过**。
- 验收流程：进入变化巡检 → 采集卡片标注校验 → T0→T1 静止对照与零误报 → 保存正式阈值 → T0→T2 合成移位检测 → 点击候选聚焦/证据回看 → 三视图同相机 → 复核（确认变化/判为误报）+ 移位配对 → 重复提交幂等 → T3 遮挡待复核 → 历史与巡检记录重开 → 坏 ROI 失败原因 → 真实单期工位“同一期几何对照/待补采真实复扫” → 待补采工位文件清单 → 切回单期巡检入口。
- 合成测试结果表：

| 项目 | 实测结果 |
| --- | --- |
| T1 静止误报区域数 | **0 处**（新增 0 / 消失 0 / 待复核 0；界面显示无候选变化区域） |
| T1 处理耗时 | 602.3 ms |
| T2 变化检测（合成移位样例） | 新增候选 **1**、消失候选 **1**、待复核 **0**；处理耗时 **1,502.7 ms** |
| T2 旧址（消失候选 R01） | 检出；中心 `[-0.5989, 0.2023, 0.2470] m`，包围盒 `[-0.8682, 0.0503, 0.0749] → [-0.3326, 0.2848, 0.4250] m`，1,388 体素，可见性 `visible` |
| T2 新址（新增候选 A01） | 检出；中心 `[0.4464, 0.2034, 0.3488] m`，包围盒 `[0.1827, 0.0579, 0.1742] → [0.7171, 0.2856, 0.5253] m`，1,381 体素，可见性 `visible` |
| 固定结构是否误报 | 否：墙/地面/固定支架/固定立柱未产生额外候选，总候选恰为 2 处 |
| 合成构造真值核对（仅自检） | 构造真值 A `(-0.60, 0.14, 0.25)`、B `(0.45, 0.14, 0.35)`；系统估计位移 **1.0502 m**（Δ `[1.0453, 0.0011, 0.1018] m`），构造距离 1.0548 m——**不是独立测量，不作为误差结论** |
| 三视图相机一致性 | 基准期 / 复扫期 / 变化叠加的相机位置/目标完全一致（`camera_identical=true`, `target_identical=true`） |
| 区域点击与证据 | 点击 R01/A01 相机聚焦对应包围盒；5 张证据图（3 张同视角点云截图 + 2 张现场/合成照片）全部加载成功 |
| 复核与配对 | A01=确认变化、R01=判为误报，写入 `change_regions`、`inspections` 与 `change_report.json`；A01↔R01 配对中心位移 1.0502 m；历史重开/巡检记录重开保留 |
| 重复提交幂等 | 运行 ID 不变、运行数不变、变化记录数不变（4→4），未重复创建历史 |
| T3 遮挡对照 | 新增 1 / 消失 1 / **待复核 1**；新增候选 A01 标“待复核 · 观测不足”，原因“候选区域落入遮挡/不可观测范围（T3 复扫遮挡/盲区（人为构造）），可见性证据不足”；耗时 1,403.5 ms |
| 失败原因界面 | 坏 ROI 提交显示“比对失败 · 共同范围覆盖检查”及 `roi_not_covered_baseline/rescan`、原始数据保留提示；无新增候选记录 |
| 标注校验 | 采集卡片含工位编号/数据来源/采集时间/是否独立复扫；T2 比对类型=合成移位样例；`iris2-zoneA-valve` 预检类型=同一期几何对照且显示待补采真实复扫；`real-station-01` 显示 9 项所需文件与三期计划，开始按钮禁用 |
| 单期入口保留 | 切回“实时巡检”正常（`iris2-zoneA-valve` / LiDAR / 齿轮与 VGGT 面板均可用）；巡检记录 27 条（变化记录 4 + 非变化记录 23） |

### 合成验收截图与同视角对比图（`data/verification/change/`）

- `01_change_entry_overlay.png`：变化巡检入口与采集卡片
- `02_t1_static_no_false_alarm.png`：T1 静止对照 0 误报
- `02b_t1_formal_thresholds.png`：T0→T1 正式阈值保存与显示
- `03_t2_change_overlay.png`：T2 合成移位样例叠加视图（合成移位样例标签）
- `04_t2_region_evidence.png`：点击候选后的聚焦与同视角证据
- `05_t2_review_and_pair.png`：确认变化/判为误报/移位配对
- `06_t3_occluded_pending.png`：T3 遮挡对照待复核
- `07_history_reopen.png`：历史重开保留复核与配对
- `08_failed_run_reason.png`：共同范围未覆盖的失败原因
- `10_same_period_geometry_label.png`：IRIS LiDAR/VGGT 同一期几何对照与待补采真实复扫标注
- `11_pending_real_rescan.png`：真实工位待补采真实复扫目录与文件清单
- `12_single_period_entry_kept_final.png`：单期实时巡检入口保留
- 同视角对比图：`comparison_baseline.png`、`comparison_rescan.png`、`comparison_overlay.png`、`comparison_photo_baseline.png`、`comparison_photo_rescan.png`
- 变化报告与点云示例（T2）：`data/changes/runs/ChangeRun-20261215083539-04b9f7/change_report.json`（读取后已由接口补齐数据来源/比对类型字段），`changes.ply`，`index.html`

## 5. 五、真实工位验收结果（当前：待验收）

| 真实工位验收项 | 状态 | 说明 |
| --- | --- | --- |
| 真实三期采集 T0/T1/T2 接入 | **待验收** | 仓库无真实独立复扫；已交付 `data/changes/stations/real-station-01/` 目录、模板、文件清单与导入校验脚本 |
| 真实独立复扫是否到位 | **待验收** | `iris2-zoneA-valve` 仅有同一期真实 LiDAR/VGGT，标为“同一期几何对照”；`real-station-01` 显示“待补采真实复扫” |
| 真实固定参考区配准残差 | **待验收** | 待真实 T0→T1 数据后按同一流程计算并保存；当前仅合成 T1 残差 P90 0.02162 m |
| 真实 T1 静止误报区域数 | **待验收** | 待真实 T0→T1；当前仅合成 T1 = 0 处 |
| 真实 T2 旧址/新址检出 | **待验收** | 待真实 T0→T2；当前仅合成移位样例 A01/R01 = 1/1 |
| 真实处理耗时 | **待验收** | 当前仅合成样例 0.6–1.5 s/次 |
| 真实定位/位移误差 | **无独立现场测量，不报告** | 真实数据接入后若提供独立控制点/全站仪/尺等测量，再报告误差；否则仅报告候选中心与系统估计位移 |
| 降级/真实资产联调 | 已具备 | 真实单期 LiDAR vs VGGT 可预检/比对，但明确标“同一期几何对照”，不作为变化验收 |

## 6. 交付物与启动/演示命令

### 6.1 本轮修改/新增文件

| 类型 | 文件 |
| --- | --- |
| 后端数据来源分类与字段 | `backend/app/change_inspection.py`（`comparison_classification`、`_station_public` 待补采/正式阈值、`_capture_public` 设备类型/独立复扫、预检告警、报告/摘要字段、`save_threshold_calibration`、独立复扫重复源校验） |
| 后端接口与报告补齐 | `backend/app/main.py`（`POST /api/changes/stations/{station_id}/thresholds`、上传字段/照片、`_enrich_change_report`、运行详情/摘要/落库字段） |
| 前端 | `frontend/src/change.tsx`（采集卡片/比对类型/待补采区块/正式阈值保存/上传表单/证据栏标注）、`frontend/src/App.tsx`（侧栏/场景标注/比对类型/待补采状态）、`frontend/src/styles.css` |
| 脚本 | `scripts/generate_change_demo_data.py`（合成移位样例标注与新字段）、`scripts/prepare_real_change_station.py`（新增：待补采真实工位模板/清单校验/导入）、`scripts/verify_change_demo.py`（更新验收流程） |
| 数据 | `data/changes/registry.json`、`data/changes/photos/*.png`（照片标注更新）、`data/changes/stations/real-station-01/**`（新增模板目录） |
| 测试 | `backend/tests/test_change.py`（新增分类、待补采、同批告警、独立复扫校验、正式阈值保存等测试） |
| 报告/文档 | `reports/change_inspection.md`（标签修正）、`reports/real_station_change_inspection.md`（本报告）、`README.md` |

### 6.2 启动与演示

```powershell
Set-Location 'D:\document\工创赛\3D巡检'
$env:npm_config_cache = 'D:\document\工创赛\3D巡检\.npm-cache'
npm.cmd --prefix frontend run build
.\scripts\run_cached.ps1
```

演示步骤（合成移位样例回归与阈值标定）：

1. 打开 `http://127.0.0.1:8000/`，确认“实时巡检”单期页面正常；“变化巡检”入口进入。
2. 工位 `toolbox-station-01`（标注合成移位样例），基准期 T0，选 T1 静止对照 → “检查采集信息” → “开始两期比对” → 结果 0/0/0。
3. 点击“保存当前参数为正式阈值（T0→T1 标定）”，结果区显示正式阈值、残差、静止误报 0 与来源运行，`registry.json` 写入 `formal_params` / `threshold_calibration`。
4. 选“T2 合成移位样例” → 使用同一组正式阈值开始比对 → 新增 1 / 消失 1；三视图切换相机不变；点击候选聚焦包围盒并查看同视角截图/照片；确认变化/判为误报/移位配对；重复提交复用原运行。
5. 选“T3 遮挡对照（合成）”验证待复核；将 ROI 改为 `10,10,10,11,11,11` 验证失败原因与原始数据保留。
6. 工位切到 `iris2-zoneA-valve`：预检/结果显示“同一期几何对照”与“待补采真实复扫”；切到 `real-station-01`：显示“待补采真实复扫”、三期数据目录与 9 项文件清单。
7. 真实数据到位后：按下文模板填入 `T0/T1/T2` 点云与照片 → 运行导入脚本 → 选择 `real-station-01` 重新执行 T0→T1 标定与 T0→T2 变化检测。

### 6.3 真实复扫导入命令（数据到位后）

```powershell
# 1) 创建/刷新待补采真实工位模板与文件清单
.\.venv\Scripts\python.exe scripts\prepare_real_change_station.py --prepare

# 2) 将真实三期文件放入 data/changes/stations/real-station-01/ 并填写 manifest.json 后导入校验
.\.venv\Scripts\python.exe scripts\prepare_real_change_station.py --manifest data\changes\stations\real-station-01\manifest.json

# 3) 运行测试与浏览器验收
.\.venv\Scripts\python.exe -m unittest discover -s backend\tests -t .
.\.venv\Scripts\python.exe scripts\verify_change_demo.py
```

## 7. 待补采/待实测清单

1. 真实工位 `real-station-01` 的三期独立采集点云与现场照片（T0 基准期、T1 静止复扫、T2 变化复扫），设备类型优先统一为同一种 LiDAR/RGB-D，或手机多视角照片分别三次独立运行 VGGT 并用同一组固定控制点统一尺度/坐标。
2. 真实 T0→T1 配准残差与静止误报记录，据此重新确定并保存真实工位正式阈值；再用同一组参数执行 T0→T2。
3. 独立现场测量记录（如尺/全站仪/控制点）用于报告真实位移误差；无独立测量时只报告候选中心与系统估计位移。
4. 真实工位网页端验收（导入三期 → 静止对照 → 变化检测 → 点选回看 → 保存复核）；在真实数据到位前，真实工位验收项保持“待验收”。
