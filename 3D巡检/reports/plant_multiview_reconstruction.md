# 独立演示 · 厂房多视角 VGGT 重建（独立演示 / 真实数据）

本轮把「独立演示」中的厂房重建图层从**单目标 4 视角候选点**升级为**厂房多目标、多批次 VGGT-1B 深度融合点云**，并补充室内巡检视角与自动环绕，解决上一版“只有正视图能看、其他视角稀疏/错位”的问题。

## 1. 上一版的问题（实测）

- 场景 `iris2-zoneA-valve` 的 VGGT 图层只有 4 个朝向同一阀门的 HFOV 70° 裁切，候选点 812,224（均衡预设显示 218,901），点云仅覆盖阀门周围约 4.5 × 2.0 × 3.6 m 的薄壳。
- 到 IRIS-v2 LiDAR 实扫最近点距离：≤5 cm 39.6%、≤10 cm 65.7%、≤20 cm 68.7%，其余为错位/重影点。
- 4 视角 VGGT 位姿头对齐结果：中心 RMS 0.0628 m、平均朝向误差 0.898°（见 `reports/vggt_geometry_improvement.md`）。
- 页面初始相机由点云包围球自动计算（相机在房间外侧），换角度看就是空壳背面。

## 2. 本轮做法

### 2.1 输入裁切（4 个相邻站点 × 多方向）

- 站点：IRIS-v2 Zone A 的 `PANO_CHOP_1018 / 1019 / 1027 / 1028`（原始 10000×5000 等距柱状全景，`data/raw/iris2/images_ZF/`）。
- `data/raw/iris2/crops_plant_targets/t02 … t12`：10 个目标点（阀门周边、厂房中部、储罐/管道/泵组方向等）各由 4 个站点共同朝向，HFOV 75°–85°，共 40 张；另有阀门专用 4 张（`data/raw/iris2/crops_valve/`，HFOV 70°）。**这批目标裁切 + 阀门 4 张（共 44 视角）是最终融合的输入。**
- `configs/iris2_plant_crops.json` + `data/raw/iris2/crops_plant/`：早期的 4 站点 × 4 个世界方位（0°/90°/180°/270°）HFOV 100° 裁切（16 张，覆盖 360°）；因同方位宽视角批次在 VGGT 位姿头下对齐不稳定（4 批中心 RMS 0.11–2.90 m、朝向误差 0.9°–14.0°，仅 1 批可用）而未纳入最终融合，配置与裁切保留供对照。
- 全部按 `iris2_geometry` 的标定几何计算朝向，manifests 记录 `station / crop_direction / preprocess`。

### 2.2 VGGT-1B 分批推理

- 官方 `facebook/VGGT-1B`（`models/vggt-1b/model.pt`），CPU 分批，每批 4 视角（`scripts/reconstruct_vggt.py`，518×518 模型输入），批次写入 `data/scenes/_plant_t*` 与 `_valve_vggt_raw`（下划线开头，不会被前端自动选为活动场景）。
- 11 个批次 / 44 个视角，单批推理约 43 s（CPU）。

### 2.3 位姿不用 VGGT 位姿头，改用 IRIS 站点 + 全景几何

对 11 个批次用「相机中心 + 裁切朝向」做相似对齐自检，VGGT 位姿头的结果不可靠（仅阀门批次 4 视角与 `t04` 可用）：

| 批次 | 中心 RMS (m) | 平均朝向误差 (°) | 相似比例 (m/VGGT 单位) |
| --- | ---: | ---: | ---: |
| `_valve_vggt_raw` | 0.065 | 0.898 | 3.638 |
| `_plant_t04` | 0.141 | 1.882 | 3.456 |
| `_plant_t08` | 0.247 | 5.104 | 4.517 |
| `_plant_t02` | 0.429 | 1.780 | 3.004 |
| `_plant_t10` | 1.557 | 25.208 | 2.766 |
| `_plant_t07` | 1.912 | 36.718 | 6.217 |
| `_plant_t12` | 1.915 | 45.870 | 4.441 |
| `_plant_t11` | 2.510 | 38.143 | 5.667 |
| `_plant_t09` | 2.589 | 42.089 | 7.595 |
| `_plant_t06` | 2.812 | 10.548 | 3.970 |
| `_plant_t03` | 2.997 | 50.785 | 3.871 |

因此本轮**不使用 VGGT 位姿头**：每个视角的相机位姿直接取 `iris2_geometry.build_metric_camera`（站点实测位置 + 标定的全景/裁切几何），VGGT 只提供深度图与内参。这样 44 个视角都能摆到正确的位置上。

### 2.4 逐视角深度尺度标定（只用 LiDAR 一个标量，不做配准/ICP）

- 对每个视角：在 518×518 模型像素网格上用 VGGT 深度反投影（VGGT 预测内参），以站点位姿放到 IRIS 米制世界；搜索一个标量尺度 s 使反投影点到 IRIS-v2 LiDAR 实扫（1,200,000 点彩色参考）的一致率最高。
- 44/44 视角通过质量门槛（`within_10cm ≥ 0.35`），标定后单视角到 LiDAR 距离 ≤10 cm 的比例为 0.47–0.95（中位约 0.78）；尺度范围 3.4–8.9 m/VGGT 单位（不同裁切目标/站点的深度尺度差异明显，说明不能用单一全局尺度）。

### 2.5 体素融合与一致性过滤

- 全部 44 视角反投影原始点 8,934,464 个；融合前到 LiDAR 距离：≤3 cm 44.0%、≤5 cm 59.5%、≤10 cm 76.8%、≤20 cm 88.2%。
- 1 cm 体素融合（每体素取平均位置与颜色）：4,888,219 体素，保留 1,533,446（每体素 ≥2 点、体素内离散度 ≤15 mm、26 邻域中 ≥2 个占用体素；保留体素中位离散度 4.14 mm）。
- LiDAR 距离 ≤0.15 m 离群剔除：保留 1,400,324 点；再均匀降采样至 800,000 点。
- 最终点云到 LiDAR 距离：≤3 cm 55.5%、≤5 cm 73.3%、≤10 cm 92.7%、≤20 cm 99.8%、>80 cm 0%。
- 点云包围盒（展示坐标，m）：`[-4.72, -0.12, -2.08] → [4.87, 3.52, 4.95]`，即覆盖厂房站点周围约 9.6 × 3.6 × 7.0 m 的立体区域（上一版约 4.5 × 2.0 × 3.6 m）。

## 3. 场景与前端改动

- 新场景：`data/scenes/iris2-zoneA-plant/`
  - `cloud.ply`：800,000 点彩色融合点云（Three.js 显示坐标）；
  - `camera_depth_cache.npz`：12 个关键帧（阀门 4 视角 + `t04`/`t09` 各 4 视角）的**米制深度**（深度已乘逐视角尺度）与显示坐标下的外参，供“关键帧点击巡检”反投影；`pixel_transforms.json` 同步记录 `metric_camera`、`view_batch`、`depth_scale_m_per_vggt`；
  - `scene.json`：`point_cloud_provenance`、`point_cloud_filter`、`alignment`、`scale_calibration`、`reference_lidar`、`localization_lidar`（复用阀门场景的 5,000,000 点米制定位缓存，供双视角射线求交）、`two_view_sample`（阀门目标投到阀门批次两帧的像素）、`camera_preset`。
  - 可复现命令（在 `3D巡检` 目录）：

```
.\.venv-vggt\Scripts\python.exe scripts\reconstruct_vggt.py --images data\raw\iris2\crops_plant_targets\t04 --output data\scenes\_plant_t04 --device cpu --max-frames 4 --max-points 200000
.\.venv\Scripts\python.exe scripts\build_plant_scene.py --scene-camera-batches _valve_vggt_raw _plant_t04 _plant_t09 --max-points 800000
```

- 前端（`frontend/src/App.tsx`、`styles.css`）：
  - 场景支持 `camera_preset`：点云加载/重置视角时以阀门区域西南侧约 3.7 m 的室内视点（展示坐标 `[-3.1465, 1.7822, -0.1235]`）朝向阀门（`[-0.4895, 1.4132, 2.4225]`）作为默认相机，并把环绕距离限制在 0.35–4.0 m，避免相机转到重建范围之外；
  - 右上新增「自动环绕」按钮（OrbitControls.autoRotate），便于从各角度观察重建；
  - `frontend/dist` 已重新构建，仓库内预构建产物同步更新。
- 旧场景 `iris2-zoneA-valve`、`iris2-zoneA-metric` 原样保留（作为 4 视角/3 视角基线对照）。

## 4. 验证

- `backend/tests` 全套（含 `test_cache_mode` 用新场景的 `two_view_sample` 走双视角一致路径、关键帧幂等路径、`test_vggt_candidates` 读旧场景候选缓存）；
- `/api/health` 的 `scene_id` 应为 `iris2-zoneA-plant`；`/api/scene`、`/api/scene/cameras`、`/api/scene/point-cloud`、`/api/scene/reference-lidar` 均 200；
- 浏览器检查：独立演示默认 LiDAR 图层（1,200,000 点），切到「VGGT 重建」显示 800,000 点，室内视角 + 自动环绕下各角度均能连续看到设备表面（不再是薄壳/空背）。

## 5. 限制与数据声明

- 逐视角尺度由 LiDAR 参考标定、并用 LiDAR 距离做过离群剔除，因此该 VGGT 图层**不是独立的几何精度验证**，只作为“真实数据三维重建演示/对照入口”；默认巡检仍使用彩色 LiDAR 实扫。
- 没有独立控制点，不报告绝对定位精度；单面重建，未被任何视角看到的表面（背面、遮挡区）没有点。
- 覆盖范围为 4 个站点周围约 9.6 × 3.6 × 7.0 m；更远的厂房区域需要新增站点或新增目标裁切后重跑批次。
- VGGT 权重为官方 facebook/VGGT-1B（非商用授权），仅本地受控环境试用。
