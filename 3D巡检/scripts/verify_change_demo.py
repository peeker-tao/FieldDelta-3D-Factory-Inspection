"""Browser acceptance check for two-period factory change inspection.

Drives headless Chrome over CDP against http://127.0.0.1:8000/ and performs the
same user-facing flow as the demo: 选择两期 → 检查采集信息 → 分析 → 点击变化区域
→ 回看两期证据 → 保存复核/移位配对 → 再次提交验证不重复 → 历史重开.
Saves screenshots + same-view comparison images + acceptance_result.json under
data/verification/change/.
"""

from __future__ import annotations

import base64
import json
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path

from websockets.sync.client import connect

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "data" / "verification" / "change"
PROFILE_DIR = ROOT / "data" / "_chrome_cdp_change_profile"
CHROME_CANDIDATES = [
    Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
]
BASE = "http://127.0.0.1:8000"
PORT = 9223


class CDP:
    def __init__(self, ws_url: str) -> None:
        self.ws = connect(ws_url, max_size=64 * 1024 * 1024)
        self.next_id = 0
        self.console_errors: list[str] = []
        self.exceptions: list[str] = []
        self.failed_responses: list[dict] = []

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
        elif method == "Network.responseReceived":
            response = params.get("response", {})
            status = int(response.get("status") or 0)
            url = str(response.get("url") or "")
            if status >= 400 and "favicon" not in url:
                self.failed_responses.append({"status": status, "url": url})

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

    def wait_js(self, expression: str, timeout: float = 25.0, desc: str = ""):
        deadline = time.time() + timeout
        last_error = None
        while time.time() < deadline:
            try:
                value = self.evaluate(expression)
                if value:
                    return value
            except Exception as exc:
                last_error = exc
            time.sleep(0.2)
        raise TimeoutError(f"等待超时：{desc or expression}（最后错误：{last_error}）")

    def screenshot(self, name: str) -> str:
        result = self.call("Page.captureScreenshot", {"format": "png"})
        path = OUT_DIR / name
        path.write_bytes(base64.b64decode(result["data"]))
        return str(path.relative_to(ROOT)).replace("\\", "/")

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


STATE_JS = r"""
(() => {
  const host = document.querySelector('.change-scene-host');
  const q = (s) => document.querySelector(s)?.textContent?.trim().replace(/\s+/g, ' ') ?? null;
  const selects = [...document.querySelectorAll('.change-panel .change-row select')].map((s) => s.value);
  const activeNav = document.querySelector('.nav-item.active')?.textContent?.trim() ?? null;
  const title = document.querySelector('.change-result .change-section-title')?.textContent?.trim().replace(/\s+/g, ' ') ?? null;
  const primary = document.querySelector('.change-actions button.primary-action');
  return {
    mode: activeNav,
    selects,
    stationId: selects[0] ?? null,
    baselineId: selects[1] ?? null,
    rescanId: selects[2] ?? null,
    clouds: host?.dataset?.changeClouds ?? null,
    regionsCount: host?.dataset?.changeRegions ?? null,
    selected: host?.dataset?.changeSelected ?? null,
    view: host?.dataset?.changeView ?? null,
    camera: host?.dataset?.changeCamera ?? null,
    target: host?.dataset?.changeTarget ?? null,
    resultTitle: title,
    resultId: (title || '').match(/ChangeRun-\d+-[0-9a-f]+/)?.[0] ?? null,
    resultMeta: q('.change-result-meta'),
    summaryChips: [...document.querySelectorAll('.change-summary-chips .chip')].map((d) => d.textContent.trim().replace(/\s+/g, ' ')),
    regionRows: [...document.querySelectorAll('.change-region-row')].map((r) => ({
      id: r.dataset.regionId ?? null,
      text: r.textContent.trim().replace(/\s+/g, ' '),
      cls: r.className,
    })),
    markers: [...document.querySelectorAll('.change-change-marker')].map((m) => ({
      id: m.dataset.changeRegion ?? null,
      text: m.textContent.trim().replace(/\s+/g, ' '),
      cls: m.className,
    })),
    detailTitle: q('.change-region-detail .change-region-title'),
    detailText: q('.change-region-detail')?.slice(0, 1600) ?? null,
    detailPill: q('.change-region-detail .change-review-pill'),
    pendingNote: q('.change-pending-note'),
    pairText: q('.change-pair-box'),
    focusCard: q('.change-focus-card'),
    evidenceImgs: [...document.querySelectorAll('.change-evidence-grid img')].map((img) => ({
      src: img.getAttribute('src'),
      ok: img.complete && img.naturalWidth > 0,
    })),
    evidenceMeta: q('.change-evidence-meta'),
    history: [...document.querySelectorAll('.change-history-row')].map((r) => r.textContent.trim().replace(/\s+/g, ' ')),
    precheck: q('.change-precheck'),
    precheckOk: Boolean(document.querySelector('.change-precheck.ok')),
    precheckIssues: [...document.querySelectorAll('.change-precheck .change-issue-list li, .change-precheck .change-warning-list li')].map((li) => li.textContent.trim().replace(/\s+/g, ' ')),
    progress: q('.change-progress'),
    progressStage: q('.change-progress-head span'),
    progressPercent: q('.change-progress-head b'),
    failure: q('.change-failure'),
    empty: q('.change-empty'),
    toast: q('.toast'),
    primaryText: primary?.textContent?.trim().replace(/\s+/g, ' ') ?? null,
    primaryDisabled: primary?.disabled ?? null,
    sideMeta: [...document.querySelectorAll('.change-side-meta .meta-grid > div')].map((d) => d.textContent.trim().replace(/\s+/g, ' ')),
    captureCards: [...document.querySelectorAll('.change-capture-card')].map((d) => d.textContent.trim().replace(/\s+/g, ' ')),
    stationNote: q('.change-station-note'),
    pendingRescan: q('.change-pending-rescan'),
    pendingRescanFiles: [...document.querySelectorAll('.change-pending-rescan code')].map((d) => d.textContent.trim()),
    calibration: q('.change-calibration'),
    comparisonChip: [...document.querySelectorAll('.change-summary-chips .chip')].map((d) => d.textContent.trim().replace(/\s+/g, ' ')).filter((t) => t.startsWith('类型')),
    sceneChip: q('.scene-overlay.scene-bottom-left'),
    legend: q('.change-legend'),
    footer: q('.scene-footer'),
    markerCount: document.querySelectorAll('.change-change-marker').length,
    recordCount: document.querySelectorAll('.alert-row').length,
  };
})()
"""


def change_state(cdp: CDP) -> dict:
    return cdp.evaluate(STATE_JS)


def click_text(cdp: CDP, selector: str, text: str) -> None:
    clicked = cdp.evaluate(f"""(() => {{
          const b = [...document.querySelectorAll({json.dumps(selector)})].find(x => (x.textContent || '').includes({json.dumps(text)}));
          if (!b) return false;
          b.click();
          return true;
        }})()""")
    if not clicked:
        raise RuntimeError(f"找不到按钮：{selector} / {text}")


def wait_idle(cdp: CDP, timeout: float = 25.0) -> dict:
    """Wait until submission finishes and progress shows completion (or failure)."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        state = change_state(cdp)
        submitting = (state.get("primaryText") or "").find("两期比对中") >= 0
        done_progress = (state.get("progressStage") or "") in (
            "完成",
            "比对完成",
        ) or "100%" in (state.get("progressPercent") or "")
        if not submitting and (done_progress or state.get("failure")):
            return state
        time.sleep(0.25)
    state = change_state(cdp)
    raise TimeoutError(
        f"等待比对完成超时：{state.get('primaryText')} / {state.get('progress')}"
    )


def run_and_wait(cdp: CDP, expected_rescan: str, timeout: float = 40.0) -> dict:
    # Select rescan capture via the quick demo button matching expected capture id.
    demo = cdp.evaluate(f"""(() => {{
          const b = [...document.querySelectorAll('.change-demo-buttons button')].find(x => (x.title || '').includes({json.dumps(expected_rescan)}));
          if (!b) return false;
          b.click();
          return true;
        }})()""")
    if not demo:
        raise RuntimeError(f"找不到演示复扫按钮：{expected_rescan}")
    cdp.wait_js(
        f"""(() => {{
          const selects = [...document.querySelectorAll('.change-panel .change-row select')];
          return selects[selects.length - 1]?.value === {json.dumps(expected_rescan)};
        }})()""",
        8,
        f"选择复扫期 {expected_rescan}",
    )
    state = change_state(cdp)
    previous_run_id = state.get("resultId")
    # Force an explicit precheck then start.
    click_text(cdp, ".change-actions button.tool-button", "检查采集信息")
    time.sleep(0.35)
    cdp.wait_js(
        """(() => {
          const btn = document.querySelector('.change-actions button.tool-button');
          return btn && !btn.querySelector('.spin') && Boolean(document.querySelector('.change-precheck'));
        })()""",
        20,
        "预检完成",
    )
    precheck_state = change_state(cdp)
    if not precheck_state.get("precheckOk"):
        raise RuntimeError(f"预检未通过：{precheck_state.get('precheck')}")
    click_text(cdp, ".change-actions button.primary-action", "开始两期比对")
    if previous_run_id:
        cdp.wait_js(
            f"document.querySelector('.change-result .change-section-title')?.textContent?.includes({json.dumps(previous_run_id)}) === false",
            8,
            "新比对运行开始",
        )
    else:
        cdp.wait_js(
            "Boolean(document.querySelector('.change-result .change-section-title'))",
            15,
            "比对结果出现",
        )
    final = wait_idle(cdp, timeout)
    return {"precheck": precheck_state, "final": final}


def wait_region_ready(cdp: CDP, timeout: float = 25.0) -> dict:
    cdp.wait_js(
        """(() => {
          const host = document.querySelector('.change-scene-host');
          if (!host) return false;
          const clouds = host.dataset.changeClouds || '';
          const rows = document.querySelectorAll('.change-region-row').length;
          const imgs = [...document.querySelectorAll('.change-evidence-grid img')];
          const loaded = imgs.length >= 5 && imgs.every((img) => img.complete && img.naturalWidth > 0);
          return clouds === '111' && rows >= 2 && loaded && Boolean(document.querySelector('.change-region-detail'));
        })()""",
        timeout,
        "变化点云/区域/证据画面加载",
    )
    return change_state(cdp)


def wait_clouds_loaded(cdp: CDP, timeout: float = 30.0) -> None:
    cdp.wait_js(
        """(() => {
          const host = document.querySelector('.change-scene-host');
          const clouds = host?.dataset?.changeClouds || '';
          return clouds.length === 3 && clouds[0] === '1' && clouds[1] === '1';
        })()""",
        timeout,
        "基准期/复扫期点云加载",
    )


def select_region_row(cdp: CDP, region_id: str) -> dict:
    before = change_state(cdp)
    clicked = cdp.evaluate(f"""(() => {{
          const row = document.querySelector('.change-region-row[data-region-id={json.dumps(region_id)}]');
          if (!row) return false;
          row.click();
          return true;
        }})()""")
    if not clicked:
        raise RuntimeError(f"找不到候选区域行：{region_id}")
    cdp.wait_js(
        f"document.querySelector('.change-scene-host')?.dataset?.changeSelected === {json.dumps(region_id)}",
        8,
        f"选中区域 {region_id}",
    )
    return before


def wait_detail(cdp: CDP, region_id: str, timeout: float = 10.0) -> None:
    cdp.wait_js(
        f"""(() => {{
          const title = document.querySelector('.change-region-detail .change-region-title');
          const buttons = [...document.querySelectorAll('.change-review-actions button')];
          return Boolean(title && (title.textContent || '').includes({json.dumps(region_id)}))
            && buttons.length >= 3 && buttons.every((b) => !b.disabled);
        }})()""",
        timeout,
        f"区域详情与复核按钮就绪 {region_id}",
    )


def download(url_path: str, target_name: str) -> str:
    full = url_path if url_path.startswith("http") else BASE + url_path
    with urllib.request.urlopen(full, timeout=20) as response:
        data = response.read()
    path = OUT_DIR / target_name
    path.write_bytes(data)
    return str(path.relative_to(ROOT)).replace("\\", "/")


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    proc = launch_chrome()
    cdp = None
    report: dict = {
        "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "data_declaration": "工位 toolbox-station-01 的 T0/T1/T2/T3 均为合成移位样例（程序化生成点云与照片，非实测复扫），仅用于流程演示、阈值标定与回归；IRIS LiDAR 与 VGGT 为同一期真实资产，标为“同一期几何对照”；真实工位三期独立复扫待补采，真实工位验收项为待验收。",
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
            "页面/单期场景加载",
        )
        # Keep baseline single-period entry facts before switching modes.
        single_entry = cdp.evaluate("""({
              navItems: [...document.querySelectorAll('.nav-item')].map((b) => b.textContent.trim().replace(/\\s+/g, ' ')),
              hasScene: Boolean(document.querySelector('[data-camera]')),
              hasGearPanel: Boolean(document.querySelector('.gear-panel')),
              hasVggtPanel: Boolean(document.querySelector('.vggt-filter-panel')),
            })""")
        report["checks"]["single_period_entry"] = single_entry

        # ---------------- Change inspection entry ----------------
        click_text(cdp, ".nav-item", "变化巡检")
        cdp.wait_js(
            "Boolean(document.querySelector('.change-panel') && document.querySelector('.change-scene-host'))",
            15,
            "变化巡检面板渲染",
        )
        wait_clouds_loaded(cdp)
        initial = change_state(cdp)
        report["checks"]["change_mode_initial"] = initial
        report["checks"]["source_labels_initial"] = {
            "station_note": initial.get("stationNote"),
            "capture_cards": initial.get("captureCards"),
            "pending_rescan": initial.get("pendingRescan"),
            "has_station_id_in_cards": all(
                "工位编号" in (card or "")
                for card in (initial.get("captureCards") or [])
            ),
            "has_source_in_cards": all(
                "数据来源" in (card or "")
                for card in (initial.get("captureCards") or [])
            ),
            "has_acquired_at_in_cards": all(
                "采集时间" in (card or "")
                for card in (initial.get("captureCards") or [])
            ),
            "has_independent_rescan_in_cards": all(
                "是否独立复扫" in (card or "")
                for card in (initial.get("captureCards") or [])
            ),
            "t2_labelled_synthetic_shift": not any(
                "真实变化样例" in (card or "")
                for card in (initial.get("captureCards") or [])
            ),
        }
        if not all(
            report["checks"]["source_labels_initial"][key]
            for key in (
                "has_station_id_in_cards",
                "has_source_in_cards",
                "has_acquired_at_in_cards",
                "has_independent_rescan_in_cards",
                "t2_labelled_synthetic_shift",
            )
        ):
            raise RuntimeError(
                f"采集卡片数据来源标注不完整：{report['checks']['source_labels_initial']}"
            )
        report["screenshots"].append(cdp.screenshot("01_change_entry_overlay.png"))

        # ---------------- T1 static rescan: 0 false alarms ----------------
        t1 = run_and_wait(cdp, "T1-static-A")
        t1_state = t1["final"]
        cdp.wait_js(
            "Boolean(document.querySelector('.change-empty')) && document.querySelector('.change-scene-host')?.dataset?.changeRegions === '0'",
            15,
            "T1 静止复扫 0 候选",
        )
        t1_final = change_state(cdp)
        report["checks"]["t1_static_rescan"] = {
            "precheck": t1["precheck"].get("precheck"),
            "summary_chips": t1_final.get("summaryChips"),
            "result_meta": t1_final.get("resultMeta"),
            "region_rows": t1_final.get("regionRows"),
            "empty": t1_final.get("empty"),
            "clouds": t1_final.get("clouds"),
            "duration_ms": None,
        }
        # Extract duration from the run detail API.
        run_id_t1 = t1_final.get("resultId")
        if run_id_t1:
            detail_t1 = cdp.evaluate(
                f"(async () => await (await fetch('/api/changes/runs/{run_id_t1}')).json())()"
            )
            report["checks"]["t1_static_rescan"]["run_id"] = run_id_t1
            report["checks"]["t1_static_rescan"]["duration_ms"] = detail_t1.get(
                "summary", {}
            ).get("duration_ms")
            report["checks"]["t1_static_rescan"]["registration"] = detail_t1.get(
                "registration"
            )
            report["checks"]["t1_static_rescan"]["summary"] = detail_t1.get("summary")
        report["screenshots"].append(cdp.screenshot("02_t1_static_no_false_alarm.png"))

        # Save the T0→T1 calibrated parameter set as the station formal thresholds.
        cdp.wait_js(
            "Boolean(document.querySelector('[data-action=\"save-thresholds\"]'))",
            10,
            "正式阈值保存按钮出现",
        )
        click_text(cdp, "[data-action='save-thresholds']", "保存当前参数为正式阈值")
        cdp.wait_js(
            "Boolean(document.querySelector('.change-calibration')?.textContent?.includes('正式阈值（T0→T1 标定）'))",
            15,
            "正式阈值写入并显示",
        )
        time.sleep(0.4)
        threshold_save_state = change_state(cdp)
        catalog_after_calibration = cdp.evaluate(
            "(async () => await (await fetch('/api/changes/catalog')).json())()"
        )
        toolbox_after = next(
            item
            for item in catalog_after_calibration["stations"]
            if item["id"] == "toolbox-station-01"
        )
        report["checks"]["t1_threshold_calibration"] = {
            "button_label": threshold_save_state.get("calibration"),
            "toast": threshold_save_state.get("toast"),
            "formal_params": toolbox_after.get("formal_params"),
            "threshold_calibration": toolbox_after.get("threshold_calibration"),
        }
        if not toolbox_after.get("formal_params") or not toolbox_after.get(
            "threshold_calibration"
        ):
            raise RuntimeError("T0→T1 正式阈值未保存到工位注册表")
        report["screenshots"].append(cdp.screenshot("02b_t1_formal_thresholds.png"))

        # ---------------- T2 moved toolbox: 1 added + 1 removed ----------------
        t2 = run_and_wait(cdp, "T2-moved-B")
        t2_final = wait_region_ready(cdp)
        run_id_t2 = t2_final.get("resultId")
        detail_t2 = cdp.evaluate(
            f"(async () => await (await fetch('/api/changes/runs/{run_id_t2}')).json())()"
        )
        added_t2 = next(
            item for item in detail_t2["regions"] if item["kind"] == "added"
        )
        removed_t2 = next(
            item for item in detail_t2["regions"] if item["kind"] == "removed"
        )
        report["checks"]["t2_moved_toolbox"] = {
            "run_id": run_id_t2,
            "comparison": detail_t2.get("comparison"),
            "comparison_label": detail_t2.get("comparison_label"),
            "independent_rescan": detail_t2.get("independent_rescan"),
            "capture_cards": t2_final.get("captureCards"),
            "summary": detail_t2.get("summary"),
            "registration": {
                "mode": detail_t2["registration"].get("mode"),
                "quality": detail_t2["registration"].get("quality"),
                "p90_m": detail_t2["registration"].get("residuals", {}).get("p90_m"),
                "median_m": detail_t2["registration"]
                .get("residuals", {})
                .get("median_m"),
                "threshold_p90_m": detail_t2["registration"].get(
                    "quality_threshold_p90_m"
                ),
                "note": detail_t2["registration"].get("note"),
            },
            "regions": [
                {
                    "id": region["id"],
                    "kind": region["kind"],
                    "label": region["label"],
                    "center_m": region["center_m"],
                    "min_m": region["min_m"],
                    "max_m": region["max_m"],
                    "voxel_count": region["voxel_count"],
                    "params": region["params"],
                    "review_status": region["review_status"],
                    "pending_review": region["pending_review"],
                    "visibility": region["visibility"],
                    "record_id": region.get("record_id"),
                    "evidence": region.get("evidence"),
                }
                for region in detail_t2["regions"]
            ],
            "summary_chips": t2_final.get("summaryChips"),
            "region_rows": t2_final.get("regionRows"),
            "markers": t2_final.get("markers"),
            "legend": t2_final.get("legend"),
            "side_meta": t2_final.get("sideMeta"),
            "evidence_imgs": t2_final.get("evidenceImgs"),
            "focus_card": t2_final.get("focusCard"),
        }
        report["screenshots"].append(cdp.screenshot("03_t2_change_overlay.png"))
        report["checks"]["t2_moved_toolbox"]["comparison_chip"] = t2_final.get(
            "comparisonChip"
        )
        report["checks"]["t2_moved_toolbox"]["result_meta"] = t2_final.get("resultMeta")
        report["checks"]["t2_moved_toolbox"]["region_click_evidence"] = None
        if (detail_t2.get("comparison") or {}).get("label") != "合成移位样例":
            raise RuntimeError(
                f"T2 合成移位样例标注错误：{detail_t2.get('comparison')}"
            )
        if detail_t2.get("independent_rescan") is not False:
            raise RuntimeError("合成样例不应被标为独立复扫")
        t2_meta = t2_final.get("resultMeta") or ""
        for needle in (
            "比对类型：合成移位样例",
            "工位编号",
            "是否独立复扫",
            "基准期：",
            "复扫期：",
        ):
            if needle not in t2_meta:
                raise RuntimeError(f"T2 结果栏缺少数据来源字段 {needle}：{t2_meta}")

        # Export the same-view before/after/overlay evidence images of the added region.
        evidence = added_t2["evidence"]
        report["comparison_images"] = {
            "baseline": download(
                evidence["baseline_image_url"], "comparison_baseline.png"
            ),
            "rescan": download(evidence["rescan_image_url"], "comparison_rescan.png"),
            "overlay": download(
                evidence["overlay_image_url"], "comparison_overlay.png"
            ),
            "photos_baseline": download(
                evidence["photos_baseline"][0]["url"], "comparison_photo_baseline.png"
            ),
            "photos_rescan": download(
                evidence["photos_rescan"][0]["url"], "comparison_photo_rescan.png"
            ),
        }

        # Click region rows -> focus camera bbox + evidence bar. Auto-selection already
        # points at the added region, so click the removed one first to prove re-focusing.
        before_target = change_state(cdp).get("target")
        select_region_row(cdp, removed_t2["id"])
        cdp.wait_js(
            f"document.querySelector('.change-scene-host')?.dataset?.changeTarget !== {json.dumps(before_target)}",
            10,
            "点击消失候选后聚焦（相机目标变化）",
        )
        removed_focus = wait_region_ready(cdp)
        removed_target = removed_focus.get("target")
        select_region_row(cdp, added_t2["id"])
        cdp.wait_js(
            f"document.querySelector('.change-scene-host')?.dataset?.changeTarget !== {json.dumps(removed_target)}",
            10,
            "点击新增候选后聚焦（相机目标变化）",
        )
        time.sleep(0.4)
        focused = wait_region_ready(cdp)
        report["checks"]["region_click_focus_and_evidence"] = {
            "selected": focused.get("selected"),
            "removed_focus_selected": removed_focus.get("selected"),
            "removed_focus_target": removed_target,
            "detail_title": focused.get("detailTitle"),
            "detail_text": focused.get("detailText"),
            "focus_card": focused.get("focusCard"),
            "evidence_meta": focused.get("evidenceMeta"),
            "evidence_imgs": focused.get("evidenceImgs"),
            "target_before": before_target,
            "target_after": focused.get("target"),
            "camera_after": focused.get("camera"),
        }
        report["screenshots"].append(cdp.screenshot("04_t2_region_evidence.png"))

        # View switch keeps identical camera position/zoom.
        time.sleep(0.4)
        view_cameras = {}
        for key, label in (
            ("baseline", "基准期"),
            ("rescan", "复扫期"),
            ("overlay", "变化叠加"),
        ):
            click_text(cdp, ".change-view-switch .layer-button", label)
            cdp.wait_js(
                f"document.querySelector('.change-scene-host')?.dataset?.changeView === {json.dumps(key)}",
                8,
                f"切换视图 {label}",
            )
            time.sleep(0.3)
            current = change_state(cdp)
            view_cameras[key] = {
                "camera": current.get("camera"),
                "target": current.get("target"),
            }
        report["checks"]["view_switch_same_camera"] = {
            "views": view_cameras,
            "camera_identical": len({item["camera"] for item in view_cameras.values()})
            == 1,
            "target_identical": len({item["target"] for item in view_cameras.values()})
            == 1,
        }
        if not report["checks"]["view_switch_same_camera"]["camera_identical"]:
            raise RuntimeError(f"切换视图后相机角度/缩放发生变化：{view_cameras}")

        # Review: confirm added, mark removed as false positive, confirm move pair.
        # The script also tolerates re-running against an existing (kept) history run.
        select_region_row(cdp, added_t2["id"])
        wait_detail(cdp, added_t2["id"])
        if "确认变化" not in (change_state(cdp).get("detailPill") or ""):
            click_text(cdp, ".change-review-actions button", "确认变化")
            cdp.wait_js(
                """(() => {
                  const pill = document.querySelector('.change-region-detail .change-review-pill');
                  const buttons = [...document.querySelectorAll('.change-review-actions button')];
                  return Boolean(pill && (pill.textContent || '').includes('确认变化'))
                    && buttons.length >= 3 && buttons.every((b) => !b.disabled);
                })()""",
                12,
                "新增候选确认变化",
            )
        confirmed_state = change_state(cdp)
        select_region_row(cdp, removed_t2["id"])
        wait_detail(cdp, removed_t2["id"])
        if "判为误报" not in (change_state(cdp).get("detailPill") or ""):
            click_text(cdp, ".change-review-actions button", "判为误报")
            cdp.wait_js(
                """(() => {
                  const pill = document.querySelector('.change-region-detail .change-review-pill');
                  const buttons = [...document.querySelectorAll('.change-review-actions button')];
                  return Boolean(pill && (pill.textContent || '').includes('判为误报'))
                    && buttons.length >= 3 && buttons.every((b) => !b.disabled);
                })()""",
                12,
                "消失候选判为误报",
            )
        false_positive_state = change_state(cdp)

        select_region_row(cdp, added_t2["id"])
        wait_detail(cdp, added_t2["id"])
        has_pair_row = cdp.evaluate(
            "Boolean(document.querySelector('.change-pair-row select'))"
        )
        if has_pair_row:
            pair_selected = cdp.evaluate(f"""(() => {{
                  const select = document.querySelector('.change-pair-row select');
                  if (!select) return false;
                  const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set;
                  setter.call(select, {json.dumps(removed_t2['id'])});
                  select.dispatchEvent(new Event('change', {{ bubbles: true }}));
                  return select.value === {json.dumps(removed_t2['id'])};
                }})()""")
            if not pair_selected:
                raise RuntimeError("无法选择移位配对目标区域")
            cdp.wait_js(
                "Boolean(document.querySelector('.change-pair-row button:not([disabled])'))",
                8,
                "配对按钮可用",
            )
            click_text(cdp, ".change-pair-box button", "确认同一次移位")
            cdp.wait_js(
                "Boolean(document.querySelector('.change-pair-box')?.textContent?.includes('已确认与')) && Boolean(document.querySelector('.change-pair-box')?.textContent?.includes('中心位移'))",
                10,
                "移位配对保存",
            )
        else:
            cdp.wait_js(
                "Boolean(document.querySelector('.change-pair-box')?.textContent?.includes('已确认与')) && Boolean(document.querySelector('.change-pair-box')?.textContent?.includes('中心位移'))",
                10,
                "已有移位配对显示",
            )
        paired_state = change_state(cdp)
        pair_detail = cdp.evaluate(
            f"(async () => await (await fetch('/api/changes/runs/{run_id_t2}')).json())()"
        )
        report["checks"]["review_and_pair"] = {
            "confirmed_pill": confirmed_state.get("detailPill"),
            "false_positive_pill": false_positive_state.get("detailPill"),
            "paired_box": paired_state.get("pairText"),
            "pairs": pair_detail.get("pairs"),
            "regions_review": [
                {
                    "id": item["id"],
                    "kind": item["kind"],
                    "review_status": item["review_status"],
                    "pair": item.get("pair"),
                }
                for item in pair_detail["regions"]
            ],
            "record_reviews": [
                {
                    "id": item["device_id"],
                    "status": item["status"],
                    "review_status": item["review_status"],
                }
                for item in cdp.evaluate(
                    "(async () => (await (await fetch('/api/inspections')).json()).filter((r) => r.details?.layer === 'change'))()"
                )
            ],
        }
        report["screenshots"].append(cdp.screenshot("05_t2_review_and_pair.png"))

        # Same data + params resubmit must reuse run and not duplicate history/records.
        runs_before = cdp.evaluate(
            "(async () => await (await fetch('/api/changes/runs')).json())()"
        )
        inspections_before = cdp.evaluate(
            "(async () => (await (await fetch('/api/inspections')).json()).filter((r) => r.details?.layer === 'change').length)()"
        )
        history_before = change_state(cdp).get("history")
        click_text(cdp, ".change-actions button.primary-action", "开始两期比对")
        time.sleep(0.3)
        cdp.wait_js(
            "!document.querySelector('.change-actions button.primary-action')?.textContent?.includes('两期比对中')",
            20,
            "重复提交返回",
        )
        wait_idle(cdp, 30)
        time.sleep(0.4)
        resubmit_state = change_state(cdp)
        runs_after = cdp.evaluate(
            "(async () => await (await fetch('/api/changes/runs')).json())()"
        )
        inspections_after = cdp.evaluate(
            "(async () => (await (await fetch('/api/inspections')).json()).filter((r) => r.details?.layer === 'change').length)()"
        )
        report["checks"]["idempotent_resubmit"] = {
            "run_id_before": run_id_t2,
            "run_id_after": resubmit_state.get("resultId"),
            "runs_count_before": len(runs_before),
            "runs_count_after": len(runs_after),
            "change_records_before": inspections_before,
            "change_records_after": inspections_after,
            "history_before": history_before,
            "history_after": resubmit_state.get("history"),
            "toast": resubmit_state.get("toast"),
        }
        if resubmit_state.get("resultId") != run_id_t2 or len(runs_after) != len(
            runs_before
        ):
            raise RuntimeError(
                f"重复提交产生了重复历史：{report['checks']['idempotent_resubmit']}"
            )

        # ---------------- T3 occluded contrast: pending review ----------------
        t3 = run_and_wait(cdp, "T3-occluded-B")
        t3_ready = cdp.wait_js(
            """(() => {
              const host = document.querySelector('.change-scene-host');
              const rows = [...document.querySelectorAll('.change-region-row')];
              const pending = rows.filter((r) => r.className.includes('pending'));
              return host?.dataset?.changeClouds === '111' && rows.length === 2 && pending.length >= 1 && Boolean(document.querySelector('.change-empty') === null);
            })()""",
            25,
            "T3 遮挡对照结果",
        )
        run_id_t3 = change_state(cdp).get("resultId")
        detail_t3 = cdp.evaluate(
            f"(async () => await (await fetch('/api/changes/runs/{run_id_t3}')).json())()"
        )
        added_t3 = next(
            item for item in detail_t3["regions"] if item["kind"] == "added"
        )
        select_region_row(cdp, added_t3["id"])
        cdp.wait_js(
            "Boolean(document.querySelector('.change-pending-note')?.textContent?.includes('遮挡'))",
            10,
            "遮挡候选进入待复核",
        )
        t3_state = wait_region_ready(cdp)
        report["checks"]["t3_occluded_pending"] = {
            "run_id": run_id_t3,
            "summary": detail_t3.get("summary"),
            "summary_chips": t3_state.get("summaryChips"),
            "region_rows": t3_state.get("regionRows"),
            "markers": t3_state.get("markers"),
            "pending_note": t3_state.get("pendingNote"),
            "detail_pill": t3_state.get("detailPill"),
            "visibility": added_t3.get("visibility"),
            "pending_review": added_t3.get("pending_review"),
            "pending_reason": added_t3.get("pending_reason"),
            "evidence_imgs": t3_state.get("evidenceImgs"),
        }
        report["screenshots"].append(cdp.screenshot("06_t3_occluded_pending.png"))

        # ---------------- History reopen via run list and via inspection record ----------------
        reopened_history = cdp.evaluate(f"""(() => {{
              const suffix = {json.dumps(run_id_t2[-6:])};
              const row = [...document.querySelectorAll('.change-history-row')].find(
                (r) => (r.textContent || '').includes(suffix) && (r.textContent || '').includes('完成')
              );
              if (!row) return false;
              row.click();
              return true;
            }})()""")
        if not reopened_history:
            raise RuntimeError("历史列表中找不到 T2-moved-B 运行")
        cdp.wait_js(
            f"document.querySelector('.change-result .change-section-title')?.textContent?.includes({json.dumps(run_id_t2)}) === true",
            15,
            "从历史列表重开 T2 比对",
        )
        history_state = wait_region_ready(cdp)
        report["checks"]["history_reopen"] = {
            "run_id": history_state.get("resultId"),
            "summary_chips": history_state.get("summaryChips"),
            "region_rows": history_state.get("regionRows"),
            "detail_title": history_state.get("detailTitle"),
            "detail_pill": history_state.get("detailPill"),
            "pair_text": history_state.get("pairText"),
            "history": history_state.get("history"),
        }
        report["screenshots"].append(cdp.screenshot("07_history_reopen.png"))

        # Reopen from inspection record list (left rail).
        reopened_record = cdp.evaluate(f"""(() => {{
              const row = [...document.querySelectorAll('.alert-row')].find((r) => (r.textContent || '').includes({json.dumps(removed_t2['id'])}));
              if (!row) return false;
              row.click();
              return true;
            }})()""")
        if not reopened_record:
            raise RuntimeError(f"巡检查记录列表中找不到区域记录 {removed_t2['id']}")
        cdp.wait_js(
            f"""(() => {{
              const host = document.querySelector('.change-scene-host');
              return host?.dataset?.changeSelected === {json.dumps(removed_t2['id'])}
                && document.querySelector('.change-result .change-section-title')?.textContent?.includes({json.dumps(run_id_t2)});
            }})()""",
            15,
            "从巡检记录重开变化比对",
        )
        record_reopen_state = change_state(cdp)
        report["checks"]["record_reopen"] = {
            "mode": record_reopen_state.get("mode"),
            "selected": record_reopen_state.get("selected"),
            "run_id": record_reopen_state.get("resultId"),
            "view": record_reopen_state.get("view"),
            "detail_title": record_reopen_state.get("detailTitle"),
            "detail_pill": record_reopen_state.get("detailPill"),
        }

        # ---------------- Failed run shows stage/reason and preserves raw data ----------------
        bad_roi = ["10", "10", "10", "11", "11", "11"]
        cdp.evaluate(f"""(() => {{
              const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
              const inputs = [...document.querySelectorAll('.change-roi-grid input')];
              const values = {json.dumps(bad_roi)};
              inputs.forEach((input, index) => {{
                setter.call(input, values[index]);
                input.dispatchEvent(new Event('input', {{ bubbles: true }}));
              }});
              return inputs.length;
            }})()""")
        time.sleep(0.6)
        click_text(cdp, ".change-actions button.primary-action", "开始两期比对")
        cdp.wait_js(
            "Boolean(document.querySelector('.change-failure'))",
            20,
            "失败原因显示",
        )
        failure_state = cdp.evaluate("""(() => {
              const box = document.querySelector('.change-failure');
              return {
                text: box?.textContent?.trim().replace(/\\s+/g, ' ') ?? null,
                stage: box?.querySelector('b')?.textContent?.trim() ?? null,
                rawKeptNote: box?.textContent?.includes('原始采集清单与点云文件均已保留') ?? false,
                primaryText: document.querySelector('.change-actions button.primary-action')?.textContent?.trim().replace(/\\s+/g, ' ') ?? null,
                history: [...document.querySelectorAll('.change-history-row')].map((r) => r.textContent.trim().replace(/\\s+/g, ' ')),
              };
            })()""")
        if not failure_state.get("rawKeptNote") or "共同范围覆盖检查" not in (
            failure_state.get("text") or ""
        ):
            raise RuntimeError(f"失败原因/原始数据保留提示不完整：{failure_state}")
        failed_records = cdp.evaluate(
            "(async () => (await (await fetch('/api/inspections')).json()).filter((r) => r.details?.layer === 'change').length)()"
        )
        failure_state["change_records_after_failure"] = failed_records
        report["checks"]["failed_run_reason_ui"] = failure_state
        report["screenshots"].append(cdp.screenshot("08_failed_run_reason.png"))

        # ---------------- Same-period geometry labels & pending real station ----------------
        def set_station(value: str) -> bool:
            return bool(cdp.evaluate(f"""(() => {{
                      const select = document.querySelectorAll('.change-row select')[0];
                      if (!select) return false;
                      const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set;
                      setter.call(select, {json.dumps(value)});
                      select.dispatchEvent(new Event('change', {{ bubbles: true }}));
                      return select.value === {json.dumps(value)};
                    }})()"""))

        if not set_station("iris2-zoneA-valve"):
            raise RuntimeError("无法切换到真实单期工位 iris2-zoneA-valve")
        cdp.wait_js(
            "document.querySelectorAll('.change-row select')[0]?.value === 'iris2-zoneA-valve'",
            10,
            "切换到真实单期工位",
        )
        cdp.wait_js(
            """(() => {
              const pre = document.querySelector('.change-precheck');
              const note = document.querySelector('.change-station-note');
              return Boolean(pre && pre.className.includes('ok') && pre.textContent.includes('同一期几何对照'))
                && Boolean(note && note.textContent.includes('待补采真实复扫'));
            })()""",
            60,
            "同一期几何对照与待补采真实复扫标注",
        )
        time.sleep(0.5)
        iris_state = change_state(cdp)
        report["checks"]["same_period_geometry_label"] = {
            "station_id": iris_state.get("stationId"),
            "precheck": iris_state.get("precheck"),
            "station_note": iris_state.get("stationNote"),
            "capture_cards": iris_state.get("captureCards"),
            "has_same_period_label": "同一期几何对照"
            in (iris_state.get("precheck") or ""),
            "has_pending_real_rescan": "待补采真实复扫"
            in (iris_state.get("stationNote") or ""),
        }
        if "同一期几何对照" not in (iris_state.get("precheck") or ""):
            raise RuntimeError(
                f"真实单期 LiDAR/VGGT 未标为同一期几何对照：{iris_state.get('precheck')}"
            )
        if "待补采真实复扫" not in (iris_state.get("stationNote") or ""):
            raise RuntimeError(
                f"真实工位未显示待补采真实复扫：{iris_state.get('stationNote')}"
            )
        report["screenshots"].append(
            cdp.screenshot("10_same_period_geometry_label.png")
        )

        if not set_station("real-station-01"):
            raise RuntimeError("无法切换到待补采真实工位 real-station-01")
        cdp.wait_js(
            "document.querySelectorAll('.change-row select')[0]?.value === 'real-station-01'",
            10,
            "切换到待补采真实工位",
        )
        cdp.wait_js(
            "Boolean(document.querySelector('.change-pending-rescan')) && document.querySelectorAll('.change-pending-rescan code').length >= 4",
            12,
            "待补采真实复扫需求清单显示",
        )
        time.sleep(0.4)
        pending_state = change_state(cdp)
        report["checks"]["pending_real_station_ui"] = {
            "station_id": pending_state.get("stationId"),
            "baseline_id": pending_state.get("baselineId"),
            "rescan_id": pending_state.get("rescanId"),
            "station_note": pending_state.get("stationNote"),
            "pending_rescan": pending_state.get("pendingRescan"),
            "pending_files": pending_state.get("pendingRescanFiles"),
            "primary_disabled": pending_state.get("primaryDisabled"),
            "capture_cards": pending_state.get("captureCards"),
        }
        if "待补采真实复扫" not in (pending_state.get("pendingRescan") or ""):
            raise RuntimeError("待补采真实工位未显示待补采提示")
        if len(pending_state.get("pendingRescanFiles") or []) < 4:
            raise RuntimeError("待补采真实工位未显示所需文件清单")
        if not pending_state.get("primaryDisabled"):
            raise RuntimeError("待补采真实工位缺少三期采集时不应允许开始比对")
        report["screenshots"].append(cdp.screenshot("11_pending_real_rescan.png"))

        # Switch back to the synthetic demo station before leaving the change mode.
        set_station("toolbox-station-01")
        cdp.wait_js(
            "document.querySelectorAll('.change-row select')[0]?.value === 'toolbox-station-01'",
            10,
            "切回合成演示工位",
        )
        time.sleep(0.5)

        # ---------------- Existing single-period view still works ----------------
        click_text(cdp, ".nav-item", "实时巡检")
        cdp.wait_js(
            "Boolean(document.querySelector('[data-camera]') && document.querySelector('.vggt-filter-panel') && document.querySelector('.gear-panel'))",
            15,
            "切回实时巡检单期页面",
        )
        inspect_state = cdp.evaluate("""({
              navItems: [...document.querySelectorAll('.nav-item')].map((b) => b.textContent.trim().replace(/\\s+/g, ' ')),
              sceneChip: document.querySelector('.scene-id-chip')?.textContent?.trim() ?? null,
              hasScene: Boolean(document.querySelector('[data-camera]')),
              gearPanel: Boolean(document.querySelector('.gear-panel')),
              vggtPanel: Boolean(document.querySelector('.vggt-filter-panel')),
              records: document.querySelectorAll('.alert-row').length,
              cameraData: document.querySelector('[data-camera]')?.dataset?.layer ?? null,
            })""")
        report["checks"]["single_period_still_works"] = inspect_state
        report["screenshots"].append(cdp.screenshot("09_single_period_entry_kept.png"))
        report["screenshots"].append(
            cdp.screenshot("12_single_period_entry_kept_final.png")
        )

        # Record/DB summary for acceptance.
        inspections = cdp.evaluate(
            "(async () => await (await fetch('/api/inspections')).json())()"
        )
        change_records = [
            {
                "id": row["id"],
                "device_id": row.get("device_id"),
                "status": row.get("status"),
                "review_status": row.get("review_status"),
                "run_id": (row.get("details") or {}).get("run_id"),
                "region_id": (row.get("details") or {}).get("region_id"),
            }
            for row in inspections
            if (row.get("details") or {}).get("layer") == "change"
        ]
        report["checks"]["records_summary"] = {
            "total_inspections": len(inspections),
            "change_layer_records": len(change_records),
            "non_change_records": len(inspections) - len(change_records),
            "change_records": change_records,
        }

        report["console_errors"] = cdp.console_errors
        report["exceptions"] = cdp.exceptions
        report["failed_responses"] = cdp.failed_responses
        report["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        report["ok"] = (
            not cdp.console_errors
            and not cdp.exceptions
            and not cdp.failed_responses
            and report["checks"]["view_switch_same_camera"]["camera_identical"]
        )
        (OUT_DIR / "acceptance_result.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(
            json.dumps(
                {
                    "ok": report["ok"],
                    "console_errors": cdp.console_errors,
                    "exceptions": cdp.exceptions,
                    "failed_responses": cdp.failed_responses,
                },
                ensure_ascii=False,
            )
        )
        print("screenshots:", report["screenshots"])
        print("comparison:", report.get("comparison_images"))
        print(
            "t1 duration_ms:", report["checks"]["t1_static_rescan"].get("duration_ms")
        )
        print("t1 calibration:", report["checks"]["t1_threshold_calibration"])
        print("t2 comparison:", report["checks"]["t2_moved_toolbox"].get("comparison"))
        print("t2 summary:", report["checks"]["t2_moved_toolbox"].get("summary"))
        print(
            "t2 regions:",
            [
                (r["id"], r["kind"], r["center_m"], r["voxel_count"])
                for r in report["checks"]["t2_moved_toolbox"]["regions"]
            ],
        )
        print("t2 review:", report["checks"]["review_and_pair"]["regions_review"])
        print("t2 pairs:", report["checks"]["review_and_pair"]["pairs"])
        print("idempotent:", report["checks"]["idempotent_resubmit"])
        print("t3:", report["checks"]["t3_occluded_pending"])
        print("history:", report["checks"]["history_reopen"])
        print("record reopen:", report["checks"]["record_reopen"])
        print("same-period label:", report["checks"].get("same_period_geometry_label"))
        print(
            "pending real station:",
            {
                k: v
                for k, v in (
                    report["checks"].get("pending_real_station_ui") or {}
                ).items()
                if k != "station_note"
            },
        )
        print("failure ui:", report["checks"].get("failed_run_reason_ui"))
        print(
            "records:",
            {
                k: v
                for k, v in report["checks"]["records_summary"].items()
                if k != "change_records"
            },
        )
        return 0 if report["ok"] else 2
    finally:
        if cdp is not None:
            cdp.close()
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
