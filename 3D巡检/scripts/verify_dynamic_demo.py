"""Browser acceptance check for stage 2 (tunable VGGT cloud + dynamic gear demo).

Drives a headless Chrome instance over the DevTools protocol against the
cached-mode backend at http://127.0.0.1:8000/.  This script performs the same
user-facing steps as the live demo, records DOM/scene facts and saves
screenshots + a JSON summary for the acceptance report.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from websockets.sync.client import connect

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "data" / "verification" / "dynamic"
PROFILE_DIR = ROOT / "data" / "_chrome_cdp_profile"
CHROME_CANDIDATES = [
    Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
]
BASE = "http://127.0.0.1:8000"
PORT = 9222


class CDP:
    def __init__(self, ws_url: str) -> None:
        self.ws = connect(ws_url, max_size=64 * 1024 * 1024)
        self.next_id = 0
        self.console_errors: list[str] = []
        self.exceptions: list[str] = []
        self.candidate_data_requests = 0

    def handle_event(self, message: dict) -> None:
        method = message.get("method")
        params = message.get("params", {})
        if method == "Runtime.exceptionThrown":
            details = params.get("exceptionDetails", {})
            text = details.get("exception", {}).get("description") or details.get(
                "text"
            )
            self.exceptions.append(str(text))
        elif method == "Runtime.consoleAPICalled" and params.get("type") == "error":
            self.console_errors.append(
                " ".join(
                    str(arg.get("value", arg.get("description", "")))
                    for arg in params.get("args", [])
                )
            )
        elif method == "Log.entryAdded":
            entry = params.get("entry", {})
            if entry.get("level") == "error":
                self.console_errors.append(str(entry.get("text")))
        elif method == "Network.requestWillBeSent":
            url = str(params.get("request", {}).get("url", ""))
            if "/api/scene/vggt-candidates/data" in url:
                self.candidate_data_requests += 1

    def call(self, method: str, params: dict | None = None):
        self.next_id += 1
        request_id = self.next_id
        self.ws.send(
            json.dumps({"id": request_id, "method": method, "params": params or {}})
        )
        while True:
            message = json.loads(self.ws.recv())
            if message.get("id") == request_id:
                if "error" in message:
                    raise RuntimeError(f"CDP {method} failed: {message['error']}")
                return message.get("result", {})
            self.handle_event(message)

    def evaluate(self, expression: str):
        result = self.call(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": True,
                "userGesture": True,
            },
        )
        if "exceptionDetails" in result:
            details = result["exceptionDetails"]
            raise RuntimeError(
                f"JS exception: {details.get('text')} {details.get('exception', {}).get('description', '')}"
            )
        return result.get("result", {}).get("value")

    def wait_js(self, expression: str, timeout: float = 25.0, desc: str = "") -> object:
        deadline = time.time() + timeout
        last_error = None
        while time.time() < deadline:
            try:
                value = self.evaluate(expression)
                if value:
                    return value
            except Exception as exc:  # page may still be booting
                last_error = exc
            time.sleep(0.2)
        raise TimeoutError(f"等待超时：{desc or expression}（最后错误：{last_error}）")

    def screenshot(self, name: str) -> str:
        result = self.call("Page.captureScreenshot", {"format": "png"})
        path = OUT_DIR / name
        path.write_bytes(base64.b64decode(result["data"]))
        return str(path)

    def close(self) -> None:
        try:
            self.ws.close()
        except Exception:
            pass


def launch_chrome() -> subprocess.Popen:
    chrome = next((p for p in CHROME_CANDIDATES if p.is_file()), None)
    if chrome is None:
        raise RuntimeError("未找到 Chrome/Edge 可执行文件")
    if PROFILE_DIR.exists():
        shutil.rmtree(PROFILE_DIR, ignore_errors=True)
    args = [
        str(chrome),
        "--headless=new",
        f"--remote-debugging-port={PORT}",
        f"--user-data-dir={PROFILE_DIR}",
        "--window-size=1600,1000",
        "--autoplay-policy=no-user-gesture-required",
        "--enable-unsafe-swiftshader",
        "--use-gl=angle",
        "--use-angle=swiftshader",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-media-suspend",
        "--disable-features=CalculateNativeWinOcclusion,MediaSessionService",
        "about:blank",
    ]
    return subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def get_ws_url(timeout: float = 20.0) -> str:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{PORT}/json/list", timeout=2
            ) as response:
                targets = json.loads(response.read().decode("utf-8"))
            for target in targets:
                if target.get("type") == "page":
                    return target["webSocketDebuggerUrl"]
        except Exception:
            time.sleep(0.3)
    raise TimeoutError("无法连接 Chrome DevTools")


VGGT_STATS_JS = """
(() => {
  const host = document.querySelector('[data-camera]');
  const q = (s) => document.querySelector(s)?.textContent?.trim().replace(/\\s+/g, ' ') ?? null;
  return {
    chip: q('.scene-id-chip'),
    layer: host?.dataset?.layer ?? null,
    visible: host?.dataset?.vggtVisible ?? null,
    preset: host?.dataset?.vggtPreset ?? null,
    markers: host?.dataset?.markers ?? null,
    target: host?.dataset?.target ?? null,
    stats: [...document.querySelectorAll('.vggt-stats > div')].map(d => d.textContent.trim().replace(/\\s+/g, ' ')),
    coord: [...document.querySelectorAll('.location-row')].map(d => d.textContent.trim().replace(/\\s+/g, ' ')),
    candidateLoads: performance.getEntriesByType('resource').filter(e => e.name.includes('vggt-candidates/data')).length,
    notice: q('.layer-marker-notice') ?? q('.mismatch-notice'),
  };
})()
"""

GEAR_STATE_JS = """
(() => {
  const host = document.querySelector('[data-camera]');
  const q = (s) => document.querySelector(s)?.textContent?.trim().replace(/\\s+/g, ' ') ?? null;
  const v = document.querySelector('.gear-panel video');
  return {
    videoId: document.querySelector('.gear-panel select')?.value ?? null,
    t: v ? Number(v.currentTime.toFixed(3)) : null,
    duration: v ? Number((v.duration || 0).toFixed(2)) : null,
    paused: v ? v.paused : null,
    gear: host?.dataset?.gear ?? null,
    statusRow: q('.gear-status-row'),
    badge: q('.gear-result .result-badge'),
    banner: q('.gear-alert-banner'),
    unmeasurable: q('.gear-unmeasurable'),
    live: q('.gear-live'),
    liveAlert: Boolean(document.querySelector('.gear-live.alert')),
    deviceAlert: Boolean(document.querySelector('.gear-device-row .state-pill.alert')),
    eventRows: [...document.querySelectorAll('.gear-event-row')].map(d => ({ text: d.textContent.trim().replace(/\\s+/g, ' '), cls: d.className })),
    noEvent: q('.gear-no-event'),
    metrics: [...document.querySelectorAll('.gear-metrics > div')].map(d => d.textContent.trim().replace(/\\s+/g, ' ')),
    records: document.querySelectorAll('.alert-row').length,
    evidenceCards: document.querySelectorAll('.gear-evidence-grid .gear-evidence-card, .evidence-frame-list a').length,
    evidenceLoaded: [...document.querySelectorAll('.gear-evidence-grid img, .evidence-frame-list img')].filter(img => img.complete && img.naturalWidth > 0).length,
    detailText: q('.detail-panel')?.slice(0, 1400) ?? null,
    focusCard: q('.focus-card'),
    toast: q('.toast'),
  };
})()
"""


def click_button_by_text(cdp: CDP, selector: str, text: str) -> None:
    clicked = cdp.evaluate(f"""(() => {{
          const b = [...document.querySelectorAll({json.dumps(selector)})].find(x => x.textContent.includes({json.dumps(text)}));
          if (!b) return false;
          b.click();
          return true;
        }})()""")
    if not clicked:
        raise RuntimeError(f"找不到按钮：{selector} / {text}")


def set_select_value(cdp: CDP, value: str) -> None:
    changed = cdp.evaluate(f"""(() => {{
          const select = document.querySelector('.gear-panel select');
          if (!select) return false;
          const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set;
          setter.call(select, {json.dumps(value)});
          select.dispatchEvent(new Event('change', {{ bubbles: true }}));
          return true;
        }})()""")
    if not changed:
        raise RuntimeError("找不到齿轮视频下拉框")


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    # Make sure the valve scene is the active scene (backend selects the newest scene.json).
    os.utime(ROOT / "data" / "scenes" / "iris2-zoneA-valve" / "scene.json", None)
    proc = launch_chrome()
    cdp = None
    report: dict = {
        "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "checks": {},
        "screenshots": [],
    }
    try:
        cdp = CDP(get_ws_url())
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        cdp.call("Log.enable")
        cdp.call("Network.enable")
        cdp.call(
            "Emulation.setDeviceMetricsOverride",
            {"width": 1600, "height": 1000, "deviceScaleFactor": 1, "mobile": False},
        )
        cdp.call("Page.navigate", {"url": f"{BASE}/"})
        cdp.wait_js(
            "Boolean(document.querySelector('.scene-id-chip') && document.querySelector('[data-camera]'))",
            30,
            "场景加载",
        )
        cdp.wait_js(
            "Boolean(document.querySelector('.gear-panel') && document.querySelector('.vggt-filter-panel'))",
            20,
            "新增面板渲染",
        )
        report["scene_id"] = cdp.evaluate(
            "document.querySelector('.scene-id-chip')?.textContent ?? ''"
        )
        report["viewport_visibility"] = cdp.evaluate(
            "({hidden: document.hidden, vis: document.visibilityState, w: innerWidth, h: innerHeight})"
        )

        # ---------------- VGGT tunable cloud ----------------
        click_button_by_text(cdp, ".layer-button", "VGGT")
        cdp.wait_js(
            "document.querySelector('[data-camera]')?.dataset?.vggtVisible === '218901'",
            25,
            "均衡预设点数",
        )
        balanced = cdp.evaluate(VGGT_STATS_JS)
        cdp.wait_js(
            "Number(document.querySelector('[data-camera]')?.dataset?.markers ?? 0) >= 0"
        )
        report["checks"]["vggt_balanced"] = balanced
        report["screenshots"].append(cdp.screenshot("01_vggt_balanced.png"))

        loads_before = cdp.candidate_data_requests
        presets = {}
        for label, expected in (
            ("完整", "812224"),
            ("去噪", "121244"),
            ("均衡", "218901"),
        ):
            click_button_by_text(cdp, ".vggt-presets button", label)
            cdp.wait_js(
                f"document.querySelector('[data-camera]')?.dataset?.vggtVisible === '{expected}'",
                15,
                f"{label}点数 {expected}",
            )
            presets[label] = cdp.evaluate(VGGT_STATS_JS)
        report["checks"]["vggt_presets"] = presets
        report["checks"]["vggt_preset_fetches_during_switching"] = (
            cdp.candidate_data_requests - loads_before
        )

        # custom slider and cache reuse
        cdp.evaluate("""(() => {
              const input = document.querySelectorAll('.vggt-sliders input')[0];
              const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
              setter.call(input, '12');
              input.dispatchEvent(new Event('input', { bubbles: true }));
            })()""")
        cdp.wait_js(
            "document.querySelector('[data-camera]')?.dataset?.vggtPreset === 'custom'",
            10,
            "自定义参数生效",
        )
        report["checks"]["vggt_custom_12pct"] = cdp.evaluate(VGGT_STATS_JS)

        # reset to balanced, select historical valve record, then switch to complete
        click_button_by_text(cdp, ".vggt-presets button", "均衡")
        cdp.wait_js(
            "document.querySelector('[data-camera]')?.dataset?.vggtVisible === '218901'",
            10,
            "恢复均衡",
        )
        selected = cdp.evaluate("""(() => {
              const row = [...document.querySelectorAll('.alert-row')].find(r => r.textContent.includes('IRIS-A-阀门-18'));
              if (!row) return false;
              row.click();
              return true;
            })()""")
        if not selected:
            raise RuntimeError("未找到历史记录 IRIS-A-阀门-18")
        cdp.wait_js(
            "document.querySelector('[data-camera]')?.dataset?.markers === '3'",
            15,
            "历史VGGT标记绘制",
        )
        await_none = cdp.wait_js(
            "document.querySelector('.location-row')?.textContent?.includes('-0.417, 1.420, 2.381')",
            10,
            "历史坐标显示",
        )
        balance_with_marker = cdp.evaluate(VGGT_STATS_JS)
        click_button_by_text(cdp, ".vggt-presets button", "完整")
        cdp.wait_js(
            "document.querySelector('[data-camera]')?.dataset?.vggtVisible === '812224'",
            15,
            "完整模式点数",
        )
        cdp.wait_js(
            "document.querySelector('[data-camera]')?.dataset?.markers === '3'",
            15,
            "完整模式标记保持",
        )
        full_with_marker = cdp.evaluate(VGGT_STATS_JS)
        report["checks"]["vggt_marker_stability"] = {
            "balanced": balance_with_marker,
            "complete": full_with_marker,
            "coordinate_unchanged": balance_with_marker.get("coord")
            == full_with_marker.get("coord"),
            "markers_unchanged": balance_with_marker.get("markers")
            == full_with_marker.get("markers"),
        }
        report["screenshots"].append(cdp.screenshot("02_vggt_complete_with_marker.png"))
        # Keep balanced for the rest of the demo
        click_button_by_text(cdp, ".vggt-presets button", "均衡")
        cdp.wait_js(
            "document.querySelector('[data-camera]')?.dataset?.vggtVisible === '218901'",
            10,
            "恢复均衡(2)",
        )

        # ---------------- Gear normal dip -> alert -> evidence -> recovery ----------------
        def collect_runs():
            return cdp.evaluate(
                "(async () => (await (await fetch('/api/gear/runs')).json()).map(r => ({id: r.id, video_id: r.video_id, events: r.summary?.event_count ?? null})))()"
            )

        runs_before = collect_runs()
        set_select_value(cdp, "gear_normal_dip_recover")
        cdp.wait_js(
            "document.querySelector('.gear-panel select')?.value === 'gear_normal_dip_recover'",
            8,
        )
        cdp.wait_js(
            "document.querySelector('.gear-panel video')?.duration >= 15.9",
            15,
            "正常视频元数据",
        )
        click_button_by_text(
            cdp, ".gear-actions button.primary-action", "开始分析并开始演示"
        )
        cdp.wait_js(
            "document.querySelectorAll('.gear-event-row').length >= 1",
            30,
            "正常视频分析完成",
        )
        cdp.wait_js(
            "(document.querySelector('.gear-panel video')?.currentTime ?? 0) > 0.6",
            15,
            "正常视频开始播放",
        )
        cdp.wait_js(
            "(document.querySelector('.gear-panel video')?.currentTime ?? 0) >= 6.2",
            20,
            "播放到降速告警段",
        )
        # pause for a deterministic alert-state snapshot
        cdp.evaluate("document.querySelector('.gear-panel video').pause()")
        time.sleep(0.6)
        cdp.wait_js("document.querySelector('.gear-panel video')?.paused === true", 5)
        normal_alert = cdp.evaluate(GEAR_STATE_JS)
        runs_after_normal = collect_runs()
        report["checks"]["gear_normal_alert"] = {
            "state": normal_alert,
            "new_runs": len(runs_after_normal) - len(runs_before),
        }
        report["screenshots"].append(cdp.screenshot("03_gear_normal_alert.png"))

        # click event row -> seek to alert time, open evidence
        cdp.evaluate("document.querySelector('.gear-event-row')?.click()")
        cdp.wait_js(
            "Math.abs((document.querySelector('.gear-panel video')?.currentTime ?? 0) - 5.733) < 0.3",
            8,
            "事件跳转到告警时间",
        )
        cdp.wait_js(
            "document.querySelectorAll('.gear-evidence-grid img, .evidence-frame-list img').length >= 4",
            10,
            "证据帧加载",
        )
        cdp.wait_js(
            "[...document.querySelectorAll('.gear-evidence-grid img, .evidence-frame-list img')].some(img => img.complete && img.naturalWidth > 0)",
            10,
            "证据图片解码",
        )
        cdp.wait_js(
            "document.querySelector('.detail-panel')?.textContent?.includes('告警类型')",
            10,
            "齿轮记录详情",
        )
        time.sleep(0.8)
        event_detail = cdp.evaluate(GEAR_STATE_JS)
        report["checks"]["gear_event_detail"] = event_detail
        report["screenshots"].append(cdp.screenshot("04_gear_alert_evidence.png"))

        # click live overlay -> focus device + scroll panel (same handler as 3D gear click)
        cdp.evaluate("document.querySelector('.gear-live')?.click()")
        cdp.wait_js(
            "document.querySelector('.toast')?.textContent?.includes('已定位台架设备 GEAR-BENCH-01')",
            6,
            "点击设备浮层定位台架",
        )
        time.sleep(0.5)
        report["checks"]["gear_live_click_toast"] = cdp.evaluate(
            "document.querySelector('.toast')?.textContent?.trim() ?? null"
        )

        # review status toggle via detail button
        review_clicked = cdp.evaluate("""(() => {
              const b = document.querySelector('.detail-panel .review-button');
              if (!b) return null;
              const text = b.textContent.trim();
              b.click();
              return text;
            })()""")
        report["checks"]["gear_review_button"] = review_clicked
        cdp.wait_js(
            "document.querySelector('.detail-panel .review-button')?.textContent?.includes('改回待复核')",
            10,
            "复核状态写入",
        )
        report["checks"]["gear_review_detail"] = cdp.evaluate(GEAR_STATE_JS).get(
            "detailText"
        )

        # Replay: clear current display state, history stays
        records_before_replay = cdp.evaluate(
            "document.querySelectorAll('.alert-row').length"
        )
        click_button_by_text(cdp, ".gear-actions button.tool-button", "重播")
        cdp.wait_js(
            "document.querySelector('[data-camera]')?.dataset?.gear?.split('|')[3] === '0'",
            10,
            "重播清除高亮",
        )
        cdp.wait_js(
            "(document.querySelector('.gear-panel video')?.currentTime ?? 0) > 0.4",
            10,
            "重播重新播放",
        )
        replay_state = cdp.evaluate(GEAR_STATE_JS)
        report["checks"]["gear_replay"] = {
            "state": replay_state,
            "records_before": records_before_replay,
            "records_after": replay_state.get("records"),
            "event_rows_kept": len(replay_state.get("eventRows") or []),
        }

        # Idempotent re-analysis of the same video + config
        runs_before_rerun = collect_runs()
        click_button_by_text(
            cdp, ".gear-actions button.primary-action", "开始分析并开始演示"
        )
        time.sleep(3.5)
        runs_after_rerun = collect_runs()
        report["checks"]["gear_idempotent_rerun"] = {
            "runs_before": len(runs_before_rerun),
            "runs_after": len(runs_after_rerun),
            "same_top_run": (
                runs_before_rerun[0]["id"] == runs_after_rerun[0]["id"]
                if runs_after_rerun and runs_before_rerun
                else None
            ),
        }
        # let it reach recovery (~11.2s) and check normal state clears highlight
        cdp.wait_js(
            "(document.querySelector('.gear-panel video')?.currentTime ?? 0) >= 11.9",
            25,
            "播放到恢复后",
        )
        recovery_state = cdp.evaluate(GEAR_STATE_JS)
        report["checks"]["gear_recovered"] = recovery_state
        report["screenshots"].append(cdp.screenshot("05_gear_recovered.png"))

        # ---------------- Gear occlusion / blur sample ----------------
        set_select_value(cdp, "gear_short_occlusion")
        cdp.wait_js(
            "document.querySelector('.gear-panel select')?.value === 'gear_short_occlusion'",
            8,
        )
        cdp.wait_js(
            "document.querySelector('.gear-panel video')?.duration >= 13.9 && (document.querySelector('.gear-panel video')?.currentTime ?? 9) < 0.2",
            20,
            "遮挡视频重置",
        )
        click_button_by_text(
            cdp, ".gear-actions button.primary-action", "开始分析并开始演示"
        )
        cdp.wait_js(
            "document.querySelector('.gear-panel video')?.currentTime > 0.5 && !document.querySelector('.gear-panel video')?.paused",
            25,
            "遮挡视频开始播放",
        )
        cdp.wait_js(
            "(document.querySelector('.gear-panel video')?.currentTime ?? 0) >= 5.0",
            20,
            "播放到遮挡段",
        )
        cdp.evaluate("document.querySelector('.gear-panel video').pause()")
        time.sleep(0.7)
        occluded_t = cdp.evaluate(
            "Number((document.querySelector('.gear-panel video')?.currentTime ?? 0).toFixed(3))"
        )
        if not (4.2 <= occluded_t <= 6.1):
            raise RuntimeError(f"遮挡截图时间点不在遮挡窗内：{occluded_t}")
        occlusion_state = cdp.evaluate(GEAR_STATE_JS)
        report["checks"]["gear_occlusion"] = occlusion_state
        report["screenshots"].append(
            cdp.screenshot("06_gear_occlusion_unmeasurable.png")
        )

        # ---------------- Gear visible stop sample ----------------
        set_select_value(cdp, "gear_visible_stop")
        cdp.wait_js(
            "document.querySelector('.gear-panel select')?.value === 'gear_visible_stop'",
            8,
        )
        cdp.wait_js(
            "document.querySelector('.gear-panel video')?.duration >= 11.9 && (document.querySelector('.gear-panel video')?.currentTime ?? 9) < 0.2",
            20,
            "停止视频重置",
        )
        click_button_by_text(
            cdp, ".gear-actions button.primary-action", "开始分析并开始演示"
        )
        cdp.wait_js(
            "document.querySelector('.gear-panel video')?.currentTime > 0.5 && !document.querySelector('.gear-panel video')?.paused",
            25,
            "停止视频开始播放",
        )
        cdp.wait_js(
            "(document.querySelector('.gear-panel video')?.currentTime ?? 0) >= 8.6",
            20,
            "播放到可观测停止段",
        )
        cdp.evaluate("document.querySelector('.gear-panel video').pause()")
        time.sleep(0.7)
        stop_state = cdp.evaluate(GEAR_STATE_JS)
        report["checks"]["gear_visible_stop"] = stop_state
        report["screenshots"].append(cdp.screenshot("07_gear_visible_stop.png"))

        # collect run details for quantitative acceptance values
        runs_final = collect_runs()
        details = []
        for item in runs_final[:6]:
            detail = cdp.evaluate(
                f"(async () => await (await fetch('/api/gear/runs/{item['id']}')).json())()"
            )
            details.append(
                {
                    "id": detail.get("id"),
                    "video_id": detail.get("video_id"),
                    "events": [
                        {
                            "type": e.get("type"),
                            "onset_time_s": e.get("onset_time_s"),
                            "alert_time_s": e.get("alert_time_s"),
                            "end_time_s": e.get("end_time_s"),
                            "recovery_time_s": e.get("recovery_time_s"),
                            "recovered": e.get("recovered"),
                            "measured_rpm_median": e.get("measured_rpm_median"),
                            "record_id": e.get("record_id"),
                            "review_status": e.get("review_status"),
                        }
                        for e in detail.get("events", [])
                    ],
                    "summary": detail.get("summary"),
                    "synthetic_self_check": detail.get("synthetic_self_check"),
                    "accuracy": detail.get("accuracy"),
                }
            )
        report["checks"]["run_details"] = details
        report["console_errors"] = cdp.console_errors
        report["uncaught_exceptions"] = cdp.exceptions
        report["candidate_data_requests_total"] = cdp.candidate_data_requests
        report["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")

        result_path = OUT_DIR / "acceptance_result.json"
        result_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(
            json.dumps(
                {
                    "result_path": str(result_path),
                    "console_errors": cdp.console_errors,
                    "exceptions": cdp.exceptions,
                },
                ensure_ascii=False,
            )
        )
        return 0
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        if cdp is not None:
            report["console_errors"] = cdp.console_errors
            report["uncaught_exceptions"] = cdp.exceptions
            try:
                report["screenshots"].append(cdp.screenshot("99_failure.png"))
                report["failure_dom"] = cdp.evaluate(
                    "({state: (() => { const h = document.querySelector('[data-camera]'); return h ? {...h.dataset} : null; })(), text: document.body.innerText.slice(0, 2000), toast: document.querySelector('.toast')?.textContent ?? null})"
                )
            except Exception:
                pass
        (OUT_DIR / "acceptance_result.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(
            json.dumps(
                {
                    "error": report["error"],
                    "console_errors": report.get("console_errors"),
                    "exceptions": report.get("uncaught_exceptions"),
                },
                ensure_ascii=False,
            )
        )
        return 1
    finally:
        if cdp is not None:
            cdp.close()
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        shutil.rmtree(PROFILE_DIR, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
