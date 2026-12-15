# 固定工位检修区占用巡检 · 工位配置与现场验收操作手册

> 配套报告：`reports/occupancy_pilot.md`（交付范围、算法说明、软件联调验收结果）。
> 数据声明：仓库内 `toolbox-station-01` 的 `T0~T7` 均为**程序化合成联调数据**（`synthetic: true`），只用于验证软件流程；真实工位验收须使用同一工位、同一坐标系下的**独立真实复扫**。现场检出率、误报率、精度只在完成真实采集后按实测结果汇报。

## 1. 角色与工作流

| 角色 | 什么时候做 | 做什么 | 界面位置 |
| --- | --- | --- | --- |
| 管理员 | 一次性 / 换工位时 | 配置检修区、固定配准参考区、排除区、站位、固定控制点、采集路线、阈值版本、发布已确认空置基准版本 | 右栏 `工位配置（管理员一次性设置…）` |
| 巡检员 | 每次巡检 | 选工位 → 选择或导入本次复扫 → 点击「开始检修区巡检」→ 查看结果与证据 → 复核 | 右栏顶部「检修区占用巡检」 |
| 复核/验收人员 | 抽查与验收 | 从历史运行或左侧记录重开证据、核对版本、填写验收记录 | 右栏「历史比对」/ 左侧「巡检记录」 |

巡检员不需要选择基准或阈值：系统自动使用该工位**当前有效空置基准版本（BV-xxxx）**与**当前阈值版本（TV-xxxx）**，并把两者写入本次运行记录，历史运行可追溯到当时的版本。

## 2. 启动

```powershell
# 在仓库的 3D巡检 目录执行（<仓库根> 换成本地克隆路径）
Set-Location '<仓库根>\3D巡检'

# 后端（开发/调试，8000 端口；或运行 .\scripts\run_backend.ps1）
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --app-dir "$PWD" --host 127.0.0.1 --port 8000

# 前端构建 + 单入口缓存模式（先构建，再由后端托管 frontend/dist）
Set-Location '<仓库根>\3D巡检\frontend'
npm.cmd run build
Set-Location '<仓库根>\3D巡检'
.\scripts\run_cached.ps1
```

浏览器访问 `http://127.0.0.1:8000/`，默认进入「检修区巡检」。顶部「独立演示（IRIS / VGGT / 双视角 / 齿轮）」保留既有演示入口。

## 3. 管理员工位一次性配置

### 3.1 界面操作

1. 右栏「工位」选择目标工位（例如 `real-station-01` 或合成对照 `toolbox-station-01`）。
2. 展开「导入本次复扫 / 采集登记（已配准米制 PLY；保留原图与来源）」，导入或登记采集（见第 4 节）。
3. 展开「工位配置（管理员一次性设置：检修区 / 参考区 / 站位 / 控制点 / 阈值 / 空置基准）」，填写检修区 6 个坐标值、采集路线、控制点容差、说明，以及固定参考区 / 排除区 / 站位 / 控制点 JSON，点击保存。
4. 在「空置基准」下拉选择已确认空置的采集，勾选确认框后点击发布，生成下一版本 `BV-xxxx`；旧版本保留在列表中，可点「切换」设为当前有效。
5. 需要更新阈值时在「工位配置」中修改体素 / 容差 / 最小体素 / 配准模式 / 参考区残差阈值并保存，生成新的 `TV-xxxx` 版本，历史阈值保留。

### 3.2 配置项说明

| 字段 | 含义 | 要点 |
| --- | --- | --- |
| `inspection_zone` | 检修区边界 `{min:[x,y,z], max:[x,y,z]}`（米） | 固定不动；三维中以绿色边界显示；保存配置时自动把该精确边界追加进配准排除区 |
| `registration_reference_rois` | 固定配准参考区数组 `[{name,min,max}]` | 至少 1 个；用墙面 / 地面 / 固定支架 / 立柱等**不会移动**的表面；不得包含检修区内可能移动物品 |
| `exclude_rois` | 配准排除区数组 `[{name,min,max}]` | 会自动追加检修区精确边界；可再加工具箱等可能移动物品区域 |
| `capture_standpoints` | 采集站位说明数组 `[{id,description,position_m?}]` | 固定机位说明，便于复现；可选坐标 |
| `control_points` | 固定控制点数组 `[{id,position_m:[x,y,z],description}]` | 用于 phone→VGGT 路线核对共同坐标与尺度；每个点必须有固定世界坐标 |
| `control_point_tolerance_m` | 控制点容差（m） | 校验点到最近表面距离，超差即「配准失败 / 需重扫」 |
| `acquisition_route` | `pre_registered_ply` / `lidar` / `photo_vggt` | 实际使用的采集路线；界面会显示路线标签 |
| `thresholds` | 体素 / 容差 / 最小体素 / 配准模式 / `max_registration_p90_m` / `visibility_check` | 每次修改保存生成 `TV-xxxx`；失败或校准后的参数不要静默覆盖旧版本 |
| `common_roi` | 共同可观测范围 `[xmin,ymin,zmin,xmax,ymax,zmax]` | 可选；通常沿用工位共同范围 |
| `note` | 工位配置说明 | 会显示在界面与报告 |

### 3.3 接口示例（PowerShell / JSON）

```powershell
# 保存工位配置（部分字段更新即可）
Invoke-RestMethod -Method Put -Uri 'http://127.0.0.1:8000/api/occupancy/stations/real-station-01/config' `
  -ContentType 'application/json' -Body (@{
    inspection_zone = @{ name = '检修区'; min = @(0.05, 0.0, 0.02); max = @(0.85, 0.45, 0.68) }
    registration_reference_rois = @(
      @{ name = '地面'; min = @(-1.5, 0.0, -1.2); max = @(1.5, 0.08, 1.2) },
      @{ name = '后墙'; min = @(-1.5, 0.08, -1.3); max = @(1.5, 1.8, -1.1) }
    )
    capture_standpoints = @(@{ id = 'S1'; description = '固定机位 1：正面俯视检修区' })
    control_points = @(@{ id = 'CP1'; position_m = @(-1.5, 0.02, -1.2); description = '地面角点' })
    control_point_tolerance_m = 0.08
    acquisition_route = 'pre_registered_ply'
    thresholds = @{ voxel_mm = 20; tolerance_mm = 60; min_voxels = 8; registration_mode = 'pre_registered'; max_registration_p90_m = 0.05; visibility_check = $true }
    note = '现场标注后配置'
  } | ConvertTo-Json -Depth 8)

# 发布已确认空置基准（必须 confirm=true；不删除旧版本）
Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8000/api/occupancy/stations/real-station-01/baselines' `
  -ContentType 'application/json' -Body (@{
    capture_id = 'real-T0-baseline'; label = 'T0 空置基准'; confirm = $true; activate = $true; confirmed_by = '现场负责人'
  } | ConvertTo-Json)

# 切换当前有效空置基准版本
Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8000/api/occupancy/stations/real-station-01/baselines/BV-0001/activate'

# 日常巡检（只给工位 + 本次复扫；可选高级参数覆盖本次运行）
Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8000/api/occupancy/inspect' `
  -ContentType 'application/json' -Body (@{
    station_id = 'real-station-01'; rescan_capture_id = 'real-T1-static'; client_request_id = 'manual-001'
  } | ConvertTo-Json)
```

其他接口：`GET /api/occupancy/stations`（可用工位与占用配置概览）、`GET /api/occupancy/stations/{id}/config`、`GET /api/occupancy/runs?station_id=...`、`POST /api/changes/runs/{run_id}/regions/{region_id}/review`（`{"review_status":"确认占用|判为误报|需补拍|待复核"}`）。

## 4. 真实工位数据准备与导入

### 4.1 目录与清单

```powershell
# 创建 real-station-01 三期目录模板并登记为“待补采真实复扫”（不会覆盖原始数据）
.\.venv\Scripts\python.exe scripts\prepare_real_change_station.py --prepare
```

模板位于 `data/changes/stations/real-station-01/`，每个期次（`T0_baseline` / `T1_static_rescan` / `T2_change_rescan`）至少包含：`pointcloud.ply`（已配准到工位米制坐标，单位 m）与 `photos/` 下至少 1 张现场原图。填写 `manifest.json` 的 `station` 段（共同 ROI、固定参考区、排除区、`occupancy` 占位配置）与 `captures` 段（每期采集时间、设备类型、数据来源、独立采集批次 `acquisition_id`、`independent_rescan`、照片清单、可选相机位姿/遮挡 ROI/变换矩阵/现场测量记录）。

### 4.2 校验与登记

```powershell
.\.venv\Scripts\python.exe scripts\prepare_real_change_station.py --manifest data\changes\stations\real-station-01\manifest.json
# 先演练不写注册表可加 --dry-run
```

校验内容：三期齐全；PLY 可读且单位必须为 `m`；采集时间/设备类型/来源/坐标系齐全；T1/T2 必须 `independent_rescan=true` 且有独立 `acquisition_id`；不同期次的点云文件摘要与照片内容不得相同、时间/批次不得与 T0 相同；固定参考区与排除区已配置。任一项失败会拒绝登记并保留原始文件，不删除、不改写。

也可在界面导入表单登记：选择工位、期次、采集路线、站位、设备类型、采集批次、独立复扫标记、上传 `.ply` 与现场照片。已配准米制 PLY 可直接导入；若手上只有非米制数据，需要重扫为米制文件（也可只作为证据保留，随后运行会明确以「数据单位检查 / 需重扫」失败，而不是假装比对成功）。

### 4.3 三条采集路线要求

| 路线 | 要求 | 当前状态 |
| --- | --- | --- |
| 已配准米制 PLY（`pre_registered_ply`） | 每期点云已配准到同一工位米制坐标，单位 m | 已跑通（合成联调 + 导入表单） |
| 现场 LiDAR（`lidar`） | 两期分别独立扫描，统一坐标系/单位，登记固定参考区 | 字段/入口就绪，真实两期待实测 |
| 手机照片→VGGT（`photo_vggt`） | **每期独立建图**，用固定控制点核对共同坐标与尺度，再登记为米制点云 | 字段/控制点校验/入口就绪，真实数据待实测 |

## 5. 空置基准与阈值标定流程（现场）

1. 确认空置状态：检修区内无应放工具/物料，工具箱等移动物品放在区外固定位置（例如 A）。
2. 采集 T0 并登记；运行一次空置对照（T0 → 空置复扫）。
3. 以空置对照轮次为基准调整体素 / 容差 / 最小体素 / 配准模式 / 参考区残差阈值，使已观测范围内无误报（或仅剩可解释的采样缝隙）；保存生成 `TV-xxxx` 并记录参考区残差与静止误报区域数。
4. 在「工位配置」中发布 T0 为已确认空置基准（勾选确认 → `BV-0001`）。
5. 其余空置复扫轮次**固定使用该阈值版本**运行并统计真实误报；不要逐轮改参数掩盖误报。
6. 后续若更换空置基准，必须重新确认发布新 `BV-xxxx`，旧版本保留；历史运行的版本记录不改写。

## 6. 日常巡检操作与结果判读

1. 右栏「工位」选择工位；确认显示的当前有效空置基准（BV-xxxx）与阈值（TV-xxxx）。
2. 在「本次复扫采集」选择或导入本次复扫；如需要，可在「高级设置」临时调整本次运行参数。
3. 点击「开始检修区巡检」；等待阶段进度与结果。
4. 结果判读：

| 检查结果 | 含义 | 建议动作 |
| --- | --- | --- |
| `检出占用候选` | 检修区内出现新增候选（可附带视线状态如「可见表面」「前景遮挡」） | 点击候选聚焦，查看基准/复扫/叠加同视角图与现场照片，给出「确认占用 / 判为误报 / 需补拍」 |
| `已观测范围内未发现占用` | 已观测到的检修区体素内未发现新增；**未观测区域不计为空置** | 若未观测比例为 0 或很低可结束；否则留意补拍提示 |
| `观测不足` | 未观测比例超过 10% 或存在显著未观测区域 | 查看「需补拍区域」的体素数/中心/范围，按提示补拍并重扫；候选保持「待复核/需补拍」 |
| `配准失败` | 固定参考区残差超阈值、控制点校验失败、单位非米制或共同覆盖不足 | 按原因「需重扫」；原始采集与照片会保留在清单中 |

5. 「检修区外变化」单独列出，只作三维对照，不计入检修区告警列表。
6. 复核结论写入 `change_regions`、`inspections`（`details.layer='occupancy'`）与 `change_report.json`，可在「历史比对」或左侧「巡检记录」重开同一处证据。

## 7. 现场验收（六类对照）与记录模板

> 现场检出率、误报率、精度只使用以下真实采集结果统计；合成 T0~T7 仅作为软件联调证据。

| 对照轮次 | 现场操作 | 预期软件表现 | 记录字段 |
| --- | --- | --- | --- |
| 空置对照（多轮） | 重复独立复扫空置状态；第 1 轮定容差/阈值并保存 TV 版本，其余轮次固定参数 | 不产生占用候选（如实统计误报） | 每轮采集 ID、时间、耗时、候选数、误报数、未观测比例 |
| 占用对照 | 工具箱放进检修区后再独立复扫 | `检出占用候选`，标出区内位置；可回看证据并「确认占用」 | 候选中心/是否落在箱体、复核结论、耗时 |
| 移除对照 | 移走工具箱恢复空置后再独立复扫 | 恢复 `已观测范围内未发现占用`，历史占用记录保留 | 是否恢复、历史记录是否可重开 |
| 遮挡对照 | 遮挡检修区一部分再采集（或减少站位/视线） | `观测不足` 并列出需补拍区域；不把未观测算空置 | 未观测比例、需补拍区域、是否提示补拍 |
| 区域外对照 | 工具箱放在检修区外再采集 | 不进入检修区告警列表，只在「检修区外变化」显示 | 区外变化数、告警候选数 |
| 未参与开发人员操作 | 由未参与开发者从采集或导入开始独立完成一次巡检与复核 | 流程可用，无需管理员介入日常设置 | 总耗时、人工步骤、漏检数、误报数、卡点记录 |

建议为每轮保存：运行 ID、`baseline_version`、`threshold_version`、采集 ID/时间/设备/来源、原始 PLY 与照片、结果截图与复核记录；报告表格中按轮次列出。无独立测量时不要填写真实位移/定位误差；有尺/全站仪记录时把测量值单独写入 `manifest.json` 的 `measurement`。

## 8. 证据与追溯位置

- 注册表：`data/changes/registry.json`（工位配置与版本、采集清单、阈值历史）。
- 运行输出：`data/changes/runs/<run_id>/change_report.json`、`changes.ply`、`data/evidence/changes/<run_id>/<region_id>_{baseline,rescan,overlay}.png`。
- 数据库：`data/inspection.sqlite3` 的 `change_runs`（`occupancy_mode`、`occupancy_status`、`baseline_version`、`threshold_version`、`occupancy_meta`）、`change_regions`、`inspections`。
- 浏览器验收脚本与产物：`scripts/verify_occupancy_demo.py` → `data/verification/occupancy/`（`acceptance_result.json`、`01~11` 截图与 `comparison_*.png`）。注意 `data/` 在 `.gitignore` 中，截图与 SQLite 不随 Git 提交，可在本地重新运行脚本生成。

## 9. 常见报错与处理

| 现象 / 错误码 | 原因 | 处理 |
| --- | --- | --- |
| `missing_registration_reference` | 保存工位配置时没有固定配准参考区 | 至少配置 1 个固定参考区（墙面/地面/固定支架） |
| `missing_inspection_zone` / `invalid_inspection_zone` | 检修区缺失或 `min/max` 格式/范围错误 | 检查 `{min:[x,y,z],max:[x,y,z]}` 且 min < max |
| `baseline_confirm_required` | 发布空置基准未确认 | 界面勾选确认框，或接口传 `confirm: true` |
| `no_active_baseline` / `occupancy_not_enabled` / `missing_inspection_zone` | 工位未启用占用巡检、未配置检修区或未发布基准 | 按第 3 节完成管理员配置并发布 `BV-xxxx` |
| `same_capture` | 本次复扫选择的就是当前空置基准采集 | 选择/导入另一次独立采集 |
| `station_mismatch` | 本次复扫不属于所选工位 | 核对工位与采集 ID |
| `units_not_metric`（结果 `配准失败`、`需重扫`） | 复扫/基准点云不是米制 PLY | 重新导出/重扫米制 PLY 后导入；原采集与照片会保留 |
| 结果 `配准失败` 且原因含参考区残差 P90 或控制点超差 | 采集偏移、参考区误选（把可能移动物品纳入参考区）或控制点标错 | 重扫并重新导入；核对参考区/排除区/控制点坐标 |
| 结果 `观测不足` | 未观测比例 > 10% 或有显著盲区/遮挡 ROI | 按「需补拍区域」补拍，或改善站位覆盖 |
| 界面保存配置报 500 / 读取 404 | Windows 下注册表并发写冲突（旧版本问题） | 当前版本已加锁与原子替换重试；如仍出现请确认只运行一个后端实例并重试 |
| 端口 8000 被占用 | 旧后端仍在运行 | 结束占用进程或换端口启动 |

## 10. 相关文件

- 后端：`backend/app/occupancy_inspection.py`、`backend/app/change_inspection.py`、`backend/app/main.py`
- 前端：`frontend/src/change.tsx`、`frontend/src/App.tsx`、`frontend/src/styles.css`
- 数据/脚本：`scripts/generate_change_demo_data.py`、`scripts/prepare_real_change_station.py`、`scripts/verify_occupancy_demo.py`
- 测试：`backend/tests/test_occupancy.py`、`backend/tests/test_change.py`
- 报告：`reports/occupancy_pilot.md`（交付与验收）、`reports/real_station_change_inspection.md`（真实工位接入准备）、`README.md`（总览与历史轮次）
