# 基于 VGGT 的工业设备间三维巡检系统（FieldDelta · 固定工位检修区占用巡检）

> **界面结构（预赛提交版）**：单页应用以「总览」为默认首页，按三大能力组织全部样例，顶部导航为 `总览 / 01 多视角重建 3D / 02 运动检测 / 03 静态异常标注`，每个入口顶部有子标签切换样例（实现见 `frontend/src/overview.tsx`、`frontend/src/App.tsx`）：
> - **01 多视角重建 3D**（`?mode=reconstruct`）：`VGGT 重建工作台`（IRIS-v2 Zone A，VGGT/LiDAR 图层、VGGT 点云调节、双视角/关键帧标注；场景点云加载时自动净化：去除远距飞点、孤立杂点与微小紧凑碎片，保留细长管线等结构，实现见 `frontend/src/cloudClean.ts`；点绘制尺寸放大以便总览视角下看清结构，图层标题显示实际显示点数与滤除杂点数）、`A01 多视角点云巡检`、`工位物体·四机位`、`办公工位·书本`；
> - **02 运动检测**（`?mode=motion`）：`真实视频 3D 运动标注`（5 例 Mixkit 实拍）、`台架单齿轮·视频测速`、`IRIS 三机位·运输车`、`机械臂·RH20T`、`机械臂·IRIS`；
> - **03 静态异常标注**（`?mode=anomaly`，实现见 `frontend/src/anomaly.tsx`）：`热像异常·IR 温度`（默认；首项为**泵房 120 帧同步双路视频序列**（`IR 红外参考视频 + RGB 可见光视频`，15 fps · 8.0 s · 1036×588，可双路并排 / 单独红外 / 单独可见光 / 按透明度融合，时间轴与 7 个关键帧刻度联动并同步该关键帧热区读数；实现见 `frontend/src/anomalyVideo.tsx`，视频位于 `frontend/public/anomaly/video/`），另有 8 例 IR 样例：泵房 7 关键帧 + 模拟热像热点，支持红外 / 可见光 / 融合切换、温度阈值滑块筛选热区、色标与均值/温升/面积读数）、`外观异常·VIS 可见光`（4 例：仪表读数越界、双视角同部位、关键帧定位、检修区工位移位，图像坐标叠加标注）、`检修区占用·基线对比`（原首屏检修区巡检）、`泵房三维热场景`（`thermal.html`：517,846 点可见光 RGB 三维点云 + 7 张同机位红外参考图；右侧同时显示 IR 红外参考图（温度来源）与 RGB 可见光图（建模来源），三维视图可切 RGB 原色 / 红外 / 融合 / 热区检测，点击三维点读出温度并定位到对应红外参考帧，关键帧缩略图为红外参考图 + RGB 小图；关键帧条右侧「同步双路视频序列（120 帧）」弹窗可播放同机位 IR 与 RGB 视频，播放 / 拖动到关键帧时右侧 IR / RGB 参考图与三维视角自动同步，弹窗内也可由左侧样例区「泵房同步双路视频序列」进入）。样例索引、图片与视频位于 `frontend/public/anomaly/`（`samples.json` + `ir/`、`vis/` + `video/pump_ir.mp4`、`video/pump_rgb.mp4`，索引与图片由 `scripts/build_anomaly_samples.py` 从现有离线数据生成）；`thermal.html` 由 `scripts/thermal_rgb/template.htm` 生成。
> 兼容旧直达参数：`?mode=change`（→检修区占用）、`?mode=inspect`（→VGGT 工作台）、`?mode=thermal`（→泵房三维热场景）、`?mode=motion`、`?mode=rgbd`、`?mode=arm`、`?mode=iris`。

**[循环水泵房热巡检](scripts/thermal_rgb/README.md)**　VGGT 从 RGB 恢复几何，配对模拟温度矩阵提供热区和温升。可在控制台打开「泵房热巡检」，或下载后直接打开 `frontend/public/thermal.html`。

> **顶部新增演示入口**（页面位于 `data/motion/<name>/index.html`，`data/` 不随仓库提交，未生成时控制台会显示生成命令）：
> - **跨视角实拍**：工业拆装四机位（IMPACT 样本，`scripts/build_industrial.py` + `scripts/pack_industrial.py`）与办公工位书本（`scripts/build_rgbd_motion.py` + `scripts/pack_rgbd.py`）；
> - **机械臂实拍**：RH20T 机械臂运动标注（`scripts/build_rh20t.py` + `scripts/pack_rh20t.py`）；
> - **IRIS 三机位**：IRIS-v2 Zone A 厂房三机位回放与运输车辆运动标注（`scripts/iris_motion.py` + `scripts/pack_iris.py`）；
> - **真实运动 3D 标注** 内另有「工厂多视角巡检 · 仿真」入口（`scripts/factory_multiview.py` + `scripts/pack_factory.py`）。
> 这些内嵌页由后端 `/api/motion/embedded` 检查可用性（接口仅返回 `available`/`size_mb`），生成后在 `frontend` 目录运行 `npm.cmd run build` 并刷新页面。

最新点云优化、离线复核和试点边界见 [点云巡检复核](reports/cloud_review.md)。历史轮次中的平面反投影和点数说明已更新。

> **当前默认入口**是第六轮的 **固定工位检修区占用巡检试点**：工位一次性配置（检修区、固定配准参考区、站位、固定控制点、阈值版本、已确认空置基准版本）与日常巡检分离；巡检员只需选工位、选择/导入本次复扫并复核占用候选，系统自动采用当前有效空置基准与阈值，并提供视线/遮挡判断、未观测区域统计、需重扫/需补拍提示与完整证据追溯。
> **第七轮新增顶部入口「真实运动 3D 标注」**：用真实公开拍摄视频（Mixkit 免费素材）经官方 VGGT-1B 重建后，做**齿轮转动（实测转速/方向/累计转角 + 3D 齿轮平面/圆环/旋转相位标注）**与**物体移动（相机运动补偿后的移动目标检测 + 3D 点簇/质心/轨迹 + 监测区 3D 包围盒与事件判定）**的 3D 标注演示，参数可实时重算；**变化点云随视频时间真的在变**：5 关键帧合并场景点云（剔除运动组件防重影）+ 齿轮组件点云绕拟合轴按实测转角旋转 / 移动目标逐采样 3D 点簇 + 包围盒 + 屏幕标注；素材来源/许可/相对尺度/测量时间轴等声明写入界面与 `reports/motion_3d_demo.md`。
> 既有能力全部保留：**真实 IRIS-v2 全景裁切 → 官方 VGGT-1B 推理 → 真实点云/关键帧接入页面 → 关键帧照片创建巡检点 → 三维标记聚焦**、**双视角同部位米制三维定位验证**、**真实工厂双期点云变化巡检**（两期采集管理 → 预检/配准/共同范围/可见性 → 双向变化候选 → 复核/移位配对/历史记录）、**动态齿轮台架视频巡检**；这些入口统一收在顶部「独立演示（IRIS / VGGT / 双视角 / 齿轮）」。
> **第八轮**升级了「独立演示」的厂房重建图层：4 个相邻站点 × 多目标透视裁切（44 视角）分批 VGGT-1B 推理 + IRIS 站点位姿 + 逐视角 LiDAR 尺度标定 + 体素融合，得到 800,000 点室内多视角融合点云（`iris2-zoneA-plant`），并新增室内默认视角与「自动环绕」；详见 `reports/plant_multiview_reconstruction.md`。
> 红外/双光巡检、仪表越界检测保留为下一阶段/模拟联调能力，均在界面中标明“模拟样例（非实测）”。

## 文档导航

| 文档 | 内容 |
| --- | --- |
| `reports/motion_3d_demo.md` | 第七轮真实数据 3D 运动异常标注演示：真实素材来源与许可、VGGT 重建与光流测量流水线、齿轮/物体用例实测结果、界面与接口、验收结果、限制与待实测 |
| `reports/plant_multiview_reconstruction.md` | 第八轮独立演示厂房多视角 VGGT 重建：裁切/分批推理/站点位姿/逐视角尺度标定/体素融合、室内视角与自动环绕、验证与限制 |
| `reports/cloud_review.md` | 点云巡检复核与离线报告（`review.html`）：使用方法、报告内容、验证结果与试点/商用边界 |
| `samples/motion-sample-data.zip` | 运动演示示例数据包（约 15 MB，2 个可查看用例），由 `scripts/pack_motion_sample.py` 生成，`scripts/restore_motion_sample.py` 还原 |
| `reports/occupancy_pilot.md` | 第六轮占用巡检交付报告：修改文件、工位配置说明、候选/视线/覆盖判定、各轮数据来源、软件联调验收结果、待实测清单 |
| `reports/occupancy_operation_guide.md` | **操作手册**：管理员工位配置与接口、真实工位 manifest 导入、空置基准/阈值标定流程、日常巡检、现场六类对照验收记录模板、常见报错处理 |
| `reports/real_station_change_inspection.md` | 第五轮真实工位接入准备与正式阈值说明 |
| `reports/change_inspection.md` | 第四轮双期点云变化巡检技术与验收记录 |
| `reports/dynamic_gear_demo.md`、`reports/vggt_presets_comparison.md` | 第三轮齿轮台架视频巡检与 VGGT 点云预设对照 |
| `reports/vggt_geometry_improvement.md`、`reports/two_view_acceptance.md` | VGGT 阀门区域几何优化与双视角同部位验证 |
| 下方各「本次交付」章节 | 第一~八轮逐轮交付记录（按时间倒序保留） |

**快速开始（Windows PowerShell）**

```powershell
Set-Location 'D:\document\工创赛\3D巡检'
# 一条命令：装依赖 → 生成首屏合成数据 → 还原示例运动数据 → 启动（已带 frontend/dist，无需 npm）
.\scripts\run_cached.ps1
# 或手动：后端 + 前端构建后缓存模式启动（单入口 http://127.0.0.1:8000/）
.\scripts\setup_backend.ps1
.\.venv\Scripts\python.exe scripts\restore_motion_sample.py
.\scripts\run_cached.ps1
# 修改前端源码后重新构建
Set-Location 'D:\document\工创赛\3D巡检\frontend'; npm.cmd run build
# 后端测试 / 浏览器验收（合成对照，非现场）
.\.venv\Scripts\python.exe -m unittest discover -s backend\tests -t .
.\.venv\Scripts\python.exe scripts\verify_occupancy_demo.py
```

**下载即看（无需重建 VGGT）**

- `samples/motion-sample-data.zip`（约 15 MB）内置 2 个可查看用例：`gear-clock-30674`（齿轮转动）与 `object-factoryline-21797`（工厂传送线物料移动），素材均为 Mixkit 免费素材。包内含：`case.json`、`video.mp4`、`evidence/*.jpg`、`cloud_scene.ply`（多关键帧合并场景点云）、`cloud_gear.ply` 或 `dynamic.bin` + `dynamic_rgb.bin`（变化点云）及对应 `registry.json`。
- 还原：`.\.venv\Scripts\python.exe scripts\restore_motion_sample.py`（会按用例 ID 合并到 `data/motion/registry.json`，保留本地已有用例；已存在文件默认跳过，`--force` 强制覆盖）。
- `run_cached.ps1` 在缺少 `data/motion/registry.json` 时会自动还原该示例包；同时会自动补齐首屏合成数据（`generate_demo.py`、`generate_change_demo_data.py`）。
- 示例包不含 VGGT 权重、`vggt_cache.npz`、每关键帧点云等重建中间产物；其余 3 个用例可用 `scripts/fetch_motion_demo_data.py` + `scripts/prepare_motion_demo_data.py` 重建（需要 VGGT-1B 源码/权重与 `.venv-vggt`）。维护者修改/新增用例后可用 `scripts/pack_motion_sample.py` 重新打包。
- 首屏「检修区巡检」与「双期点云复核」的合成工位数据由 `generate_change_demo_data.py` 在首次启动时自动生成（程序化合成，`synthetic: true`）。

## 本次交付（第八轮）：独立演示 厂房多视角 VGGT 重建与室内视角

> **数据声明**：本轮点云由官方 VGGT-1B（CPU）在 IRIS-v2 Zone A 四个相邻站点（PANO_CHOP_1018/1019/1027/1028）的多目标透视裁切上分批推理；相机位姿取 IRIS 实测站点位置与标定全景/裁切几何（**未使用 VGGT 位姿头**，自检显示 11 批中仅 2 批可通过位姿头对齐），每个视角的深度尺度用一个标量按 LiDAR 参考标定，并用 LiDAR 距离做一致性筛选。因此该图层是“真实数据重建演示/对照入口”，不是独立的几何精度验证，默认巡检仍使用彩色 LiDAR 实扫。详见 `reports/plant_multiview_reconstruction.md`。

- 输入裁切：`data/raw/iris2/crops_plant_targets/t02…t12`（10 个目标 × 4 站点，HFOV 75°–85°）与 `data/raw/iris2/crops_valve/`（阀门 4 视角，HFOV 70°），均为 1024×768，按 `iris2_geometry` 标定几何朝目标点渲染；`configs/iris2_plant_crops.json` + `data/raw/iris2/crops_plant/`（4 站点 × 4 世界方位 HFOV 100°）是早期 360° 方位裁切试验，位姿头对齐不稳定，未纳入最终融合，仅保留配置与裁切供对照。
- 推理：`scripts/reconstruct_vggt.py` 分批（每批 4 视角，11 批 44 视角，CPU 约 43 s/批）写入 `data/scenes/_plant_*`、`_valve_vggt_raw`（下划线目录不参与活动场景选择）。
- 融合：新增 `scripts/build_plant_scene.py` —— 逐视角 LiDAR 尺度标定（44/44 视角通过，`within_10cm` 0.47–0.95，尺度 3.4–8.9 m/VGGT 单位）→ 8,934,464 原始点 → 1 cm 体素融合（保留 1,533,446）→ LiDAR ≤0.15 m 离群剔除（1,400,324）→ 降采样 800,000 点，写入新场景 `data/scenes/iris2-zoneA-plant/`。
- 效果（到 IRIS-v2 LiDAR 最近点距离）：上一版（4 视角候选均衡 218,901 点）≤5 cm 39.6% / ≤10 cm 65.7% / ≤20 cm 68.7%；本轮（800,000 点）≤5 cm 73.3% / ≤10 cm 92.7% / ≤20 cm 99.8%；覆盖范围由约 4.5×2.0×3.6 m 扩大到约 9.6×3.6×7.0 m。
- 场景资产：`cloud.ply`（800,000 点，显示坐标）、`camera_depth_cache.npz`（12 个关键帧米制深度 + 显示坐标外参，供关键帧点击反投影）、`pixel_transforms.json`、`scene.json`（含 `point_cloud_provenance`、`point_cloud_filter`、`alignment`、`scale_calibration`、`reference_lidar`、`localization_lidar`（复用阀门场景 5,000,000 点米制定位缓存）、`two_view_sample`、`camera_preset`）。
- 前端：`Scene` 支持 `camera_preset`（默认室内视点为阀门区域西南侧约 3.7 m，朝向阀门；环绕距离限制 0.35–4.0 m，避免相机转到重建范围之外），右上新增「自动环绕」按钮；`frontend/dist` 已重新构建。
- 旧资产保留：`iris2-zoneA-valve`（4 视角精化云 + 812,224 候选点）与 `iris2-zoneA-metric`（旧 3 视角）原样保留作基线对照；`build_plant_scene.py` 默认读取 `data/scenes/_plant_t*` 与 `_valve_vggt_raw`，可用 `--batches` 指定批次、`--dry-run` 只看统计。
- 限制：无独立控制点，不报告绝对定位精度；单面重建（遮挡/背面无点）；覆盖仅限 4 个站点周围；VGGT 官方权重为非商用授权。

## 本次交付（第七轮）：真实数据 3D 运动异常标注演示（齿轮转动 / 物体移动）

> **数据声明**：本轮演示使用 **真实公开拍摄视频素材**（Mixkit 免费素材，非程序化合成），来源页面、作者、许可、URL 与 SHA-256 写入 `data/motion/source/sources.json` 与各用例 `case.json`；三维几何由官方 VGGT-1B 在真实关键帧上推理得到（**相对尺度、未做外部标定**）；转速/转角/像素运动/事件时间为**视频时间轴上的真实测量**（非设备铭牌转速）；异常规则为演示性巡检判定逻辑，**未在真实工厂开展精度验收**。详见 `reports/motion_3d_demo.md`。

### 1. 真实素材与数据流水线
- 新增 `scripts/fetch_motion_demo_data.py`：下载/缓存 5 个真实公开视频（Mixkit：Old Clock Gears Rotating #30674、Worker operating an industrial lathe #2244、Parcels on a Conveyor Belt #20770、Machine Placing Components on a Circuit Board #46965、Conveyor Inside a Factory #21797），记录 URL、提供方、作者、许可、原始页面、SHA-256 与字节数。
- 新增 `scripts/motion_vggt_worker.py`：在 `.venv-vggt` 中用官方 VGGT-1B（`third_party/vggt-main` + `models/vggt-1b/model.pt`，CPU 约 44–64 s/例）推理每例 5 个真实关键帧，导出 `cloud.ply`（默认关键帧 0 反投影，152,292 点）、**每个关键帧各自的 `cloud_kf00..04.ply`** 与深度/置信度/内参/外参缓存（均在同一个 VGGT 世界坐标）。
- **输入 → 输出联动**：`prepare_motion_demo_data.py` 为每例计算输入签名（视频 SHA-256 + 关键帧帧号/时间 + 关键帧图像 SHA-256 + worker 参数 + 管线版本）并写入 `vggt_frames.json`/`case.json`；修改输入（换视频/改关键帧）后自动重跑 VGGT 并重导点云，只有输入未变才复用缓存。
- **场景点云与变化点云（区域级）**：
  - `cloud_scene.ply`：5 个关键帧点云在共同世界坐标下**剔除运动组件区域后体素去重合并**（齿轮剔除圆盘区；物体剔除各关键帧 ±0.6 s 内所有运动组件 2D 框外扩 14 px 区域），避免重影与旧位置残留。
  - 齿轮 `cloud_gear.ply`（45,000 点，真彩色，中间关键帧深度反投影按拟合平面/圆环筛选）：前端转换到齿轮平面局部基，随时间轴按实测累计转角（− 参考时刻角）绕拟合轴旋转；场景点云已剔除齿轮区域，无旧位置幽灵。
  - 物体 `dynamic.bin` + `dynamic_rgb.bin`（逐采样 float32 xyz + RGB24，≤2600 点/采样）：每个采样时刻取**整块运动掩膜像素**，按对象深度平面（对象深度锚定在最近 VGGT 关键帧上该跟踪目标的深度）反投影到同一世界坐标，得到真实颜色的实心区域点云；前端用共享 BufferAttribute + `setDrawRange` 只显示当前采样（旧位置不保留），同步包围盒与屏幕标注，区域变化在点云上明显可见。
- **工程化能力**：`prepare_motion_demo_data.py --video ... --kind object|gear --zone/--roi --metric-length` 可直接接入任意现场视频（VGGT 缓存签名只含 VGGT 输入，调参不重跑推理）；可选 `--metric-length` 已知长度标定把 VGGT 相对单位换算为米（写入 `metric_calibration`，事件增加 `displacement_m`，界面显示“已标定”）；`GET /api/motion/cases/{id}/report`（JSON / `?format=csv`）导出含参数/事件/尺度/声明的工程报告。
- 新增 `scripts/prepare_motion_demo_data.py`：关键帧抽取 → VGGT → 真实运动测量 → 3D 标注几何 → 场景点云/组件点云构造 → 证据图 → `case.json` / `data/motion/registry.json`（5 个用例）。
  - 齿轮：ROI 内 Farneback 光流 + 加权稳健（IRLS）拟合旋转场 `v = ω×(p−c)+t` 得到转速/累计转角/方向/质量；对 ROI 圆环采样 VGGT 深度反投影点做 PCA 平面拟合，得到 3D 圆心/法向/平面内 u-v 轴/圆环半径/平面 RMS。
  - 物体：光流 → 全帧网格点 RANSAC 拟合相机相似变换扣除手持整体运动 → 残差光流阈值 + 形态学 + 连通域（排除 >45% 整帧块）→ 最近质心跟踪 → 逐像素 VGGT 深度反投影得 3D 点簇/质心/包围盒；监测区 3D 包围盒由图像矩形内点云反投影得到；输出事件起止/峰值/3D 路径。

### 2. 实测结果（真实视频）
- **齿轮 `gear-clock-30674`**：转速中位 **−0.452 rpm**（P10 −0.456 / P90 −0.447）、方向 **逆时针（画面）**、片段累计转角 **−56.1°**、光流质量中位 0.833；3D 平面拟合 RMS **0.0059**、内点 566/616、圆环半径 0.1260（相对单位）；场景点云 171,974 点、齿轮组件点云 45,000 点（t=0.5 s 时转角 −1.3° → t=18.6 s 时 −50.7°，组件点云随之旋转）；默认参数判定 `正常`（0 异常段）；目标转速改为 1.2 rpm 后生成 1 段「反转」异常（0.13→20.65 s）。
- **物体 `object-lathe-2244`**（车床操作面板手部入区）：残差运动峰值 **29.44 px/0.12 s**，默认参数判出 14 段「手部/移动目标进入车床操作面板区」事件；取消仅区内判定 14→18 段，最小面积 5000 px² 时 14→6 段；场景点云 25,248 点、变化点云 47 采样/119,728 点（真彩）。
- **物体 `object-conveyor-20770`**（包裹传送带）：相机整体位移峰值 2.23 px（已补偿），残差运动峰值 **23.28 px**，默认参数判出 4 段事件；场景点云 50,131 点、变化点云 39 采样/89,369 点。
- **物体 `object-placer-46965`**（贴片机作业头）：残差运动峰值 **31.32 px**，默认参数判出 14 段事件；场景点云 33,966 点、变化点云 88 采样/190,320 点。
- **物体 `object-factoryline-21797`**（工厂控制柜与传送线物料通道）：29.13 s / 640×360 / 29.97 fps / 124 采样，固定机位（相机位移峰值 0.26 px），残差运动峰值 **29.70 px**，默认参数判出 **33 段**「物料/移动目标经过传送线监测区」事件；场景点云 123,785 点、变化点云 123 采样/277,235 点。

### 3. 后端与前端
- 新增 `backend/app/motion_demo.py` + `backend/app/main.py` 接口：`GET /api/motion/cases`、`GET /api/motion/cases/{id}`、`POST /api/motion/cases/{id}/evaluate`、`GET /api/motion/cases/{id}/video`；静态白名单新增 `data/motion`（视频、点云、关键帧、证据图、case.json）。判定规则（齿轮：正常/偏低/偏高/停止/反转/无法测量 + 持续时长；物体：区内判定、最小面积、最短持续、间隙合并、事件标签）全部由后端实时重算。
- 新增/升级 `frontend/src/motion.tsx`「真实运动 3D 标注」工作区（顶部导航入口，亦可用 `?mode=motion` 进入）：Three.js 分三层渲染——场景点云（`cloud_scene.ply`，已剔除运动区域）、变化点云（齿轮组件点云真彩随实测转角绕拟合轴旋转 / 移动组件逐采样真彩密集区域点云，当前帧整体替换旧位置不保留）、3D 标注（齿轮平面框/圆环/u-v 轴/法向/旋转相位标记与扫过角度弧线；物体监测区 3D 包围盒、3D 质心、事件 3D 轨迹）；顶部图层按钮（场景点云/变化点云/3D 标注/重置视角）；屏幕标注标签显示当前变化点数与转角/采样时刻；真实视频播放/时间轴/5 个关键帧标记；参数滑块实时重算，事件列表点击跳转峰值时间同步 3D；证据图可放大；左栏展示真实素材来源/许可、重建参数、标定状态与全部声明。

### 4. 验收与测试
- 后端测试：`backend/tests/test_motion.py` 16 项（含 `scene_cloud`/`gear_cloud`/`dynamic`、点云/报告导出、米制换算与报告导出测试）、`backend/tests/test_sample_data.py` 4 项（示例数据包完整性与还原脚本）；全套 `python -m unittest discover -s backend\tests -t .` **106 项通过**。
- 浏览器端到端验收：`scripts/verify_motion_demo.py`（`data/verification/motion/acceptance_result.json`，`status=passed`，控制台错误 0 / JS 异常 0 / 失败响应 0）：5 个真实用例 API 与 `cloud_scene.ply`/`cloud_gear.ply`/`dynamic.bin`/`dynamic_rgb.bin`/每关键帧点云均可访问（404 正确）；报告导出 JSON/CSV 200；导航进入 WebGL 3D 场景；**齿轮变化点云随转角旋转**（t=0.5 s −1.3° → t=18.6 s −50.7°）与图层开关正常；**车床变化点云区域级切换**（t=0.2 s 采样 #1 2492 pts → t=6.0 s 采样 #29 2598 pts，标注同步「真实颜色/旧位置已移除」）；齿轮默认正常 → 目标 1.2 rpm 检出「反转」→ 点击事件视频跳转 → 恢复默认正常 → 播放推进；车床/传送带/贴片机/工厂传送线用例加载场景点云、变化点云、3D 包围盒、事件与证据图，点击事件跳转（车床 1.877 s）、证据图放大关闭、参数实时重算（14→18→14、14→6）。
- 截图：`data/verification/motion/01_motion_gear_case.png`、`02a_motion_gear_dynamic_t0.png`（t=0.5 s）、`02b_motion_gear_dynamic_t1.png`（t=18.6 s 已旋转）、`02c_motion_gear_scene_only.png`、`02_motion_gear_deviation_alarm.png`、`03_motion_object_case.png`、`03b_motion_object_dynamic_t1.png`、`03a_motion_object_dynamic_t6.png`（t=6.05 s 区域已移动）、`04_motion_evidence_modal.png`、`05_motion_object_last_case.png`。
- 工程接入：`scripts/prepare_motion_demo_data.py --video <现场视频> --kind object|gear --zone/--roi --metric-length ...` 直接生成新用例；`/api/motion/cases/{id}/report`（JSON/CSV）导出报告；详见 `reports/motion_3d_demo.md` 第 8 节。
- 复现：`scripts/fetch_motion_demo_data.py` → `scripts/prepare_motion_demo_data.py` → 启动后端（前端 `npm.cmd run build` 后 `scripts/run_cached.ps1`）→ 顶部「真实运动 3D 标注」。
- **待实测**：真实工厂素材与现场检出率/误报率、米制标定的现场标尺校验、独立转速计参考与时间对齐、慢动作/高速视频的时间轴换算、相机运动补偿在强视差/前景大面积运动下的边界、GPU 推理/微调。

## 本次交付（第六轮）：固定工位检修区占用巡检试点（FieldDelta Occupancy Pilot）

> **数据声明**：默认工位 `toolbox-station-01` 的 `T0~T7` 均为**程序化合成的软件联调数据（`synthetic: true`）**，不是实测复扫；T0 空置基准、T1 空置对照、T2 占用对照（检修区内 B）、T3 遮挡对照、T4 移除对照、T5 区域外对照、T6 单位错误（mm）、T7 配准失败。真实 IRIS-v2 LiDAR/VGGT 仍是同一期真实资产，只保留在“独立演示”入口。当前没有真实工位同一检修区的独立复扫，**现场检出率、误报率、定位精度、未参与开发人员操作验收均待实测**，本报告不使用合成结果代替现场指标。详见 `reports/occupancy_pilot.md`，管理员配置、真实工位导入与现场验收步骤见 `reports/occupancy_operation_guide.md`。

### 1. 工位配置与日常巡检分离
- 新增 `backend/app/occupancy_inspection.py`：工位管理员一次配置检修区边界、固定配准参考区、配准排除区（自动追加检修区精确边界）、采集站位说明、固定控制点及容差、采集路线、阈值版本（TV-xxxx，保留历史）与已确认空置基准版本（BV-xxxx，发布需 `confirm=true` 明确确认，旧版本保留可切换）。
- 接口：`GET /api/occupancy/stations`、`GET/PUT /api/occupancy/stations/{id}/config`、`POST /api/occupancy/stations/{id}/baselines`、`POST /api/occupancy/stations/{id}/baselines/{version_id}/activate`、`POST /api/occupancy/inspect`、`GET /api/occupancy/runs`；`change_runs` 迁移新增 `occupancy_mode / baseline_version / threshold_version / occupancy_status / occupancy_meta`，每个运行记录可追溯当时使用的空置基准与阈值版本。
- 巡检员只需选工位、选择/导入本次复扫并查看结果；系统自动选用该工位当前有效空置基准与阈值；体素/容差/最小体素/配准模式/共同范围收进“高级设置”，点云单位在导入表单，VGGT 调参在“独立演示”入口。
- 采集登记新增路线（已配准米制 PLY / 现场 LiDAR / 手机照片→每期独立 VGGT→固定控制点统一坐标与尺度）与站位；导入表单与固定控制点校验支持 phone→VGGT 路线要求，但当前**实际跑通的是已配准米制 PLY 导入（合成）**，真实照片/VGGT 与 LiDAR 两期路线待实测。
- 注册表 `load_registry/save_registry` 增加进程内锁、原子替换与 Windows 冲突重试，避免轮询/保存并发导致的读写冲突。

### 2. 从「变化点」到「可复核占用候选」
- `analyze_pair` 在租用现有双向点云比较/配准/阈值/证据输出基础上应用 `occupancy_snapshot`：固定参考区残差 P90 超阈值、固定控制点校验失败、单位非米制、共同覆盖不足时给出「配准失败 / 需重扫」及具体原因；失败运行与采集/照片/点云均保留；配准失败不再输出大量无效候选。
- 区域新增 `in_inspection_zone / zone_scope / occupancy_candidate / sightline / recommended_review`；日常告警列表优先显示检修区内新增候选，区外变化单独列为「检修区外变化（仅三维对照，不计入检修区告警列表）」。
- 视线/遮挡：相机位姿/内参与点云构建前景深度缓冲，区分「可见表面 / 前景遮挡 / 无足够观测」；仅有 PLY 且缺可见性证据时保留候选并标「视线未验证 / 待复核」；检修区按 10 cm 体素统计已观测/未观测/物体自身遮挡阴影，未观测区域不计为空置，未观测比例 > 10% 或显著未观测区域 → 「观测不足」并列出「需补拍区域」。整体状态区分「检出占用候选 / 已观测范围内未发现占用 / 观测不足 / 配准失败」；复核结论支持「确认占用 / 判为误报 / 需补拍 / 待复核」，写入 `change_regions`、`inspections`（`details.layer='occupancy'`）与 `change_report.json`。

### 3. 页面与证据流程
- 默认进入「检修区巡检」（`frontend/src/App.tsx`、`frontend/src/change.tsx`）：首屏显示工位、有效空置基准/阈值版本、检修区边界、本次采集时间、检查结果与新增占用候选数；三维视图绘制绿色检修区边界，点击候选聚焦并回看基准/复扫/叠加同视角截图与现场照片、区域边界/位置/来源/时间/视线判断及复核按钮；切换空置基准/本次复扫/变化叠加共用观察角度；历史运行/左侧记录可重开同一处证据。
- 管理员配置区可维护检修区/参考区/排除区/站位/控制点/路线/阈值与空置基准版本（发布需勾选确认，旧版本保留可切换）。
- IRIS 单期场景、VGGT 重建对照、双视角与齿轮台架保留在顶部「独立演示（IRIS / VGGT / 双视角 / 齿轮）」入口。

### 4. 软件联调验收结果（合成对照，非现场指标）
- 浏览器端到端验收 `scripts/verify_occupancy_demo.py`（无头 Chrome，1600×1000，`data/verification/occupancy/acceptance_result.json`，`ok=true`，2026-12-15 19:00:24~19:01:36；控制台错误 0 / JS 异常 0 / 失败响应 0）：
  - 默认进入检修区巡检；首屏显示 BV-0001 / TV-0001 与检修区边界；独立演示入口（单期场景、VGGT 调参、台架）保留。
  - **空置对照 T1**：`已观测范围内未发现占用`，占用候选 0，观测 280/280 体素，耗时 2031.5 ms。
  - **占用对照 T2**：`检出占用候选`，区内占用候选 1 处（中心 `0.446, 0.203, 0.349 m`，1381 体素，视线「可见表面」），区外移除变化 1 处仅在区外对照；点击聚焦加载 3 张同视角截图与 2 期照片，复核保存「确认占用」写入记录；耗时 4198.8 ms。
  - **移除对照 T4**：`已观测范围内未发现占用`，候选 0；历史仍保留 T2 运行与「确认占用」，可重开同一证据；耗时 2374.7 ms。
  - **遮挡对照 T3**：`观测不足`，未观测 75.4%（211/280 体素），需补拍区域 1 处（中心 `0.500, 0.225, 0.396 m`），候选标「需补拍」；耗时 3749.5 ms。
  - **区域外对照 T5**：`已观测范围内未发现占用`，告警候选 0，区外变化 2 处只在区外列表/三维对照显示；耗时 3637.0 ms。
  - **单位错误 T6**：失败运行 `配准失败 / 需重扫`（`units_not_metric`，复扫为 mm），采集 `T6-unit-mm` 与照片保留在清单；流程 2.39 s。
  - **配准失败 T7**：`配准失败 / 需重扫`，候选 0；原因含参考区残差 P90 0.08869 m > 0.05 m、控制点 CP2 超出 0.08 m，采集证据保留；耗时 3475.9 ms。
  - **管理员版本**：发布 BV-0002 后版本 1→2 且旧版保留，界面切回 BV-0001；阈值 20→21 mm 生成 TV-0002、恢复 20 mm 生成 TV-0003，保留 `TV-0001/0002/0003` 历史；检修区精确边界已加入配准排除区。
- 后端测试：`backend/tests/test_occupancy.py` 新增 19 项；全套 `python -m unittest discover -s backend\tests -t .` **83 项通过**。
- 截图/对照图：`data/verification/occupancy/01_default_occupancy_entry.png`、`01b_independent_demo_entry.png`、`02_empty_control.png`、`03a_occupancy_result_summary.png`、`03_occupancy_candidate_focus.png`、`03b_same_view_evidence_and_photos.png`、`04_review_confirmed_occupancy.png`、`05_removal_recovered_empty.png`、`06_history_reopen_same_evidence.png`、`07_occluded_insufficient_retake_areas.png`、`08_outside_zone_not_alerted.png`、`09_unit_mismatch_need_rescan.png`、`10_registration_failed_need_rescan.png`、`11_admin_config_baseline_versions.png` 与 `comparison_{baseline,rescan,overlay,photo_1,photo_2}.png`。
- 启动：后端 `python -m uvicorn backend.app.main:app --app-dir <项目根> --host 127.0.0.1 --port 8000`（或 `.\scripts\run_backend.ps1`）；前端 `npm.cmd --prefix frontend run build` 后运行 `.\scripts\run_cached.ps1`。
- **待实测**：真实工位独立采集（多轮空置对照定容差并统计误报、真实占用/移除/遮挡/区域外对照）、真实 phone→VGGT 每期独立建图与固定控制点统一坐标尺度、真实 LiDAR 两期采集、未参与开发人员操作计时与漏检/误报、现场检出率与精度（本报告不汇报合成现场指标）。详见 `reports/occupancy_pilot.md`。

## 本次交付（第五轮）：数据来源标注修正、真实工位接入准备与正式阈值

> **数据声明**：`toolbox-station-01` 的 `T0/T1/T2/T3` 均为**合成移位样例**（程序化生成点云与照片，非实测复扫）；T2 不再称为“真实变化样例”。现有 IRIS-v2 LiDAR 与 VGGT 为**同一期真实单期采集**，标为“同一期几何对照”。仓库当前仍无同一工位的真实独立复扫，`real-station-01` 与 `iris2-zoneA-valve` 界面显示“待补采真实复扫”；真实工位验收项标为**待验收**，不报告真实定位/位移误差。详细报告见 `reports/real_station_change_inspection.md`。

### 1. 数据来源标注
- 界面（采集卡片、下拉选项、演示按钮、比对结果、历史列表、侧栏/场景标注）、`scripts/generate_change_demo_data.py`、`data/changes/photos/*.png` 与报告统一使用“合成移位样例”；采集卡片显示工位编号、数据来源、采集时间、设备类型、是否独立复扫与采集批次；结果栏/证据栏/导出报告同步显示。
- 比对类型规则（`comparison_classification`）：合成输入 → **合成移位样例**；同一工位两次真实独立采集（`independent_rescan=true`、采集批次/时间不同、点云文件不同）→ **现场双期比对**；其余真实输入（同一期 LiDAR vs VGGT、同文件/同批次）→ **同一期几何对照**。预检告警改为 `synthetic_test_data` / `same_period_geometry` / `pending_real_rescan`。
- `change_report.json` 与 `/api/changes/runs/{id}/report` 补齐并回写 `comparison*`、`independent_rescan`、`station_id`、`baseline_capture/rescan_capture`（来源/时间/工位/设备类型/独立复扫）等字段；历史运行与合成样例均保留。

### 2. 真实工位三期接入准备（待补采真实复扫）
- 新增 `scripts/prepare_real_change_station.py`：`--prepare` 创建并登记 `real-station-01` 待补采工位与三期目录模板（`data/changes/stations/real-station-01/{T0_baseline,T1_static_rescan,T2_change_rescan}/`、`manifest.template.json`、`manifest.json`、`README.md`）；`--manifest` 校验并导入真实三期数据。
- 校验要点：T0/T1/T2 三期齐全；单位为米；设备类型/数据来源/采集时间/坐标系齐全；T1/T2 必须 `independent_rescan=true` 且有独立采集批次；点云与照片内容摘要不得重复；采集时间/批次不得与 T0 相同；固定参考区与变化排除区必须配置。任一缺失/冲突拒绝导入且不修改原始文件。
- 上传接口/页面表单新增设备类型、独立复扫标记、采集批次与现场证据照片（多文件）；同样拒绝复用同一文件作为独立复扫。
- `real-station-01` 无可用采集时开始按钮禁用，界面展示“待补采真实复扫”、三期数据目录、9 项所需文件清单与三期计划；真实单期 `iris2-zoneA-valve` 预检/结果标“同一期几何对照”并显示待补采。

### 3. 正式阈值标定与保存
- 新增 `POST /api/changes/stations/{station_id}/thresholds` 与界面按钮“保存当前参数为正式阈值（T0→T1 标定）”，将 T0→T1 静止对照的体素/容差/最小区域/配准参数、固定参考区残差、静止误报区域数与来源运行写入 `registry.json` 的 `formal_params` / `threshold_calibration`；后续 T0→T2 沿用同一组参数并在结果区/报告展示。
- 合成样例标定实测：正式阈值 **20 mm / 60 mm / 8 体素**；固定参考区残差中位 0.01161 m / P90 0.02162 m / RMSE 0.01439 m / inlier 0.9997；T1 静止误报 **0 处**；耗时 602.3 ms。

### 4. 验收结果（合成测试与真实工位分开呈现）
- **合成测试（端到端浏览器，`scripts/verify_change_demo.py`，`data/verification/change/acceptance_result.json`，`ok=true`，控制台错误/异常/失败响应 0）**：T1 静止误报 0，耗时 602.3 ms；T2 合成移位样例新增 1 / 消失 1 / 待复核 0，耗时 1,502.7 ms，旧址 R01 中心 `-0.5989, 0.2023, 0.2470 m`（1,388 体素），新址 A01 中心 `0.4464, 0.2034, 0.3488 m`（1,381 体素）；固定结构无误报；点击区域聚焦与 5 张证据图加载；三视图相机一致；复核（确认变化/判为误报）与移位配对（系统估计位移 1.0502 m，非独立测量）保存并可重开；重复提交运行/记录数不变；T3 遮挡待复核 1；失败原因/原始数据保留；单期入口保留（记录 27：变化 4 + 其余 23）。
- **真实工位验收：待验收**（无真实独立复扫 T0/T1/T2）；待补采清单见 `reports/real_station_change_inspection.md`。
- 测试：`backend/tests/test_change.py` 新增比对分类、待补采工位、同批告警、独立复扫去重、正式阈值保存等测试；全套 `python -m unittest discover -s backend\tests -t .` **64 项通过**。
- 截图/对比图：`data/verification/change/01..12_*.png`（含 `02b_t1_formal_thresholds.png`、`10_same_period_geometry_label.png`、`11_pending_real_rescan.png`）与 `comparison_{baseline,rescan,overlay,photo_baseline,photo_rescan}.png`。

## 本次交付（第四轮）：真实工厂双期点云变化巡检

> **数据声明**：现有 IRIS-v2 / VGGT 资产为**同一期真实单期采集**，仅用于采集清单登记与页面联调，不能验证真实变化。本轮验收使用工位 `toolbox-station-01` 的**合成移位样例** `T0/T1/T2/T3`（`synthetic: true`，点云与照片均为程序化生成，非实测复扫；界面标注“合成移位样例”）。无独立测量，**不报告真实定位/位移误差**；真实变化验收需补采独立复扫。详细数据与结论见 `reports/change_inspection.md`、`reports/real_station_change_inspection.md` 与 `data/verification/change/acceptance_result.json`。

### 1. 两期采集管理与预检

- 新增采集清单 `data/changes/registry.json`：工位 ID、采集 ID、时间、数据来源、点云路径、原图/现场照片、坐标系、单位 `m`、相机位姿、遮挡区、变换矩阵；合成与真实资产分别标注。
- 后端 `backend/app/change_inspection.py` + `backend/app/main.py`：
  - 支持导入已配准米制 PLY（`POST /api/changes/captures/upload`，页面表单上传），逐项校验工位、点云文件（必须位于 `data/` 内）、坐标系、单位、采集时间、来源；缺项返回具体代码与说明并保留原始文件，不修改/不删除；支持 `baseline_transform`/`rescan_transform` 处理坐标系差异。
  - 支持照片路线（每期独立 VGGT + 尺度校准/对齐后登记为米制点云）与 LiDAR 路线（同一流程登记两期 LiDAR），当前已提供字段与导入入口，真实两期照片/LiDAR 路线待实测。
  - 预检 `POST /api/changes/precheck`：返回 `ok/stage/message/issues/warnings/resolved`，覆盖采集校验、共同范围覆盖点数、固定参考区点数与配准残差；第五轮起同一期真实资产提示 `same_period_geometry`（同一期几何对照）与 `pending_real_rescan`（待补采真实复扫），合成数据提示 `synthetic_test_data`（合成移位样例）。
- 页面右栏选择工位/基准期/复扫期（含 T1 静止 / T2 工具箱移位 / T3 遮挡对照快捷按钮），显示采集卡片与预检详情。

### 2. 配准验证、共同范围与可见性

- 使用地面、后墙、左侧墙、右侧固定支架、左侧固定立柱等固定参考区验证配准；工具箱等变化区 `exclude_rois` 不参与配准参考（重叠部分注明“已剔除出配准参考”）。
- `pre_registered` 模式：保存单位变换与固定参考区残差（中位/P90/RMSE/最大/inlier 比例）；`refine` 模式：在固定参考区（排除变化区）做**点到面 ICP** 刚性精修，保存 4×4 变换矩阵与残差。
- 质量阈值 `max_registration_p90_m=0.05 m`；超阈值判定 `review_required`，所有候选自动进入待复核。共同范围未覆盖两期点云时以 `roi_not_covered_baseline/rescan` 明确失败。
- 相机位姿可见性：投影候选区域中心+8 角点判断两期是否在视野内；候选落入 `occluded_rois`（遮挡/盲区）或仅一期可见时标记“待复核 · 观测不足”并给出原因，不强行确认。

### 3. 复用变化算法与输出

- 复用 `scripts/compare_scene_changes.py`：体素采样、距离容差、FLANN 最近邻、连通区域聚合（`min_voxels`）与 `changes.ply` 输出；界面可调 `voxel_mm`、`tolerance_mm`、`min_voxels`、配准模式、共同 ROI、可见性检查。
- 双向比较：复扫期独有 → 新增候选（橙红）；基准期独有 → 消失候选（青色）；每个区域有唯一编号 (`<run_id>-A01/R01`)、类型、中心、包围盒、体素数、参数、复核状态、待复核原因、可见性与证据。
- 输出 `data/changes/runs/<run_id>/change_report.json`（兼容 `compare_scene_changes.py` 的 `added_candidates/removed_candidates/roi_m/voxel_mm/...` 字段，并新增 `registration/candidates/pairs/...`）、`changes.ply`（橙红=新增、青色=消失、单位 m）与 `index.html` 预览；每区域生成 `data/evidence/changes/<run_id>/<region_id>_{baseline,rescan,overlay}.png` 同视角截图。
- 支持确认“一增一减为同一次移位”（`POST /api/changes/runs/{run_id}/move-pairs`），记录中心位移与 Δ，并明确为两候选中心差而非独立测量精度。

### 4. 页面、记录与验收结果

- 顶部新增“变化巡检”入口，原“实时巡检”单期页面与记录保留；三维场景支持“基准期 / 复扫期 / 变化叠加”切换且共用同一相机角度与缩放；候选框/标记可点击聚焦包围盒，证据栏显示两期同视角点云截图、现场照片、采集时间与区域坐标。
- 复核状态“确认变化 / 判为误报 / 待复核”写入 `change_regions`、`inspections`（`details.layer='change'`）与 `change_report.json`，可从历史比对或左侧记录重新打开；处理中显示阶段与百分比进度，失败显示阶段与具体原因并说明原始数据保留；相同数据+参数重复提交复用原运行与记录；失败重试复用同一历史行。
- 新增 SQLite 表 `change_runs`、`change_regions`；新增接口 `/api/changes/catalog`、`/precheck`、`/captures`、`/captures/upload`、`/captures/{id}/cloud`、`/runs`、`/runs/{id}`、`/runs/{id}/regions/{rid}/review`、`/runs/{id}/move-pairs`、`/runs/{id}/changes.ply|preview|report`。
- 合成样例生成：`scripts/generate_change_demo_data.py`（T0 基准期 60,982 点、T1 静止复扫 57,936 点、T2 工具箱移位 59,710 点、T3 遮挡对照 55,357 点；默认 `voxel 20 mm / tolerance 60 mm / min 8 体素`，T1 残差 P90 0.0216 m）。
- 浏览器端到端验收（`scripts/verify_change_demo.py`，无头 Chrome + CDP，1600×1000，`data/verification/change/acceptance_result.json`，控制台错误 0 / 未捕获异常 0 / 失败响应 0，`ok=true`）：
  - **T1 静止复扫**：新增 0 / 消失 0 / 待复核 0（静止误报 0），耗时 602.3 ms；
  - **T2 工具箱移位（合成移位样例）**：新增 1 / 消失 1 / 待复核 0，耗时 1,502.7 ms；消失候选中心 `-0.5989, 0.2023, 0.2470 m`（1,388 体素），新增候选中心 `0.4464, 0.2034, 0.3488 m`（1,381 体素）；固定设备（墙/地/支架/立柱）未产生误报；三视图相机完全一致；点击区域聚焦与 5 张证据图加载；确认变化/判为误报/移位配对（中心位移 1.0502 m）写入并可从历史与巡检记录重开；重复提交运行数 2→2、变化记录数 2→2；
  - **T3 遮挡对照**：新增 1 / 消失 1 / 待复核 1，新增候选标注“待复核 · 观测不足”及遮挡原因，耗时 1,403.5 ms；
  - **失败提示**：坏 ROI 提交显示“比对失败 · 共同范围覆盖检查”及 `roi_not_covered_baseline/rescan`，原始数据保留，无候选记录；
  - 既有“实时巡检”单期入口仍正常（记录总数 27：变化记录 4、其余 23 保留）。
- 截图与同视角对比图：`data/verification/change/01..09_*.png`、`comparison_{baseline,rescan,overlay,photo_baseline,photo_rescan}.png`；测试：`backend/tests/test_change.py`（第四轮 13 项；第五轮更新为 19 项，全套 `python -m unittest discover -s backend\tests -t .` **64 项通过**）。
- 启动与演示：`.\scripts\run_cached.ps1`（前端需先 `npm.cmd --prefix frontend run build`）；演示步骤：选“变化巡检”→ 工位 `toolbox-station-01` + T0 → 依次选 T1/T2/T3 → 检查采集信息 → 开始两期比对 → 点击候选区域回看证据 → 确认变化/判为误报/待复核/移位配对 → 历史重开。
- 待实测：真实独立复扫、真实照片路线每期 VGGT 尺度校准与配准、真实 LiDAR 两期对齐与阈值复核、独立测量下的真实位置/位移误差、遮挡多边形/相机标定、大点云性能。

## 本次交付（第三轮）：动态设备巡检 Demo（VGGT 点云可调 + 单齿轮视频巡检 + 三维联动）

> 样本声明：`data/gear/videos/*.mp4` 为**程序化合成的样例视频（非实测台架视频）**，画面带 `SYNTHETIC BENCH SAMPLE - NOT REAL VIDEO` 水印；绝对转速精度字段在无独立编码器/转速计参考时留空，待真实台架视频实测。

### 1. VGGT 点云可调（只看显示，不改数据）

- 从现有 VGGT 深度缓存导出候选点：`data/scenes/iris2-zoneA-valve/vggt_candidates.bin`（812,224 点，补边与无效深度永久排除）+ `vggt_candidates_meta.json`，含深度置信度、支持视角数（由其余视角相对深度误差计算）、跨视角误差、20 mm 体素 3×3×3 邻域密度。
- 前端左侧新增“VGGT 点云调节”面板：预设“完整 / 均衡 / 去噪”，开放“跨视角深度容差、最低支持视角数、孤立点过滤”三个参数并实时显示当前可见点数、支持一致、单视角可见、深度冲突（橙色）、孤立点被过滤数量；单视角可见点仅在完整模式以低透明度显示。
- 调参只重建显示缓冲并复用同一份候选点缓存；不修改深度/定位缓存，不改变历史巡检记录坐标（验收中 `IRIS-A-阀门-18` 标记数 3 与坐标 `-0.417, 1.420, 2.381` 在均衡/完整切换前后保持不变）。
- 同视角三预设对照图与结论见 `reports/vggt_presets_comparison.md`（`data/scenes/iris2-zoneA-valve/experiments/vggt_presets_{overview,closeup}*.jpg`）；均衡 218,901 点、完整 812,224 点（含冲突 319,436）、去噪 121,244 点。

### 2. 单齿轮视频巡检

- 后端 `backend/app/gear_monitor.py`：OpenCV HSV 标记检测/跟踪、模糊检查、角度展开、滑动时间窗拟合转速、状态机（正常/转速偏低/转速偏高/停止/无法测量）、持续告警与恢复时间、证据帧、参考转速 CSV 时间对齐。
- 有效观测不足显示“无法测量”；只有画面可观测且标记连续静止达到阈值才判“停止”，遮挡/模糊不误报停转。
- 接口：`GET /api/gear/devices`、`GET /api/gear/videos`、`POST /api/gear/videos/upload`、`POST /api/gear/videos/import`、`GET /api/gear/videos/{id}/file`、`POST /api/gear/analyze`、`POST /api/gear/runs`、`GET /api/gear/runs`、`GET /api/gear/runs/{id}`；新增 SQLite `gear_runs` 表。
- 前端右侧新增“动态设备 · 齿轮视频巡检”面板：视频选择/导入、ROI/轴心点选与输入、标记 HSV、目标转速、判定阈值、参考 CSV、分析并演示、转速曲线（可点击跳转）、事件列表、证据帧、复核、历史运行与重播。

### 3. 三维联动与记录

- 独立设备 `GEAR-BENCH-01`：`scene_id=gear-bench-01`，挂载场景 `iris2-zoneA-valve`，显示锚点 `[-1.55, 1.48, 2.75]` m，旋转轴 `[0,0,1]`，来源与 IRIS 厂房资产分别标明。
- 估计角度驱动简化齿轮模型旋转；转速偏差/停止期间仅匹配设备高亮；点击三维齿轮/设备浮层/设备行会聚焦设备并滚动到右侧视频、当前/目标转速、曲线与告警；点击事件按同一视频时间轴跳转并打开对应巡检记录与证据帧。
- 齿轮记录写入 `inspections`（`details.layer='gear'`），保存时间区间、测量值、目标转速、方向、阈值、证据帧路径、来源与复核状态；重播只清除本次显示状态，历史记录保持可回查；同视频同配置重复分析幂等复用同一运行。

### 4. 样例、验收与启动

- 合成样例：`scripts/generate_gear_demo_videos.py` 生成 3 段 MP4(VP9) 视频（正常→降速→恢复 16 s、短时遮挡+模糊 14 s、可观测静止→停止 12 s）；因本机浏览器不支持 WebM 解复用且无 H.264 编码器，采用浏览器可解码的 MP4(VP9) 容器。
- 端到端验收：`scripts/verify_dynamic_demo.py`（无头 Chrome + CDP，1600×1000），结果 `data/verification/dynamic/acceptance_result.json` 与截图 `data/verification/dynamic/01..07_*.png`，控制台错误 0、未捕获异常 0。
- 验收数据：VGGT 预设 218,901 / 812,224 / 121,244，自定义 12% 为 370,005，候选点数据仅请求 1 次；正常样本误报 0 次、降速告警延迟 1.733 s、恢复延迟 1.133 s；遮挡/模糊样本状态“无法测量”且无停止事件；停止样本 7.80 s 告警（方向“静止”）；复核状态写入并回查；重播前后记录数不变；幂等重分析运行数 1→1。
- 测试：`backend/tests/test_gear.py`（8 项）、`backend/tests/test_vggt_candidates.py`（5 项）；全套 `python -m unittest discover -s backend\tests -t .` 共 45 项通过。
- 详细报告：`reports/dynamic_gear_demo.md`、`reports/vggt_presets_comparison.md`。
- 启动（缓存模式单入口）：`.\scripts\run_cached.ps1`（前端需先 `npm.cmd --prefix frontend run build`）；如活动场景不是阀门场景，可执行 `(Get-Item 'data\scenes\iris2-zoneA-valve\scene.json').LastWriteTime = Get-Date` 将其设为最新场景。
- 待实测：真实台架视频替换与阈值复核、独立编码器/转速计绝对精度与时间对齐、真实光照/反光/遮挡鲁棒性、固定标记方案稳定后再评估 CoTracker、多齿轮设备扩展、VGGT 完整模式重影定量评估。

## 本次交付（第二轮）：图层/相机修复、Failed to fetch 修复、VGGT 阀门区域几何优化与验收

### 1. 图层、坐标与相机聚焦修复

- 场景选择与记录归属：后端 `/api/scene` 返回 `scene_id`/`asset_base`，自动跳过 `_` 开头或 `experimental=true` 的目录；新记录在 `details` 写入 `layer`（双视角=`lidar`、关键帧=`vggt`）和 `scene_id`。
- 前端 `SceneView`（`frontend/src/App.tsx`）：
  - 双视角记录只在 LiDAR 图层用米制 `point_display_m`（缺省时用 `irisToDisplay(point_iris_m)`）绘制，禁止把米制 x/y/z 直接当 VGGT 标记坐标；
  - VGGT 关键帧记录只在 VGGT 图层用记录 x/y/z 绘制；`recordLayerOf()` 先看 `details.layer`，再按 `two_view`/`geometry_source.coordinate_space` 兼容旧记录；
  - 场景切换/刷新时 `cancelFocusAnimation()` + 动画 token 取消旧聚焦；点云加载完成并 `fitGeometry()` 设置相机范围后才执行标记聚焦，避免相机飞出；
  - 历史记录 `scene_id` 与当前场景不一致时保留记录与证据、不绘制标记并提示“请切换到对应场景”；缺 `scene_id` 的旧记录保守处理为“未写入场景标识，当前不绘制三维标记”；旧场景 `iris2-zoneA-metric` 记录原样保留在 SQLite，不改写、不删除；
  - 点云加载失败浮层显示图层名、失败资源 URL 与“重试点云加载”入口。
- 浏览器实测（Playwright，缓存模式 8000）：
  - 打开页面默认 LiDAR 底图 1,200,000 pts，`data-layer=lidar`；
  - 点旧场景记录（`scene_id=iris2-zoneA-metric`）→ 提示“历史记录属于场景 iris2-zoneA-metric，当前场景为 iris2-zoneA-valve”，`data-markers=0`，记录与证据仍可看；
  - 点当前场景双视角记录（`HTTP-DUAL-CHECK`）→ 自动切 LiDAR，`data-markers=13`，相机聚焦到 `(-0.489, 1.412, 2.424)`；
  - 手动切“VGGT 重建”→ `data-layer=vggt`、`data-markers=0`，提示“该记录属于 LiDAR 米制图层…”；切回 LiDAR → `data-markers=13` 恢复；
  - 连续切换多条记录/刷新后相机坐标均有限且位于场景附近（例如 `(1.411,2.462,4.474)` → `(-0.589,1.467,3.976)` → 回到 `(1.411,2.462,4.474)`）；VGGT 关键帧点击生成 `IRIS-A-阀门-18`，在 VGGT 图层 `data-markers=3`。

### 2. Failed to fetch 原因与启动链路修复

- 原因：缓存模式构建后前端曾硬编码 `API='http://127.0.0.1:8000'`，且依赖 5173 静态服务器另起一服务；`/api`、`/data` 与前端回退未统一，失败时缺少连接/接口/资源三类区分，重试会重复创建记录。
- 修改：
  - 前端 `API = ''`，所有请求走相对路径；开发模式继续由 Vite `server.proxy` 把 `/api`、`/data` 代理到 8000；
  - `backend/app/main.py`：统一 FastAPI 单入口，优先注册 API/LiDAR/点云路由；`/api/{rest:path}` 未知接口返回 JSON 404；新增 `/`、`/assets/*` 与构建产物 SPA 回退（仅无扩展名路径回退 `index.html`，`data/*` 缺失仍 404）；`/api/health` 返回 `scene_id`；
  - 幂等提交：`KeyframeInspectionRequest`/`TwoViewInspectionRequest` 支持 `client_request_id`，SQLite 新增 `submission_keys` 表；同一请求重试返回原记录并标记 `details.idempotent_replay=true`；
  - 前端错误分类：连接失败（`TypeError`/网络中断）、接口错误（HTTP 非 2xx，带状态码与 detail）、资源加载失败（点云 URL 与重试）；提交失败保留同一 `client_request_id` 并在顶部 banner 提供“重试提交/重新检查连接”；
  - `scripts/run_cached.ps1` 改为单一入口 `http://127.0.0.1:8000/`，循环检查 `/api/health`（最多 20 秒），通过后再检查 `/api/scene` 并提示地址，失败 exit 1；`scripts/serve_cached_frontend.ps1` 仅保留兼容探测，不再占用 5173。
- 实测结果：
  - 缓存模式 `http://127.0.0.1:8000/`：`/api/health` 200（`scene_id=iris2-zoneA-valve`）、`/api/scene` 200、`/` 200、`/inspections` SPA 回退 200、`/api/does-not-exist` 404；
  - 双视角 `POST /api/inspections/two-view` 同 `client_request_id` 连续提交两次：`id1==id2`，第二次 `replay=True`，SQLite 仅 1 条；
  - 开发模式 `http://127.0.0.1:5173/`：经 Vite 代理访问 `/api/health`、`/api/scene`、`/data/scenes/iris2-zoneA-valve/scene.json` 均 200；
  - 断开后端（停止 8000）点“执行双视角定位验证”：顶部 banner 显示“连接失败：POST /api/inspections/two-view 未到达后端（Failed to fetch）…”，在线状态变“后端连接失败”，出现“重试双视角提交/重新检查连接”；重启后端后点“重试双视角提交”成功生成 `IRIS-DUAL-阀门-19`（双视角一致，落点差 1.86 mm），未重复创建；
  - 通过 Playwright 拦截 `/api/scene/point-cloud` 模拟资源失败：浮层显示“VGGT 重建点云加载失败 / 失败资源：/api/scene/point-cloud / Failed to fetch / 重试点云加载”，解除拦截后点击重试恢复 137,352 pts；
  - 通过注入 HTTP 503：banner 显示“接口错误：POST /api/inspections/two-view 返回 HTTP 503：测试注入后端不可用”，在线状态“接口错误”，与连接失败/资源失败三类提示相互区分。

### 3. VGGT 几何质量改进（阀门/红色立柱区域）

- 基线与资产保留：`data/scenes/iris2-zoneA-metric`（旧 3 视角、150,000 点 `cloud_filtered.ply`）原样保留；新场景为 `data/scenes/iris2-zoneA-valve`（`scene.json` 含 `point_cloud_provenance`、`two_view_sample`、`experiments`）。
- 新裁切与共同可见区域：`configs/iris2_valve_crops.json` 选取 4 个相邻站点 `PANO_CHOP_1018/1019/1027/1028`，HFOV 70° 朝向阀门目标 `[22.6695, 9.8683, 151.8018]`；裁切在 `data/raw/iris2/crops_valve/`；`scripts/analyze_valve_views.py` 输出共同可见区域 `data/scenes/iris2-zoneA-valve/verification/common_visibility.json` 与拼图；4 帧 LiDAR 投影核验覆盖率为 50.6% / 54.2% / 36.0% / 54.4%（`verification/overlay_*.jpg`）。
- VGGT 位姿与 IRIS 实测站点核对（`scripts/optimize_vggt_pose.py`）：
  - 原始 VGGT 位姿：站间距离比例中位 3.6357 m/VGGT 单位、离散 6.4%；4 站相似对齐中心 RMS 62.8 mm、最大 86.7 mm；平均朝向误差 0.898°、相对旋转平均误差 1.481°（1018/1019/1027 三站子集 RMS 约 42.5 mm、比例离散 2.4%；1028 被前景遮挡）；
  - VGGT + BA（SIFT + 对极 RANSAC + 固定相机 0 的 Huber LM）：中心 RMS 63.7 mm、朝向误差 3.424°、比例离散 5.0%，可靠三角化点仅 28 个，位姿反而退化，未采用；
  - 已知 IRIS 位姿 MVS（`scripts/mvs_known_pose_refined.py`：局部对比度归一化代价体 + 5×5 聚合 + 亚像素深度 + 跨视角一致性 + 体素融合）单独作为实验源：ROI 点数 6,308，局部厚度 3.1 mm，到 LiDAR 中位 100.33 mm，双视角点击未命中，保存在 `experiments/cloud_mvs_known_pose_metric.ply`，不替代 VGGT 或 LiDAR。
- 精化实现（`scripts/refine_vggt_cloud.py`，实验脚本 `scripts/mvs_known_pose_refined.py`、`scripts/compare_reconstructions.py`）：
  - 去补边 + 跨视角深度一致性（相对深度 5.0%，至少 1 个其他视角支持）+ 5 mm 米制体素融合 + 40 mm 离散度去重影 + 孤立体素去除；
  - 相机与深度缓存按 IRIS 站点位置相似对齐到显示米制坐标（`cloud_refined.ply`，137,352 点；4 站对齐比例 3.6371 m/VGGT 单位，中心 RMS 62.8 mm；对齐使用全部 4 站，1028 遮挡导致误差偏大）；页面标注“按 IRIS 站点位置相似尺度校准，非绝对精度标定”。
- 同区域同视角对照（`data/scenes/iris2-zoneA-valve/experiments/comparison_overview.jpg` / `comparison_closeup.jpg`，JSON `geometry_comparison.json`，报告 `reports/vggt_geometry_improvement.md`）：

| 重建来源 | ROI 点数 | 局部厚度中位 / P75 (mm) | 到 LiDAR 中位 (mm) | 相同点击双视角落点差 (mm) |
| --- | --- | --- | --- | --- |
| 旧 3 视角 VGGT 基线（保留） | 13,117 | 0.41 / 0.70 | 18.73 | 448.68 |
| 新 4 视角 VGGT 原始位姿过滤 | 17,008 | 0.48 / 2.07 | 84.41 | 176.78 |
| 新 4 视角 VGGT + BA 位姿 | 24,549 | 0.92 / 3.40 | 41.25 | 147.87 |
| **新 4 视角 VGGT 精化（采用为 VGGT 图层）** | **18,542** | **0.43 / 1.13** | **86.33** | **169.86** |
| 已知 IRIS 位姿 MVS | 6,308 | 3.10 / 4.85 | 100.33 | 未命中 |
| 彩色 IRIS LiDAR 实扫参考 | 29,780 | 0.43 / 0.58 | 0 | 0.15 |

- 结论：精化后 ROI 点数较原始过滤增加（17,008→18,542）、局部厚度 P75 由 2.07→1.13 mm（接近 LiDAR 0.58 mm；旧基线存在双层/重影 P75 0.70 mm），双视角落点差 176.78→169.86 mm；但到 LiDAR 中位 86.33 mm 受 4 站相似对齐误差影响（旧基线 18.73 mm 对齐更好）。因此默认巡检底图继续使用彩色 LiDAR 实扫，VGGT 仅作明确标注来源/过滤/尺度状态的重建对照入口；无独立控制点，不报告绝对定位精度。
- 新阀门场景可复现样本：`two_view_sample` = 视角 A 帧 0 `PANO_CHOP_1018` 点击 `(512, 385)` ↔ 视角 B 帧 1 `PANO_CHOP_1019` 点击 `(513, 385)`；实测独立落点 22.670, 9.866, 151.800 / 22.670, 9.867, 151.801 m，落点差 1.86 mm（整数像素取整），法向夹角 0.5°，双向重投影 0.81/0.37 px，融合点 22.670, 9.867, 151.800 m，回贴 0.25 mm；第三视角 1027/1028 复核为前景遮挡。

### 4. 验收清单（实测）

1. 打开页面看到完整 LiDAR 巡检底图：1,200,000 pts，`data-layer=lidar`，默认显示“IRIS 米制”。
2. 点双视角历史记录切到正确图层且设备与标记同时出现：当前场景记录 `HTTP-DUAL-CHECK` / `IRIS-DUAL-阀门-17` / `IRIS-DUAL-阀门-19` 显示 `data-markers=13`；旧场景记录显示场景不匹配提示且 `data-markers=0`。
3. 手动切 VGGT 米制标记消失、切回 LiDAR 恢复：`lidar 13 → vggt 0 → lidar 13`，并显示图层不匹配提示。
4. 刷新页面、切换图层、连续回看两条记录时相机不飞出场景：刷新后默认相机 `(9.152, 8.120, 10.415)`，切换及连续回看相机坐标均保持在目标附近且有限。
5. 缓存模式完成双视角请求与记录回看、断开后端验证错误提示：已实测（`IRIS-DUAL-阀门-19`，1.86 mm；断线 banner + 重试成功；拦截资源失败 + 重直通过；注入 503 接口错误）。
6. 输出同区域优化前后截图与实测数据、区分浏览器操作/接口/重建方案：见上文 1~3 节与 `reports/vggt_geometry_improvement.md`。

### 5. 本轮新增/修改脚本与命令

```powershell
# 启动（缓存模式，单一入口，健康检查通过才提示成功）
.\scripts\run_cached.ps1
# 浏览器访问 http://127.0.0.1:8000/

# 启动（开发模式，Vite 5173 代理 /api 与 /data 到 8000）
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --app-dir . --host 127.0.0.1 --port 8000
$env:npm_config_cache = 'D:\document\工创赛\3D巡检\.npm-cache'
npm.cmd --prefix frontend run dev -- --host 127.0.0.1 --port 5173

# 构建前端
$env:npm_config_cache = 'D:\document\工创赛\3D巡检\.npm-cache'; npm.cmd --prefix frontend run build

# 运行全部后端测试（32 条）
.\.venv\Scripts\python.exe -m unittest discover -s backend\tests -t . -v

# 阀门区域 4 相邻站裁切 + 覆盖分析
.\.venv\Scripts\python.exe scripts\prepare_iris2_crops.py --config configs\iris2_valve_crops.json --output-dir data\raw\iris2\crops_valve
.\.venv\Scripts\python.exe scripts\analyze_valve_views.py

# 4 帧 VGGT 推理 / 位姿核对与 BA / 已知位姿 MVS / 精化 / 对照
.\.venv-vggt\Scripts\python.exe scripts\reconstruct_vggt.py --images data\raw\iris2\crops_valve --output data\scenes\_valve_vggt_raw --device cpu --max-frames 4 --max-points 150000 --title "valve 4view raw"
.\.venv\Scripts\python.exe scripts\optimize_vggt_pose.py --scene-dir data\scenes\_valve_vggt_raw --crops-dir data\raw\iris2\crops_valve --report-dir data\scenes\iris2-zoneA-valve\experiments --write-cloud
.\.venv\Scripts\python.exe scripts\mvs_known_pose_refined.py
.\.venv\Scripts\python.exe scripts\refine_vggt_cloud.py --output-scene data\scenes\iris2-zoneA-valve --align-frames all --relative-tolerance 0.05 --voxel-m 0.005 --max-voxel-spread-mm 40
.\.venv\Scripts\python.exe scripts\verify_lidar_projection.py --crop-dir data\raw\iris2\crops_valve --output-dir data\scenes\iris2-zoneA-valve\verification
.\.venv\Scripts\python.exe scripts\prepare_metric_scene.py --scene-dir data\scenes\iris2-zoneA-valve --crops-dir data\raw\iris2\crops_valve
.\.venv\Scripts\python.exe scripts\finalize_valve_scene.py
.\.venv\Scripts\python.exe scripts\compare_reconstructions.py
```

## 本次交付：双视角同部位三维定位验证（真实设备部位）

### 1. 统一米制坐标系与点击前核验

- **统一坐标系**：IRIS 米制世界坐标（右手系，X/Y 水平，Z 向上，单位 m）。全景与透视内参/旋转推导见 `scripts/iris2_geometry.py`：
  - ZF 全景朝向：`phi = theta_eff + 180°`，其中 `theta_eff = rotation_angle_deg * sign(axis_z)`；
  - 在 `phi` 处：右向 `(sin φ, -cos φ, 0)`、上向 `(0,0,1)`、前向 `(cos φ, sin φ, 0)`；
  - 透视裁切方向：`forward_local=(sin yaw cos pitch, sin pitch, cos yaw cos pitch)`、`right_local=(cos yaw, 0, -sin yaw)`、`up=forward×right`；
  - OpenCV 透视相机（x 右、y 下、z 前）：`fx = fy = (W/2)/tan(HFOV/2)`、`cx=W/2`、`cy=H/2`（本项目 1024×768、HFOV=75°、`fx=fy=667.251391`）。
- **点击定位前的 LiDAR 投影叠加核验图**（已生成并目视通过）：
  - `data/scenes/iris2-zoneA-metric/verification/overlay_00_PANO_CHOP_1018.jpg`（覆盖率 0.498）
  - `data/scenes/iris2-zoneA-metric/verification/overlay_01_PANO_CHOP_1019.jpg`（覆盖率 0.447）
  - 对照帧 `overlay_02_PANO_CHOP_1027.jpg`（覆盖率 0.329）
  - 每张图三段：原裁切图 | LiDAR RGB 投影 | 50% 混合 + 深度不连续边缘（黄色）；生成脚本 `scripts/verify_lidar_projection.py`，清单 `verification/projection_overlay_manifest.json` 含每帧 `metric_camera`。
- **真实场景资产**：`data/scenes/iris2-zoneA-metric/`
  - 关键帧：`PANO_CHOP_1018`（帧 0）、`PANO_CHOP_1019`（帧 1）、`PANO_CHOP_1027`（帧 2），来自 `configs/iris2_zoneA_crops.json` 重新裁切的全景透视图像；
  - `scene.json` 的每帧相机已写入 `metric_camera`（位姿、旋转、内参、全景/裁切元数据）；
  - `localization_lidar.npy`：从完整 Zone A LiDAR（`data/raw/iris2/zoneA_lidar_density_10pct_full.ply`，20,018,306 点，540.5 MB）按固定种子 20260429 均匀抽样 5,000,000 点的米制定位缓存（float32，米）；
  - `lidar_reference.ply`：1,200,000 点，转换到 Three.js 展示坐标 `(x-ox, z-oz, -(y-oy))`（米），与双视角候选点同坐标；
  - 同一批新关键帧也完成了真实 VGGT-1B 推理（150,000 点 `cloud.ply`、`camera_depth_cache.npz`），仅作未校准对照。

### 2. 双视角独立投影与一致性融合

- 后端核心：`backend/app/metric_localization.py`
  - `localize_pixel()`：从点击像素发米制射线 → 在射线附近取 LiDAR 点 → 按深度聚类取**最近可见深度层** → 局部邻域 MAD 鲁棒平面拟合 → 视线朝向修正 → 射线与局部平面求交 → 检查平面残差/入射余弦/深度层一致/前景遮挡/质量分；失败时返回具体原因，不伪造命中；
  - `evaluate_two_view()`：**分别独立**执行两次 `localize_pixel()`，得到 `point_a`、`point_b`；计算 `gap_mm`、法向夹角、双向重投影误差、点到对方局部平面距离；全部通过后质量加权融合并正交投影回联合局部平面（回贴表面距离上限 20 mm、重投影上限 10 px）；
  - `verify_third_view()`：对未参与融合的第三视角做投影与遮挡复核；
  - `THRESHOLD_RATIONALE`：逐项说明阈值依据。
- 后端 API：`POST /api/inspections/two-view`（`backend/app/main.py`）
  - 请求：`frame_a/frame_b`、两视角点击 `pixel_a_x/y`、`pixel_b_x/y`、设备信息、可选阈值覆盖与第三视角参考点击；
  - 返回并持久化为现有 SQLite 巡检记录：状态 `双视角一致` / `双视角不一致` / `待定位`，融合点写入 `x/y/z`；`details` 保存 `two_view`（含融合前 `hit_a/hit_b` 独立落点、`gap_mm`、重投影误差、质量、法向、失败原因）、`frames`（两图/像素/相机）、`vggt_baseline`（VGGT 未校准对照并标注几何来源）、`third_view_checks`、阈值与依据、`geometry_source`；
  - 自动生成证据图 `data/evidence/two_view_*.jpg`：左右两幅关键帧 + 红色 A 点击、青色 B 点击、A/B 候选点互重投影与黄色融合点投影。
- 前端（`frontend/src/App.tsx`、`frontend/src/styles.css`）：
  - 右侧新增“双视角同部位定位验证”面板：选择视角 A/B、分别点击两图生成十字标记、一键载入已验证同部位样本；
  - 结果显示融合前两个独立落点坐标、间距、法向夹角、双向重投影误差、融合点与失败原因；
  - 三维视图自动切到米制 LiDAR 图层，用红/青两色显示两个候选点、黄色显示融合标记，并用连线与图例标注间距；
  - 巡检记录列表可回看证据图与全部中间量。

### 3. 真实设备部位完整演示与验收结果

- **主演示样本（真实同部位）**：`PANO_CHOP_1018` 点击 `(455, 359)` ↔ `PANO_CHOP_1019` 点击 `(250, 330)`，同一红色立柱/阀门组件。
  - 融合前独立落点 A：`22.6703, 9.8665, 151.8021 m`；独立落点 B：`22.6695, 9.8683, 151.8018 m`；
  - 落点差 `1.96 mm`，法向夹角 `0.11°`，双向重投影误差 `0.79 / 0.33 px`；
  - 通过一致性检查后融合点 `22.6699, 9.8674, 151.8019 m`（回贴局部表面）；
  - 第三视角 `PANO_CHOP_1027` 中融合点被前景遮挡（`visible=false`，给出遮挡深度原因），因此未参与融合。
  - 启动后在双视角面板点击“载入同部位样本”即可复现，页面会先展示 A/B 两个独立落点，再展示融合标记。
- **样本验收报告**：`reports/two_view_acceptance.md`（完整 JSON：`data/scenes/iris2-zoneA-metric/verification/two_view_sample_report.json`）；每个样本的融合前独立落点/重投影对照图：`data/scenes/iris2-zoneA-metric/verification/sample_<id>.jpg`。
  - 样本总数 13：同部位 6 例（1018↔1019），错配 4 例（红色立柱 vs 黑色法兰盖、前后景/深度层不一致等），单视角未命中 3 例（局部平面残差过大、射线附近点云过疏、前景遮挡保护）。
  - 同部位样本融合成功 6/6（100%），融合前独立落点差中位数 **约 2.7 mm**（约 1.7–5.0 mm）；
  - 错配样本拒绝 4/4（100%，落点差 1047–2387 mm，远超 40 mm 阈值）；
  - 单视角未命中样本均返回 `待定位` 并给出具体原因，保留两图、点击像素与已命中一侧的候选点；
  - 第三视角复核按未参与融合的帧检查可见性/遮挡并记录。
- **阈值依据**：`max_gap_mm=40`（同部位中位约 2.7 mm、错配最小约 1047 mm，取 40 mm 保留点击/采样容差并拒绝错配）；`max_cross_reproj_px=12`（1024×768、HFOV=75° 约 0.075°/px，12 px≈0.9°）；`max_normal_angle_deg=30`；`max_point_to_other_plane_mm=25`；`max_plane_rms_mm=20`；`max_fused_reproj_px=10`；`max_fused_snap_mm=20`。详见 `metric_localization.THRESHOLD_RATIONALE` 与验收报告。

### 4. 双视角验证复现命令

```powershell
# 1) 重新裁切 Zone A 关键帧（1019/1027/1018）
.\.venv\Scripts\python.exe scripts\prepare_iris2_crops.py
# 2) 生成点击前 LiDAR 投影叠加核验图（默认读取完整 LiDAR：zoneA_lidar_density_10pct_full.ply）
.\.venv\Scripts\python.exe scripts\verify_lidar_projection.py
# 3) 用新关键帧运行 VGGT（可选，用于 VGGT 未校准对照）
.\.venv-vggt\Scripts\python.exe scripts\reconstruct_vggt.py --images data\raw\iris2\crops --output data\scenes\iris2-zoneA-metric --device cpu --max-frames 3 --max-points 150000 --title "IRIS-v2 Zone A 双视角米制巡检场景"
# 4) 注入米制相机、构建定位 LiDAR 缓存与米制显示点云
.\.venv\Scripts\python.exe scripts\prepare_metric_scene.py --scene-dir data\scenes\iris2-zoneA-metric
# 5) 运行真实样本验收并生成报告/对照图
.\.venv\Scripts\python.exe scripts\evaluate_two_view_samples.py
# 6) 启动服务（与下文一致）
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --app-dir . --host 127.0.0.1 --port 8000
```

> 说明：旧的 `data/scenes/iris2-zoneA-vggt`（PANO_CHOP_0007/0008/0009）保留为早期 VGGT 场景；当前后端按 `scene.json` 修改时间自动选择最新的 `iris2-zoneA-metric` 场景。原 `data/raw/iris2/zoneA_lidar_density_10pct.ply` 曾被后台进程占用，本次已使用完整校验文件 `zoneA_lidar_density_10pct_full.ply`（540,494,562 bytes）。

## 当前已完成的真实数据闭环

1. **真实 IRIS-v2 影像接入**
   - 数据来源：IRIS-v2（Industrial Room In Saclay，版本 2.0，[Zenodo 记录](https://zenodo.org/records/18671364)，License `CC-BY-NC-ND-4.0`）。
   - 选择 Zone A 内 3 个低层扫描站：`PANO_CHOP_0007` / `PANO_CHOP_0008` / `PANO_CHOP_0009`，三站均位于 Zone A LiDAR 包围盒内。
   - 从 10000×5000 等距柱状全景裁出面向同一设备区（大型储罐/管路）的 1024×768 透视图；保留原始全景文件名、站点编号、yaw/pitch/HFOV 与全景像素边界。
2. **修复并实际运行官方 VGGT-1B 推理**
   - 修复 `scripts/reconstruct_vggt.py` 的深度反投影维度：
     - 传给官方 `unproject_depth_map_to_point_map()` 的深度形状为 **`(3, 518, 518, 1)`**（保留尾部单通道维度）；
     - 另存后端取样用的二维深度缓存 **`depth` 形状 `(3, 518, 518)`**。
   - 使用本地官方源码 `third_party/vggt-main` 与官方权重 `models/vggt-1b/model.pt`（5,026,874,952 bytes）完成一次真实推理。
   - 实测推理环境：Windows + Python 3.14 + `torch 2.15.0+cpu`；3 帧推理耗时 **23.32 秒**，导出 150,000 点彩色 PLY、3 帧相机内外参、深度/置信度缓存和像素变换清单。
   - **CUDA 阻塞记录**：已成功安装 `torch 2.14.1+cu130` / `torchvision 0.29.1+cu130`，但本机 Windows Smart App Control 阻止加载未签名的 `torch\lib\c10.dll`，报 `OSError: [WinError 4551] 应用程序控制策略已阻止此文件`（事件日志 `Microsoft-Windows-CodeIntegrity/Operational`，Smart App Control 拦截）。脚本因此在 CPU 回退下完成真实推理，没有伪报 GPU 结果。
3. **真实场景接入现有页面**
   - 页面加载真实 VGGT 彩色点云 `cloud.ply`。
   - 右侧“关键帧点击巡检”列出 VGGT 建图关键帧；选中后可看到原始裁切图与站点/裁切方向。
   - 选择设备类型（阀门 / 泵/机组 / 仪表 / 储罐/设备）后在照片中点击：
     - 先按 `pixel_transforms.json` 把原图像素映射到深度图 `(x*scale_x+pad_left, y*scale_y+pad_top)`，再检查边界、深度值、置信度；
     - 有效时通过该帧内参 `K` 和 `camera-from-world` 外参反投影到 VGGT 场景坐标，写入 SQLite 并在三维视图绘制标记、聚焦；
     - 无有效深度（如低置信度、越界）时保留原图、点击位置和 `待定位` 状态，不绘制三维异常标记。
   - 点击左侧记录可回到对应关键帧原图和点击标记，并重新聚焦三维点。
4. **Zone A LiDAR 几何参考**
   - 使用 IRIS-v1 `point_cloud_stations_merged_zoneA_density_10%.ply`（20,018,306 点，540.5 MB，原始毫米坐标）。
   - 页面生成 400,000 点轻量参考 `lidar_reference.ply`，保留原始 IRIS 坐标与 RGB。
   - 界面提供“VGGT 重建 / LiDAR 参考”图层切换，分别明确标识；在尺度校准和坐标对齐完成前保留各自场景坐标，**不报告厘米误差**，仅作几何对照。
5. **模拟台架保留用于联调**
   - 原程序化泵阀工位、模拟仪表/热像/双光演示仍可通过“模拟联调（非真实数据）”运行；界面与 README 均标明来源，不混入真实数据结论。

## 真实样例资产路径

> 以下真实数据资产均位于本地并已在 `.gitignore` 中排除（IRIS 数据 `CC-BY-NC-ND-4.0`，不随仓库分发）。

- 原始全景（按 ZIP 条目范围提取）：
  - `data/raw/iris2/images_ZF/PANO_CHOP_0007.jpg`
  - `data/raw/iris2/images_ZF/PANO_CHOP_0008.jpg`
  - `data/raw/iris2/images_ZF/PANO_CHOP_0009.jpg`
- 原始元数据与站点解析：
  - `data/raw/iris2/images_ZF_camera_info/`
  - `data/raw/iris2/point_cloud_stations_info/`
  - `data/raw/iris2/parsed_stations.json`
- 透视裁切图与清单：
  - `data/raw/iris2/crops/pano_chop_0007_yawp0045.0_pitchm6.0_hfov95.jpg`
  - `data/raw/iris2/crops/pano_chop_0008_yawp0050.0_pitchm6.0_hfov95.jpg`
  - `data/raw/iris2/crops/pano_chop_0009_yawp0018.0_pitchm6.0_hfov95.jpg`
  - `data/raw/iris2/crops/crop_manifest.json`
- 真实 VGGT 场景缓存：
  - `data/scenes/iris2-zoneA-vggt/scene.json`
  - `data/scenes/iris2-zoneA-vggt/cloud.ply`（150,000 点，真实 VGGT 输出）
  - `data/scenes/iris2-zoneA-vggt/camera_depth_cache.npz`
  - `data/scenes/iris2-zoneA-vggt/pixel_transforms.json`
  - `data/scenes/iris2-zoneA-vggt/keyframes/frame_000.jpg` ~ `frame_002.jpg`
- LiDAR 参考：
  - 原始：`data/raw/iris2/zoneA_lidar_density_10pct.ply`
  - 网页参考：`data/scenes/iris2-zoneA-vggt/lidar_reference.ply`（400,000 点，未对齐/未缩放）

## 复现命令（Windows PowerShell，项目根目录）

### 1. 准备 VGGT 环境与官方源码/权重

```powershell
# 官方源码（已解压到 third_party/vggt-main）与权重（已下载到 models/vggt-1b/model.pt）
& 'D:\app\miniconda\python.exe' -m venv .venv-vggt
.\.venv-vggt\Scripts\python.exe -m pip install --upgrade pip
.\.venv-vggt\Scripts\python.exe -m pip install -r backend\requirements-vggt.txt
```

> 若目标机器可用、且允许运行 PyTorch CUDA 轮子，可将 torch/torchvision 替换为对应 CUDA 版本，并使用 `--device cuda`。本机实测 `--device cpu` 可在 23 秒内完成 3 帧推理。

### 2. 提取全景、裁切透视关键帧

```powershell
# 仅按 ZIP 条目范围下载 3 站全景（无需下载 809 MiB 全量 ZIP）
.\.venv\Scripts\python.exe scripts\iris2_zip_extract.py --stations 0007 0008 0009 --workers 3
# 等距柱状全景 → 透视关键帧（yaw/pitch/HFOV 见 configs/iris2_zoneA_crops.json）
.\.venv\Scripts\python.exe scripts\prepare_iris2_crops.py
```

### 3. 运行官方 VGGT-1B 真实推理

```powershell
.\.venv-vggt\Scripts\python.exe scripts\reconstruct_vggt.py `
  --images data\raw\iris2\crops `
  --output data\scenes\iris2-zoneA-vggt `
  --device cpu --max-frames 3 --max-points 150000 `
  --title "IRIS-v2 Zone A 真实三维巡检场景" `
  --source-label "IRIS-v2 + VGGT-1B 官方推理"
```

### 4. 生成网页关键帧与 LiDAR 参考资产

```powershell
.\.venv\Scripts\python.exe scripts\finalize_scene_assets.py `
  --scene-dir data\scenes\iris2-zoneA-vggt
```

### 5. 启动服务

```powershell
# 后端
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --app-dir . --host 127.0.0.1 --port 8000
# 前端（开发）
$env:npm_config_cache = 'D:\document\工创赛\3D巡检\.npm-cache'
npm.cmd --prefix frontend run dev -- --host 127.0.0.1
# 或缓存模式（先构建一次）
npm.cmd --prefix frontend run build
.\scripts\run_cached.ps1
```

开发模式浏览器访问 http://127.0.0.1:5173 ；缓存模式访问 http://127.0.0.1:8000/ 。

## 已实测验收结果

- 后端测试：`32` 条全部通过（含本轮新增的幂等、SPA 回退、API 404、layer/scene_id 测试；最新一次 `Ran 32 tests ... OK`）。
- 前端生产构建：`tsc -b && vite build` 通过。
- 浏览器端到端：
  - 页面成功加载真实 VGGT 点云（150,000 pts）与 3 个关键帧（PANO_CHOP_0007/0008/0009）。
  - 点击关键帧 1 储罐区域：状态 `已定位`，三维坐标示例 `0.013, -0.026, 0.359`（VGGT 未校准场景坐标），点击像素 `(531, 345)` → 深度图像素 `(269, 239)`，深度 `0.358`，置信度 `1.0479`；三维视图出现红色巡检标记并聚焦。
  - 将置信度阈值调至 `1.10` 后点击低置信度区域：状态 `待定位：深度置信度不足`，原图与点击位置保留，界面显示“无三维标记”，三维场景不绘制异常点。
  - 从记录列表重新选择已定位记录：自动切回“VGGT 重建”图层、对应关键帧原图和点击标记，并聚焦三维点。
  - 切换“LiDAR 参考”：成功加载并显示 400,000 点 Zone A LiDAR 参考点云；页面明确提示“未与 VGGT 对齐/未尺度校准，仅作几何对照，不报告厘米误差”。
- 模拟联调入口仍可用，并明确标注“模拟联调 / 非真实数据”。

## 当前限制与下一阶段

- **VGGT 自身尺度仍未校准**：VGGT 点云与深度反投影仅作未校准对照；双视角同部位定位使用 IRIS-v2 米制 LiDAR + 全景相机位姿推导的 `metric_camera`，不依赖 VGGT 深度，因此在 LiDAR 覆盖区域内可报告毫米级落点差（本次中位约 2.7 mm）。
- **LiDAR 遮挡与覆盖边界**：第三视角中部分融合点被前景遮挡，页面会如实显示遮挡原因；LiDAR 点云未覆盖或曲面/边缘处会返回 `待定位`，不会伪造三维点。
- **首轮裁切为小批量密集设备视角**：当前 3 个 Zone A 站（1018/1019/1027）面向同一设备区，后续可增加更多重叠视角和更广上下文，并用现场已知尺寸进一步验证绝对定位误差。
- **红外与可见光双光巡检为下一阶段**：当前热像/仪表检测仍使用模拟样例联调；有合适真实样本和双光标定数据后再接入。
- **CUDA 说明**：本机 GPU 为 RTX 5060 Laptop 8GB，驱动支持 CUDA，但 Windows Smart App Control 阻止未签名 PyTorch CUDA DLL；如需 GPU 推理，需要调整系统应用控制策略或改用允许的运行环境，并重新实测。

## 两期点云变化检测

输入同一区域的两份 PLY，先配准到同一米制坐标系。ROI 取两次扫描共同可见的范围。示例参数中的数据路径和 ROI 需替换为实际值。

```powershell
.\.venv\Scripts\python.exe scripts\compare_scene_changes.py --before data/raw/before.ply --after data/raw/after.ply --roi -1 0 -1 1 2 1 --voxel-mm 20 --tolerance-mm 60 --out data/changes/latest
```

打开输出的 `index.html` 旋转查看，橙红色为新增候选，青色为消失候选。`changes.ply` 使用原米制坐标，`change_report.json` 保存候选区域中心、包围盒和参数。移动部件可能在旧位置和新位置各产生一个候选区域。候选区域需结合两次扫描的遮挡情况复核，容差应根据静态区域的配准残差和点间距设定。
