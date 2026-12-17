"""静态异常标注样例包生成脚本（IR 热像 + VIS 外观）。

从工程自有离线数据生成前端样例索引与图片：
  frontend/public/anomaly/ir/*.jpg       泵房 7 关键帧（IR 伪彩 + 同机位 RGB）与模拟热像热点温度伪彩图
  frontend/public/anomaly/vis/*.jpg      模拟仪表正常/越界图像
  frontend/public/anomaly/samples.json   样例索引（热区阈值行、标注点、事实与数据声明）

VIS 样例中的 IRIS-v2 关键帧与检修区合成照片直接引用 data/ 下的既有文件，不重复拷贝。
生成后需在 frontend 目录执行 npm.cmd run build 使图片进入 dist。

Sources:
  * frontend/public/thermal.html (embedded 7 keyframes: RGB + IR image + hotspot rows)
  * data/demo/thermal_temperature.npy, thermal_hotspot.jpg, gauge_*.jpg
  * data/scenes/iris2-zoneA-plant/keyframes (real IRIS-v2 frames, referenced in place)
  * data/changes/photos (synthetic station photos, referenced in place)
"""

from __future__ import annotations

import base64
import io
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "frontend" / "public"
OUT = PUBLIC / "anomaly"
IR_DIR = OUT / "ir"
VIS_DIR = OUT / "vis"

# --------------------------------------------------------------------------- #
# 1. Pump-room 7 keyframes from thermal.html
# --------------------------------------------------------------------------- #
html = (PUBLIC / "thermal.html").read_text(encoding="utf-8")
start = html.find("const data=")
data, _ = json.JSONDecoder().raw_decode(html[start + len("const data=") :])
palette = list(data["colors"])
frames = sorted(data["frames"], key=lambda f: int(f["id"]))

IR_DIR.mkdir(parents=True, exist_ok=True)
VIS_DIR.mkdir(parents=True, exist_ok=True)


def hotspot_name(box: list[int]) -> str:
    return "H01 配电端子" if box[0] < 200 else "H02 电机外壳"


pump_samples = []
for frame in frames:
    fid = int(frame["id"])
    rgb_bytes = base64.b64decode(frame["rgb"].split(",", 1)[1])
    ir_bytes = base64.b64decode(frame["url"].split(",", 1)[1])
    rgb_img = Image.open(io.BytesIO(rgb_bytes)).convert("RGB")
    ir_img = Image.open(io.BytesIO(ir_bytes)).convert("RGB")
    rgb_path = IR_DIR / f"pump_rgb_F{fid:03d}.jpg"
    ir_path = IR_DIR / f"pump_ir_F{fid:03d}.jpg"
    rgb_img.save(rgb_path, quality=86, optimize=True, progressive=True)
    ir_img.save(ir_path, quality=92, optimize=True, progressive=True)

    rows = {}
    for key, boxes in sorted(frame["rows"].items(), key=lambda kv: int(kv[0])):
        rows[key] = [
            {
                "box": [int(v) for v in item["box"]],
                "name": hotspot_name(item["box"]),
                "peak": round(float(item["peak"]), 1),
                "avg": round(float(item["avg"]), 1),
                "rise": round(float(item["rise"]), 1),
                "area": int(item["area"]),
            }
            for item in boxes
        ]

    default_boxes = rows.get("58", [])
    summary = " · ".join(f"{b['name']} {b['peak']:.1f}°C" for b in default_boxes)
    pump_samples.append(
        {
            "id": f"pump-F{fid:03d}",
            "series": "pump",
            "group": "循环水泵房 · 合成场景 + 模拟温度矩阵",
            "title": f"F{fid:03d} 关键帧",
            "subtitle": f"{fid / 15:.2f} s · {summary}",
            "peak": max((b["peak"] for b in default_boxes), default=0.0),
            "frame": fid,
            "time_s": round(fid / 15.0, 2),
            "width": rgb_img.width,
            "height": rgb_img.height,
            "ir": f"/anomaly/ir/{ir_path.name}",
            "rgb": f"/anomaly/ir/{rgb_path.name}",
            "temp_min": 16,
            "temp_max": 86,
            "threshold": {"min": 54, "max": 86, "default": 58, "unit": "°C"},
            "rows": rows,
            "tags": [
                {"label": "IR 红外温度", "kind": "ir"},
                {"label": "合成场景", "kind": "synthetic"},
                {"label": "模拟温度矩阵", "kind": "synthetic"},
            ],
            "facts": [
                ["场景", "循环水泵房 ZONE 01（程序化合成三维场景）"],
                ["同步通道", "同机位 RGB 可见光 + 模拟红外温度矩阵"],
                ["关键帧", "7 帧：F000 / F020 / F040 / F060 / F080 / F100 / F119"],
                ["色标范围", "16–86 °C（inferno 伪彩，固定色标）"],
                ["热区预设", "H01 配电端子（x < 200 px）· H02 电机外壳（x ≥ 200 px）"],
                [
                    "三维热场景",
                    "517,846 个 RGB 三维点 / 7 视角（见“泵房三维热场景”标签页）",
                ],
            ],
            "declaration": "循环水泵房为程序化合成的三维场景；红外温度矩阵为同机位模拟数据（相对预设正常工况的温升），用于演示红外热像标注、阈值判定与三维映射，并非实测红外测温或真实设备故障结论。",
        }
    )

# --------------------------------------------------------------------------- #
# 2. Demo thermal hotspot from the temperature matrix (data/demo)
# --------------------------------------------------------------------------- #
matrix = np.load(ROOT / "data" / "demo" / "thermal_temperature.npy").astype(np.float32)
mh, mw = matrix.shape
edge = max(2, min(mh, mw) // 30)
border_mask = np.zeros((mh, mw), dtype=bool)
border_mask[:edge, :] = border_mask[-edge:, :] = True
border_mask[:, :edge] = border_mask[:, -edge:] = True
reference = float(np.median(matrix[border_mask]))
peak = float(np.max(matrix))
tmin, tmax = float(np.min(matrix)), float(np.max(matrix))

pal = np.array(
    [[int(c[i : i + 2], 16) for i in (1, 3, 5)] for c in palette], dtype=np.float32
)
norm = (matrix - tmin) / max(tmax - tmin, 1e-6)
idx = np.clip(np.rint(norm * 255.0), 0, 255).astype(np.int32)
heat = pal[idx].astype(np.uint8)
Image.fromarray(heat).save(
    IR_DIR / "demo_heat.jpg", quality=90, optimize=True, progressive=True
)
shutil.copy2(
    ROOT / "data" / "demo" / "thermal_hotspot.jpg", IR_DIR / "demo_original.jpg"
)

demo_rows = {}
for t in range(30, 45):
    mask = matrix >= t
    area = int(mask.sum())
    if area < 8:
        demo_rows[str(t)] = []
        continue
    ys, xs = np.nonzero(mask)
    box = [
        int(xs.min()),
        int(ys.min()),
        int(xs.max() - xs.min() + 1),
        int(ys.max() - ys.min() + 1),
    ]
    values = matrix[mask]
    demo_rows[str(t)] = [
        {
            "box": box,
            "name": "H01 模拟热点",
            "peak": round(float(values.max()), 1),
            "avg": round(float(values.mean()), 1),
            "rise": round(float(values.max()) - reference, 1),
            "area": area,
        }
    ]

demo_sample = {
    "id": "demo-hotspot",
    "series": "demo",
    "group": "模拟热像热点 · 联调样例",
    "title": "模拟热像热点（温度矩阵）",
    "subtitle": f"480×360 · 峰值 {peak:.1f} °C · 参考 {reference:.1f} °C · 温升 +{peak - reference:.1f} °C",
    "peak": round(peak, 2),
    "frame": None,
    "time_s": None,
    "width": mw,
    "height": mh,
    "ir": "/anomaly/ir/demo_heat.jpg",
    "rgb": None,
    "alt_images": [
        {
            "label": "原始模拟热像（SIMULATED THERMAL / NO CALIBRATION）",
            "src": "/anomaly/ir/demo_original.jpg",
        },
    ],
    "temp_min": round(tmin, 1),
    "temp_max": round(tmax, 1),
    "threshold": {"min": 30, "max": 44, "default": 34, "unit": "°C"},
    "rows": demo_rows,
    "tags": [
        {"label": "IR 红外温度", "kind": "ir"},
        {"label": "模拟样例", "kind": "synthetic"},
    ],
    "facts": [
        ["温度矩阵", "data/demo/thermal_temperature.npy（360×480，float32）"],
        ["矩阵范围", f"{tmin:.1f} – {tmax:.1f} °C"],
        ["参考温度", f"{reference:.1f} °C（图像边缘带中位数）"],
        ["峰值 / 温升", f"{peak:.1f} °C / +{peak - reference:.1f} °C"],
        ["热像记录", "P-101 / G-201 热像异常（3 条，来源：模拟样例，状态：热点）"],
        ["判定阈值", "参考温度 + 5 °C（与后端 /api/inspections/thermal 一致）"],
    ],
    "declaration": "来自 data/demo 的模拟热像与温度矩阵（图中标注 SIMULATED THERMAL / NO CALIBRATION），用于演示热像异常标注、阈值判定与证据留存，非实测测温结果。",
}

ir_samples = pump_samples + [demo_sample]

# --------------------------------------------------------------------------- #
# 3. Visible-light (VIS) examples
# --------------------------------------------------------------------------- #
shutil.copy2(ROOT / "data" / "demo" / "gauge_normal.jpg", VIS_DIR / "gauge_normal.jpg")
shutil.copy2(
    ROOT / "data" / "demo" / "gauge_out_of_range.jpg",
    VIS_DIR / "gauge_out_of_range.jpg",
)

vis_samples = [
    {
        "id": "gauge-out-of-range",
        "group": "仪表读数越界 · 模拟样例",
        "title": "压力表 G-201 读数越界",
        "subtitle": "指针角 164.38°（正常区间 35–145°）· 判定：越界",
        "category": "外观 / 读数越界",
        "images": [
            {
                "label": "待检仪表（越界）",
                "src": "/anomaly/vis/gauge_out_of_range.jpg",
                "width": 480,
                "height": 480,
                "markers": [
                    {
                        "x": 0.5,
                        "y": 0.5,
                        "r": 0.30,
                        "label": "指针 164.38° · 越界",
                        "kind": "alert",
                    }
                ],
                "caption": "红色指针指向左下（约 0.7 bar），超出正常角度区间 [35°, 145°]",
            },
            {
                "label": "正常参照（区间内）",
                "src": "/anomaly/vis/gauge_normal.jpg",
                "width": 480,
                "height": 480,
                "markers": [
                    {
                        "x": 0.5,
                        "y": 0.5,
                        "r": 0.30,
                        "label": "指针 92.29° · 正常",
                        "kind": "ok",
                    }
                ],
                "caption": "红色指针指向上方（约 3.8 bar），位于正常区间内",
            },
        ],
        "facts": [
            ["识别结果", "识别成功（红色指针检测）"],
            ["待检指针角度", "164.38°"],
            ["正常角度区间", "35° – 145°"],
            ["判定", "越界（超出正常角度区间）"],
            ["正常参照角度", "92.29°"],
            ["三维定位", "待定位（模拟仪表未提供相机内外参与深度图）"],
        ],
        "tags": [
            {"label": "VIS 可见光", "kind": "vis"},
            {"label": "模拟样例", "kind": "synthetic"},
        ],
        "declaration": "data/demo 中程序化生成的模拟仪表图像（SIMULATED GAUGE），用于演示可见光图像上的读数越界标注与判定，并非真实仪表照片；角度由后端 detect_needle 在同一图像上实测得到。",
    },
    {
        "id": "dual-view-valve",
        "group": "阀门 / 红色立柱 · 真实 IRIS-v2 Zone A",
        "title": "双视角同部位米制定位",
        "subtitle": "PANO_CHOP_1018 ↔ PANO_CHOP_1019 · 点击像素 (512,385) / (513,385)",
        "category": "外观 / 跨视角同部位标注",
        "images": [
            {
                "label": "视角 A · PANO_CHOP_1018（关键帧 #0）",
                "src": "/data/scenes/iris2-zoneA-plant/keyframes/frame_000.jpg",
                "width": 1024,
                "height": 768,
                "markers": [
                    {
                        "x": round(512 / 1024, 5),
                        "y": round(385 / 768, 5),
                        "r": 0.04,
                        "label": "A (512, 385)",
                        "kind": "a",
                    }
                ],
                "caption": "真实全景裁切图；机位 PANO_CHOP_1018，目标为阀门 / 红色立柱区域同部位",
            },
            {
                "label": "视角 B · PANO_CHOP_1019（关键帧 #1）",
                "src": "/data/scenes/iris2-zoneA-plant/keyframes/frame_001.jpg",
                "width": 1024,
                "height": 768,
                "markers": [
                    {
                        "x": round(513 / 1024, 5),
                        "y": round(385 / 768, 5),
                        "r": 0.04,
                        "label": "B (513, 385)",
                        "kind": "b",
                    }
                ],
                "caption": "相邻站点同部位裁切图；两视角独立定位后检查一致性并融合",
            },
        ],
        "facts": [
            ["样本标识", "阀门 / 红色立柱区域（two_view_sample）"],
            ["站点 A / B", "PANO_CHOP_1018 / PANO_CHOP_1019"],
            ["点击像素 A / B", "(512, 385) / (513, 385)"],
            ["目标点（IRIS 米制）", "22.6695, 9.8683, 151.8018"],
            ["示例记录", "IRIS-DUAL-阀门-19：双视角一致，独立落点差 1.86 mm"],
            [
                "验收结果",
                "13 样本双视角均命中 10/13；同部位 6/6 融合成功；错配 4/4 被拒绝",
            ],
            ["独立落点差", "同部位中位数 2.705 mm（1.74–4.97 mm；融合阈值 40 mm）"],
        ],
        "tags": [
            {"label": "VIS 可见光", "kind": "vis"},
            {"label": "真实 IRIS-v2", "kind": "real"},
            {"label": "双视角融合", "kind": "real"},
        ],
        "declaration": "两幅图像为 IRIS-v2 Zone A 真实全景裁切图；点击像素取自场景清单 two_view_sample，融合与验收数据来自真实双视角同部位验证报告。",
    },
    {
        "id": "keyframe-point",
        "group": "设备巡检点 · 真实 IRIS-v2 Zone A",
        "title": "关键帧点击三维定位",
        "subtitle": "关键帧 #4 · 像素 (547,222) → 三维 (-1.630, 2.277, 0.941) m",
        "category": "外观 / 关键帧巡检点",
        "images": [
            {
                "label": "关键帧 #4 · PANO_CHOP_1018（frame_004.jpg）",
                "src": "/data/scenes/iris2-zoneA-plant/keyframes/frame_004.jpg",
                "width": 1024,
                "height": 768,
                "markers": [
                    {
                        "x": round(547 / 1024, 5),
                        "y": round(222 / 768, 5),
                        "r": 0.035,
                        "label": "巡检点 (547, 222)",
                        "kind": "a",
                    }
                ],
                "caption": "在可见光关键帧上点击设备部位，结合 VGGT 深度反投影得到三维巡检点",
            }
        ],
        "facts": [
            ["记录", "IRIS-A-仪表-54 · 仪表巡检点"],
            ["状态", "已定位"],
            ["关键帧 / 站点", "#4 / PANO_CHOP_1018"],
            ["点击像素", "(547, 222)"],
            ["深度值 / 置信度", "1.9956 / 1.2241（置信阈值 1.0）"],
            ["三维坐标（展示坐标）", "(-1.6298, 2.2771, 0.9413) m"],
        ],
        "tags": [
            {"label": "VIS 可见光", "kind": "vis"},
            {"label": "真实 IRIS-v2", "kind": "real"},
            {"label": "三维定位", "kind": "real"},
        ],
        "declaration": "图像为 IRIS-v2 Zone A 真实全景裁切图；点击像素、深度值与三维坐标为系统巡检记录（inspection.sqlite3）中保存的真实数据。",
    },
    {
        "id": "toolbox-shift",
        "group": "检修区工具箱移位 · 合成样例",
        "title": "检修区占用 / 移位变化",
        "subtitle": "T0 空置基准（工具箱在 A）→ T2 复扫（工具箱移到 B）· 新增候选 1 / 消失 1",
        "category": "外观 / 位置变化",
        "images": [
            {
                "label": "T0 空置基准 · 工具箱在 A",
                "src": "/data/changes/photos/T0_baseline_toolbox_A.png",
                "width": 1280,
                "height": 960,
                "markers": [],
                "caption": "空置基准：检修区（黄色框）内无占用，工具箱位于左侧 A 位",
            },
            {
                "label": "T2 合成移位样例 · 工具箱移到 B",
                "src": "/data/changes/photos/T2_change_rescan_toolbox_B.png",
                "width": 1280,
                "height": 960,
                "markers": [],
                "caption": "复扫：检修区内出现工具箱（新增占用候选 A01），A 位变为空（消失候选 R01）",
            },
        ],
        "facts": [
            ["工位", "toolbox-station-01（合成对照工位）"],
            ["两期", "T0-baseline-A → T2-change-B"],
            ["检查结果", "检出占用候选；新增 1 / 消失 1 / 待复核 0"],
            ["新增候选 A01", "中心 (0.4464, 0.2034, 0.3488) m · 1,381 体素"],
            ["消失候选 R01", "中心 (-0.599, 0.202, 0.247) m · 1,388 体素"],
            ["配准参考区残差", "P90 21.12 mm"],
        ],
        "tags": [
            {"label": "VIS 可见光（点云渲染）", "kind": "vis"},
            {"label": "合成样例", "kind": "synthetic"},
        ],
        "declaration": "工位 T0–T7 的点云与照片均为程序化生成的合成对照数据（图中标注 SYNTHETIC TEST DATA - NOT REAL RESCAN），非实测复扫；完整三维比对与复核流程见“检修区占用 · 基线对比”标签页。",
        "action": {
            "label": "进入检修区占用巡检工作台",
            "mode": "anomaly",
            "tab": "occupancy",
        },
    },
]

payload = {
    "generated_at": datetime.now(timezone.utc).isoformat(),
    "palette": palette,
    "ir": ir_samples,
    "vis": vis_samples,
}
json_path = OUT / "samples.json"
json_path.write_text(
    json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
)

print("IR samples:", [s["id"] for s in ir_samples])
print("VIS samples:", [s["id"] for s in vis_samples])
for p in sorted(OUT.rglob("*")):
    if p.is_file():
        print(f"  {p.relative_to(OUT)}  {p.stat().st_size / 1024:.1f} KB")
print(
    "total KB:",
    round(sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file()) / 1024, 1),
)
