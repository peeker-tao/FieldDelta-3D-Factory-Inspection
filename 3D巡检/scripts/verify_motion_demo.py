"""Browser acceptance check for the REAL-DATA 3D motion annotation demo.

Requires the backend running on 127.0.0.1:8000 and the motion demo assets built
(scripts/fetch_motion_demo_data.py + scripts/prepare_motion_demo_data.py).

Drives headless Chrome (CDP) through:
- entering "真实运动 3D 标注" from the top navigation;
- verifying registry/API/static assets (video / cloud.ply / evidence) are served;
- each real case: 3D canvas (WebGL) + reconstructed cloud + 3D annotations +
  evidence images + real source/license/declaration labels;
- gear case: measured RPM readout, parameter change re-evaluation (deviation ->
  alarm events), reset defaults back to normal, click event seeks video;
- object case: in-zone events, event click seeks video, zone toggle changes
  evaluation, event label edit, evidence modal;
- collecting console errors / exceptions / failed requests.

The footage is REAL public stock footage (Mixkit Free License); VGGT-1B runs on
the real keyframes.  This acceptance proves the software integration and honest
labels, NOT field detection accuracy (3D scale is relative, angular values are on
the video timeline).
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import verify_change_demo as vc  # noqa: E402

OUT_DIR = ROOT / "data" / "verification" / "motion"
vc.OUT_DIR = OUT_DIR
vc.PROFILE_DIR = ROOT / "data" / "_chrome_cdp_motion_profile"
vc.PORT = 9225
BASE = vc.BASE

STAGE_JS = r"""
(() => {
  const q = (s) => document.querySelector(s)?.textContent?.trim().replace(/\s+/g, ' ') ?? null;
  const canvas = document.querySelector('.motion-canvas canvas');
  const video = document.querySelector('.motion-video-box video');
  let webgl = null;
  if (canvas) {
    const gl = canvas.getContext('webgl2') || canvas.getContext('webgl');
    webgl = Boolean(gl);
  }
  const imgs = [...document.querySelectorAll('.motion-evidence-grid img, .motion-evidence-strip img')];
  return {
    activeNav: q('.nav-item.active'),
    caseCount: document.querySelectorAll('.motion-case').length,
    activeCase: q('.motion-case.active b'),
    activeCaseSub: q('.motion-case.active small'),
    canvas: canvas ? { width: canvas.width, height: canvas.height, webgl } : null,
    video: video ? {
      src: video.getAttribute('src'),
      readyState: video.readyState,
      duration: Number.isFinite(video.duration) ? Number(video.duration.toFixed(3)) : null,
      currentTime: Number((video.currentTime || 0).toFixed(3)),
      width: video.videoWidth,
      height: video.videoHeight,
      paused: video.paused,
    } : null,
    liveChips: [...document.querySelectorAll('.motion-live-chip')].map((n) => n.textContent.trim()),
    changeChip: (() => {
      const c = document.querySelector('.motion-change-chip');
      if (!c) return null;
      return {
        text: c.textContent.trim(),
        mode: c.dataset.dynMode ?? null,
        index: c.dataset.dynIndex ?? null,
        points: c.dataset.dynPoints ?? null,
        t: c.dataset.dynT ?? null,
        angle: c.dataset.dynAngle ?? null,
      };
    })(),
    changeLabel: (() => {
      const l = document.querySelector('.motion-change-label');
      if (!l) return null;
      return {
        text: (l.textContent || '').trim(),
        mode: l.dataset.mode ?? null,
        index: l.dataset.index ?? null,
        points: l.dataset.points ?? null,
        angle: l.dataset.angle ?? null,
        opacity: l.style.opacity,
      };
    })(),
    layerButtons: [...document.querySelectorAll('.motion-toggle-row .layer-button[data-layer]')].map((b) => ({
      layer: b.dataset.layer,
      text: b.textContent.trim(),
      active: b.classList.contains('active'),
    })),
    liveState: q('.motion-live .motion-state-chip'),
    overallStatus: q('.motion-right .motion-panel .motion-state-chip'),
    overallText: q('.motion-overall'),
    metrics: [...document.querySelectorAll('.motion-metrics > div')].map((d) => d.textContent.trim().replace(/\s+/g, ' ')),
    events: [...document.querySelectorAll('.motion-event')].slice(0, 6).map((n) => n.textContent.trim().replace(/\s+/g, ' ')),
    eventCount: document.querySelectorAll('.motion-event').length,
    evidence: imgs.map((img) => ({ ok: img.complete && img.naturalWidth > 0, src: img.getAttribute('src') })),
    sourceText: q('.motion-side .motion-panel:nth-of-type(2)')?.slice(0, 500) ?? null,
    reconstructionText: q('.motion-side .motion-panel:nth-of-type(3)')?.slice(0, 700) ?? null,
    declarations: [...document.querySelectorAll('.motion-decl li')].map((li) => li.textContent.trim()),
    note: q('.motion-panel .motion-note'),
    cloudError: q('.layer-caption.error'),
    loading: Boolean(document.querySelector('.motion-canvas-overlay.center')),
    modal: Boolean(document.querySelector('.motion-modal')),
    modalImg: q('.motion-modal-body img')?.slice(0, 200) ?? null,
    params: [...document.querySelectorAll('.motion-form input')].map((i) => ({ type: i.type, value: i.type === 'checkbox' ? i.checked : i.value })),
    timelineMarks: document.querySelectorAll('.motion-kf-mark').length,
    spans: document.querySelectorAll('.motion-span').length,
    toast: q('.toast'),
  };
})()
"""


def api_get(path: str):
    with urllib.request.urlopen(BASE + path, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def fetch_status(url_path: str) -> tuple[int, str, int]:
    full = url_path if url_path.startswith("http") else BASE + url_path
    req = urllib.request.Request(full, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=60) as response:
            data = response.read(4096)
            length = int(response.headers.get("Content-Length") or len(data))
            return response.status, response.headers.get("Content-Type", ""), length
    except urllib.error.HTTPError as exc:
        return int(exc.code), str(exc.headers.get("Content-Type", "")), 0
    except Exception as exc:  # noqa: BLE001
        return 0, str(exc), 0


def click_case(cdp, title_part: str) -> None:
    ok = cdp.evaluate(f"""(() => {{
          const nodes = [...document.querySelectorAll('.motion-case')];
          const t = nodes.find((n) => (n.textContent || '').includes({json.dumps(title_part)}));
          if (!t) return false;
          t.click();
          return true;
        }})()""")
    if not ok:
        raise RuntimeError(f"找不到用例按钮：{title_part}")


def set_range_or_number(cdp, selector: str, value: str) -> None:
    ok = cdp.evaluate(f"""(() => {{
          const input = document.querySelector({json.dumps(selector)});
          if (!input) return false;
          const proto = input.type === 'checkbox' ? HTMLInputElement.prototype : HTMLInputElement.prototype;
          const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
          if (input.type === 'checkbox') {{
            input.click();
            return true;
          }}
          setter?.call(input, {json.dumps(value)});
          input.dispatchEvent(new Event('input', {{ bubbles: true }}));
          input.dispatchEvent(new Event('change', {{ bubbles: true }}));
          return true;
        }})()""")
    if not ok:
        raise RuntimeError(f"找不到输入控件：{selector}")


def click_first(cdp, selector: str) -> bool:
    return bool(cdp.evaluate(f"""(() => {{
              const el = document.querySelector({json.dumps(selector)});
              if (!el) return false;
              el.click();
              return true;
            }})()"""))


def wait_stage_ready(cdp, case_id: str, timeout: float = 45.0) -> dict:
    def check():
        state = cdp.evaluate(STAGE_JS)
        if not isinstance(state, dict):
            return None
        video = state.get("video") or {}
        if state.get("loading") or not state.get("canvas"):
            return None
        if state.get("cloudError"):
            return None
        chip = state.get("changeChip") or {}
        want_mode = "gear" if case_id.startswith("gear") else "object"
        if chip.get("mode") != want_mode:
            return None
        if case_id not in str(video.get("src") or ""):
            return None
        if int(video.get("readyState") or 0) < 1:
            return None
        loaded = [e for e in (state.get("evidence") or []) if e.get("ok")]
        if not loaded:
            return None
        return state

    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            state = check()
            if state:
                return state
        except Exception as exc:  # noqa: BLE001
            last = exc
        time.sleep(0.35)
    raise TimeoutError(f"用例 {case_id} 舞台等待超时（最后错误：{last}）")


def wait_cloud_ready(cdp, timeout: float = 40.0) -> None:
    cdp.wait_js(
        """(() => {
          const err = document.querySelector('.layer-caption.error');
          if (err) throw new Error('cloud error: ' + err.textContent);
          const captions = [...document.querySelectorAll('.motion-stage .layer-caption')].map((n) => n.textContent || '');
          const loading = captions.some((t) => t.includes('加载中'));
          const canvas = document.querySelector('.motion-canvas canvas');
          return Boolean(canvas && canvas.width > 10 && !loading);
        })()""",
        timeout,
        "点云加载完成",
    )


def wait_eval_change(
    cdp, predicate_js: str, timeout: float = 15.0, desc: str = ""
) -> dict:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        state = cdp.evaluate(STAGE_JS)
        if isinstance(state, dict):
            try:
                if cdp.evaluate(f"(() => Boolean({predicate_js}))()"):
                    return state
            except Exception as exc:  # noqa: BLE001
                last = exc
        time.sleep(0.25)
    raise TimeoutError(f"判定等待超时：{desc}（最后错误：{last}）")


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    report: dict = {
        "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "data_declaration": (
            "真实公开拍摄视频素材（Mixkit Free License，非程序化合成）；三维几何为 VGGT-1B 相对尺度；"
            "角速度/事件时间为视频时间轴实测；规则为演示性巡检逻辑，不代表现场检测精度。"
        ),
        "checks": {},
        "screenshots": [],
    }
    proc = vc.launch_chrome()
    cdp = None
    try:
        cdp = vc.CDP(vc.get_ws_url())
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        cdp.call("Log.enable")
        cdp.call("Network.enable")
        cdp.call(
            "Emulation.setDeviceMetricsOverride",
            {"width": 1720, "height": 1040, "deviceScaleFactor": 1, "mobile": False},
        )
        cdp.call("Page.navigate", {"url": f"{BASE}/"})
        cdp.wait_js(
            "Boolean(document.querySelector('.nav-item') && document.querySelector('.scene-id-chip'))",
            30,
            "主页面加载",
        )

        # ---------------- API & static assets ----------------
        listing = api_get("/api/motion/cases")
        report["checks"]["registry"] = {
            "available": listing.get("available"),
            "count": listing.get("count"),
            "scale_status": listing.get("scale_status"),
            "ids": [c.get("id") for c in listing.get("cases", [])],
            "kinds": sorted({c.get("kind") for c in listing.get("cases", [])}),
            "all_real_footage": all(
                (c.get("source") or {}).get("is_real_footage") is True
                and (c.get("source") or {}).get("synthetic") is False
                for c in listing.get("cases", [])
            ),
            "all_have_license": all(
                bool((c.get("source") or {}).get("license"))
                for c in listing.get("cases", [])
            ),
            "all_have_3d": all(bool(c.get("has_3d")) for c in listing.get("cases", [])),
        }
        assert report["checks"]["registry"]["count"] == 5, "应有 5 个真实运动用例"
        assert "object-factoryline-21797" in (
            report["checks"]["registry"]["ids"] or []
        ), "应包含传送线物料通道用例 object-factoryline-21797"
        assert report["checks"]["registry"][
            "all_real_footage"
        ], "所有用例必须标记真实素材"
        assert report["checks"]["registry"]["all_have_3d"], "所有用例应有 3D 重建"

        assets = {}
        for case in listing.get("cases", []):
            cid = case["id"]
            detail = api_get(f"/api/motion/cases/{cid}")
            cloud_keyframes = (detail.get("reconstruction") or {}).get(
                "cloud_keyframes"
            ) or []
            per_kf_status = [
                fetch_status(str(kf.get("url")))[0] for kf in cloud_keyframes
            ]
            scene_cloud = (detail.get("reconstruction") or {}).get("scene_cloud") or {}
            gear_cloud = (detail.get("reconstruction") or {}).get("gear_cloud") or {}
            dynamic_info = (detail.get("reconstruction") or {}).get("dynamic") or {}
            scene_status = None
            if scene_cloud.get("available") and scene_cloud.get("url"):
                scene_status = fetch_status(str(scene_cloud["url"]))
            gear_status = None
            if gear_cloud.get("url"):
                gear_status = fetch_status(str(gear_cloud["url"]))
            dynamic_status = None
            dynamic_colors_status = None
            if dynamic_info.get("available") and dynamic_info.get("buffer_url"):
                dynamic_status = fetch_status(str(dynamic_info["buffer_url"]))
                if dynamic_info.get("colors_url"):
                    dynamic_colors_status = fetch_status(
                        str(dynamic_info["colors_url"])
                    )
            else:
                gear_dyn_url = dynamic_info.get("cloud_url") or (
                    (detail.get("reconstruction") or {}).get("dynamic") or {}
                ).get("url")
                if gear_dyn_url:
                    dynamic_status = fetch_status(str(gear_dyn_url))
            assets[cid] = {
                "detail_status": 200 if detail.get("id") == cid else 0,
                "video": fetch_status(case["video_url"]),
                "cloud": fetch_status(case["cloud_url"]),
                "cloud_keyframes": len(cloud_keyframes),
                "cloud_keyframe_status": per_kf_status,
                "scene_cloud": {
                    "available": bool(scene_cloud.get("available")),
                    "status": scene_status[0] if scene_status else None,
                    "points": scene_cloud.get("points"),
                    "keyframes": scene_cloud.get("keyframes"),
                },
                "gear_cloud": {
                    "available": bool(gear_cloud.get("available")),
                    "status": gear_status[0] if gear_status else None,
                    "points": gear_cloud.get("points"),
                },
                "dynamic": {
                    "mode": dynamic_info.get("mode"),
                    "available": bool(dynamic_info.get("available")),
                    "status": dynamic_status[0] if dynamic_status else None,
                    "colors_status": (
                        dynamic_colors_status[0] if dynamic_colors_status else None
                    ),
                    "points": dynamic_info.get("total_points"),
                    "samples": len(dynamic_info.get("samples") or []),
                    "max_points_per_sample": dynamic_info.get("max_points_per_sample"),
                    "max_sample_count": max(
                        (
                            int(s.get("count") or 0)
                            for s in (dynamic_info.get("samples") or [])
                        ),
                        default=0,
                    ),
                },
                "input_signature": (detail.get("reconstruction") or {}).get(
                    "input_signature"
                ),
                "case_json": fetch_status(case["case_url"]),
                "evidence": (
                    fetch_status("/" + case["evidence"][0])
                    if case.get("evidence")
                    else None
                ),
                "evaluation_status": (detail.get("evaluation") or {})
                .get("summary", {})
                .get("overall_status"),
                "declarations": len(detail.get("declarations") or []),
                "cloud_points": (detail.get("reconstruction") or {}).get(
                    "cloud_points"
                ),
                "engine": (detail.get("reconstruction") or {}).get("engine"),
                "video_seconds": (detail.get("video") or {}).get("duration_s"),
                "scale_status": (detail.get("reconstruction") or {}).get(
                    "scale_status"
                ),
            }
            for key in ("video", "cloud", "case_json"):
                status = assets[cid][key][0]
                if status != 200:
                    raise RuntimeError(
                        f"资产不可访问：{cid} {key} -> {assets[cid][key]}"
                    )
            if not cloud_keyframes or any(s != 200 for s in per_kf_status):
                raise RuntimeError(f"每关键帧点云不可访问：{cid} -> {per_kf_status}")
            if assets[cid]["scene_cloud"]["status"] not in (None, 200):
                raise RuntimeError(
                    f"场景点云不可访问：{cid} -> {assets[cid]['scene_cloud']}"
                )
            if assets[cid]["gear_cloud"]["status"] not in (None, 200):
                raise RuntimeError(
                    f"齿轮组件点云不可访问：{cid} -> {assets[cid]['gear_cloud']}"
                )
            if assets[cid]["dynamic"]["status"] not in (None, 200):
                raise RuntimeError(
                    f"变化点云不可访问：{cid} -> {assets[cid]['dynamic']}"
                )
            if assets[cid]["dynamic"]["colors_status"] not in (None, 200):
                raise RuntimeError(
                    f"变化点云颜色缓冲不可访问：{cid} -> {assets[cid]['dynamic']}"
                )
            if case.get("kind") == "gear_rotation":
                if not (
                    assets[cid]["scene_cloud"]["available"]
                    and assets[cid]["gear_cloud"]["available"]
                    and assets[cid]["gear_cloud"]["points"]
                ):
                    raise RuntimeError(f"齿轮用例缺少场景/齿轮组件点云：{cid}")
            else:
                if not (
                    assets[cid]["scene_cloud"]["available"]
                    and assets[cid]["dynamic"]["available"]
                    and assets[cid]["dynamic"]["samples"]
                    and assets[cid]["dynamic"]["points"]
                ):
                    raise RuntimeError(f"目标移动用例缺少场景/变化点云：{cid}")
                if assets[cid]["dynamic"]["max_sample_count"] < 1000:
                    raise RuntimeError(
                        f"变化点云每日采样点数过少（非区域级）：{cid} -> {assets[cid]['dynamic']}"
                    )
                if not assets[cid]["dynamic"]["colors_status"] == 200:
                    raise RuntimeError(f"变化点云缺少真实颜色缓冲：{cid}")
        report["checks"]["assets"] = assets
        eval_probe = api_get("/api/motion/cases/gear-clock-30674")
        report["checks"]["gear_default_evaluation"] = eval_probe.get(
            "evaluation", {}
        ).get("summary")
        missing_status = fetch_status("/api/motion/cases/not-exist")[0]
        report["checks"]["missing_case_status"] = missing_status
        assert missing_status == 404, "不存在的用例应返回 404"
        # engineering report export (JSON + CSV events table)
        report_json_status = fetch_status("/api/motion/cases/object-lathe-2244/report")[
            0
        ]
        report_csv_status = fetch_status(
            "/api/motion/cases/object-lathe-2244/report?format=csv"
        )[0]
        report_gear_status = fetch_status("/api/motion/cases/gear-clock-30674/report")[
            0
        ]
        report["checks"]["report_export"] = {
            "json_status": report_json_status,
            "csv_status": report_csv_status,
            "gear_json_status": report_gear_status,
        }
        assert (
            report_json_status == 200
            and report_csv_status == 200
            and report_gear_status == 200
        ), f"工程报告导出接口不可用：{report['checks']['report_export']}"

        # ---------------- enter motion mode from top nav ----------------
        vc.click_text(cdp, ".nav-item", "真实运动 3D 标注")
        cdp.wait_js(
            "Boolean(document.querySelector('.motion-shell') && document.querySelectorAll('.motion-case').length >= 5)",
            20,
            "运动演示工作区",
        )
        wait_cloud_ready(cdp)
        first = wait_stage_ready(cdp, "gear-clock-30674")
        report["checks"]["entry"] = {
            "nav_items": cdp.evaluate(
                "[...document.querySelectorAll('.nav-item')].map((b) => b.textContent.trim())"
            ),
            "active_nav": first["activeNav"],
            "case_count": first["caseCount"],
            "canvas_webgl": (first["canvas"] or {}).get("webgl"),
        }
        assert (
            first["activeNav"] and "真实运动" in first["activeNav"]
        ), "顶部导航应高亮真实运动 3D 标注"
        assert (first["canvas"] or {}).get("webgl"), "三维画布应具备 WebGL 上下文"
        report["screenshots"].append(cdp.screenshot("01_motion_gear_case.png"))

        # ---------------- gear case: default evaluation + parameter change ----------------
        gear_state = first
        report["checks"]["gear_default"] = {
            "case": gear_state["activeCase"],
            "overall_status": gear_state["overallStatus"],
            "overall_text": gear_state["overallText"],
            "event_count": gear_state["eventCount"],
            "live_chips": gear_state["liveChips"],
            "metrics": gear_state["metrics"],
            "change_chip": gear_state["changeChip"],
            "change_label": gear_state["changeLabel"],
            "layer_buttons": gear_state["layerButtons"],
            "evidence_ok": any(e["ok"] for e in gear_state["evidence"]),
            "evidence_loaded": sum(1 for e in gear_state["evidence"] if e["ok"]),
            "evidence_count": len(gear_state["evidence"]),
            "source_text": gear_state["sourceText"],
            "reconstruction_text": gear_state["reconstructionText"],
            "declarations": gear_state["declarations"],
            "timeline_marks": gear_state["timelineMarks"],
            "video": gear_state["video"],
        }
        assert gear_state["eventCount"] == 0, "默认参数下稳定转动齿轮不应有异常事件"
        assert "正常" in str(gear_state["overallStatus"]), "默认参数应判定正常"
        assert "真实视频" in str(gear_state["sourceText"]) or "Mixkit" in str(
            gear_state["sourceText"]
        ), "应显示真实素材来源"
        assert "相对尺度" in str(
            gear_state["reconstructionText"]
        ), "应标注 VGGT 相对尺度"
        assert len(gear_state["declarations"]) >= 3, "应列出如实声明"
        assert gear_state["evidence"] and any(
            e["ok"] for e in gear_state["evidence"]
        ), "证据图应加载"

        # dynamic component cloud: gear rotation follows measured angle; scene cloud stays static
        seek_js = """(t) => {
          const input = document.querySelector('.motion-timeline input[type=range]');
          if (!input) return false;
          const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
          setter?.call(input, String(t));
          input.dispatchEvent(new Event('input', { bubbles: true }));
          input.dispatchEvent(new Event('change', { bubbles: true }));
          const video = document.querySelector('.motion-video-box video');
          if (video) video.currentTime = t;
          return true;
        }"""
        gear_chip = gear_state["changeChip"] or {}
        assert (
            gear_chip.get("mode") == "gear"
        ), f"齿轮用例应展示齿轮组件变化点云，实际 {gear_chip}"
        assert int(gear_chip.get("points") or 0) > 1000, "齿轮组件点云应包含足够多点"
        assert (
            gear_state["changeLabel"]
            and gear_state["changeLabel"].get("mode") == "gear"
        ), "应显示齿轮组件变化标注"
        assert "齿轮组件" in str(
            gear_state["changeLabel"].get("text")
        ), "变化标注应说明齿轮组件点云"
        layers_gear = {b["layer"]: b for b in gear_state["layerButtons"]}
        assert layers_gear.get("scene", {}).get("active") and layers_gear.get(
            "dynamic", {}
        ).get("active"), "场景点云与变化点云图层应默认开启"

        cdp.evaluate(f"(() => {{ const f = {seek_js}; return f(0.5); }})()")
        cdp.wait_js(
            "(() => { const c = document.querySelector('.motion-change-chip'); return c && c.dataset.dynMode === 'gear' && c.dataset.dynAngle && !document.querySelector('.motion-stage .layer-caption')?.textContent?.includes('加载中'); })()",
            20,
            "定位到齿轮起始时刻",
        )
        gear_t0 = cdp.evaluate(STAGE_JS)
        angle_t0 = float(gear_t0["changeChip"]["angle"])
        report["checks"]["gear_dynamic_t0"] = {
            "video_time": gear_t0["video"]["currentTime"],
            "change_chip": gear_t0["changeChip"],
            "change_label": gear_t0["changeLabel"],
        }
        report["screenshots"].append(cdp.screenshot("02a_motion_gear_dynamic_t0.png"))

        cdp.evaluate(f"(() => {{ const f = {seek_js}; return f(18.6); }})()")
        cdp.wait_js(
            f"(() => {{ const c = document.querySelector('.motion-change-chip'); return c && c.dataset.dynMode === 'gear' && Math.abs(parseFloat(c.dataset.dynAngle) - ({angle_t0})) > 5 && !document.querySelector('.motion-stage .layer-caption')?.textContent?.includes('加载中'); }})()",
            20,
            "齿轮组件点云随转角变化",
        )
        gear_t1 = cdp.evaluate(STAGE_JS)
        angle_t1 = float(gear_t1["changeChip"]["angle"])
        label_angle_t1 = float((gear_t1["changeLabel"] or {}).get("angle") or 0)
        report["checks"]["gear_dynamic_rotation"] = {
            "video_time_t0": gear_t0["video"]["currentTime"],
            "video_time_t1": gear_t1["video"]["currentTime"],
            "angle_t0": angle_t0,
            "angle_t1": angle_t1,
            "label_angle_t1": label_angle_t1,
            "label_text": (gear_t1["changeLabel"] or {}).get("text"),
            "delta_deg": round(angle_t1 - angle_t0, 2),
        }
        assert (
            abs(angle_t1 - angle_t0) > 5
        ), f"齿轮组件变化点云应随实测转角变化：{angle_t0} -> {angle_t1}"
        assert abs(label_angle_t1 - angle_t1) < 0.5, "变化标注角度应与时间轴一致"
        assert "齿轮组件点云" in str(
            (gear_t1["changeLabel"] or {}).get("text")
        ), "变化标注应说明齿轮组件点云随转角转动"
        report["screenshots"].append(cdp.screenshot("02b_motion_gear_dynamic_t1.png"))

        # toggle dynamic layer off/on around a middle time so the difference is visible
        clicked_dyn = click_first(
            cdp, '.motion-toggle-row .layer-button[data-layer="dynamic"]'
        )
        assert clicked_dyn, "应能找到变化点云图层按钮"
        time.sleep(0.6)
        dyn_off = cdp.evaluate(STAGE_JS)
        layers_off = {b["layer"]: b for b in dyn_off["layerButtons"]}
        assert not layers_off.get("dynamic", {}).get(
            "active"
        ), "点击后变化点云图层应关闭"
        report["screenshots"].append(cdp.screenshot("02c_motion_gear_scene_only.png"))
        assert click_first(
            cdp, '.motion-toggle-row .layer-button[data-layer="dynamic"]'
        ), "应能重新开启变化点云图层"
        time.sleep(0.5)
        dyn_on = cdp.evaluate(STAGE_JS)
        layers_on = {b["layer"]: b for b in dyn_on["layerButtons"]}
        report["checks"]["layer_toggle"] = {
            "dynamic_off": layers_off.get("dynamic"),
            "dynamic_on": layers_on.get("dynamic"),
            "scene": layers_on.get("scene"),
        }
        assert layers_on.get("dynamic", {}).get(
            "active"
        ), "再次点击后变化点云图层应恢复"

        # set target_rpm far away -> deviation/stop events appear
        set_range_or_number(cdp, ".motion-form input[type=number]", "1.2")
        after_change = wait_eval_change(
            cdp,
            "document.querySelectorAll('.motion-event').length > 0",
            15,
            "齿轮参数调整后出现异常事件",
        )
        report["checks"]["gear_after_target_change"] = {
            "params": after_change["params"],
            "overall_status": after_change["overallStatus"],
            "event_count": after_change["eventCount"],
            "events": after_change["events"],
            "spans": after_change["spans"],
        }
        assert after_change["eventCount"] > 0, "目标转速改为 1.2 后应检出偏差事件"
        assert "异常" in str(after_change["overallStatus"]) or "检出" in str(
            after_change["overallStatus"]
        ), "应显示检出异常"
        report["screenshots"].append(
            cdp.screenshot("02_motion_gear_deviation_alarm.png")
        )

        # click first event -> video seeks near peak
        before_events = after_change["events"]
        click_first(cdp, ".motion-event")
        cdp.wait_js(
            "(() => { const v = document.querySelector('.motion-video-box video'); return Boolean(v && v.currentTime > 0.05); })()",
            10,
            "点击事件跳转视频",
        )
        seek_state = cdp.evaluate(STAGE_JS)
        report["checks"]["gear_event_seek"] = {
            "video_time": seek_state["video"]["currentTime"],
            "first_event": before_events[0] if before_events else None,
            "live_chips": seek_state["liveChips"],
            "live_state": seek_state["liveState"],
        }
        assert (
            float(seek_state["video"]["currentTime"]) > 0.05
        ), "点击事件应跳转视频时间"

        # reset defaults -> back to normal
        vc.click_text(cdp, ".motion-form button", "恢复默认参数")
        after_reset = wait_eval_change(
            cdp,
            "document.querySelectorAll('.motion-event').length === 0",
            15,
            "恢复默认后无异常",
        )
        report["checks"]["gear_after_reset"] = {
            "overall_status": after_reset["overallStatus"],
            "event_count": after_reset["eventCount"],
        }
        assert "正常" in str(after_reset["overallStatus"]), "恢复默认参数后应回到正常"

        # playback works
        click_first(cdp, ".motion-play")
        time.sleep(1.4)
        play_state = cdp.evaluate(STAGE_JS)
        report["checks"]["playback"] = {
            "currentTime": play_state["video"]["currentTime"],
            "paused": play_state["video"]["paused"],
        }
        assert float(play_state["video"]["currentTime"]) > 0.15, "播放按钮应推进视频"
        click_first(cdp, ".motion-play")
        time.sleep(0.4)

        # ---------------- object cases ----------------
        object_ids = [
            c for c in listing.get("cases", []) if c.get("kind") == "object_movement"
        ]
        object_checks = {}
        for index, entry in enumerate(object_ids):
            title_part = entry["title"].split(" · ")[0]
            click_case(cdp, title_part)
            cdp.wait_js(
                f"Boolean(document.querySelector('.motion-case.active')?.textContent.includes({json.dumps(title_part)}))",
                10,
                f"切换到用例 {entry['id']}",
            )
            wait_cloud_ready(cdp)
            state = wait_stage_ready(cdp, entry["id"])
            record = {
                "case": state["activeCase"],
                "overall_status": state["overallStatus"],
                "overall_text": state["overallText"],
                "event_count": state["eventCount"],
                "events": state["events"][:3],
                "live_chips": state["liveChips"],
                "metrics": state["metrics"],
                "change_chip": state["changeChip"],
                "change_label": state["changeLabel"],
                "layer_buttons": state["layerButtons"],
                "evidence_ok": any(e["ok"] for e in state["evidence"]),
                "evidence_loaded": sum(1 for e in state["evidence"] if e["ok"]),
                "source_text": state["sourceText"],
                "declarations": len(state["declarations"]),
                "video": state["video"],
            }
            if state["eventCount"] <= 0:
                raise RuntimeError(f"{entry['id']} 应检出移动目标事件")
            chip_obj = state["changeChip"] or {}
            if chip_obj.get("mode") != "object":
                raise RuntimeError(f"{entry['id']} 应展示移动组件变化点云：{chip_obj}")
            if index == 0:
                # first object case: detailed interactions
                assert state["eventCount"] > 0, f"{entry['id']} 应检出移动目标事件"
                assert any(e["ok"] for e in state["evidence"]), "证据图应加载"
                report["screenshots"].append(
                    cdp.screenshot("03_motion_object_case.png")
                )
                # dynamic moving-component cloud changes with sample time
                cdp.evaluate(f"(() => {{ const f = {seek_js}; return f(0.2); }})()")
                time.sleep(0.6)
                dyn_a = cdp.evaluate(STAGE_JS)
                cdp.evaluate(f"(() => {{ const f = {seek_js}; return f(6.0); }})()")
                time.sleep(0.6)
                dyn_b = cdp.evaluate(STAGE_JS)
                report["checks"]["object_dynamic_change"] = {
                    "case": entry["id"],
                    "a": {
                        "time": dyn_a["video"]["currentTime"],
                        "chip": dyn_a["changeChip"],
                        "label": dyn_a["changeLabel"],
                    },
                    "b": {
                        "time": dyn_b["video"]["currentTime"],
                        "chip": dyn_b["changeChip"],
                        "label": dyn_b["changeLabel"],
                    },
                }
                assert dyn_b["changeChip"] and dyn_b["changeChip"].get(
                    "index"
                ) != dyn_a["changeChip"].get("index"), (
                    "移动组件变化点云应随视频时间切换采样"
                )
                assert (
                    int(dyn_b["changeChip"].get("points") or 0) >= 1000
                ), "移动组件变化点云应为区域级密集点簇（非稀疏标点）"
                assert "旧位置已移除" in str(
                    dyn_b["changeChip"].get("text")
                ), "变化点云说明应标注旧位置已移除"
                assert (dyn_b["changeLabel"] or {}).get(
                    "mode"
                ) == "object", "应显示移动组件变化标注"
                assert "变化点云" in str(
                    (dyn_b["changeLabel"] or {}).get("text")
                ), "变化标注应说明当前移动组件点云"
                assert "真实颜色" in str(
                    (dyn_b["changeLabel"] or {}).get("text")
                ), "变化标注应说明真实颜色区域点云"
                report["screenshots"].append(
                    cdp.screenshot("03a_motion_object_dynamic_t6.png")
                )
                cdp.evaluate(f"(() => {{ const f = {seek_js}; return f(1.2); }})()")
                time.sleep(0.6)
                report["screenshots"].append(
                    cdp.screenshot("03b_motion_object_dynamic_t1.png")
                )
                cdp.evaluate(f"(() => {{ const f = {seek_js}; return f(0.5); }})()")
                time.sleep(0.4)
                clicked = cdp.evaluate("""(() => {
                  const nodes = [...document.querySelectorAll('.motion-event')];
                  const target = nodes.find((n) => {
                    const m = (n.textContent || '').match(/峰值定位\\s*([0-9.]+)\\s*s/);
                    return m && Number(m[1]) > 0.3;
                  }) || nodes[nodes.length - 1];
                  if (!target) return null;
                  target.click();
                  return target.textContent.trim().replace(/\\s+/g, ' ').slice(0, 160);
                })()""")
                time.sleep(0.7)
                seek_state = cdp.evaluate(STAGE_JS)
                record["event_seek_clicked"] = clicked
                record["event_seek_video_time"] = seek_state["video"]["currentTime"]
                assert clicked, "应存在可点击的物体事件"
                assert (
                    float(seek_state["video"]["currentTime"]) > 0.2
                ), "点击物体事件应跳转视频"
                # evidence modal open/close
                click_first(cdp, ".motion-evidence-grid .motion-evidence-thumb")
                cdp.wait_js(
                    "Boolean(document.querySelector('.motion-modal'))", 8, "证据图放大"
                )
                report["screenshots"].append(
                    cdp.screenshot("04_motion_evidence_modal.png")
                )
                click_first(cdp, ".motion-modal-close")
                cdp.wait_js("!document.querySelector('.motion-modal')", 8, "关闭证据图")
                # zone toggle changes event count
                before = state["eventCount"]
                zone_selector = ".motion-form input[type=checkbox]"
                click_first(cdp, zone_selector)
                time.sleep(1.2)
                toggled = cdp.evaluate(STAGE_JS)
                record["zone_toggle"] = {
                    "before_events": before,
                    "after_events": toggled["eventCount"],
                    "overall_status": toggled["overallStatus"],
                }
                click_first(cdp, zone_selector)
                time.sleep(0.8)
                # min_area high -> fewer events (large blobs filtered out)
                set_range_or_number(cdp, ".motion-form input[type=range]", cdp.evaluate("document.querySelector('.motion-form input[type=range]').max"))
                filtered = wait_eval_change(
                    cdp,
                    f"document.querySelectorAll('.motion-event').length < {before}",
                    15,
                    "提高最小面积后事件减少",
                )
                record["min_area_filter"] = {
                    "event_count": filtered["eventCount"],
                    "overall_status": filtered["overallStatus"],
                }
                assert filtered["eventCount"] < before, "提高最小面积后事件数应减少"
                vc.click_text(cdp, ".motion-form button", "恢复默认参数")
                wait_eval_change(
                    cdp,
                    f"document.querySelectorAll('.motion-event').length === {before}",
                    15,
                    "物体用例恢复默认",
                )
            object_checks[entry["id"]] = record
        report["checks"]["object_cases"] = object_checks
        report["screenshots"].append(cdp.screenshot("05_motion_object_last_case.png"))

        report["checks"]["console_errors"] = cdp.console_errors
        report["checks"]["exceptions"] = cdp.exceptions
        report["checks"]["failed_responses"] = cdp.failed_responses
        assert not cdp.exceptions, f"页面出现 JS 异常：{cdp.exceptions}"
        assert not cdp.failed_responses, f"页面存在失败请求：{cdp.failed_responses}"
        report["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        report["status"] = "passed"
    except Exception as exc:  # noqa: BLE001
        report["status"] = "failed"
        report["error"] = str(exc)
        if cdp is not None:
            try:
                report["screenshots"].append(cdp.screenshot("99_failure_state.png"))
            except Exception:  # noqa: BLE001
                pass
            report["checks"]["console_errors"] = cdp.console_errors
            report["checks"]["exceptions"] = cdp.exceptions
            report["checks"]["failed_responses"] = cdp.failed_responses
        raise
    finally:
        if cdp is not None:
            cdp.close()
        try:
            proc.terminate()
        except Exception:  # noqa: BLE001
            pass
        (OUT_DIR / "acceptance_result.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(
            json.dumps(
                {
                    "status": report.get("status"),
                    "error": report.get("error"),
                    "screenshots": report.get("screenshots"),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
