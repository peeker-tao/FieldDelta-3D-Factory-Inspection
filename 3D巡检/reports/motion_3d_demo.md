# 真实数据 3D 运动异常标注演示（齿轮转动 / 物体移动）

> **数据与能力声明**
> - **视频素材为真实公开拍摄素材（非程序化合成）**：5 个用例全部使用 Mixkit 免费素材（Mixkit Stock Video Free License），来源页面、作者、许可、URL 与 SHA-256 均写入 `data/motion/source/sources.json`、每个用例 `case.json` 的 `source` 字段以及页面左侧「真实素材来源与许可」卡片。
> - **三维几何由官方 VGGT-1B 在真实关键帧上推理得到**（本地权重 `models/vggt-1b/model.pt`，CPU 推理约 44–64 s/用例，每例 5 关键帧，每帧 152,292 点彩色点云；合并后的场景点云 `cloud_scene.ply` 去重采样后 7–19 万点，**已剔除运动组件区域以免重影**）。**VGGT 输出为相对尺度（未做外部标定），不是米制精度**；界面与报告均标注「相对尺度（VGGT 未标定）」。
> - **运动组件点云随时间真实发生区域级变化**：齿轮用例的 45,000 点齿轮组件点云 `cloud_gear.ply`（真彩）绕拟合齿轮轴按光流实测转角随时间转动；物体用例的 `dynamic.bin` + `dynamic_rgb.bin` 逐采样导出**移动组件整块区域**的密集真彩 3D 点云（当前帧运动掩膜全部像素按对象深度平面反投影，≤2600 点/采样），拖动时间轴/播放时当前区域整体替换、旧位置不再保留，场景点云也已剔除运动区域无残留。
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
| `object-factoryline-21797` | 物体移动（物料经过传送线） | Conveyor Inside a Factory（#21797） | Mixkit / Mixkit Stock Video Free License | 29.13 s / 640×360 / 29.97 fps | https://mixkit.co/free-stock-video/conveyor-inside-a-factory-21797/ |

许可条款：https://mixkit.co/license/#videoFree 。`data/motion/source/sources.json` 记录每个素材的 URL、原始页面、作者、许可、SHA-256 与字节数；各用例 `case.json` 的 `source` 字段同步记录 `is_real_footage: true`、`synthetic: false`、`attribution`。

> 素材不随 Git 仓库分发（`3D巡检/data/` 已被 `.gitignore` 忽略）；运行 `scripts/fetch_motion_demo_data.py` 可重新下载并核验 SHA-256。

## 3. 真实数据流水线

```
真实公开视频
  ├─ scripts/fetch_motion_demo_data.py      → data/motion/source/*.mp4 + sources.json（URL/许可/SHA-256）
  └─ scripts/prepare_motion_demo_data.py    → data/motion/cases/<id>/
        ├─ 关键帧抽取（每例 5 帧，写入 frames/frame_00..04.jpg）
        ├─ scripts/motion_vggt_worker.py（.venv-vggt + 官方 VGGT-1B，CPU）
        │     → cloud.ply（默认关键帧 0 反投影彩色点云，152,292 点）
        │     → cloud_kf00..04.ply（5 个关键帧各自反投影一份，同一 VGGT 世界坐标）
        │     → vggt_cache.npz / vggt_frames.json（深度、置信度、内参、外参、transforms、input_signature）
        ├─ 齿轮：analyze_gear（ROI 内 Farneback 光流 → 加权稳健拟合 v = ω×(p−c)+t，IRLS 抗外点）
        │        + fit_gear_3d（ROI 圆环采样深度反投影 → PCA 平面拟合 → 圆心/法向/u-v 轴/圆环半径/平面 RMS）
        │        + build_scene_cloud（5 关键帧点云在共同世界坐标下剔除齿轮圆盘区域后体素去重合并）
        │        + build_gear_component（中间关键帧深度反投影 → 按拟合齿轮平面/圆环筛选 → cloud_gear.ply ≤45,000 点）
        ├─ 物体：analyze_objects（光流 → 网格点 RANSAC 拟合相机相似变换扣除全局抖动 → 残差光流阈值
        │        → 形态学开闭 + 连通域（面积/整帧块过滤）→ 最近质心跟踪 → 逐像素 VGGT 深度反投影 3D 点簇
        │        → 3D 质心/3D 包围盒/3D 轨迹；fit_zone_3d 由监测区像素反投影得 3D 包围盒）
        │        + build_scene_cloud（5 关键帧点云剔除各关键帧附近 ±0.6 s 内运动组件 2D 框外扩 14 px 区域后合并，无旧位置残留）
        │        + dynamic.bin + dynamic_rgb.bin（逐采样导出移动组件密集区域点云：当前帧运动掩膜整块像素 × 对象深度平面反投影，float32 xyz + rgb24，≤2600 点/采样）
        ├─ 证据图（原视频帧 + ROI/圆环/角度弧线/方向，或监测区框 + 目标框/编号/区内区外标注）
        └─ case.json（全部采样、逐帧 3D 数据、默认参数、来源与声明）
  → data/motion/registry.json（5 个用例索引）
  → backend/app/motion_demo.py + main.py（/api/motion/cases*，静态资源 /data/motion/**）
  → frontend/src/motion.tsx（顶部导航「真实运动 3D 标注」）
```

### 关键实现要点

- **真实推理**：`scripts/motion_vggt_worker.py` 加载官方 `third_party/vggt-main` 与 `models/vggt-1b/model.pt`，输入 518×518 补边，输出每关键帧深度/置信度/相机外参（camera-from-world, OpenCV）与内参；**5 个关键帧各自反投影为彩色点云 `cloud_kfNN.ply`**（均在同一个 VGGT 世界坐标，关键帧 0 相机为原点），默认 `cloud.ply` 取关键帧 0。
- **场景点云（多关键帧合并，剔除运动组件）**：`build_scene_cloud` 将 5 个关键帧的 VGGT 点云变换到共同世界坐标，**先按几何/投影剔除运动区域再体素去重合并**（齿轮：剔除拟合齿轮圆盘区域；物体：剔除各关键帧时间 ±0.6 s 内所有采样移动组件 2D 框外扩 14 px 围成的区域，即使目标已移开也不会在场景点云中留下旧位置），避免运动目标重影与残留；体素边长 = 场景对角线 × 0.0018，输出 `cloud_scene.ply`。
- **齿轮组件变化点云**：`build_gear_component` 取中间关键帧 VGGT 深度反投影，按拟合齿轮平面（|距离| ≤ 厚度）与圆环半径（≤ 1.15r）筛选出 45,000 点写入 `cloud_gear.ply`（带真实颜色，记录参考时刻 `reference_t_s`）。前端把点转换到齿轮平面局部基（u/v/n）并保留真彩色，随时间轴把整组点云**绕拟合齿轮轴旋转（实测光流累计转角 − 参考角）**；场景点云已剔除齿轮圆盘区域，不再绘制旧位置幽灵，旋转变化直接体现在齿轮部件本身。
- **移动组件变化点云（区域级）**：`analyze_objects` 对每个采样时刻的每个运动连通域，取**整块掩膜的密集像素**（均匀降采样至区域级密度），先由最近 VGGT 关键帧估计对象深度：当采样时刻与关键帧对齐（|t−t_kf| ≤ 0.35 s）时用该掩膜像素在关键帧深度上的中位值作为对象深度锚点并绑定到跟踪 ID，其余时刻沿用锚点深度；再把当前帧整块掩膜像素按该深度平面反投影到同一个 VGGT 世界坐标（`unproject_plane_batch`），颜色取当前帧 RGB。写入 `dynamic.bin`（小端 float32 xyz）与 `dynamic_rgb.bin`（RGB24，与 xyz 逐点对齐），每采样 ≤2600 点；`dynamic.samples[i]` 记录 t/offset/count/components/质心/包围盒。前端只保留一个共享 BufferAttribute 的当前采样 draw range（真彩 `vertexColors`），拖时间轴/播放时整块区域被替换、旧位置不保留。相比“只标稀疏点”的 v3，本版每个采样是遮挡/背景不混入的实心区域点簇，肉眼可见大体区域在变。
- **输入 → 输出联动（缓存失效）**：VGGT 结果缓存不再只看文件是否存在，而是比较 **输入签名**（`PIPELINE_VERSION` + 视频内容 SHA-256 + 关键帧帧号/时间 + 关键帧图像 SHA-256 + worker 参数）并校验每关键帧点云是否齐全；修改输入（换视频、改关键帧时间/个数）会自动重跑 VGGT，重新生成 `cloud.ply`、`cloud_kfNN.ply` 与 `cloud_scene.ply`，签名写入 `vggt_frames.json` 与 `case.json`（`reconstruction.input_signature`），界面左栏也展示该签名。
- **相机运动补偿**：真实手持/云台素材存在整体画面位移（如包裹传送带用例峰值整体位移 2.23 px/0.12 s）。物体检测先在全帧网格光流上 RANSAC 拟合相似变换，仅当内点比例 ≥ 0.35 时扣除全局运动，再对残差光流做阈值分割（`camera_motion_px` 写入每个采样，UI 实时显示）。
- **3D 标注几何**：
  - 齿轮：3D 圆心、法向、平面内 u/v 轴（由相机右/下方向投影到平面得到）、圆环半径、平面拟合 RMS、内点/采样点；前端用这些真实拟合结果绘制 3D 平面框、圆环、法向与随时间插值的旋转相位标记 + 扫过角度弧线，并驱动 `cloud_gear.ply` 转动。
  - 物体：监测区 3D 包围盒（VGGT 点云在图像矩形内反投影的 5%–95% 分位），每个移动目标保留最多 36 个 3D 采样点、3D 质心、3D 包围盒，并绘制事件 3D 轨迹；变化点云包络盒取自 `dynamic.samples[i].bbox_min/max`。
- **判定逻辑**（`backend/app/motion_demo.py`，前端参数改动后 180 ms 去抖调用 `POST /api/motion/cases/{id}/evaluate` 实时重算）：
  - 齿轮：逐采样状态 ∈ {正常, 转速偏低/偏高, 停止（可见静止）, 反转, 无法测量}；光流质量 < 0.35 判「无法测量」而非停转；持续超过 `deviation_duration_s` / `stop_duration_s` 才生成事件；整体状态区分「检出运动异常 / 部分时段无法测量 / 正常」。
  - 物体：按质心是否落在监测区（可关闭）、最小面积、最短持续时间与间隙合并容差（默认 0.6 s）把同一轨迹的连续采样聚成事件，输出起止时间、峰值定位时间、最大面积、VGGT 相对尺度 3D 位移、3D 路径与逐帧 3D 质心。

## 4. 用例实测结果（真实视频）

### 4.1 齿轮转动 · `gear-clock-30674`（Old Clock Gears Rotating）

- 视频：真实旧时钟黄铜齿轮特写，20.85 s / 640×360 / 23.98 fps，83 个采样（0.25 s 步长），ROI 为圆心像素 `[360,180]`、半径 172 px。
- 真实测量：转速中位 **−0.452 rpm**（P10 −0.456 / P90 −0.447），方向 **逆时针（画面）**，片段累计转角 **−56.1°**，光流质量中位 0.833，有效率 100%；自动基线（前 2 s）−0.443 rpm。
- VGGT 3D 拟合（中间关键帧 t=10.01 s）：齿轮平面拟合 RMS **0.0059**（相对尺度），内点 566/616；圆心 `[-0.0003, 0.0974, 0.9864]`、法向 `[0.073, -0.159, -0.984]`、圆环半径 **0.1260**（相对单位，非米制）。
- 点云资产：5 关键帧合并场景点云 `cloud_scene.ply` **171,974 点**（已剔除齿轮圆盘区域，避免转动重影）；齿轮组件点云 `cloud_gear.ply` **45,000 点**（参考时刻 t=10.01 s）。
- 动态展示：齿轮组件点云（真彩）绕拟合轴随实测转角转动（t=0.5 s 时累计角 −1.3°，t=18.6 s 时 −50.7°，区间变化 −49.4°）；时间轴/播放推进时旋转真的发生变化，屏幕标注同步显示当前点数与转角。
- 默认规则（目标 −0.45 rpm，偏差 25%，停转 ≤0.05 rpm，偏差持续 1.0 s，停转持续 1.5 s）：0 段异常，`正常 —— 全程在阈值范围内稳定转动`。
- 参数化演示（点击「用实测中位转速作目标」/修改目标转速）：目标设为 **+1.2 rpm** 时，逐采样判定为「反转」，生成 1 段异常事件（0.13→20.65 s，持续 20.52 s，中位 −0.452 rpm）并高亮时间轴与 3D 状态；恢复默认后回到正常。

### 4.2 物体移动 · `object-lathe-2244`（Worker operating an industrial lathe）

- 视频：真实车床操作面板，工人手部在按钮/旋钮区操作，10.01 s / 640×360 / 23.98 fps，47 个采样；监测区「车床操作面板区」像素矩形 `[40,10,620,240]`，3D 包围盒由 VGGT 点云反投影得到。
- 真实测量：峰值残差运动 **29.44 px/0.12 s**（峰值相机整体位移 1.89 px），跟踪轨迹 15 条；默认参数（仅区内、最小面积 500 px²、最短 0.4 s、间隙合并 1.0 s）判出 **14 段**「手部/移动目标进入车床操作面板区」事件，最长 4.80 s（区内目标帧 45/47），事件带 3D 轨迹（如 T2 段 VGGT 相对尺度位移 0.53）。
- 点云资产：场景点云 `cloud_scene.ply` **25,248 点**（体素 0.00412，已剔除各关键帧 ±0.6 s 内手部区域）；移动组件变化点云 `dynamic.bin` 47 个采样共 **119,728 点**（≤2600 点/采样，真实颜色 `dynamic_rgb.bin`），每个采样对应整块手部区域点簇 + 包围盒，随采样时刻整体替换。
- 交互：点击事件跳转视频到峰值时间（如 1.88 s）并同步 3D 点簇；取消「仅在监测区内判定」后事件 14→18 段；最小面积调至 5000 px² 后事件 14→6 段；恢复默认参数后回到 14 段；拖动时间轴从 0.2 s 到 6.0 s，变化点云从采样 #1 切到 #29，整块区域位置与遮挡真实颜色同步变化。

### 4.3 物体移动 · `object-conveyor-20770`（Parcels on a Conveyor Belt）

- 视频：真实仓库传送带包裹，8.04 s / 640×360 / 50 fps，40 个采样；监测区「传送带监测区」`[140,80,460,350]`。
- 真实测量：相机整体位移峰值 2.23 px（手持跟随），补偿后残差运动峰值 **23.28 px**，默认参数判出 **4 段**「移动目标经过传送带监测区」事件，峰值残差 23.3 px。
- 点云资产：场景点云 **50,131 点**（体素 0.00182）；移动组件变化点云 39 个采样共 **89,369 点**（≤2600 点/采样，真彩）。

### 4.4 物体移动 · `object-placer-46965`（Machine Placing Components on a Circuit Board）

- 视频：真实贴装设备作业头在电路板上方移动，22.36 s / 640×360 / 25 fps，111 个采样；监测区「作业头监测区」`[150,20,520,300]`。
- 真实测量：残差运动峰值 **31.32 px**，默认参数判出 **14 段**「移动目标进入作业头监测区」事件（作业头间歇下降/移动段）。
- 点云资产：场景点云 **33,966 点**（体素 0.00251）；移动组件变化点云 88 个采样共 **190,320 点**（≤2600 点/采样，真彩）。

### 4.5 物体移动 · `object-factoryline-21797`（Conveyor Inside a Factory）

- 视频：真实工厂控制柜与下方传送线，物料沿画面下方传送线移动，29.13 s / 640×360 / 29.97 fps，124 个采样（0.25 s 步长）；监测区「传送线物料通道」`[40,230,620,352]`。
- 真实测量：相机整体位移峰值 0.26 px（固定机位），补偿后残差运动峰值 **29.70 px**，跟踪轨迹 26 条；默认参数（仅区内、最小面积 140 px²、最短 0.4 s、间隙合并 1.0 s）判出 **33 段**「物料/移动目标经过传送线监测区」事件（物料逐个经过监测区，区内目标帧 123/124）。
- 点云资产：5 关键帧合并场景点云 `cloud_scene.ply` **123,785 点**（体素 0.00106，已剔除各关键帧 ±0.6 s 内移动物料框区域）；移动组件变化点云 `dynamic.bin` 123 个采样共 **277,235 点**（≤2600 点/采样，真彩 `dynamic_rgb.bin`）。

> 说明：物体移动用例的监测区为人工按画面含义指定的图像矩形（非自动分割）；事件段数受「跟踪 ID 按最近质心距离/时间重连」与阈值参数影响，属于演示性规则输出，不代表现场统计口径。

## 5. 前端演示入口与交互

- 顶部导航新增 **「真实运动 3D 标注」**（`frontend/src/motion.tsx`，独立工作区 `MotionWorkspace`；也可用 `?mode=motion` 直接进入）。
- 三栏布局：
  - 左栏：5 个真实运动用例卡片（类型徽标、素材标题、摘要指标）、「真实素材来源与许可」卡片（素材标题、提供方/作者、许可、数据属性、分辨率/帧率、原始页面/许可链接、署名与说明）、「三维重建（VGGT-1B）」卡片（引擎/模型/设备/耗时/关键帧/点云数/尺度状态/坐标系/**场景点云（多关键帧合并，已剔除运动组件）**/**变化点云（齿轮组件或移动组件）**/齿轮平面 RMS 与圆环半径 或 监测区 3D 包围盒/输入签名）、「声明与边界」清单；
  - 中间栏：Three.js 三维场景，分三层：
    1. **场景点云层**：`cloud_scene.ply`（5 个关键帧 VGGT 点云在共同世界坐标下剔除运动组件后体素去重合并，真实颜色）；
    2. **变化点云层**：齿轮用例加载 `cloud_gear.ply`（45,000 点，真彩色，转换到拟合齿轮平面局部基 u/v/n），随时间轴把整组点云绕拟合轴旋转（实测累计转角 − 参考时刻角度）；物体用例加载 `dynamic.bin` + `dynamic_rgb.bin`，单一共享 BufferAttribute 用 `setDrawRange` 只显示当前采样（整块移动组件区域，真实颜色，旧位置不保留），同步更新包围盒；
    3. **3D 标注层**：齿轮绘制拟合平面框/圆环/u-v 轴/法向/旋转相位标记/扫过角度弧线；物体绘制监测区 3D 包围盒/逐采样 3D 目标点簇/3D 质心球与环/事件 3D 轨迹。
  - 顶部浮层切换：**场景点云 / 变化点云 / 3D 标注 / 重置视角**；实时读数（t、实测转速与累计角 或 残差运动/相机位移补偿/区内目标数、当前状态、**变化点云点数与当前转角/采样时刻**）；屏幕上的**变化标注标签**（齿轮：`齿轮组件点云 45,000 pts · 随实测转角 −50.5°（真实颜色）`；物体：`变化点云 2598 pts · 当前 t=6.05s · 移动组件整体区域（真实颜色）`）随 3D 位置投影固定在目标上方；
  - 真实视频播放区（播放/暂停、时间轴、异常时段色带、5 个 VGGT 关键帧标记可点击跳转、标注证据缩略图可点击放大）；切用例时自动重拟合相机视角，且切换图层/时间不重置视角；
  - 右栏：运动异常判定（整体状态、实测指标）、判定参数（齿轮：目标转速、偏差阈值、停转阈值、偏差持续、停转持续、用实测中位转速作目标、恢复默认；物体：仅区内判定、最小面积、最短持续时间、间隙合并容差、事件标签、恢复默认）、判定事件列表（点击跳转峰值时间并同步 3D 标注）、证据网格（点击放大）与尺度/测量说明。
- 视频时间轴与三维动画同步：`requestAnimationFrame` 读取 `video.currentTime`，齿轮按相邻采样线性插值转角驱动相位标记、扫过弧线与**齿轮组件点云旋转**；物体按最近采样切换**移动组件点云 draw range**、包围盒与标注标签。

## 6. 软件验收（真实素材 + 软件联调）

- **后端单元测试**：`backend/tests/test_motion.py` 14 项（新增 `test_public_detail_exposes_scene_and_dynamic_clouds` 覆盖 `scene_cloud`/`gear_cloud`/`dynamic` 字段，`test_report_and_metric_displacement` 覆盖米制换算与报告导出）；全套 `python -m unittest discover -s backend\tests -t .` **97 项通过**。
- **工程报告导出**：`GET /api/motion/cases/{id}/report`（JSON，含参数/汇总/事件/尺度状态/声明）与 `?format=csv`（事件表格，含 `displacement_m`）；已由验收脚本确认 200。
- **浏览器端到端验收**：`scripts/verify_motion_demo.py`（无头 Chrome + CDP，1720×1040，`data/verification/motion/acceptance_result.json`，`status=passed`，2026-12-16 02:13 前后，控制台错误 0 / JS 异常 0 / 失败响应 0）：
  - 顶部导航进入「真实运动 3D 标注」（`active_nav=真实运动 3D 标注`），5 个真实用例加载（含 `object-factoryline-21797`），WebGL 画布与场景点云/变化点云/3D 标注可见；
  - API 与静态资源：5 例的 `video.mp4`、`cloud.ply`、`cloud_kf00..04.ply`、**`cloud_scene.ply`**、`case.json`、证据图均 200；齿轮用例 `cloud_gear.ply` 200（45,000 点），4 个物体用例 `dynamic.bin` 与 **`dynamic_rgb.bin`** 均 200（采样数 47/39/88/123，单采样最多 2598 点）；工程报告 JSON/CSV 200；不存在用例 404；
  - **齿轮变化点云随转角旋转**：`t=0.5 s` 时 `data-dyn-angle=-1.3°`，拖时间轴到 `t=18.6 s` 时 `data-dyn-angle=-50.7°`（区间变化 −49.4°），屏幕标注同步；切换「变化点云」图层关闭/开启时点云隐藏/恢复（`layer_toggle`）；
  - **移动组件变化点云区域级变化**：车床用例 `t=0.2 s` 时采样 #1（2492 pts）→ `t=6.0 s` 时采样 #29（2598 pts），屏幕标注 `变化点云 2598 pts · 当前 t=6.05s · 移动组件整体区域（真实颜色）`，变化点云 chip 标注「旧位置已移除」；截图中可见整块手部颜色区域确实从左侧移到右下；
  - 齿轮默认判定 `正常`（0 事件，实测 −0.452 rpm、−56.1°、6 个关键帧标记、证据图加载）；目标转速改为 1.2 后出现 1 段「反转」异常事件（0.13→20.65 s）；点击事件视频跳转到 0.125 s；恢复默认后回到 `正常`；播放 1.4 s 后 `currentTime=1.526 s`；
  - 物体用例：车床（14 段）、传送带（4 段）、贴片机（14 段）、工厂传送线（33 段）均加载场景点云、监测区 3D 包围盒、变化点云与事件列表；车床用例点击事件（峰值 1.88 s）视频跳转到 1.877 s；证据图可放大并关闭；取消「仅在区内判定」后事件 14→18 段；最小面积调到 5000 px² 后事件 14→6 段；恢复默认参数回到 14 段；
  - 截图：`01_motion_gear_case.png`、`02a_motion_gear_dynamic_t0.png`（t=0.5 s 齿轮组件点云）、`02b_motion_gear_dynamic_t1.png`（t=18.6 s 已旋转 −50.7°）、`02c_motion_gear_scene_only.png`、`02_motion_gear_deviation_alarm.png`、`03_motion_object_case.png`、`03b_motion_object_dynamic_t1.png`（t=1.25 s 手部区域）、`03a_motion_object_dynamic_t6.png`（t=6.05 s 手部区域已移至另一位置）、`04_motion_evidence_modal.png`、`05_motion_object_last_case.png`。

## 7. 已知限制与待实测

1. **真实工厂未验证**：当前仅为真实公开视频素材的软件演示，未在真实工厂采集与验收；检出率、误报率、定位/角度精度、未参与开发人员操作验收均为**待实测**。
2. **VGGT 相对尺度**：点云、3D 位移、圆环半径均为未标定相对单位，不能当作米制尺寸；事件中的「3D 位移」仅用于同场景内相对比较。
3. **视频时间轴测量**：角速度与事件时刻基于素材时间轴；若素材为慢动作/高速摄影，数值不代表真实设备转速/真实时间。
4. **相机运动补偿的边界**：RANSAC 相似变换只能补偿整体平移/旋转/缩放，不能补偿明显视差或前景大面积运动；当画面大部分都在运动时残差检测会退化为整帧运动区域（已过滤 >45% 画面面积的整帧连通域）。
5. **检测与跟踪为经典光流+连通域+最近质心**：物体运动检测对慢速、低对比、遮挡与反光敏感；跟踪 ID 在目标快速移动或短暂遮挡时会断开，默认参数下事件段数偏多（齿轮用例为真实稳定转动，未触发异常；物体用例的段数/起止时间按默认阈值输出）。
6. **点云与时间的关系（已改进但仍有边界）**：场景点云由 5 个关键帧的 VGGT 结果合并而成（`cloud_scene.ply`，**只在关键帧处重建，不是逐帧重建**；合并前已剔除运动组件区域避免重影和旧位置残留）。时间轴上的“变化点云”是**基于关键帧重建结果的区域级动态化展示**：齿轮组件点云因为是刚体转动而绕拟合轴做实测转角旋转（不重新推理单帧深度）；移动组件点云是每个采样时刻的**整块运动掩膜像素 × 对象深度平面反投影**（对象深度锚定在最近关键帧上对应该跟踪目标的深度，不是每帧重跑 VGGT）。两者都能随视频时间看到大体区域变化，但不等于逐帧稠密重建。规则判定参数仍只影响判定与 3D 标注事件，不改变点云。修改视频/关键帧后会因输入签名变化自动重跑 VGGT（CPU 约 44–64 s/例）；仅修改下游分析/点云算法会复用 VGGT 缓存（签名只含 VGGT 输入）。
7. **对象深度平面假设**：移动组件点云按对象跟踪锚点深度做平面抬升，适用于目标深度变化不大、相机幅动不大的工位场景；大幅前后/远离视屏面的目标会存在深度误差，需逐帧深度或立体校正才能消除。
8. **模型微调未开展（环境限制）**：已评估对 VGGT-1B 进行微调/LoRA 适配，但本机仅有 CPU（PyTorch 2.15.0+cpu，CUDA 不可用，无 GPU 驱动/显存），对 1.2B 级权重做反向传播与多轮训练在时间/内存上不可行，且没有带 3D 真值的工业标定数据集；因此本轮未微调模型，而是通过下游工程化（对象深度平面、区域级动态点云、米制标定、工程报告、任意视频 CLI）达到可用效果。若后续具备 GPU 与标注数据，可在 `scripts/motion_vggt_worker.py` 关键帧输入上做 LoRA/轻量微调（需另建训练脚本与验证集）。
9. **尚未接入的能力**：逐帧稠密 VGGT 重建、多目标类别识别（人/手/包裹/作业头）、齿轮齿数/键相标记法转速精测、实时视频流推理、GPU 加速（本机 PyTorch CUDA 受 Windows Smart App Control 阻止，当前为 CPU 推理）。

## 8. 复现命令与文件清单

```powershell
Set-Location 'D:\document\工创赛\3D巡检'
# 1) 下载真实公开视频素材（写入 data/motion/source/ 与 sources.json，含 SHA-256）
.\.venv\Scripts\python.exe scripts\fetch_motion_demo_data.py
# 2) 生成 5 个真实运动用例（5 关键帧 → VGGT-1B → 运动分析 → 场景/变化点云 → 证据图 → registry.json）
.\.venv\Scripts\python.exe scripts\prepare_motion_demo_data.py
# 2b) 工程化接入：处理任意用户视频（可选 --metric-length 做米制标定）
.\.venv\Scripts\python.exe scripts\prepare_motion_demo_data.py --video "D:\data\我的工位.mp4" --kind object --id my-station --zone 40,10,620,240 --zone-name 我的监测区 --metric-length "0,160,180,380,180,0.8"
# 3) 后端
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --app-dir "$PWD" --host 127.0.0.1 --port 8000
# 4) 前端构建
Set-Location frontend; npm.cmd run build; Set-Location ..
# 5) 单元测试与浏览器验收（需后端运行）
.\.venv\Scripts\python.exe -m unittest discover -s backend\tests -t .
.\.venv\Scripts\python.exe scripts\verify_motion_demo.py
# 6) 导出工程报告（JSON / CSV 事件表）
Invoke-WebRequest http://127.0.0.1:8000/api/motion/cases/object-lathe-2244/report -OutFile report.json
Invoke-WebRequest 'http://127.0.0.1:8000/api/motion/cases/object-lathe-2244/report?format=csv' -OutFile report.csv
```

### 工程化接入说明
- **任意现场视频**：`--video` + `--zone`（物体）或 `--roi`（齿轮）会复用同一 VGGT/光流/点云流水线，生成前端可看的用例并写入注册表；默认 5 关键帧自动均布，可用 `--keyframes` 指定。
- **米制标定（可选）**：`--metric-length keyframe_index,u1,v1,u2,v2,length_m` 用一个关键帧上两个像素间的已知实际长度，把 VGGT 相对单位换算为米（写入 `reconstruction.metric_calibration` 与 `scale_status`；事件输出增加 `displacement_m`；界面显示“已标定”与换算系数）。未提供时仍为相对尺度并如实标注。
- **报告导出**：`GET /api/motion/cases/{id}/report`（JSON）与 `?format=csv`（事件表），含参数、汇总、事件、尺度/标定、声明，可直接归档。
- **缓存与重现**：VGGT 缓存签名只包含 VGGT 输入（视频/关键帧/worker 参数），适合对同一现场反复调参/重算分析而不重跑推理；修改视频或关键帧自动重跑。

| 文件 | 作用 |
| --- | --- |
| `scripts/fetch_motion_demo_data.py` | 下载/缓存 5 个真实公开视频素材（含 Conveyor Inside a Factory #21797），写入来源、许可、页面、SHA-256 |
| `scripts/motion_vggt_worker.py` | 在 `.venv-vggt` 中用官方 VGGT-1B 推理关键帧，导出 `cloud.ply`、`cloud_kfNN.ply`、深度/位姿缓存与输入签名 |
| `scripts/prepare_motion_demo_data.py` | 真实数据流水线 + 工程化入口：5 关键帧、VGGT、光流运动测量、3D 标注几何、场景点云（剔除运动组件合并）、齿轮组件点云/`dynamic.bin`+`dynamic_rgb.bin`、米制标定、证据图、`case.json`、`registry.json`；`--video/--kind/--zone|--roi/--metric-length` 可直接接入任意现场视频 |
| `backend/app/motion_demo.py` | 用例加载与校验、齿轮/物体判定规则实时重算（`evaluate`）、米制换算、工程报告（`case_report`），public detail 暴露 `scene_cloud`/`gear_cloud`/`dynamic`/`metric_calibration` |
| `backend/app/main.py` | `/api/motion/cases`、`/api/motion/cases/{id}`、`POST .../evaluate`、`.../video`、`.../report`（JSON/CSV）；静态白名单新增 `data/motion` |
| `backend/tests/test_motion.py` | 14 项运动演示后端测试（含动态点云字段、米制换算、报告导出） |
| `frontend/src/motion.tsx` | 「真实运动 3D 标注」工作区：Three.js 场景点云 + 真彩区域级变化点云 + 3D 标注、屏幕标注标签、视频同步、参数实时判定、事件/证据交互 |
| `frontend/src/App.tsx` | 顶部导航新增入口与 `motion` 模式（支持 `?mode=motion`） |
| `frontend/src/styles.css` | `.motion-*` 样式 |
| `scripts/verify_motion_demo.py` | 无头 Chrome 端到端验收，输出 `data/verification/motion/` 截图与 `acceptance_result.json` |

## 9. 资产路径（本地，不随 Git 提交）

- 来源视频与元数据：`data/motion/source/*.mp4`、`data/motion/source/sources.json`
- 用例资产：`data/motion/cases/<id>/{video.mp4, frames/frame_00..04.jpg, cloud.ply, cloud_kf00..04.ply, cloud_scene.ply, cloud_gear.ply 或 dynamic.bin + dynamic_rgb.bin, vggt_cache.npz, vggt_frames.json, keyframes.json, evidence/*.jpg, case.json}`
- 注册表：`data/motion/registry.json`（5 个用例）
- 验收产物：`data/verification/motion/acceptance_result.json` 与截图 `01..05_*.png`（含 `02a/02b/02c` 齿轮旋转对比与 `03a/03b` 物体区域变化对比）
