# 真实数据 3D 运动异常标注演示（齿轮转动 / 物体移动）

> **数据与能力声明**
> - **视频素材为真实公开拍摄素材（非程序化合成）**：4 个用例全部使用 Mixkit 免费素材（Mixkit Stock Video Free License），来源页面、作者、许可、URL 与 SHA-256 均写入 `data/motion/source/sources.json`、每个用例 `case.json` 的 `source` 字段以及页面左侧「真实素材来源与许可」卡片。
> - **三维几何由官方 VGGT-1B 在真实关键帧上推理得到**（本地权重 `models/vggt-1b/model.pt`，CPU 推理约 50–60 s/用例，每例 3 关键帧、152,292 点彩色点云）。**VGGT 输出为相对尺度（未做外部标定），不是米制精度**；界面与报告均标注「相对尺度（VGGT 未标定）」。
> - **转速、转角、像素运动与事件时间均为视频时间轴上的真实测量**（光流场稳健拟合 / RANSAC 相机运动补偿后的残差光流 + 连通域，再做 VGGT 深度反投影）。素材若为慢动作或高速拍摄，角速度只代表视频时间轴，**不是设备铭牌额定转速**。
> - **异常规则为演示性工业巡检判定逻辑**（转速偏差/停转/反转；移动目标进入监测区），尚未在真实工厂开展检出率、误报率或定位精度验收，不将本报告作为现场指标。

## 1. 本轮目标

在已有 IRIS 单期巡检、双视角定位、双期变化巡检、固定工位占用巡检试点与合成齿轮台架视频的基础上，补齐「**真实数据 → 3D 重建 → 运动异常标注**」的可视化演示：

1. **齿轮转动 3D 标注**：真实齿轮视频 → VGGT 重建场景点云 → 拟合 3D 齿轮平面/圆心/圆环 → 光流实测角速度/累计转角/方向 → 3D 旋转相位标记随时间转动、扫过角度弧线；参数（目标转速、偏差阈值、停转阈值、持续时间）可实时重算并给出异常段。
2. **物体移动 3D 标注**：真实设备/传送带/操作面板视频 → VGGT 重建场景点云与监测区 3D 包围盒 → 相机全局运动补偿后的移动目标检测 → 目标 2D 框/质心经 VGGT 深度反投影为 3D 点簇、3D 质心与 3D 轨迹 → 区内/区外与事件区间判定；参数（仅区内判定、最小面积、最短持续时间、间隙合并容差、事件标签）可实时重算。

## 2. 真实素材来源与许可

| 用例 ID | 类型 | 真实视频素材 | 提供方 / 许可 | 时长 / 分辨率 / 帧率 | 来源页面 |
| --- | --- | --- | --- | --- | --- |
| `gear-clock-30674` | 齿轮转动 | Old Clock Gears Rotating（#30674） | Mixkit / Mixkit Stock Video Free License | 20.85 s / 640×360 / 23.98 fps | https://mixkit.co/free-stock-video/old-clock-gears-rotating-30674/ |
| `object-lathe-2244` | 物体移动（手部进入操作区） | Worker operating an industrial lathe（#2244） | Mixkit / Mixkit Stock Video Free License | 10.01 s / 640×360 / 23.98 fps | https://mixkit.co/free-stock-video/worker-operating-an-industrial-lathe-2244/ |
| `object-conveyor-20770` | 物体移动（包裹经过监测区） | Parcels on a Conveyor Belt（#20770） | Mixkit / Mixkit Stock Video Free License | 8.04 s / 640×360 / 50 fps | https://mixkit.co/free-stock-video/parcels-on-a-conveyor-belt-20770/ |
| `object-placer-46965` | 物体移动（作业头运动） | Machine Placing Components on a Circuit Board（#46965） | Mixkit / Mixkit Stock Video Free License | 22.36 s / 640×360 / 25 fps | https://mixkit.co/free-stock-video/machine-placing-components-on-a-circuit-board-46965/ |

许可条款：https://mixkit.co/license/#videoFree 。`data/motion/source/sources.json` 记录每个素材的 URL、原始页面、作者、许可、SHA-256 与字节数；各用例 `case.json` 的 `source` 字段同步记录 `is_real_footage: true`、`synthetic: false`、`attribution`。

> 素材不随 Git 仓库分发（`3D巡检/data/` 已被 `.gitignore` 忽略）；运行 `scripts/fetch_motion_demo_data.py` 可重新下载并核验 SHA-256。

## 3. 真实数据流水线

```
真实公开视频
  ├─ scripts/fetch_motion_demo_data.py      → data/motion/source/*.mp4 + sources.json（URL/许可/SHA-256）
  └─ scripts/prepare_motion_demo_data.py    → data/motion/cases/<id>/
        ├─ 关键帧抽取（每例 3 帧，写入 frames/frame_XX.jpg）
        ├─ scripts/motion_vggt_worker.py（.venv-vggt + 官方 VGGT-1B，CPU）
        │     → cloud.ply（默认关键帧 0 反投影彩色点云，152,292 点）
        │     → cloud_kf00/01/02.ply（每个关键帧各自反投影一份，同一 VGGT 世界坐标）
        │     → vggt_cache.npz / vggt_frames.json（深度、置信度、内参、外参、transforms、input_signature）
        ├─ 齿轮：analyze_gear（ROI 内 Farneback 光流 → 加权稳健拟合 v = ω×(p−c)+t，IRLS 抗外点）
        │        + fit_gear_3d（ROI 圆环采样深度反投影 → PCA 平面拟合 → 圆心/法向/u-v 轴/圆环半径/平面 RMS）
        ├─ 物体：analyze_objects（光流 → 网格点 RANSAC 拟合相机相似变换扣除全局抖动 → 残差光流阈值
        │        → 形态学开闭 + 连通域（面积/整帧块过滤）→ 最近质心跟踪 → 逐像素 VGGT 深度反投影 3D 点簇
        │        → 3D 质心/3D 包围盒/3D 轨迹；fit_zone_3d 由监测区像素反投影得 3D 包围盒）
        ├─ 证据图（原视频帧 + ROI/圆环/角度弧线/方向，或监测区框 + 目标框/编号/区内区外标注）
        └─ case.json（全部采样、逐帧 3D 数据、默认参数、来源与声明）
  → data/motion/registry.json（4 个用例索引）
  → backend/app/motion_demo.py + main.py（/api/motion/cases*，静态资源 /data/motion/**）
  → frontend/src/motion.tsx（顶部导航「真实运动 3D 标注」）
```

### 关键实现要点

- **真实推理**：`scripts/motion_vggt_worker.py` 加载官方 `third_party/vggt-main` 与 `models/vggt-1b/model.pt`，输入 518×518 补边，输出每关键帧深度/置信度/相机外参（camera-from-world, OpenCV）与内参；**每个关键帧各自反投影为彩色点云 `cloud_kfNN.ply`**（同一 VGGT 世界坐标），默认 `cloud.ply` 取关键帧 0；运动目标会破坏静态场景假设，故不做多帧融合点云，逐帧深度仍用于运动目标 3D 反投影。
- **输入 → 输出联动（缓存失效）**：VGGT 结果缓存不再只看文件是否存在，而是比较 **输入签名**（`PIPELINE_VERSION` + 视频内容 SHA-256 + 关键帧帧号/时间 + 关键帧图像 SHA-256 + worker 参数）并校验每关键帧点云是否齐全；修改输入（换视频、改关键帧时间/个数）会自动重跑 VGGT，重新生成 `cloud.ply` 与 `cloud_kfNN.ply`，签名写入 `vggt_frames.json` 与 `case.json`（`reconstruction.input_signature`），界面左栏也展示该签名；只有输入未变时才复用缓存。此前“改输入但点云不变”的问题由此修复。
- **相机运动补偿**：真实手持/云台素材存在整体画面位移（如包裹传送带用例峰值整体位移 2.23 px/0.12 s）。物体检测先在全帧网格光流上 RANSAC 拟合相似变换，仅当内点比例 ≥ 0.35 时扣除全局运动，再对残差光流做阈值分割（`camera_motion_px` 写入每个采样，UI 实时显示）。
- **3D 标注几何**：
  - 齿轮：3D 圆心、法向、平面内 u/v 轴（由相机右/下方向投影到平面得到）、圆环半径、平面拟合 RMS、内点/采样点；前端用这些真实拟合结果绘制 3D 平面框、圆环、法向与随时间插值的旋转相位标记 + 扫过角度弧线。
  - 物体：监测区 3D 包围盒（VGGT 点云在图像矩形内反投影的 5%–95% 分位），每个移动目标保留最多 36 个 3D 采样点、3D 质心、3D 包围盒，并绘制事件 3D 轨迹。
- **判定逻辑**（`backend/app/motion_demo.py`，前端参数改动后 180 ms 去抖调用 `POST /api/motion/cases/{id}/evaluate` 实时重算）：
  - 齿轮：逐采样状态 ∈ {正常, 转速偏低/偏高, 停止（可见静止）, 反转, 无法测量}；光流质量 < 0.35 判「无法测量」而非停转；持续超过 `deviation_duration_s` / `stop_duration_s` 才生成事件；整体状态区分「检出运动异常 / 部分时段无法测量 / 正常」。
  - 物体：按质心是否落在监测区（可关闭）、最小面积、最短持续时间与间隙合并容差（默认 0.6 s）把同一轨迹的连续采样聚成事件，输出起止时间、峰值定位时间、最大面积、VGGT 相对尺度 3D 位移、3D 路径与逐帧 3D 质心。

## 4. 用例实测结果（真实视频）

### 4.1 齿轮转动 · `gear-clock-30674`（Old Clock Gears Rotating）

- 视频：真实旧时钟黄铜齿轮特写，20.85 s / 640×360 / 23.98 fps，83 个采样（0.25 s 步长），ROI 为圆心像素 `[360,180]`、半径 172 px。
- 真实测量：转速中位 **−0.452 rpm**（P10 −0.456 / P90 −0.447），方向 **逆时针（画面）**，片段累计转角 **−56.1°**，光流质量中位 0.833，有效率 100%；自动基线（前 2 s）−0.443 rpm。
- VGGT 3D 拟合：齿轮平面拟合 RMS **0.006**（相对尺度），内点 566/616；圆心 `[-0.0002, 0.1033, 0.9831]`、法向 `[0.079, -0.174, -0.982]`、圆环半径 **0.1341**（相对单位，非米制）。
- 默认规则（目标 −0.45 rpm，偏差 25%，停转 ≤0.05 rpm，偏差持续 1.0 s，停转持续 1.5 s）：0 段异常，`正常 —— 全程在阈值范围内稳定转动`。
- 参数化演示（点击「用实测中位转速作目标」/修改目标转速）：目标设为 **+1.2 rpm** 时，逐采样判定为「反转」，生成 1 段异常事件（0.13→20.65 s，持续 20.52 s，中位 −0.452 rpm）并高亮时间轴与 3D 状态；恢复默认后回到正常。

### 4.2 物体移动 · `object-lathe-2244`（Worker operating an industrial lathe）

- 视频：真实车床操作面板，工人手部在按钮/旋钮区操作，10.01 s / 640×360 / 23.98 fps，47 个采样；监测区「车床操作面板区」像素矩形 `[40,10,620,240]`，3D 包围盒由 VGGT 点云反投影得到。
- 真实测量：峰值残差运动 **29.44 px/0.12 s**（峰值相机整体位移 0.52 px），跟踪轨迹 15 条；默认参数（仅区内、最小面积 500 px²、最短 0.4 s、间隙合并 1.0 s）判出 **14 段**「手部/移动目标进入车床操作面板区」事件，最长 4.80 s（区内目标帧 45/47），事件带 3D 轨迹（如 T2 段 VGGT 相对尺度位移 0.53）。
- 交互：点击事件跳转视频到峰值时间（如 1.88 s）并同步 3D 点簇；取消「仅在监测区内判定」后事件 14→18 段；最小面积调至 5000 px² 后事件 14→6 段；恢复默认参数后回到 14 段。

### 4.3 物体移动 · `object-conveyor-20770`（Parcels on a Conveyor Belt）

- 视频：真实仓库传送带包裹，8.04 s / 640×360 / 50 fps，40 个采样；监测区「传送带监测区」`[140,80,460,350]`。
- 真实测量：相机整体位移峰值 2.23 px（手持跟随），补偿后残差运动峰值 **23.28 px**，默认参数判出 **4 段**「移动目标经过传送带监测区」事件，峰值残差 23.3 px。

### 4.4 物体移动 · `object-placer-46965`（Machine Placing Components on a Circuit Board）

- 视频：真实贴装设备作业头在电路板上方移动，22.36 s / 640×360 / 25 fps，111 个采样；监测区「作业头监测区」`[150,20,520,300]`。
- 真实测量：残差运动峰值 **31.32 px**，默认参数判出 **14 段**「移动目标进入作业头监测区」事件（作业头间歇下降/移动段）。

> 说明：物体移动用例的监测区为人工按画面含义指定的图像矩形（非自动分割）；事件段数受「跟踪 ID 按最近质心距离/时间重连」与阈值参数影响，属于演示性规则输出，不代表现场统计口径。

## 5. 前端演示入口与交互

- 顶部导航新增 **「真实运动 3D 标注」**（`frontend/src/motion.tsx`，独立工作区 `MotionWorkspace`；也可用 `?mode=motion` 直接进入）。
- 三栏布局：
  - 左栏：4 个真实运动用例卡片（类型徽标、素材标题、摘要指标）、「真实素材来源与许可」卡片（素材标题、提供方/作者、许可、数据属性、分辨率/帧率、原始页面/许可链接、署名与说明）、「三维重建（VGGT-1B）」卡片（引擎/模型/设备/耗时/关键帧/点云数/尺度状态/坐标系/点云来源帧/齿轮平面 RMS 与圆环半径 或 监测区 3D 包围盒）、「声明与边界」清单；
  - 中间栏：Three.js 三维场景（`PLYLoader` 加载重建点云；齿轮绘制 3D 平面框/圆环/u-v 轴/法向/旋转相位标记/扫过角度弧线；物体绘制监测区 3D 包围盒/逐采样 3D 目标点簇/3D 质心球与环/事件 3D 轨迹）+ 顶部浮层切换（VGGT 点云 / 3D 标注 / 重置视角 / **点云来源：随视频、KF1、KF2、KF3**）+ 实时读数（t、实测转速与累计角/残差运动与相机位移补偿与区内目标数、当前状态、**当前点云 KF 来源与点数**）+ 真实视频播放区（播放/暂停、时间轴、异常时段色带、VGGT 关键帧标记可点击跳转、标注证据缩略图可点击放大）；**默认「随视频」：视频时间落在哪个关键帧区间就加载该关键帧的 VGGT 点云，拖时间轴/播放/点击 KF 标记都会切换输出点云；也可手动选择 KF1/KF2/KF3；切关键帧不重置相机视角**；
  - 右栏：运动异常判定（整体状态、实测指标）、判定参数（齿轮：目标转速、偏差阈值、停转阈值、偏差持续、停转持续、用实测中位转速作目标、恢复默认；物体：仅区内判定、最小面积、最短持续时间、间隙合并容差、事件标签、恢复默认）、判定事件列表（点击跳转峰值时间并同步 3D 标注）、证据网格（点击放大）与尺度/测量说明。
- 视频时间轴与三维动画同步：`requestAnimationFrame` 读取 `video.currentTime`，齿轮按相邻采样线性插值转角驱动相位标记与扫过弧线，物体按最近采样切换 3D 目标点簇。

## 6. 软件验收（真实素材 + 软件联调）

- **后端单元测试**：新增 `backend/tests/test_motion.py` 12 项（用例列表/注册表缺失、404 与非法 ID、齿轮停转/反转/偏低/无法测量、参数变化重算、物体间隙合并与小目标过滤、关闭区内判定、public detail 声明/每关键帧点云/输入签名、视频路径越界拒绝、注册表缺失空列表）；全套 `python -m unittest discover -s backend\tests -t .` **95 项通过**。
- **浏览器端到端验收**：`scripts/verify_motion_demo.py`（无头 Chrome + CDP，1720×1040，`data/verification/motion/acceptance_result.json`，`status=passed`，2026-12-15 23:10:31~23:10:50，控制台错误 0 / JS 异常 0 / 失败响应 0）：
  - 顶部导航进入「真实运动 3D 标注」（`active_nav=真实运动 3D 标注`），4 个真实用例加载，WebGL 画布（`canvas.webgl=true`）与重建点云/3D 标注可见；
  - API 与静态资源：`/api/motion/cases` 4 例均为 `is_real_footage=true, synthetic=false`、带许可、带 3D；4 例的 `video.mp4`、`cloud.ply`、`cloud_kf00/01/02.ply`、`case.json`、证据图均 200；每例记录输入签名；不存在用例 404；
  - **点云随输入关键帧联动**：齿轮默认显示 KF1 点云（`cloudKf=0`）；时间轴到 KF2 时间（10.01 s）后自动切换为 `cloud_kf01.ply`（`cloudKf=1`，`cloudMode=auto`）；手动点 KF3 切换为 `cloud_kf02.ply`（`cloudMode=manual`）；切回「随视频」+ 0.5 s 回到 KF1；
  - 齿轮默认判定 `正常`（0 事件，实测 −0.452 rpm、−56.1°、3 个关键帧标记、8 张证据图加载）；目标转速改为 1.2 后出现 1 段「反转」异常事件（0.13→20.65 s，中位 −0.452 rpm）并高亮时间轴；点击事件视频跳转到 0.125 s 且实时状态显示「反转」；恢复默认参数后回到 `正常`；播放按钮 1.4 s 后 `currentTime=1.54 s`；
  - 物体用例：车床（14 段事件）、传送带（4 段）、贴片机（14 段）均加载重建点云、监测区 3D 包围盒、目标 3D 点簇/轨迹与事件列表；车床用例点击事件（峰值 1.88 s）视频跳转到 1.877 s；证据图可放大并关闭；取消「仅在区内判定」后事件 14→18 段；最小面积调到 5000 px² 后事件 14→6 段；恢复默认参数回到 14 段；
  - 截图：`data/verification/motion/01_motion_gear_case.png`、`02a_motion_cloud_kf2.png`（视频时间到 KF2 后自动切换为 KF2 点云）、`02_motion_gear_deviation_alarm.png`、`03_motion_object_case.png`、`04_motion_evidence_modal.png`、`05_motion_object_last_case.png`。

## 7. 已知限制与待实测

1. **真实工厂未验证**：当前仅为真实公开视频素材的软件演示，未在真实工厂采集与验收；检出率、误报率、定位/角度精度、未参与开发人员操作验收均为**待实测**。
2. **VGGT 相对尺度**：点云、3D 位移、圆环半径均为未标定相对单位，不能当作米制尺寸；事件中的「3D 位移」仅用于同场景内相对比较。
3. **视频时间轴测量**：角速度与事件时刻基于素材时间轴；若素材为慢动作/高速摄影，数值不代表真实设备转速/真实时间。
4. **相机运动补偿的边界**：RANSAC 相似变换只能补偿整体平移/旋转/缩放，不能补偿明显视差或前景大面积运动；当画面大部分都在运动时残差检测会退化为整帧运动区域（已过滤 >45% 画面面积的整帧连通域）。
5. **检测与跟踪为经典光流+连通域+最近质心**：物体运动检测对慢速、低对比、遮挡与反光敏感；跟踪 ID 在目标快速移动或短暂遮挡时会断开，默认参数下事件段数偏多（齿轮用例为真实稳定转动，未触发异常；物体用例的段数/起止时间按默认阈值输出）。
6. **点云与输入的关系**：点云由输入视频的关键帧经 VGGT 推理得到，**只在关键帧处更新**（每例 3 个关键帧对应 3 份 `cloud_kfNN.ply`，默认随视频时间在关键帧间切换），不是逐帧实时重建；规则判定参数（目标转速、最小面积等）只影响判定与 3D 标注事件，不改变 VGGT 点云。修改视频/关键帧后会因输入签名变化自动重跑 VGGT（CPU 约 50–60 s/例）。
7. **尚未接入的能力**：逐帧稠密 VGGT 重建、多目标类别识别（人/手/包裹/作业头）、齿轮齿数/键相标记法转速精测、绝对尺度标定、实时视频流推理、GPU 加速（本机 PyTorch CUDA 受 Windows Smart App Control 阻止，当前为 CPU 推理）。

## 8. 复现命令与文件清单

```powershell
Set-Location 'D:\document\工创赛\3D巡检'
# 1) 下载真实公开视频素材（写入 data/motion/source/ 与 sources.json，含 SHA-256）
.\.venv\Scripts\python.exe scripts\fetch_motion_demo_data.py
# 2) 生成 4 个真实运动用例（关键帧 → VGGT-1B → 运动分析 → 3D 标注 → 证据图 → registry.json）
.\.venv\Scripts\python.exe scripts\prepare_motion_demo_data.py
# 3) 后端
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --app-dir "$PWD" --host 127.0.0.1 --port 8000
# 4) 前端构建
Set-Location frontend; npm.cmd run build; Set-Location ..
# 5) 单元测试与浏览器验收（需后端运行）
.\.venv\Scripts\python.exe -m unittest discover -s backend\tests -t .
.\.venv\Scripts\python.exe scripts\verify_motion_demo.py
```

| 文件 | 作用 |
| --- | --- |
| `scripts/fetch_motion_demo_data.py` | 下载/缓存 4 个真实公开视频素材，写入来源、许可、页面、SHA-256 |
| `scripts/motion_vggt_worker.py` | 在 `.venv-vggt` 中用官方 VGGT-1B 推理关键帧，导出 `cloud.ply` 与深度/位姿缓存 |
| `scripts/prepare_motion_demo_data.py` | 真实数据流水线：关键帧、VGGT、光流运动测量、3D 标注几何、证据图、`case.json`、`registry.json` |
| `backend/app/motion_demo.py` | 用例加载与校验、齿轮/物体判定规则实时重算（`evaluate`） |
| `backend/app/main.py` | `/api/motion/cases`、`/api/motion/cases/{id}`、`POST .../evaluate`、`.../video`；静态白名单新增 `data/motion` |
| `backend/tests/test_motion.py` | 12 项运动演示后端测试 |
| `frontend/src/motion.tsx` | 「真实运动 3D 标注」工作区：Three.js 点云与 3D 标注、视频同步、参数实时判定、事件/证据交互 |
| `frontend/src/App.tsx` | 顶部导航新增入口与 `motion` 模式（支持 `?mode=motion`） |
| `frontend/src/styles.css` | `.motion-*` 样式 |
| `scripts/verify_motion_demo.py` | 无头 Chrome 端到端验收，输出 `data/verification/motion/` 截图与 `acceptance_result.json` |

## 9. 资产路径（本地，不随 Git 提交）

- 来源视频与元数据：`data/motion/source/*.mp4`、`data/motion/source/sources.json`
- 用例资产：`data/motion/cases/<id>/{video.mp4, frames/, cloud.ply, vggt_cache.npz, vggt_frames.json, keyframes.json, evidence/*.jpg, case.json}`
- 注册表：`data/motion/registry.json`
- 验收产物：`data/verification/motion/acceptance_result.json` 与截图 `01..05_*.png`
