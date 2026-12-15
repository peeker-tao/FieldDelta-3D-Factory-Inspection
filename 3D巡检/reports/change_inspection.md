# 真实工厂双期点云变化巡检：验收报告

> **数据性质声明（重要）**
> - 本仓库现有 IRIS-v2 / VGGT 资产来自**同一次真实单期采集**，只能证明真实单期点云可被登记到变化巡检采集清单、可正常查看与联调，**不能用于验证真实变化检测**；两期 LiDAR/VGGT 对比在系统与报告中明确标为“同一期几何对照”。
> - 本次变化验收使用的工位 `toolbox-station-01` 的 `T0/T1/T2/T3` 四期点云与现场照片均为**人为构造的测试数据**（程序化生成、非实测复扫），在 `data/changes/registry.json` 中标记 `synthetic: true`，界面显示“人为构造测试数据”，照片带 `SYNTHETIC TEST DATA - NOT REAL RESCAN` 水印。
> - 由于没有独立的现场复扫与独立测量（全站仪/标尺/控制点等），**本报告不报告真实的定位误差或位移测量误差**；下文给出的候选中心与构造真值的差值仅用于核对软件流程，构造真值 `truth.note` 明确写为“不是独立测量”。

## 1. 交付范围与新增/修改文件

| 类型 | 文件 | 作用 |
| --- | --- | --- |
| 后端算法 | `backend/app/change_inspection.py` | 采集清单校验/缺项说明、共同范围覆盖检查、固定参考区配准残差、可挑选的点面刚性精修（自动排除变化区）、候选区域遮挡/相机可见性判断、同视角证据图渲染、两期变化分析流水线与报表/PLY/预览输出 |
| 后端接口与记录 | `backend/app/main.py` | `/api/changes/*` 路由、后台线程执行与进度、幂等与去重、复核状态写入、一增一减移位配对、失败原因结构化返回；SQLite 新增 `change_runs`、`change_regions` 表；每个候选区域同时生成一条 `inspections` 记录（`details.layer='change'`）；静态路径开放 `data/changes` |
| 前端 | `frontend/src/change.tsx` | 变化巡检面板 `ChangeInspectionPanel` 与三维场景 `ChangeScene`：工位/基准期/复扫期选择、演示复扫快捷按钮、采集卡片、体素/容差/最小区域/配准模式/ROI/可见性配置、预检、进度条、失败原因、历史比对、候选列表、区域详情、同视角证据、现场照片、复核按钮、移位配对、PLY 上传登记表单 |
| 前端整合 | `frontend/src/App.tsx`、`frontend/src/styles.css` | 顶部“变化巡检”入口与“实时巡检”并存；基准期/复扫期/变化叠加三视图共用同一相机角度与缩放；候选框/标记/点击聚焦；左侧变化巡检状态栏与历史记录联动；新增 `.change-*` 样式 |
| 合成样例 | `scripts/generate_change_demo_data.py`、`data/changes/**` | 生成 T0/T1/T2/T3 米制点云、带水印照片与 `registry.json`；登记真实单期 IRIS 采集（只读登记，不伪造复扫） |
| 浏览器验收 | `scripts/verify_change_demo.py`、`data/verification/change/**` | 无头 Chrome + CDP 全流程验收，输出截图、同视角对比图与 `acceptance_result.json` |
| 测试 | `backend/tests/test_change.py` | 新增 13 项后端测试（采集清单、缺项、静态零误报、移位定位、遮挡待复核、单视角可见性、刚性精修、PLY 登记、运行生命周期/幂等/复核/配对/失败复用、422 结构化错误、上传校验） |
| 报告 | `reports/change_inspection.md` | 本报告 |

## 2. 数据目录与采集清单

- `data/changes/registry.json`：工位与采集清单。
  - 工位 `toolbox-station-01`（`synthetic: true`）：坐标系“工位米制坐标（X 向右，Y 向上，Z 向前；单位 m）”，统一单位 `m`；共同范围默认 `[-1.7, 0, -1.3, 1.65, 1.9, 1.2]`；固定参考区 5 处（地面、后墙、左侧墙、右侧固定支架、左侧固定立柱）；变化排除区 `[-0.95,0,-0.05]–[0.8,0.48,0.65]`（工具箱可能变化区域，不参与配准参考）；默认参数 `voxel_mm=20`、`tolerance_mm=60`、`min_voxels=8`、`registration_mode=pre_registered`；`truth` 仅作为构造自检参考。
  - 工位 `iris2-zoneA-valve`（`synthetic: false`）：登记真实单期 LiDAR 参考 `data/scenes/iris2-zoneA-valve/lidar_reference.ply` 与真实单期 VGGT 点云 `cloud_refined.ply`，照片为 4 张真实关键帧；备注明确“两期均为同一期真实资产，仅用于采集清单与页面联调，真实变化验收需要独立复扫”。
- 采集清单（`captures`）字段：`id`、`station_id`、`period`、`label`、`acquired_at`、`source`、`dataset`、`synthetic`、`point_cloud`、`photos`、`coordinate_system`、`units`、`camera_poses`、`occluded_rois`、`transform`、`note`。
- 样例生成参数：

| 采集 ID | 点云 | 点数 | 生成条件 | 声明 |
| --- | --- | ---: | --- | --- |
| `T0-baseline-A` | `data/changes/stations/toolbox-station-01/T0_baseline_toolbox_A.ply` | 60,982 | 工具箱在 A(-0.60, 0.14, 0.25)，噪声 σ=1.8 mm | 人为构造测试数据 |
| `T1-static-A` | `.../T1_static_rescan_toolbox_A.ply` | 57,936 | 同一几何，不同随机种子，噪声 σ=4.2 mm，5% 丢点 | 人为构造测试数据 |
| `T2-moved-B` | `.../T2_change_rescan_toolbox_B.ply` | 59,710 | 工具箱移到 B(0.45, 0.14, 0.35)，σ=2.0 mm，2% 丢点 | 人为构造测试数据 |
| `T3-occluded-B` | `.../T3_occluded_rescan_toolbox_B.ply` | 55,357 | 工具箱在 B，但复扫仅保留 B 左侧 0.16 m 可见条带，其余落在遮挡/盲区 ROI `[0.15,0,0.10,1.05,0.52,0.78]` | 人为构造测试数据 |
| `iris2-T0-lidar` | `data/scenes/iris2-zoneA-valve/lidar_reference.ply` | — | 真实单期 LiDAR | 真实单期资产 |
| `iris2-T0-vggt4` | `data/scenes/iris2-zoneA-valve/cloud_refined.ply` | — | 真实单期 VGGT | 真实单期资产 |

- 合成照片：`data/changes/photos/*.png`（1280×960，带声明水印）；合成相机位姿：`data/changes/photos` 对应采集均带 `camera_poses`（`fixed-cam-01`，位置 `[-0.25,1.55,2.60]`，朝向 `[0,0.35,0]`，HFOV 78°，注明非真实标定相机）。
- 运行产物：
  - `data/changes/runs/<run_id>/change_report.json`：兼容原有 `changes.ply` 报告字段（`before/after/roi_m/voxel_mm/tolerance_mm/min_voxels/added_candidates/removed_candidates/limits`），另含 `run_id/station_id/baseline_capture/rescan_capture/registration/candidates/pairs/synthetic/engine_version/generated_at/status_note`。
  - `data/changes/runs/<run_id>/changes.ply`：头部注释 `orange-red added candidate; cyan removed candidate; units meters`，点云包含新增候选（橙红）与消失候选（青色）。
  - `data/changes/runs/<run_id>/index.html`：三视角静态预览页。
  - `data/evidence/changes/<run_id>/<region_id>_{baseline,rescan,overlay}.png`：每区域同视角基准期/复扫期/变化叠加截图（960×720）。
  - `data/changes/uploads/*.ply`：通过页面表单上传登记的 PLY（原文件保留）。
  - `data/inspection.sqlite3`：`change_runs` 保存参数、配准、进度、摘要、错误与配对；`change_regions` 保存每个候选区域编号/类型/中心/包围盒/体素数/参数/复核状态/待复核原因/可见性/证据/记录 ID；`inspections` 每个区域一条记录，`details.layer='change'`，包含两期采集时间/照片/证据/配准摘要/复核状态/合成标记。

## 3. 算法与阈值

### 3.1 采集校验与预检

- 缺少必要信息时返回具体缺项并保留原始数据（不修改/不删除）：`missing_station`、`missing_point_cloud`、`point_cloud_missing_file`、`point_cloud_outside_data`、`missing_coordinate_system`、`units_not_metric`、`missing_acquired_at`、`missing_source`、`capture_not_found`、`same_capture`、`station_mismatch`、`coordinate_frame_mismatch_requires_transform`、`invalid_roi`、`invalid_params`、`roi_not_covered_baseline`、`roi_not_covered_rescan`。
- 两期必须属于同一工位且坐标系一致（或提供变换矩阵）；支持 `baseline_transform` / `rescan_transform`（identity / 4×4 matrix / rotation+translation+scale）。
- 预检检查：采集清单与文件、单位是否为米、坐标系/变换、共同范围覆盖点数、固定参考区点数与配准残差；返回 `ok/stage/message/issues/warnings/resolved` 与 `comparison` 分类：同一期真实资产给出 `same_period_geometry`（“同一期几何对照”）与 `pending_real_rescan`（“待补采真实复扫”）警告，合成数据给出 `synthetic_test_data`（“合成移位样例”）警告。

### 3.2 配准与共同观测范围

- 使用地面/墙面/固定支架/立柱等固定参考区验证配准；工具箱等变化区域 `exclude_rois` 从固定参考中剔除（参考区与排除区重叠时在报告中注明“重叠部分已剔除出配准参考”）。
- `pre_registered` 模式：输入为预配准米制点云，变换为单位矩阵，同时计算固定参考区最近邻残差（中位/P90/RMSE/最大/inlier 比例）判断质量。
- `refine` 模式：仅在固定参考区（排除变化区）做**点到面 ICP** 刚性精修，保存 4×4 变换矩阵、残差与迭代信息；对平面主导的工厂点云可稳定恢复平移（单元测试注入 `[0.06,-0.02,0.03] m` 偏移后估计 `[-0.0599,0.0202,-0.0297] m`，残差 P90 由 0.0656 m 降至约 0.02 m 采样网格基线）。
- 配准质量阈值 `max_registration_p90_m = 0.05 m`；残差 P90 超过阈值判定 `quality='review_required'`，所有候选区域自动加注“配准质量不足”进入待复核，不把整片设备边缘当成变化。
- 共同范围需同时覆盖两期点云；任一期未覆盖时报告 `roi_not_covered_baseline/rescan` 并失败，不产生候选与记录。
- 可见性：若采集提供相机位姿（内参+外参或 position/look_at/HFOV），投影候选区域采样点（中心+8 角点）判断两期是否在视野内；候选区域落入 `occluded_rois`（遮挡/盲区）时，即使几何上有增减也进入“待复核 · 观测不足”；仅一期可见/另一期不可见同样进入待复核；两期均无相机位姿时按人工共同 ROI 处理，`visibility=null` 不强制待复核。

### 3.3 复用现有变化算法

- 复用 `scripts/compare_scene_changes.py` 的体素采样、FLANN 最近邻双向匹配（`tolerance_mm`，通过距离平方与 `tolerance_mm` 平方比较）、连通区域聚合（`min_voxels`）与 `changes.ply` 写入逻辑；报告保持与 `compare_scene_changes.py` 兼容字段。
- 双向比较：每个复扫期体素在基准期点云中找不到 `tolerance_mm` 内近邻 → **新增候选**（橙红）；每个基准期体素在复扫期找不到近邻 → **消失候选**（青色）。
- 每个候选区域唯一编号（`<run_id>-A01` / `<run_id>-R01`）、类型（`added/removed`）、中心、包围盒、体素数、采用参数、复核状态、待复核标记/原因、可见性、证据路径、记录 ID。
- 支持确认“一增一减为同一次移位”：记录两区域中心差 `delta_m` 与中心距 `displacement_m`、确认时间与备注；界面明确“位移为两候选中心差，由巡检人员确认，不是独立测量误差”。

### 3.4 默认阈值及依据（在 T1 静止复扫上整定）

| 参数 | 默认值 | 依据/验证 |
| --- | ---: | --- |
| 体素大小 `voxel_mm` | 20 mm | 合成点云平面采样步长约 22–24 mm、工具箱 12 mm；20 mm 体素可保留候选形态并抑制采样抖动 |
| 距离容差 `tolerance_mm` | 60 mm | T1 静止复扫（不同随机种子 + 4.2 mm 噪声 + 5% 丢点）固定参考区残差 P90 为 21.6 mm、中位约 10.6 mm；60 mm 约为 P90 的 2.8 倍，T1 实测 **0 个误报候选**；T2 工具箱移动 1.05 m 仍能稳定检出 |
| 最小区域 `min_voxels` | 8 体素 | 20 mm 体素下 8 体素约 64 cm³ 连通块，可过滤孤立噪声；T2 新增/消失区域体素数 1,381/1,388，T3 可见部分 516 |
| 配准质量阈值 `max_registration_p90_m` | 50 mm | T1/T2/T3 残差 P90 约 21.6 mm 通过；注入 60 mm 未配准偏移时 P90 约 65.6 mm 触发复核 |
| 配准模式 `registration_mode` | `pre_registered` | 两期样例已预配准；真实数据可选择 `refine` 做固定参考区点到面刚性精修 |
| 可见性检查 | 开启 | T3 遮挡区进入“待复核”；单视角/配准质量不足均进入待复核 |

前端“体素大小 / 距离容差 / 最小区域 / 配准模式 / 共同 ROI / 可见性检查”均可调整后重新比对，参数随候选区域保存。

## 4. 页面交互与记录

- 顶部导航保留“实时巡检 / 变化巡检 / 场景资产 / 导出记录”；点击“变化巡检”进入新面板，原单期巡检页面与记录不受影响。
- 右栏选择工位、基准期、复扫期（含 T1/T2/T3 演示复扫快捷按钮）；显示两期采集卡片（来源、时间、坐标系/单位/点数、照片、合成/真实标签）。
- “基准期 / 复扫期 / 变化叠加”三种视图只切换点云与叠加层可见性，不改变相机位置/朝向/缩放（验收中三视图相机均为 `1.476,0.956,1.846`，目标均为 `0.450,0.172,0.350`）。新增候选橙红、消失候选青色、待复核在候选列表/标记上单独标注“待复核 · 观测不足”，变化叠加视图带图例。
- 预检显示检查项、覆盖点数、固定参考区/排除区、配准模式与残差；处理中显示阶段与百分比进度条；失败显示阶段、具体失败原因列表与“原始采集清单与点云文件均已保留，未做修改或删除”。
- 候选区域列表显示唯一编号、类型、中心/包围盒、体素数、复核状态与配对标记；点击区域行或三维标记会聚焦包围盒并显示详情与证据栏（基准期/复扫期/变化叠加同视角截图 3 张、现场照片、两期采集时间与区域坐标/包围盒）。
- 复核按钮“确认变化 / 判为误报 / 待复核”写入 `change_regions`、`inspections` 记录与 `change_report.json`；可从历史比对或左侧巡检记录重新打开，状态与证据保留。
- 相同采集与参数再次提交复用原运行（相同 `client_request_id` 或相同去重键），不重复创建历史运行、候选或巡检记录；失败运行重试复用同一历史行。
- 通过页面 `<details>` 表单可上传已配准米制 PLY 登记新采集（校验 PLY/工位/单位/坐标系/时间等元数据，保留上传原文件）。

## 5. 浏览器端到端验收结果

验收脚本：`scripts/verify_change_demo.py`（无头 Chrome + CDP，1600×1000，`http://127.0.0.1:8000/`）；结果文件 `data/verification/change/acceptance_result.json`。**控制台错误 0、未捕获异常 0、HTTP 4xx/5xx 失败响应 0，`ok=true`。**

| 项目 | 实测结果 |
| --- | --- |
| 采集预检（T0→T1/T2/T3） | 全部“预检通过”；共同范围覆盖基准期 22,109 点 / 复扫期 21,010（T1）或 21,629（T2）、18,188（T3）；固定参考区 5 处、排除区 1 处；警告“当前数据为人为构造的测试样例（非实测复扫）” |
| 配准（T0→T2） | 模式 `pre_registered`、质量 `ok`、固定参考区残差中位 0.0106 m / P90 0.0217 m（阈值 0.05 m）；报告注明“地面固定参考区与工具箱可能变化区域重叠部分已剔除出配准参考” |
| **T1 静止复扫（静止误报统计）** | **新增候选 0、消失候选 0、待复核 0**；界面显示“当前参数下未产生候选变化区域”；处理耗时 602.3 ms（本次浏览器运行） |
| **T2 工具箱移位（合成移位样例）** | **新增候选 1、消失候选 1、待复核 0**；处理耗时 1,502.7 ms（含 3 张证据图渲染与写盘） |
| T2 消失候选 R01 | 类型“消失候选”，中心 `[-0.5989, 0.2023, 0.2470] m`，包围盒 `[-0.8682, 0.0503, 0.0749] → [-0.3326, 0.2848, 0.4250] m`，1,388 体素，可见性 `visible`（固定设备未被误报，总候选恰为 2 处） |
| T2 新增候选 A01 | 类型“新增候选”，中心 `[0.4464, 0.2034, 0.3488] m`，包围盒 `[0.1827, 0.0579, 0.1742] → [0.7171, 0.2856, 0.5253] m`，1,381 体素，可见性 `visible` |
| 与合成构造真值核对（仅流程自检，非独立测量） | 工具箱 A 中心 `(-0.60,0.14,0.25)`、B 中心 `(0.45,0.14,0.35)`；候选中心与构造真值中心距离约 9 cm 量级（表面观测中心与体中心定义不同；不据此报告真实定位误差） |
| 区域点击与聚焦 | 点击 R01 后相机目标由 A01 处 `0.438,0.197,0.340` 移至 R01 `-0.511,0.168,0.258`；再点击 A01 聚焦到 `0.450,0.172,0.350`；焦点卡片与证据栏更新，5 张证据图（3 张同视角点云截图 + 2 张照片）全部加载成功 |
| 三视图相机一致性 | 基准期 / 复扫期 / 变化叠加：相机 `1.476,0.956,1.846`，目标 `0.450,0.172,0.350`，三视图完全相同（`camera_identical=true`, `target_identical=true`） |
| 复核保存 | A01 保存为“确认变化”，R01 保存为“判为误报”；`inspections` 对应记录 `review_status` 与 `change_report.json` 同步 |
| 一增一减移位配对 | 确认 A01↔R01 为同一次移位：中心位移 **1.0502 m**（Δ `[1.0453, 0.0011, 0.1018] m`）；合成构造距离为 1.0548 m（仅构造自检，非独立测量）；界面注明“不是独立测量误差” |
| 相同数据+参数重复提交 | 运行 ID 前后相同（`ChangeRun-20261215083539-04b9f7`），运行数 2→2、变化记录数 2→2，历史列表条数不变；界面提示复用原运行 |
| **T3 遮挡对照** | 新增候选 1、消失候选 1、**待复核 1**；处理耗时 1,403.5 ms；新增候选 A01 标记“待复核 · 观测不足”，待复核原因“候选区域落入遮挡/不可观测范围（T3 复扫遮挡/盲区（人为构造）），可见性证据不足”，`visibility.status=occluded`、`pending_review=true`；消失候选不受影响 |
| 历史重新打开 | 历史列表重新打开 T2 运行：区域行保持 2 条，A01 仍“确认变化”、R01 仍“判为误报”，配对信息保留；从左侧巡检记录点击 R01 记录可回到变化巡检并自动选中 R01、视图为变化叠加 |
| 失败原因与原始数据保留 | 将共同 ROI 改为 `[10,10,10,11,11,11]` 后提交：界面显示“比对失败 · 共同范围覆盖检查”及 `roi_not_covered_baseline` / `roi_not_covered_rescan` 具体说明，并提示“原始采集清单与点云文件均已保留，未做修改或删除”；变化巡检记录数保持 4 条（失败运行不产生候选记录与区域记录） |
| 既有单期入口 | 切回“实时巡检”：页面仍加载 `iris2-zoneA-valve` 单期场景（`cameraData=lidar`）、齿轮面板与 VGGT 调参面板存在；巡检记录总数 27 条（其中变化记录 4 条、非变化记录 23 条，均保留） |
| 后端测试 | 全部 `python -m unittest discover -s backend\tests -t .`：**58 项通过**（含新增 `backend/tests/test_change.py` 13 项） |

验收截图与同视角对比图（均位于 `data/verification/change/`）：

- `01_change_entry_overlay.png`：变化巡检入口与变化叠加初始界面
- `02_t1_static_no_false_alarm.png`：T1 静止复扫 0 误报
- `03_t2_change_overlay.png`：T2 工具箱移位，新增（橙红）/消失（青色）叠加
- `04_t2_region_evidence.png`：点击候选区域后的聚焦与两期证据栏
- `05_t2_review_and_pair.png`：确认变化 / 判为误报 / 移位配对
- `06_t3_occluded_pending.png`：T3 遮挡对照，待复核 · 观测不足
- `07_history_reopen.png`：历史比对重新打开，复核与配对保留
- `08_failed_run_reason.png`：共同范围未覆盖时的失败阶段与原因
- `09_single_period_entry_kept.png`：原有单期实时巡检入口保留
- 同视角对比图：`comparison_baseline.png`（基准期）、`comparison_rescan.png`（复扫期）、`comparison_overlay.png`（变化叠加）、`comparison_photo_baseline.png`（T0 合成照片）、`comparison_photo_rescan.png`（T2 合成照片）
- 每次运行的原始报告与点云：`data/changes/runs/ChangeRun-20261215083539-04b9f7/{change_report.json, changes.ply, index.html}`（T2 示例）等。

## 6. 启动、演示步骤与常用命令

```powershell
Set-Location 'D:\document\工创赛\3D巡检'

# 构建前端（如已构建可跳过）
$env:npm_config_cache = 'D:\document\工创赛\3D巡检\.npm-cache'
npm.cmd --prefix frontend run build

# 启动缓存模式单入口（后端 + 已构建前端，http://127.0.0.1:8000/）
.\scripts\run_cached.ps1

# 或开发方式单独启动后端
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --app-dir . --host 127.0.0.1 --port 8000
```

演示步骤（与浏览器验收一致）：

1. 打开 `http://127.0.0.1:8000/`，确认默认单期巡检页面正常（既有入口保留）。
2. 点击顶部“变化巡检”，选择工位 `toolbox-station-01`（界面标明“人为构造样例”），基准期 `T0-baseline-A`。
3. 先选演示复扫“T1 静止”，点击“检查采集信息”查看预检/残差，再点击“开始两期比对”：结果应为新增 0 / 消失 0 / 待复核 0。
4. 选“T2 工具箱移位”，点击“开始两期比对”：结果 1 个新增候选（橙红）与 1 个消失候选（青色）；在基准期 / 复扫期 / 变化叠加间切换（相机保持同一角度与缩放）；点击区域行或三维标记聚焦包围盒，查看两期同视角截图、现场照片、采集时间与区域坐标。
5. 对新增候选点击“确认变化”，对消失候选点击“判为误报”；选中新增候选，在“一增一减同一次移位确认”中选择消失候选并点击“确认同一次移位”；可再次点击“开始两期比对”验证复用原运行、不重复历史。
6. 选“T3 遮挡对照”并比对：新增候选显示“待复核 · 观测不足”及遮挡原因；在“历史比对”或左侧“真实巡检记录”中可重新打开 T2 与 T3 的候选、证据与复核状态。
7. 如需验证缺项/失败提示：把共同 ROI 改为 `10,10,10,11,11,11` 后提交，界面显示“共同范围覆盖检查”阶段与 `roi_not_covered_*` 原因，并说明原始数据保留。

复现验收：

```powershell
.\.venv\Scripts\python.exe scripts\generate_change_demo_data.py   # 可重新生成合成样例
.\.venv\Scripts\python.exe scripts\verify_change_demo.py          # 无头 Chrome 端到端验收
.\.venv\Scripts\python.exe -m unittest backend.tests.test_change -v
.\.venv\Scripts\python.exe -m unittest discover -s backend\tests -t .
```

## 7. 待实测项（当前证据边界）

1. **真实独立复扫**：现有 IRIS/VGGT 资产为同一期，真实变化验收必须补采独立复扫（建议使用同一工位/坐标系/扫描仪或同一全景站点，保持预配准或提供控制点）。
2. **真实照片路线**：每个采集期独立运行 VGGT 并做尺度校准/到工位坐标配准；当前 `photo route` 代码路径提供了采集元数据与位姿字段，但尚未用真实两期照片实测尺度与配准残差。
3. **真实 LiDAR 路线**：同一流程可接入两期预配准 LiDAR 点云；需实测配准残差（含 `refine` 点到面 ICP 或控制点/标定板对齐）并复核 `max_registration_p90_m` 等阈值。
4. **真实独立测量**：现场存在独立控制点/全站仪/钢尺等测量时，才可报告真实定位/位移误差；本次仅以合成构造真值做流程自检，不作为精度结论。
5. **阈值现场复核**：在真实静止复扫样本上统计固定参考区残差与误报数，按现场噪声/采样密度重新整定体素、容差与最小区域；遮挡区建议使用现场遮挡多边形/相机位姿标定。
6. **大点云性能与上传**：本次合成样例约 6 万点/期、单次处理约 0.6–1.8 s（含证据图）；真实百万级/千万级点云的加载、配准与浏览器显示性能待实测。
