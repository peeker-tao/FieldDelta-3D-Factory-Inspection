# 固定工位检修区占用巡检试点（FieldDelta Occupancy Pilot）交付报告

> **数据声明（重要）**
> - 本轮默认工位 `toolbox-station-01` 的 `T0~T7` 全部为**程序化合成的软件联调数据（`synthetic: true`，非实测复扫）**：T0 空置基准；T1 空置对照；T2 占用对照（工具箱移入检修区 B）；T3 遮挡对照（部分检修区被遮挡/盲区）；T4 移除对照（移回检修区外 A）；T5 区域外对照（放到检修区外 C）；T6 单位错误对照（`units=mm`）；T7 配准失败对照（整幅点云平移且控制点超差）。
> - 现有真实 IRIS-v2 LiDAR 与 VGGT 仍来自**同一期现场**，只保留在“独立演示”入口，不作真实双期比对。
> - 当前**没有真实工位同一检修区的独立复扫数据**，因此真实工位验收项、未参与开发人员的操作计时、真实检出率/误报率/定位精度**全部待实测**，本报告**不使用合成联调结果汇报现场检出率、误报或精度**；下文验收结果仅证明软件流程与失败处理按设计工作。
> - 管理员工位配置、真实工位 manifest 导入、现场六类对照验收记录模板与常见报错处理见配套手册 `reports/occupancy_operation_guide.md`。

## 0. 需求条款与实现对应

| 需求条款 | 实现位置 | 验证证据 |
| --- | --- | --- |
| 一、工位配置与日常巡检分离（一次性配置检修区/固定参考区/站位/基准/阈值；日常只选工位+复扫；高级设置收起；基准确认发布与版本保留；历史可追溯版本） | `backend/app/occupancy_inspection.py`（配置、TV/BV 版本、`build_inspect_payload`）、`backend/app/main.py`（`/api/occupancy/*`、`change_runs` 版本列与迁移）、`frontend/src/change.tsx`（管理员配置区、高级设置、自动基准/阈值） | `backend/tests/test_occupancy.py` 的配置/版本/基准测试；验收中 BV-0001→BV-0002 旧版保留并切回、TV-0001~0003 历史保留、运行记录含 `baseline_version`/`threshold_version` |
| 二、可复核占用候选（配准残差/控制点失败→需重扫并保留证据；区内优先、区外单列；视线/遮挡与未观测不计空置；无深度证据标视线未验证；四种整体状态；复核结论） | `occupancy_inspection.py` 的 `classify_region_sightline`、`analyze_zone_coverage`、`check_control_points`、`apply_occupancy`；`change_inspection.py` 的 `units_not_metric`、配准失败清空候选 | 19 项占用测试；验收 T1/T2/T3/T4/T5/T6/T7 的 API 状态与界面状态、需重扫/需补拍原因、失败运行证据保留 |
| 三、页面与证据流程（默认首屏；三维检修区边界；点击候选聚焦、同视角基准/复扫对照、照片与复核；历史重开同一证据；独立演示入口保留） | `frontend/src/change.tsx` 与 `frontend/src/App.tsx`：默认 `appMode='change'`、`ChangeScene` 检修区边界、候选/证据/复核/管理员/历史 UI、独立演示导航 | `scripts/verify_occupancy_demo.py`：`acceptance_result.json` `ok=true`、0 控制台错误/JS 异常/失败响应；14 张界面截图 + 5 张对照图 |
| 四、真实现场验收（空置/占用/移除/遮挡/区域外/未参与人员操作） | 软件流程与导入校验已就绪（真实工位模板、manifest 校验、独立复扫去重、操作手册记录模板） | **待实测**：仓库无真实工位独立复扫；仅合成 T0~T7 验证软件行为，清单见第 6 节 |

## 1. 交付范围与修改文件

### 1.1 后端
- 新增 `backend/app/occupancy_inspection.py`：工位检修区配置、阈值/空置基准版本、管理员配置保存、空置基准确认发布与切换、日常巡检 payload 组装（自动带入当前有效空置基准和阈值）、相机前景深度视线/遮挡判断、检修区体素覆盖（未观测区域不计为空置）、固定控制点校验、占用候选/区外变化归类、整体状态判定（`检出占用候选` / `已观测范围内未发现占用` / `观测不足` / `配准失败`）与 `需重扫`/`需补拍`原因。
- 修改 `backend/app/change_inspection.py`：
  - 采集元数据增加 `route`（采集路线）与 `standpoint`（站位）；支持将非米制采集以证据形式登记（`allow_non_metric_evidence`），巡检运行明确以“数据单位检查 / 需重扫”失败但保留采集与照片。
  - `build_resolved_config` / `analyze_pair` 传递并应用 `occupancy_mode` / `occupancy_snapshot`；写回 `occupancy`、`occupancy_mode`、区域 `in_inspection_zone`/`zone_scope`/`occupancy_candidate`/`sightline`/`recommended_review` 及同视角证据。
  - 配准残差超阈值或固定控制点校验失败时进入“配准失败 / 需重扫”，不再输出大量无效候选（几何比较已不可信），原始采集证据保留。
  - 注册表 `load_registry`/`save_registry` 增加进程内锁、原子替换与 Windows 冲突重试，避免轮询与保存并发时读到半写文件。
- 修改 `backend/app/main.py`：
  - 新增/扩展模型与接口：`GET /api/occupancy/stations`、`GET/PUT /api/occupancy/stations/{station_id}/config`、`POST /api/occupancy/stations/{station_id}/baselines`、`POST /api/occupancy/stations/{station_id}/baselines/{version_id}/activate`、`POST /api/occupancy/inspect`、`GET /api/occupancy/runs`；扩展 `/api/changes/captures/upload` 表单字段（路线、站位、非米制证据）；`/api/changes/runs/{run_id}/regions/{region_id}/review` 支持 `确认占用 / 判为误报 / 需补拍 / 待复核`。
  - 数据库 `change_runs` 迁移新增 `occupancy_mode`、`baseline_version`、`threshold_version`、`occupancy_status`、`occupancy_meta`（启动时自动 ALTER 旧库）；`_persist_change_run`/`_change_run_detail`/`_change_run_row_summary`/`_enrich_change_report` 返回占用状态、版本追溯、覆盖与视线结果；巡检记录 `details.layer='occupancy'`、`anomaly_type` 区分“检修区占用候选 / 检修区外变化 / 检修区移除变化”。

### 1.2 前端
- 修改 `frontend/src/change.tsx`：
  - 默认首屏“检修区占用巡检”：选工位、自动显示当前有效空置基准版本（BV-xxxx）与阈值版本（TV-xxxx）、检修区边界、采集路线与站位/控制点；复扫只选本次采集或导入；体素/容差/最小区域/配准模式/共同范围收进“高级设置”。
  - 三维场景 `ChangeScene` 绘制绿色检修区边界（线框 + 半透明体）；候选行优先显示“区内占用候选”，单列“检修区外变化（仅三维对照，不计入检修区告警列表）”。
  - 结果区展示检查结果、需重扫/需补拍、原因列表、需补拍区域、已观测/未观测比例、基准/阈值版本、配准与固定控制点、视线方法；区域详情显示边界/位置/来源/时间/路线/视线判断；点击候选聚焦并回看基准/复扫/叠加同视角截图与现场照片；复核按钮“确认占用 / 判为误报 / 需补拍 / 待复核”。
  - 管理员配置区：检修区边界 6 参数、固定参考区/排除区/站位/控制点 JSON、采集路线、控制点容差、阈值保存（生成 TV-xxxx 新版本并保留历史）、空置基准选择 + 强制确认勾选发布、BV-xxxx 版本列表与切换。
  - 导入表单支持采集路线（已配准米制 PLY / 现场 LiDAR / 手机多视角照片→每期独立 VGGT→固定控制点统一坐标与尺度）、站位、设备、批次与照片；注明每期独立建图与固定控制点要求。
- 修改 `frontend/src/App.tsx`：默认进入“检修区巡检”；顶部导航为“检修区巡检 / 独立演示（IRIS / VGGT / 双视角 / 齿轮）/ 场景资产 / 导出记录”；三维场景传入检修区边界；左侧状态面板显示检查结果、新增占用候选数、需重扫/需补拍、版本与采集时间；`details.layer='occupancy'` 记录可回到检修区巡检重开。
- 修改 `frontend/src/styles.css`：新增占用摘要/结果/状态胶囊/管理员配置/版本列表/区外变化等样式。
- 修改 `frontend/src/...` 构建产物：`frontend/dist`（`npm.cmd run build`）。

### 1.3 数据、测试与验证脚本
- 修改 `scripts/generate_change_demo_data.py`：合成工位新增 T4（移除）、T5（区域外）、T6（单位 mm）、T7（配准失败）及对应照片；写入工位 `occupancy` 配置（检修区 `[0.05,0,0.02]→[0.85,0.45,0.68]`、固定参考区、配准排除区含检修区精确边界、站位 S1/S2、固定控制点 CP1~CP3、采集路线、TV-0001 阈值、已确认空置基准 BV-0001 = T0）。
- 修改 `scripts/prepare_real_change_station.py`：真实工位模板加入检修区/站位/控制点/阈值/路线配置占位，待现场导入米制 PLY 后由管理员确认空置基准与阈值。
- 新增 `scripts/verify_occupancy_demo.py`：无头 Chrome + CDP 浏览器端到端验收脚本。
- 新增 `backend/tests/test_occupancy.py`（19 项）：配置/版本/空置基准确认、日常巡检自动基准与阈值、视线（可见/前景遮挡/无足够观测/视线未验证）、覆盖未观测不计空置、空置/占用/移除/遮挡/区外/单位错误/配准失败/控制点失败、证据与报告字段；全套 `python -m unittest discover -s backend\tests -t .` **83 项通过**。

## 2. 工位配置说明（管理员一次性设置）

以合成工位 `toolbox-station-01` 为例（真实工位按现场坐标修改；接口 `PUT /api/occupancy/stations/{id}/config`）：

| 配置项 | 说明 | 合成工位示例 |
| --- | --- | --- |
| `inspection_zone` | 固定检修区边界（工位米制坐标，m） | `min [0.05, 0.0, 0.02]`, `max [0.85, 0.45, 0.68]`（工具箱 B 位置） |
| `registration_reference_rois` | 固定配准参考区，至少 1 个；墙面/地面/固定支架/立柱 | 地面、后墙、左侧墙、右侧固定支架、左侧固定立柱 |
| `exclude_rois` | 配准排除区；保存配置时自动把检修区精确边界追加为排除区 | 工具箱可能变化区域（A/B/C）+ 检修区精确边界 |
| `capture_standpoints` | 采集站位说明（可带位置） | S1 正面俯视固定机位；S2 左前斜视固定机位（合成样例相机） |
| `control_points` / `control_point_tolerance_m` | 固定控制点及容差，用于 phone→VGGT 路线校验共同坐标与尺度 | CP1 地面、CP2 后墙、CP3 支架顶部；容差 0.08 m |
| `acquisition_route` | 采集路线：`pre_registered_ply` / `lidar` / `photo_vggt` | `pre_registered_ply`（当前实际跑通路线） |
| `thresholds` | 体素/容差/最小体素/配准模式/参考区残差阈值/可见性开关；保存生成 TV-xxxx 新版本并保留历史 | TV-0001：20 mm / 60 mm / 8 体素 / pre_registered / P90 0.05 m |
| `baseline_versions` / `active_baseline_version` | 空置基准版本（BV-xxxx）；发布必须 `confirm=true` 明确确认，保留旧版本，可切换当前有效版本 | BV-0001 = `T0-baseline-A`（工具箱在检修区外 A）；验收中另发布 BV-0002 并切回 BV-0001 |
| `note` | 工位配置说明 | 界面与报告展示 |

- 日常巡检（`POST /api/occupancy/inspect` 或界面“开始检修区巡检”）只需提供 `station_id` 与 `rescan_capture_id`（及可选高级参数）；系统自动使用当前有效 BV 与 TV 快照，运行记录写入 `baseline_version`/`threshold_version`，历史记录可追溯到当时版本。
- 空置基准更新：界面/接口未勾选确认时不允许发布；已确认采集必须属于当前工位且为米制 PLY，旧版本保留在列表中可切换；历史运行记录不会改写当时使用的基准/阈值版本。

## 3. 占用候选、视线与遮挡判断

- **配准/单位/覆盖检查**：固定参考区配准残差 P90 超阈值、固定控制点校验未通过、单位非米制、共同范围未覆盖等 → 状态“配准失败”/“需重扫”，并列出具体原因；失败运行与原始采集/照片/点云保留。合成对照 T6（mm）记录失败运行 `ChangeRun-20261215110119-00c046`，采集 `T6-unit-mm` 仍在采集清单且 `available=true`、照片 1 张；T7 记录 `配准失败`（P90 0.08869 m > 0.05 m，CP2 最近表面距离 0.137 m > 0.08 m）。
- **候选与区域**：复用双向点云比较；新增区域落在检修区内为 `occupancy_candidate`（优先显示），区外变化只在“检修区外变化”与三维对照出现，不进入告警列表；每区域记录边界、中心、体素数、来源、时间、参数。
- **视线/遮挡**：
  - 构建相机位姿/内参的投影深度缓冲（扫描视线）与检修区 10 cm 体素覆盖；状态分为 `可见表面` / `前景遮挡` / `无足够观测` / `视线未验证 / 待复核`（两份 PLY 无相机/深度证据时保留候选并标注）。
  - 检修区未观测体素（含声明遮挡 ROI 与相机不可达区域）不计为空置；过小的孤立体素簇（阈值 `max(4, 1% 体素)`）视为采样缝隙；候选物体自身遮挡的阴影体素单列 `object_shadow_voxels`，不使已确认候选的轮次误判为整体观测不足。
  - 未观测比例超过 10% 或区内存在显著未观测区域 → 整体状态“观测不足”，列出“需补拍区域”（体素数、中心、范围），候选标注“需补拍 / 待复核”。
- **整体状态**：`检出占用候选` / `已观测范围内未发现占用` / `观测不足` / `配准失败`；复核结果 `确认占用` / `判为误报` / `需补拍` / `待复核` 写入 `change_regions`、`inspections`（`details.layer='occupancy'`）与 `change_report.json`。

## 4. 各轮数据来源（当前仓库）

| 轮次 | 采集 ID | 几何/状态（合成） | 数据来源标注 | 用途 |
| --- | --- | --- | --- | --- |
| 空置基准 | `T0-baseline-A` | 工具箱在检修区外 A | 合成移位样例（程序化生成，非实测复扫） | 已确认空置基准 BV-0001 |
| 空置对照 | `T1-static-A` | 工具箱在 A，独立噪声/丢点 | 合成移位样例 | 空置对照 |
| 占用对照 | `T2-moved-B` | 工具箱移入检修区 B | 合成移位样例 | 占用候选、复核 |
| 遮挡对照 | `T3-occluded-B` | 工具箱在 B，仅左侧窄条可见，声明遮挡 ROI | 合成移位样例 | 观测不足 / 需补拍区域 |
| 移除对照 | `T4-removed-A` | 工具箱移回 A（区外） | 合成移位样例 | 恢复空置 / 历史占用保留 |
| 区域外对照 | `T5-outside-C` | 工具箱在 C（区外） | 合成移位样例 | 区外变化不告警 |
| 单位错误 | `T6-unit-mm` | T2 几何 ×1000，`units=mm` | 合成移位样例 | 需重扫、保留证据 |
| 配准失败 | `T7-bad-registration` | T2 整幅平移 (0.22, 0.05, 0.18) m | 合成移位样例 | P90/控制点失败→需重扫 |
| 真实资产 | `iris2-T0-lidar` / `iris2-T0-vggt4` | 真实 IRIS LiDAR 与 VGGT，同一期现场 | 真实扫描/重建（单期，仅联调） | 独立演示入口（同一期几何对照） |
| 真实工位模板 | `real-station-01` | 无采集（待补采） | 现场真实采集（待补采） | 工位配置占位，待实测 |

实际跑通的采集路线：**已配准米制 PLY 直接导入**（T0/T1~T7 合成流程与导入表单；真实 IRIS 单期资产仅演示）。**手机照片→每期独立 VGGT→固定控制点统一坐标与尺度**与**现场 LiDAR 两期独立采集**：代码已提供路线字段、固定控制点校验、导入入口与每期独立建图提示，但**未在真实独立采集上跑通，待实测**。

## 5. 软件联调验收结果（合成对照，非现场指标）

- 浏览器端到端验收（`scripts/verify_occupancy_demo.py`，无头 Chrome，1600×1000，`data/verification/occupancy/acceptance_result.json`，`ok=true`，`2026-12-15 19:00:24 ~ 19:01:36`，约 72 s；控制台错误 0 / JS 异常 0 / 失败响应 0）：
  - 默认进入“检修区巡检”：导航“检修区巡检”激活；标题“固定工位检修区占用巡检”；首屏显示有效空置基准 `BV-0001`、阈值 `TV-0001`、检修区边界与站位/控制点；三维绘制检修区边界（`0.05,0,0.02 → 0.85,0.45,0.68`）。
  - 独立演示入口保留：切到“独立演示（IRIS / VGGT / 双视角 / 齿轮）”后单期场景、VGGT 调参、台架面板均存在。
  - **空置对照 T1**：`已观测范围内未发现占用`，占用候选 0，观测 280/280 体素（已观测 100%），需重扫/需补拍否；耗时 2031.5 ms（前端流程 4.72 s）。**仅证明合成空置对照不产生候选**。
  - **占用对照 T2**：`检出占用候选`，区内占用候选 1 处（`ChangeRun-...-A01`，中心 `0.446, 0.203, 0.349 m`，1381 体素，视线“可见表面”），区外移除变化 1 处（A 位置，归入区外对照），未观测 0 体素、候选物体阴影 30 体素（10.7%）；耗时 4198.8 ms。点击候选聚焦并加载基准/复扫/叠加 3 张同视角截图 + 基准/复扫照片；复核写入“确认占用”（记录 `details.layer='occupancy'`，`anomaly_type='检修区占用候选'`）。
  - **移除对照 T4**：`已观测范围内未发现占用`，候选 0；耗时 2374.7 ms。历史中仍保留 T2 运行与“确认占用”结论，可从历史重开同一处证据（同视角图/照片/区域详情）。
  - **遮挡对照 T3**：`观测不足`，未观测比例 75.4%（211/280 体素），需补拍区域 1 处（中心 `0.500, 0.225, 0.396 m`）；候选标注“需补拍”，详情有“需补拍 / 待复核”按钮与“未观测区域不计为空置”提示；耗时 3749.5 ms。
  - **区域外对照 T5**：`已观测范围内未发现占用`，检修区告警候选 0，区外变化 2 处（C 处新增 + A 处移除）只在“检修区外变化”与三维对照显示；耗时 3637.0 ms。
  - **单位错误 T6**：失败运行（`status=failed`，`occupancy_status=配准失败`，`need_rescan=true`），原因“复扫期点云单位不是米制（当前：mm）；数据单位不一致，需重扫并重新导入米制 PLY”；采集 `T6-unit-mm` 及照片保留在采集清单，运行/采集均可在历史中追溯；界面显示“需重扫 / 配准失败”并保留证据（流程 2.39 s）。
  - **配准失败 T7**：`配准失败 / 需重扫`，候选 0（不再产生无效区域）；原因列出固定参考区残差 P90 0.08869 m > 0.05 m、固定控制点 CP2 超出 0.08 m、需重扫并保留本次采集证据；耗时 3475.9 ms。
  - **管理员配置与版本**：未勾选确认时发布按钮禁用；发布 `T4-removed-A` 为 BV-0002（空置基准版本 1→2，旧版保留），界面切回 BV-0001 生效；保存阈值 20→21 mm 生成 TV-0002，恢复 20 mm 生成 TV-0003，历史保留 `TV-0001 / TV-0002 / TV-0003`；保存配置后检修区精确边界在配准排除区中（`zone_in_exclude=true`）。
- 后端测试：`python -m unittest discover -s backend\tests -t .` → **83 项通过**（其中本轮新增 `backend/tests/test_occupancy.py` 19 项；原有变化巡检/齿轮/VGGT 测试保持通过）。
- 截图与前后对照（`data/verification/occupancy/`）：
  - 界面流程：`01_default_occupancy_entry.png`、`01b_independent_demo_entry.png`、`02_empty_control.png`、`03a_occupancy_result_summary.png`、`03_occupancy_candidate_focus.png`、`03b_same_view_evidence_and_photos.png`、`04_review_confirmed_occupancy.png`、`05_removal_recovered_empty.png`、`06_history_reopen_same_evidence.png`、`07_occluded_insufficient_retake_areas.png`、`08_outside_zone_not_alerted.png`、`09_unit_mismatch_need_rescan.png`、`10_registration_failed_need_rescan.png`、`11_admin_config_baseline_versions.png`。
  - 前后对照/证据图：`comparison_baseline.png`、`comparison_rescan.png`、`comparison_overlay.png`、`comparison_photo_1.png`、`comparison_photo_2.png`。
  - 说明：`.gitignore` 忽略 `3D巡检/data/`，上述截图、验收 JSON 与 `inspection.sqlite3` 不随 Git 仓库分发（保留在本地工作区）；可在启动后端后运行 `python scripts\verify_occupancy_demo.py` 在本机重新生成。截图清单与验收数字已写入本报告和 `README.md`。

## 6. 待实测项目（现场验收清单）

> 每类对照的现场操作步骤、验收记录字段与报告模板见 `reports/occupancy_operation_guide.md` 第 7 节；现场结果只填写真实采集数字。

1. **真实工位独立采集**：同一检修区、同一坐标系下采集空置基准 + 多轮独立空置复扫（非合成、非复用同一文件/同一采集批次）；用其中一轮设定容差和阈值（TV-xxxx），其余轮次固定参数统计真实误报。当前状态：**待实测/待验收**。
2. **真实占用对照**：工具箱真实放入检修区再独立复扫，验证能标出箱子位置（与现场独立测量对照）、巡检员回看证据并“确认占用”。当前：**待实测**。
3. **真实移除对照**：移走工具箱后独立复扫，验证恢复空置并保留历史占用记录。当前：**待实测**。
4. **真实遮挡/盲区对照**：部分检查区不可见（真实遮挡或相机视野/扫描视线缺失），验证标记观测不足并指出需补拍区域；无相机/深度证据时应显示“视线未验证 / 待复核”。当前：**仅合成遮挡 T3 与单元测试验证**，现场待实测。
5. **真实区域外对照**：工具箱放在检修区外，验证不进入检修区告警列表、仅作为区外对照。当前：**仅合成 T5 验证**，现场待实测。
6. **真实采集路线**：先用真实工位已配准米制 PLY 验证；再验证手机照片每次独立 VGGT 建图 + 固定控制点校验共同坐标与尺度，以及现场 LiDAR 两期独立采集。当前：**只跑通已配准米制 PLY 导入（合成）**，真实路线待实测。
7. **未参与开发人员操作验收**：从采集/导入开始由未参与开发者操作，记录采集到完成一次复核的总耗时、人工步骤、漏检与误报。当前：**待实测（尚未安排）**。
8. **真实精度/检出率/误报**：只在完成上述真实独立采集后统计汇报；本报告不做现场精度声明。
9. 其他：真实工位相机标定/遮挡多边形、真实大点云性能、阈值在不同光照/设备下的稳定性。

## 7. 启动命令与使用说明

```powershell
# 后端（开发/调试，8000 端口；或直接运行 .\scripts\run_backend.ps1）
Set-Location 'D:\document\工创赛\3D巡检'
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --app-dir 'D:\document\工创赛\3D巡检' --host 127.0.0.1 --port 8000

# 前端构建与缓存模式启动（构建后由后端托管 frontend/dist）
Set-Location 'D:\document\工创赛\3D巡检\frontend'
npm.cmd run build
Set-Location 'D:\document\工创赛\3D巡检'
.\scripts\run_cached.ps1

# 浏览器验收（后端需先启动；合成对照，非现场）
.\.venv\Scripts\python.exe scripts\verify_occupancy_demo.py

# 后端测试
.\.venv\Scripts\python.exe -m unittest discover -s backend\tests -t .
```

界面操作：默认进入“检修区巡检”→ 选工位（如 `toolbox-station-01`）→ 在“本次复扫采集”选择或导入本次复扫 → 点击“开始检修区巡检”（自动使用当前有效 BV/TV）→ 点击区内占用候选聚焦并回看同视角截图/照片 → 选择“确认占用 / 判为误报 / 需补拍 / 待复核” → 可展开“高级设置”调整体素/容差/配准模式/共同范围，或展开“工位配置（管理员）”维护检修区、参考区、站位、控制点、阈值版本与空置基准版本。独立演示（IRIS 单期 / VGGT 对照 / 双视角 / 齿轮台架）在顶部“独立演示”入口。

> 当前工作区 `data/changes/registry.json` 处于完成上述验收后的状态（合成工位保留验收产生的 BV-0002 旧版本与 TV-0001~TV-0003 历史，当前有效仍为 BV-0001；如需恢复初始演示状态可重新运行 `scripts/generate_change_demo_data.py`，注意会重置合成工位配置与注册表）。
