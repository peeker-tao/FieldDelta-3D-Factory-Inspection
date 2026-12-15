# 动态设备巡检 Demo：单齿轮视频巡检 + 三维联动 + VGGT 调参验收

> 重要声明：当前台架视频为**程序化合成的样例视频（非实测台架视频）**，画面带 `SYNTHETIC BENCH SAMPLE - NOT REAL VIDEO` 水印；所有绝对精度类指标（视频转速误差）在无独立编码器/转速计参考时保持为空，待接入真实台架视频后实测。

## 1. 交付范围与新增文件

| 类型 | 文件 | 作用 |
| --- | --- | --- |
| 后端算法 | `backend/app/gear_monitor.py` | 固定机位单齿轮视频：标记 HSV 检测/跟踪、角度展开、滑窗转速、状态机/告警/恢复、证据帧、参考转速对齐 |
| 后端接口 | `backend/app/main.py` | VGGT 候选点 meta/data、齿轮设备/视频/上传/导入/分析/运行记录/文件播放；新增 `gear_runs` 表；齿轮记录写入 `inspections`（`details.layer='gear'`） |
| 前端 | `frontend/src/gear.tsx` | 齿轮视频监控面板：视频选择/导入、ROI/轴心/HSV/目标转速/阈值配置、曲线、事件、证据帧、复核、历史运行、重播 |
| 前端 | `frontend/src/vggt.tsx` | VGGT 候选点过滤面板：三预设、三参数滑块、可见/支持/单视角/冲突/孤立统计、图例与说明 |
| 前端 | `frontend/src/App.tsx`、`frontend/src/styles.css` | 三维齿轮模型与角度驱动/高亮、候选点过滤渲染、齿轮记录详情、左/右栏与浮层样式 |
| 样本 | `scripts/generate_gear_demo_videos.py`、`data/gear/videos/*.mp4`、`data/gear/registry.json`、`data/gear/devices.json` | 生成 3 段合成样例视频与设备/视频注册表 |
| 对比与验收 | `scripts/compare_vggt_presets.py`、`scripts/verify_dynamic_demo.py`、`data/verification/dynamic/*`、`data/scenes/iris2-zoneA-valve/experiments/vggt_presets*` | 同视角三预设对照图、无头 Chrome 端到端验收脚本/结果/截图 |
| 测试 | `backend/tests/test_gear.py`、`backend/tests/test_vggt_candidates.py` | 新增 13 项测试；全套 45 项通过 |
| 报告 | `reports/vggt_presets_comparison.md`、`reports/dynamic_gear_demo.md` | 本报告与 VGGT 调参对照结论 |

## 2. 台架样例视频与设备配置

样本由 `scripts/generate_gear_demo_videos.py` 程序化生成（OpenCV `VP90` 写入 MP4(VP9)，640×480，15 fps；本机浏览器不支持 WebM 解复用且无 H.264 编码器，因此使用 MP4(VP9) 容器）：

| 视频 ID | 文件 | 时长/帧数 | 合成指令说明 | 声明 |
| --- | --- | --- | --- | --- |
| `gear_normal_dip_recover` | `data/gear/videos/gear_normal_dip_recover.mp4` | 16 s / 240 帧 | 0–4.0 s 30 rpm；4.0–4.45 s 降至 14 rpm；4.45–10.0 s 保持 14 rpm；10.0–10.45 s 恢复 30 rpm | 合成样例、非实测 |
| `gear_short_occlusion` | `data/gear/videos/gear_short_occlusion.mp4` | 14 s / 210 帧 | 恒定 30 rpm；4.0–6.2 s 标记被遮挡；9.0–10.0 s 画面模糊 | 合成样例、非实测 |
| `gear_visible_stop` | `data/gear/videos/gear_visible_stop.mp4` | 12 s / 180 帧 | 0–5.0 s 30 rpm；5.0–5.25 s 降至 0；5.25–12 s 静止且标记始终可见 | 合成样例、非实测 |

设备配置（`data/gear/devices.json`）：

- 独立设备 ID：`GEAR-BENCH-01`（台架单齿轮 01）
- `scene_id = gear-bench-01`，`mounted_scene_id = iris2-zoneA-valve`
- 三维锚点：display `[-1.55, 1.48, 2.75]` m（IRIS `[21.6089825, 9.54081165, 151.86855]`）
- 旋转轴：`[0, 0, 1]`；半径 0.34 m；14 齿；目标 30 rpm
- 台架设备记录与 IRIS-v2 厂房点云资产在界面和记录中分别标明来源；厂房点云保持原样作为三维底图。

## 3. 算法与状态判定

1. **检测/跟踪**：ROI 内按 HSV 阈值提取黄色转动标记，形态学去噪后按轮廓面积、圆度、面积占比、与上一帧位置跳变（`max_marker_jump_px`）与拉普拉斯方差模糊判定计算检测质量；未通过时记为未检测。
2. **角度展开**：以轴心为原点计算标记极角，连续帧按预测角展开跨 0°/360°；观测间隔超过 `unwrap_reset_gap_s=0.7 s` 时分段重置，避免跨遮挡累计错误圈数。
3. **滑动窗转速**：对当前帧前 `window_sec=1.2 s` 内同一展开段的已检测样本做线性拟合，要求最少 6 个有效样本、时间跨度 ≥0.4 s、有效占比 ≥0.5、拟合 RMS ≤10°；`rpm = slope / 6`。有效观测不足时该帧不输出 rpm，状态为**无法测量**并给出原因（未检测/有效观测不足/跨度不足/有效率不足/残差过大）。
4. **方向**：`|rpm| ≤ stop_rpm_eps(1.0)` 判为“静止”，否则按 `rpm` 正负输出逆时针/顺时针。
5. **状态机**：
   - 正常转速：`|rpm - target| ≤ 20% × target`（含 0.5 滞回避免边界抖动）且持续。
   - 转速偏低/偏高：`|rpm - target| > 20% × target`（回落到 10% 内恢复），连续达到 `deviation_duration_s=1.0 s` 才生成持续告警。
   - 停止：只有“画面可观测且标记连续静止（|rpm| ≤ 1 rpm）达到 1.5 s”才判定；`无法测量` 或检测失败永不生成停止告警。
   - 告警恢复：状态回到正常时写入 `end_time_s` / `recovery_time_s` 并置 `recovered=true`；视频结束时仍处于告警则保持未恢复。
6. **证据帧**：每个持续告警保存异常前、异常起始、告警确认、恢复后（或结束前）4 张标注帧及拼接图到 `data/evidence/GearRun-*`，记录时间区间、测量值、目标转速、方向、阈值、来源与复核状态。
7. **参考转速对齐**：上传 `time_s,rpm` CSV 后，在 ±2.0 s 内以 0.05 s 步长搜索使平均绝对误差最小的偏移 `offset_s`（`t_ref = t_video + offset`）；视频转速观测时间戳取滑动窗中点以补偿半窗滞后。输出 MAE、RMSE、中位/最大绝对误差、中位带符号误差。没有参考时 `accuracy.independent_reference_supplied=false`、`reference_rpm_error=null`（绝对精度字段留空）。
8. **缓存与幂等**：分析结果按视频文件大小/mtime + 配置 + 参考 + 引擎版本（`ENGINE_VERSION`）缓存于 `data/gear/analysis`；前端为同一“视频+配置+参考”签名复用同一 `client_request_id`，重复点击“开始分析并开始演示”后端返回同一次运行，不重复创建历史记录。

### 阈值取值与验证依据

| 参数 | 取值 | 依据/验证 |
| --- | ---: | --- |
| ROI / 轴心 | `[150, 70, 340, 340]` / `[320, 240]` | 样例齿轮中心与半径覆盖；界面支持“框选 ROI / 点选轴心”修改，真实视频按现场重新标定 |
| 目标转速 | 30 rpm | 台架样例指令；界面可改为真实台架额定转速 |
| 标记 HSV | `[0,110,110]`–`[30,255,255]` | 样例黄色标记；真实台架如为其他颜色或反光需重新标定 |
| 滑动窗 / 最少样本 / 最小跨度 | 1.2 s / 6 / 0.4 s | 15 fps 下窗口约 18 帧，可容忍少量丢帧/模糊并满足低速短片响应；在正常样本上测得告警延迟 1.733 s |
| 最低有效占比 / 最大拟合 RMS | 0.5 / 10° | 遮挡样本 4.0–6.2 s 触发“无法测量”而不产生停止；清晰样本中位误差 0.007 rpm |
| 偏差阈值 / 持续时间 | 20% / 1.0 s | 30→14 rpm 偏差 53% 明显越限；正常段无误报；告警延迟 1.733 s（含 1.0 s 确认） |
| 停止阈值 / 持续时间 | 1.0 rpm / 1.5 s | 只有可观测静止才判定；停止样本 7.80 s 告警（指令 5.0 s 后 2.8 s）；遮挡样本不误报 |
| 滞回比例 / 展开重置间隔 / 模糊阈值 | 0.5 / 0.7 s / 30 | 避免边界抖动与跨遮挡圈数错误；模糊窗口 9.0–10.0 s 被识别为不可测量 |
| 证据前后时间 | 0.6 s / 0.6 s | 覆盖异常前后各约 9 帧，足够复核 |

上述阈值在 3 段合成样本上通过合成指令自检（误报/漏报/延迟）与单元测试复核，并可在界面“判定阈值”中调整后重新分析；真实噪声、反光、运动模糊下需重新评估。

## 4. 样例实测结果（合成样本，非实测台架）

| 样本 | 检测帧占比 | 有效测量帧占比 | 无法测量时长 / 最长 | 告警事件 | 起始 / 告警 / 恢复时间 | 事件中位转速 | 合成自检 |
| --- | ---: | ---: | ---: | --- | --- | ---: | --- |
| 正常转动→降速→恢复 | 1.000 | 0.975 | 0.400 s / 0.400 s | 转速偏低（1 次，已恢复） | onset 4.733 s / alert 5.733 s / end 11.133 s | 14.007 rpm | 误报 0、漏报 0；告警延迟 1.733 s，恢复延迟 1.133 s |
| 短时遮挡 + 模糊 | 0.7524 | 0.6381 | 5.067 s / 2.867 s | 无（0 次） | — | — | 误报 0、漏报 0；未生成“停止”事件 |
| 可观测静止→停止 | 1.000 | 0.9167 | 1.000 s / 0.600 s | 停止（1 次，未恢复） | onset 6.267 s / alert 7.800 s / end 未关闭 | 0.002 rpm | 误报 0、漏报 0；停止告警延迟 2.800 s |

状态帧数统计：

- 正常样本：`无法测量 6 / 正常 138 / 确认中 15 / 转速偏低 81`；转速范围 13.971–30.048 rpm。
- 遮挡样本：`无法测量 76 / 正常 134`；可见时转速 29.931–30.048 rpm；遮挡与模糊区间均被标为“无法测量”。
- 停止样本：`无法测量 15 / 正常 76 / 确认中 26 / 停止 63`；停止后输出方向“静止”。

相对合成指令曲线的转速误差（仅软件自检，不是独立编码器参考）：

- 正常样本：全段中位绝对误差 0.009 rpm、MAE 0.304 rpm、P90 1.184 rpm、最大 4.106 rpm（出现在指令阶跃处）；正常转速段中位绝对误差 0.007 rpm、MAE 0.182 rpm。
- 遮挡样本：中位绝对误差 0.007 rpm、MAE 0.009 rpm、最大 0.069 rpm。
- 停止样本：全段中位绝对误差 0.004 rpm、MAE 0.125 rpm；正常段中位绝对误差 0.007 rpm、MAE 0.146 rpm。

参考转速对齐验证（合成平移参考，仅验证算法）：

- 将指令曲线平移 +0.40 s 作为“参考转速 CSV”：对齐结果 `offset_s = 0.400 s`（234 对采样），中位绝对误差 0.009 rpm、MAE 0.304 rpm、RMSE 0.868 rpm、最大 4.106 rpm、中位带符号误差 0.000 rpm。
- 无参考时 `reference_rpm_error = null`，绝对精度字段留空。

## 5. 三维场景接入与交互验收

三维联动实现：

- `SceneView` 在厂房点云之上按设备配置创建简化齿轮模型（独立 group/材质/marker/glow），来源与 IRIS 厂房资产分离标注；每帧从 `gearPoseRef` 读取 `angleDeg` 驱动转子旋转（`rotation.z`）。
- 转速偏低/偏高/停止告警期间仅匹配 `pose.deviceId` 的齿轮高亮（自发光增强 + 红色光环脉冲）；验收时 `data-camera.dataset.gear = GEAR-BENCH-01|转速偏低|14.00|1|941.7`，仅该设备高亮。
- 点击三维齿轮（射线拾取）或顶部设备浮层 `GEAR-BENCH-01` 会触发 `handleGearClick`：聚焦该设备、滚动到右侧面板并显示视频、当前/目标转速、转速曲线、告警类型和时间。
- 点击事件条目按视频时间轴跳转到告警时间并选中对应巡检记录；记录详情显示台架锚点、scene_id、告警类型、起始/告警/恢复时间、事件中位转速、目标转速、方向、阈值、运行/视频 ID、来源、独立参考状态、4 张证据帧、合成自检与复核按钮。
- 重播只清除当前显示状态（高亮/曲线播放头/当前状态）并从头播放，历史运行、巡检记录与证据保持不变。

浏览器端到端验收（`scripts/verify_dynamic_demo.py`，无头 Chrome，1600×1000，自动激活 `iris2-zoneA-valve` 场景；完整 JSON：`data/verification/dynamic/acceptance_result.json`，控制台错误 0、未捕获异常 0）：

| 验收项 | 实测结果 | 截图 |
| --- | --- | --- |
| VGGT 均衡/完整/去噪可见点 | 218,901 / 812,224 / 121,244；自定义 12% 为 370,005；候选点数据文件仅请求 1 次 | `01_vggt_balanced.png`、`02_vggt_complete_with_marker.png` |
| 调参不影响历史标记 | 选中 `IRIS-A-阀门-18`（`-0.417, 1.420, 2.381`），均衡→完整后标记数保持 3、坐标不变 | 同上 |
| 正常视频告警态（播放到 6.38 s） | 状态“转速偏低告警”，当前 14.00 rpm / 目标 30 rpm / 逆时针；持续告警条显示 5.73 s 告警、11.13 s 恢复；右侧曲线出现红色下跌段；仅 `GEAR-BENCH-01` 高亮（`state-pill.alert`） | `03_gear_normal_alert.png` |
| 点击事件跳转与证据 | 视频跳至 5.733 s 并暂停；记录详情显示告警类型/时间区间/测量值/阈值/复核状态；证据帧 4 张（面板+详情共 8 张图片）全部加载成功 | `04_gear_alert_evidence.png` |
| 点击设备浮层 | toast 显示“已定位台架设备 GEAR-BENCH-01；右侧显示视频、当前/目标转速、转速曲线与告警” | — |
| 复核状态 | 点击“标记已复核”后写入 `已完成`，重播/重分析后仍保持 | — |
| 重播 | 状态回到 0.9 s 正常段、高亮清除；巡检记录数重播前后 20 → 20 不变，事件条目仍可回查 | — |
| 幂等重复分析 | 同视频同配置再次点击分析：运行数 1 → 1，最新运行 ID 不变（`idempotent_replay`） | — |
| 恢复正常 | 播放到 11.99 s 状态“正常”、无高亮/无告警条；事件条目显示 11.13 s 恢复 | `05_gear_recovered.png` |
| 遮挡/模糊样本（5.06 s） | 状态“无法测量”，原因“有效观测不足：未检测到可识别的转动标记 → 显示‘无法测量’，不判定停转”；无告警条、无事件、无高亮 | `06_gear_occlusion_unmeasurable.png` |
| 可观测停止（8.70 s） | 状态“停止告警”，0.00 rpm、方向“静止”、仅该齿轮高亮；事件 7.80 s 告警、未恢复 | `07_gear_visible_stop.png` |

验收指标汇总（当前合成样本）：

- 正常样本误报次数：**0 次**（遮挡/模糊样本同样 0 次，且不误报停转）。
- 指令降速（4.0 s）→ 持续告警：延迟 **1.733 s**；恢复指令（10.0 s）→ 告警关闭：延迟 **1.133 s**。
- 可观测静止指令（5.0 s）→ 停止告警：延迟 **2.800 s**（未恢复属预期）。
- 独立参考：当前 3 段样例均未提供独立编码器/转速计，绝对精度字段按要求留空；参考对齐算法已通过 +0.40 s 平移合成参考验证（估计偏移 0.400 s）。
- VGGT 调参：完整找回更多局部可见点，但冲突/重影点同步增加；均衡作为默认；历史巡检标记位置在调参前后保持不变。

## 6. 启动与复现

```powershell
Set-Location 'D:\document\工创赛\3D巡检'
# 1) 构建前端（如已构建可跳过）
$env:npm_config_cache = 'D:\document\工创赛\3D巡检\.npm-cache'
npm.cmd --prefix frontend run build
# 2) 缓存模式启动（FastAPI 单入口，同时提供前端与 API）
.\scripts\run_cached.ps1
# 3) 如当前活动场景不是阀门场景，可将其设为活动场景（后端按 scene.json 修改时间自动选择最新）
(Get-Item 'data\scenes\iris2-zoneA-valve\scene.json').LastWriteTime = Get-Date
# 4) 可选：重新生成合成样例视频 / 导出候选点 / 运行验收
.\.venv\Scripts\python.exe scripts\generate_gear_demo_videos.py
.\.venv\Scripts\python.exe scripts\export_vggt_candidates.py
.\.venv\Scripts\python.exe scripts\verify_dynamic_demo.py
```

新增接口：

- `GET /api/scene/vggt-candidates/meta`、`GET /api/scene/vggt-candidates/data`
- `GET /api/gear/devices`、`GET /api/gear/videos`、`POST /api/gear/videos/upload`、`POST /api/gear/videos/import`、`GET /api/gear/videos/{video_id}/file`（支持 Range 206）
- `POST /api/gear/analyze`、`POST /api/gear/runs`、`GET /api/gear/runs`、`GET /api/gear/runs/{run_id}`

## 7. 待实测项（无真实台架视频/参考时不做假结论）

1. **真实台架视频替换**：用固定机位真实拍摄的齿轮台架视频替换合成样例，确认 ROI、轴心、标记 HSV、模糊阈值与目标转速；上传后设备来源需由“合成样例”改为真实来源。
2. **绝对转速精度**：接入独立编码器或转速计参考（CSV：`time_s,rpm`），记录时间对齐偏移与视频转速误差（MAE/RMSE/最大误差），当前字段留空。
3. **阈值真实场景复核**：在真实光照变化、金属反光、油污、运动模糊、标记局部遮挡下复核 `deviation_ratio`、`deviation_duration_s`、`stop_duration_s` 与误报/漏报统计。
4. **短时遮挡/跟踪失败鲁棒性**：真实遮挡样本下评估“无法测量”时长与恢复；固定标记方案跑通后再评估 CoTracker 等特征跟踪方案。
5. **多齿轮/多设备**：当前仅配置 1 个台架设备；多设备时需为每个设备独立锚点、旋转轴与视频来源，并验证仅当前设备高亮。
6. **VGGT 定量精度**：当前“完整”模式找回细节/重影为同视角目视核对，尚缺独立几何真值做定量精度评估；完整模式不作为默认展示，重影问题需继续通过多视角融合/滤波改善。
