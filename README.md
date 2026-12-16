# FieldDelta · 工业设备间三维巡检系统

**[循环水泵房热巡检](3D巡检/scripts/thermal_rgb/README.md)**　VGGT 从 RGB 恢复几何，配对模拟温度矩阵提供热区和温升。可在控制台打开「泵房热巡检」，或下载后直接打开 `3D巡检/frontend/public/thermal.html`。

> 顶部导航还提供「跨视角实拍」「机械臂实拍」「IRIS 三机位」等内嵌演示入口，对应页面位于 `3D巡检/data/motion/<name>/index.html`，由 `scripts/build_*.py` + `scripts/pack_*.py` 在本地生成（`data/` 不随仓库提交；未生成时控制台会显示生成命令）。

基于真实 IRIS-v2 全景与官方 VGGT-1B 的工业设备间三维巡检平台，当前默认入口为 **固定工位检修区占用巡检试点（FieldDelta Occupancy Pilot）**：管理员一次性配置固定工位（检修区边界、固定配准参考区、采集站位、固定控制点、阈值版本、已确认空置基准版本），巡检员只需选择工位与本次复扫，系统自动选用当前有效空置基准与阈值，输出可复核的占用候选、视线/遮挡判断、检修区观测覆盖、需重扫/需补拍提示与完整证据链。

> 数据声明：仓库不包含大体积点云/模型/截图（`.gitignore` 忽略 `3D巡检/models/`、`3D巡检/third_party/`、`3D巡检/data/`）。为了下载后即可查看页面，仓库另外随包提供了两项小体积资产：`3D巡检/frontend/dist`（前端预构建产物，约 1 MB，无需 Node/npm）与 `3D巡检/samples/motion-sample-data.zip`（运动演示示例数据，约 15 MB，含 2 个可查看用例：齿轮转动 `gear-clock-30674` 与工厂传送线 `object-factoryline-21797`，均为 Mixkit 免费素材）。默认合成工位 `toolbox-station-01` 的 `T0~T7` 为程序化联调数据（`synthetic: true`），由 `scripts/generate_change_demo_data.py` 自动生成；真实 IRIS-v2 LiDAR/VGGT 为同一期真实单期资产；**真实工位独立复扫尚未到位，现场检出率、误报率、精度与未参与开发人员操作验收均待实测**，文档不使用合成结果代替现场指标。

## 文档

| 文档 | 内容 |
| --- | --- |
| [3D巡检/README.md](3D巡检/README.md) | 总览、快速开始、第一~八轮逐轮交付记录 |
| [3D巡检/reports/plant_multiview_reconstruction.md](3D巡检/reports/plant_multiview_reconstruction.md) | 第八轮独立演示厂房多视角 VGGT 重建：4 站 44 视角深度融合、室内默认视角与自动环绕 |
| [3D巡检/reports/motion_3d_demo.md](3D巡检/reports/motion_3d_demo.md) | 第七轮真实数据 3D 运动异常标注演示：真实素材来源/许可、VGGT 重建与光流测量、齿轮转动/物体移动用例实测结果、场景点云/变化点云、界面与接口、验收与待实测 |
| [3D巡检/reports/occupancy_pilot.md](3D巡检/reports/occupancy_pilot.md) | 第六轮占用巡检交付报告：需求对应、修改文件、工位配置、判定逻辑、各轮数据来源、软件联调验收结果、待实测清单 |
| [3D巡检/reports/occupancy_operation_guide.md](3D巡检/reports/occupancy_operation_guide.md) | 操作手册：管理员配置与接口、真实工位 manifest 导入、空置基准/阈值标定、日常巡检、现场六类对照验收记录模板、常见报错处理 |
| [3D巡检/reports/real_station_change_inspection.md](3D巡检/reports/real_station_change_inspection.md) | 第五轮工位接入准备与正式阈值 |
| [3D巡检/reports/change_inspection.md](3D巡检/reports/change_inspection.md) | 第四轮双期点云变化巡检 |
| [3D巡检/reports/dynamic_gear_demo.md](3D巡检/reports/dynamic_gear_demo.md) | 第三轮齿轮台架视频巡检 |
| [3D巡检/reports/vggt_geometry_improvement.md](3D巡检/reports/vggt_geometry_improvement.md) / [3D巡检/reports/two_view_acceptance.md](3D巡检/reports/two_view_acceptance.md) | VGGT 几何优化与双视角同部位验证 |

## 快速开始（Windows PowerShell）

```powershell
# 以下命令在仓库根目录下的 3D巡检 目录执行（把 <仓库根> 替换为本地克隆路径）
Set-Location '<仓库根>\3D巡检'
# 一条命令：装后端依赖 → 生成首屏合成数据 → 还原运动演示示例数据 → 启动（已带预构建前端，无需 Node）
.\scripts\run_cached.ps1
# 打开 http://127.0.0.1:8000/ 查看首屏「检修区巡检」
# 打开 http://127.0.0.1:8000/?mode=motion 查看「真实运动 3D 标注」
```

> 需要后端依赖安装（首次）：`scripts/setup_backend.ps1` 会自动执行（Python 3.11+）。
> 已随仓库提供的示例数据：`samples/motion-sample-data.zip`（齿轮旋转 + 工厂传送线两个用例的真实场景点云、变化点云、视频、证据图）。
> 还原命令（`run_cached.ps1` 在缺少 `data/motion/registry.json` 时会自动调用）：
> ```powershell
> .\.venv\Scripts\python.exe scripts\restore_motion_sample.py
> ```
> 示例包只含查看所需最小文件（不含 VGGT 权重与缓存）；其余 3 个用例用 `fetch_motion_demo_data.py` + `prepare_motion_demo_data.py` 重建；维护者可用 `scripts/pack_motion_sample.py` 重新打包。详见 [3D巡检/README.md](3D巡检/README.md)。

```powershell
# 以下为开发/重建命令（在 3D巡检 目录执行）
# 手动启动后端（或 .\scripts\run_backend.ps1）
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --app-dir "$PWD" --host 127.0.0.1 --port 8000
# 修改前端源码后重新构建 + 缓存模式单入口 http://127.0.0.1:8000/
Set-Location '<仓库根>\3D巡检\frontend'; npm.cmd run build
Set-Location '<仓库根>\3D巡检'; .\scripts\run_cached.ps1
# 完整重建 5 个真实运动演示用例（真实公开视频素材，非合成；需 VGGT-1B 权重与 .venv-vggt）
.\.venv\Scripts\python.exe scripts\fetch_motion_demo_data.py
.\.venv\Scripts\python.exe scripts\prepare_motion_demo_data.py
.\.venv\Scripts\python.exe scripts\verify_motion_demo.py
# 后端测试 / 浏览器端到端验收（合成对照，非现场）
.\.venv\Scripts\python.exe -m unittest discover -s backend\tests -t .
.\.venv\Scripts\python.exe scripts\verify_occupancy_demo.py
```

默认首屏为「检修区巡检」；顶部「真实运动 3D 标注」为第七轮真实数据运动异常标注演示（真实公开拍摄视频或用户视频 → VGGT-1B 重建 → 齿轮转动/物体移动 3D 标注；5 关键帧合并场景点云已剔除运动区域 + 齿轮组件真彩点云随实测转角旋转 / 移动组件逐采样真彩区域级点云与屏幕标注，旧位置不保留；支持已知长度米制标定与 JSON/CSV 报告导出）；既有 IRIS 单期场景、VGGT 重建对照、双视角与齿轮台架保留在顶部「独立演示（IRIS / VGGT / 双视角 / 齿轮）」入口。完整功能、配置字段、接口与逐轮验收记录见 [3D巡检/README.md](3D巡检/README.md)。
