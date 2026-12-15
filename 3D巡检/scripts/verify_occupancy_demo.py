"""Browser acceptance check for the fixed-station maintenance-zone occupancy pilot.

Drives headless Chrome (CDP) against http://127.0.0.1:8000/ and walks the daily
inspector flow using the clearly-labelled synthetic control rounds:

    空置对照 T1 → 占用对照 T2（点击候选/同视角证据/确认占用）
    → 移除对照 T4（恢复 + 历史重开）→ 遮挡对照 T3（观测不足/需补拍区域）
    → 区域外对照 T5（不进告警列表）→ 单位错误 T6（需重扫、保留证据）
    → 配准失败 T7（需重扫与具体原因）
    → 管理员工位配置/空置基准版本确认与切换/阈值版本历史
    → 独立演示入口（IRIS / VGGT / 双视角 / 齿轮）

All captures used here are synthetic (programmatically generated), so the
result is a software integration acceptance, NOT a field detection-rate,
false-alarm or accuracy measurement.  Real field acceptance items remain
marked pending in the report.
"""

from __future__ import annotations

import json
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import verify_change_demo as vc  # noqa: E402

OUT_DIR = ROOT / "data" / "verification" / "occupancy"
vc.OUT_DIR = OUT_DIR
vc.PROFILE_DIR = ROOT / "data" / "_chrome_cdp_occupancy_profile"
vc.PORT = 9224
BASE = vc.BASE


def api_get(path: str):
    with urllib.request.urlopen(BASE + path, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def download(url_path: str, target_name: str) -> str:
    full = url_path if url_path.startswith("http") else BASE + url_path
    with urllib.request.urlopen(full, timeout=30) as response:
        data = response.read()
    path = OUT_DIR / target_name
    path.write_bytes(data)
    return str(path.relative_to(ROOT)).replace("\\", "/")


def click_text(cdp, selector: str, text: str) -> bool:
    clicked = cdp.evaluate(f"""(() => {{
          const nodes = [...document.querySelectorAll({json.dumps(selector)})];
          const target = nodes.find((node) => (node.textContent || '').includes({json.dumps(text)}));
          if (!target) return false;
          target.click();
          return true;
        }})()""")
    if not clicked:
        raise RuntimeError(f"找不到可点击元素：{selector} / {text}")
    return True


def set_select(cdp, selector: str, value: str) -> bool:
    return bool(cdp.evaluate(f"""(() => {{
              const select = document.querySelector({json.dumps(selector)});
              if (!select) return false;
              const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set;
              setter.call(select, {json.dumps(value)});
              select.dispatchEvent(new Event('change', {{ bubbles: true }}));
              return select.value === {json.dumps(value)};
            }})()"""))


def set_input(cdp, selector: str, value: str) -> bool:
    return bool(cdp.evaluate(f"""(() => {{
              const input = document.querySelector({json.dumps(selector)});
              if (!input) return false;
              const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
              setter.call(input, {json.dumps(value)});
              input.dispatchEvent(new Event('input', {{ bubbles: true }}));
              input.dispatchEvent(new Event('change', {{ bubbles: true }}));
              return input.value === {json.dumps(value)};
            }})()"""))


def wait_clouds(cdp, timeout: float = 25.0) -> None:
    cdp.wait_js(
        """(() => {
          const host = document.querySelector('.change-scene-host');
          const value = host?.dataset?.changeClouds || '';
          return value.startsWith('11');
        })()""",
        timeout,
        "三维点云加载",
    )


def wait_result(cdp, run_id: str, expected_status: str, timeout: float = 30.0) -> None:
    cdp.wait_js(
        f"""(() => {{
          const result = document.querySelector('.change-result');
          const button = document.querySelector('[data-action="start-occupancy"]');
          const busy = (button?.textContent || '').includes('巡检中');
          const status = document.querySelector('[data-occupancy-status]')?.getAttribute('data-occupancy-status');
          return Boolean(result && (result.textContent || '').includes({json.dumps(run_id)}) && !busy && status === {json.dumps(expected_status)});
        }})()""",
        timeout,
        f"检修区巡检结果渲染 {run_id} / {expected_status}",
    )


def scroll_to(cdp, selector: str) -> None:
    cdp.evaluate(
        f"document.querySelector({json.dumps(selector)})?.scrollIntoView({{block: 'start'}})"
    )
    time.sleep(0.25)


def run_round(cdp, capture_id: str, expect_status: str, timeout: float = 40.0) -> dict:
    if not set_select(cdp, 'select[data-field="occupancy-rescan"]', capture_id):
        raise RuntimeError(f"无法选择复扫采集：{capture_id}")
    time.sleep(0.2)
    if not cdp.evaluate(
        "Boolean(document.querySelector('[data-action=\"start-occupancy\"]:not([disabled])'))"
    ):
        raise RuntimeError("开始检修区巡检按钮不可用")
    click_text(cdp, '[data-action="start-occupancy"]', "开始检修区巡检")
    started = time.time()
    run_id = cdp.wait_js(
        f"""(async () => {{
          const capture = {json.dumps(capture_id)};
          const deadline = Date.now() + 40000;
          while (Date.now() < deadline) {{
            const runs = await (await fetch('/api/changes/runs')).json();
            const run = runs.find((item) =>
              item.occupancy_mode && item.rescan_capture_id === capture
            );
            if (run && run.status !== 'queued' && run.status !== 'running') return run.id;
            await new Promise((resolve) => setTimeout(resolve, 250));
          }}
          return null;
        }})()""",
        timeout,
        f"巡检运行完成 {capture_id}",
    )
    if not run_id:
        raise RuntimeError(f"运行未产生结果：{capture_id}")
    wait_result(cdp, run_id, expect_status, timeout)
    wait_clouds(cdp, 30)
    detail = api_get(f"/api/changes/runs/{run_id}")
    dom_status = cdp.evaluate(
        "document.querySelector('[data-occupancy-status]')?.getAttribute('data-occupancy-status')"
    )
    actual = detail.get("occupancy", {}).get("status") or detail.get("occupancy_status")
    if actual != expect_status:
        raise RuntimeError(
            f"{capture_id} 期望状态 {expect_status}，实际 {actual}；occupancy={detail.get('occupancy')}"
        )
    if dom_status and dom_status != actual:
        raise RuntimeError(f"页面状态 {dom_status} 与接口状态 {actual} 不一致")
    return {
        "run_id": run_id,
        "capture_id": capture_id,
        "expected_status": expect_status,
        "actual_status": actual,
        "ui_seconds": round(time.time() - started, 2),
        "duration_ms": (detail.get("summary") or {}).get("duration_ms"),
        "occupancy": detail.get("occupancy"),
        "regions": [
            {
                "id": region["id"],
                "kind": region["kind"],
                "zone_scope": region.get("zone_scope"),
                "occupancy_candidate": region.get("occupancy_candidate"),
                "sightline": region.get("sightline"),
                "recommended_review": region.get("recommended_review"),
                "review_status": region.get("review_status"),
                "pending_review": region.get("pending_review"),
                "pending_reason": region.get("pending_reason"),
            }
            for region in detail.get("regions", [])
        ],
    }


def state(cdp) -> dict:
    return cdp.evaluate("""(() => {
          const q = (s) => document.querySelector(s)?.textContent?.trim().replace(/\\s+/g, ' ') ?? null;
          const host = document.querySelector('.change-scene-host');
          return {
            navItems: [...document.querySelectorAll('.nav-item')].map((b) => b.textContent.trim().replace(/\\s+/g, ' ')),
            activeNav: q('.nav-item.active'),
            heading: q('.scene-heading h1'),
            occupancySummary: q('[data-occupancy-summary]'),
            occupancyStatus: document.querySelector('[data-occupancy-status]')?.getAttribute('data-occupancy-status') ?? null,
            occupancyReasons: [...document.querySelectorAll('.change-occupancy-reasons li')].map((li) => li.textContent.trim()),
            occupancyFacts: q('.change-occupancy-facts'),
            candidateRows: [...document.querySelectorAll('.change-region-row.occupancy-candidate')].map((r) => r.textContent.trim().replace(/\\s+/g, ' ')),
            outsideRows: [...document.querySelectorAll('[data-outside-changes] .change-region-row')].map((r) => r.textContent.trim().replace(/\\s+/g, ' ')),
            allRows: [...document.querySelectorAll('.change-region-row')].length,
            emptyText: q('.change-empty'),
            pendingNote: q('.change-occupancy-result .change-pending-note'),
            failure: q('.change-failure'),
            resultTitle: q('.change-result .change-section-title'),
            resultPill: q('.change-occupancy-status .occ-status-pill'),
            history: [...document.querySelectorAll('.change-history-row')].map((r) => r.textContent.trim().replace(/\\s+/g, ' ')),
            detailTitle: q('.change-region-detail .change-region-title'),
            detailPill: q('.change-region-detail .change-review-pill'),
            detailRows: [...document.querySelectorAll('.change-region-detail .change-detail-table > div')].map((d) => d.textContent.trim().replace(/\\s+/g, ' ')),
            reviewButtons: [...document.querySelectorAll('.change-review-actions button')].map((b) => b.textContent.trim()),
            evidenceImgs: [...document.querySelectorAll('.change-evidence-grid img')].map((img) => ({ src: img.getAttribute('src'), complete: img.complete, width: img.naturalWidth })),
            clouds: host?.dataset?.changeClouds ?? null,
            zone: host?.dataset?.changeZone ?? null,
            zoneMin: host?.dataset?.changeZoneMin ?? null,
            zoneMax: host?.dataset?.changeZoneMax ?? null,
            toast: q('.toast'),
          };
        })()""")


def click_region(cdp, region_id: str) -> None:
    clicked = cdp.evaluate(f"""(() => {{
          const row = [...document.querySelectorAll('.change-region-row')].find(
            (item) => item.getAttribute('data-region-id') === {json.dumps(region_id)}
          );
          if (!row) return false;
          row.click();
          return true;
        }})()""")
    if not clicked:
        raise RuntimeError(f"找不到候选区域行：{region_id}")
    cdp.wait_js(
        f"""(() => {{
          const title = document.querySelector('.change-region-detail .change-region-title');
          const buttons = [...document.querySelectorAll('.change-review-actions button')];
          const imgs = [...document.querySelectorAll('.change-evidence-grid img')];
          return Boolean(title && (title.textContent || '').includes({json.dumps(region_id)}))
            && buttons.length >= 3 && buttons.every((b) => !b.disabled)
            && imgs.length >= 2 && imgs.every((img) => img.complete && img.naturalWidth > 0);
        }})()""",
        20,
        f"区域详情/同视角证据就绪 {region_id}",
    )


def click_review(cdp, label: str) -> None:
    click_text(cdp, ".change-review-actions button", label)
    cdp.wait_js(
        f"""(async () => {{
          const pill = document.querySelector('.change-region-detail .change-review-pill');
          const buttons = [...document.querySelectorAll('.change-review-actions button')];
          return Boolean(pill && (pill.textContent || '').includes({json.dumps(label)}))
            && buttons.length >= 3 && buttons.every((b) => !b.disabled);
        }})()""",
        15,
        f"复核状态保存 {label}",
    )


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    proc = vc.launch_chrome()
    cdp = None
    report: dict = {
        "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "mode": "software_integration_acceptance_with_synthetic_controls",
        "data_declaration": (
            "工位 toolbox-station-01 的 T0~T7 均为程序化合成的联调数据（非实测复扫）；"
            "本结果仅验证检修区占用巡检软件流程（空置/占用/移除/遮挡/区域外/单位错误/配准失败/版本管理/历史重开），"
            "不代表现场检出率、误报率或定位精度；现场验收需在同一工位使用独立采集数据，真实工位验收项待实测。"
        ),
        "checks": {},
        "screenshots": [],
        "pending_field_items": [
            "真实工位同一检修区独立多轮空置复扫（用于以一轮定容差，其余轮次固定参数统计误报）——待实测",
            "真实工具箱放入检修区后的独立复扫（验证标出箱子位置与巡检员确认）——待实测",
            "真实移走工具箱后的独立复扫（验证恢复空置并保留历史占用记录）——待实测",
            "真实部分遮挡/盲区采集（验证观测不足与需补拍区域）——待实测",
            "真实工具箱置于检修区外（验证不出现在检修区告警列表）——待实测",
            "未参与开发人员从采集/导入到完成一次复核的操作与耗时记录——待实测",
        ],
    }
    try:
        cdp = vc.CDP(vc.get_ws_url())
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
            "Boolean(document.querySelector('.change-panel') && document.querySelector('.change-scene-host'))",
            30,
            "默认进入检修区巡检",
        )
        wait_clouds(cdp, 30)
        initial = state(cdp)
        report["checks"]["default_entry"] = initial
        if initial.get("activeNav") != "检修区巡检":
            raise RuntimeError(f"默认导航不是检修区巡检：{initial.get('activeNav')}")
        if "固定工位检修区占用巡检" not in (initial.get("heading") or ""):
            raise RuntimeError(f"首屏标题不正确：{initial.get('heading')}")
        if "BV-0001" not in (initial.get("occupancySummary") or ""):
            raise RuntimeError("首屏未显示当前有效空置基准版本 BV-0001")
        if "TV-0001" not in (initial.get("occupancySummary") or ""):
            raise RuntimeError("首屏未显示当前有效阈值版本 TV-0001")
        if initial.get("zone") != "1":
            cdp.wait_js(
                "document.querySelector('.change-scene-host')?.dataset?.changeZone === '1'",
                10,
                "三维检修区边界绘制",
            )
        report["screenshots"].append(cdp.screenshot("01_default_occupancy_entry.png"))

        # Independent demo entry remains available for IRIS / VGGT / dual-view / gear.
        click_text(cdp, ".nav-item", "独立演示")
        cdp.wait_js(
            "Boolean(document.querySelector('[data-camera]') || document.querySelector('.gear-panel') || document.querySelector('.detail-panel'))",
            25,
            "独立演示入口加载",
        )
        demo_state = cdp.evaluate("""({
              activeNav: document.querySelector('.nav-item.active')?.textContent?.trim() ?? null,
              hasSingleScene: Boolean(document.querySelector('.scene-card [data-camera]') || document.querySelector('.scene-card')),
              hasGearPanel: Boolean(document.querySelector('.gear-panel')),
              hasVggtFilter: Boolean(document.querySelector('.vggt-filter-panel')),
              navItems: [...document.querySelectorAll('.nav-item')].map((b) => b.textContent.trim().replace(/\\s+/g, ' ')),
            })""")
        report["checks"]["independent_demo_entry"] = demo_state
        report["screenshots"].append(cdp.screenshot("01b_independent_demo_entry.png"))
        click_text(cdp, ".nav-item", "检修区巡检")
        cdp.wait_js(
            "Boolean(document.querySelector('.change-panel') && document.querySelector('.change-scene-host'))",
            15,
            "返回检修区巡检",
        )
        wait_clouds(cdp, 20)

        # ---------------- Empty control T1 ----------------
        t1 = run_round(cdp, "T1-static-A", "已观测范围内未发现占用")
        t1_state = state(cdp)
        if t1_state.get("candidateRows"):
            raise RuntimeError(
                f"空置对照仍出现占用候选：{t1_state.get('candidateRows')}"
            )
        if "已观测范围内未发现占用" not in (t1_state.get("emptyText") or ""):
            raise RuntimeError(
                f"空置对照未显示已观测范围内未发现占用：{t1_state.get('emptyText')}"
            )
        report["checks"]["empty_control_t1"] = {"round": t1, "state": t1_state}
        report["screenshots"].append(cdp.screenshot("02_empty_control.png"))

        # ---------------- Occupied inside zone T2 ----------------
        t2 = run_round(cdp, "T2-moved-B", "检出占用候选")
        wait_clouds(cdp, 25)
        t2_state = state(cdp)
        if len(t2_state.get("candidateRows") or []) != 1:
            raise RuntimeError(
                f"占用对照候选数量不是 1：{t2_state.get('candidateRows')}"
            )
        if not (t2_state.get("outsideRows") or []):
            raise RuntimeError("占用对照应把检修区外移除变化放入区外对照，不计入告警")
        candidate_id = next(
            item["id"] for item in t2["regions"] if item.get("occupancy_candidate")
        )
        outside_ids = {
            item["id"]
            for item in t2["regions"]
            if item.get("zone_scope") == "outside_zone"
        }
        if candidate_id in outside_ids:
            raise RuntimeError("区内占用候选不应出现在区外变化")
        scroll_to(cdp, ".change-occupancy-result")
        report["screenshots"].append(cdp.screenshot("03a_occupancy_result_summary.png"))
        click_region(cdp, candidate_id)
        evidence_state = state(cdp)
        detail_t2 = api_get(f"/api/changes/runs/{t2['run_id']}")
        evidence_region = next(
            r for r in detail_t2["regions"] if r["id"] == candidate_id
        )
        evidence = evidence_region.get("evidence") or {}
        report["checks"]["occupied_control_t2"] = {
            "round": t2,
            "candidate_id": candidate_id,
            "candidate_sightline": evidence_region.get("sightline"),
            "candidate_facts": evidence_state.get("detailRows"),
            "review_buttons": evidence_state.get("reviewButtons"),
            "evidence_imgs": evidence_state.get("evidenceImgs"),
            "outside_rows": evidence_state.get("outsideRows"),
            "capture_cards": evidence_state.get("occupancyFacts"),
        }
        report["screenshots"].append(cdp.screenshot("03_occupancy_candidate_focus.png"))
        scroll_to(cdp, ".change-region-detail")
        evidence_paths = evidence.get("overlay_image_url") or evidence.get(
            "overlay_image"
        )
        if evidence.get("baseline_image_url"):
            report.setdefault("comparison_images", {})["baseline"] = download(
                evidence["baseline_image_url"], "comparison_baseline.png"
            )
        if evidence.get("rescan_image_url"):
            report["comparison_images"]["rescan"] = download(
                evidence["rescan_image_url"], "comparison_rescan.png"
            )
        if evidence.get("overlay_image_url"):
            report["comparison_images"]["overlay"] = download(
                evidence["overlay_image_url"], "comparison_overlay.png"
            )
        photos = (evidence.get("photos_rescan") or []) + (
            evidence.get("photos_baseline") or []
        )
        for index, photo in enumerate(photos[:2]):
            if photo.get("available") is not False and photo.get("url"):
                report["comparison_images"][f"photo_{index + 1}"] = download(
                    photo["url"], f"comparison_photo_{index + 1}.png"
                )
        report["screenshots"].append(
            cdp.screenshot("03b_same_view_evidence_and_photos.png")
        )

        # Review as confirmed occupancy.
        click_review(cdp, "确认占用")
        confirmed = api_get(f"/api/changes/runs/{t2['run_id']}")
        confirmed_region = next(
            r for r in confirmed["regions"] if r["id"] == candidate_id
        )
        if confirmed_region["review_status"] != "确认占用":
            raise RuntimeError("确认占用未写入后端")
        report["checks"]["review_confirm_occupancy"] = {
            "region_id": candidate_id,
            "review_status": confirmed_region["review_status"],
            "reviewed_at": confirmed_region.get("reviewed_at"),
            "records": [
                item
                for item in api_get("/api/inspections")
                if (item.get("details") or {}).get("run_id") == t2["run_id"]
            ],
        }
        report["screenshots"].append(
            cdp.screenshot("04_review_confirmed_occupancy.png")
        )

        # ---------------- Removal control T4 ----------------
        t4 = run_round(cdp, "T4-removed-A", "已观测范围内未发现占用")
        t4_state = state(cdp)
        if t4_state.get("candidateRows"):
            raise RuntimeError("移除对照仍出现占用候选")
        report["checks"]["removal_control_t4"] = {
            "round": t4,
            "state": {
                key: t4_state.get(key) for key in ("resultPill", "emptyText", "history")
            },
        }
        report["screenshots"].append(cdp.screenshot("05_removal_recovered_empty.png"))

        # History reopen the earlier confirmed occupancy run and verify same evidence.
        reopened = cdp.evaluate(f"""(() => {{
              const suffix = {json.dumps(t2['run_id'][-6:])};
              const row = [...document.querySelectorAll('.change-history-row')].find(
                (item) => (item.textContent || '').includes(suffix)
              );
              if (!row) return false;
              row.click();
              return true;
            }})()""")
        if not reopened:
            raise RuntimeError("历史记录中找不到占用对照运行")
        wait_result(cdp, t2["run_id"], "检出占用候选", 20)
        cdp.wait_js(
            f"""(() => {{
              const host = document.querySelector('.change-scene-host');
              return host?.dataset?.changeClouds === '111';
            }})()""",
            25,
            "历史重开点云加载",
        )
        reopened_state = state(cdp)
        click_region(cdp, candidate_id)
        reopened_detail = state(cdp)
        if "确认占用" not in (reopened_detail.get("detailPill") or ""):
            raise RuntimeError(
                f"历史重开未保留复核结论：{reopened_detail.get('detailPill')}"
            )
        report["checks"]["history_reopen"] = {
            "run_id": t2["run_id"],
            "result_title": reopened_state.get("resultTitle"),
            "detail_pill": reopened_detail.get("detailPill"),
            "detail_rows": reopened_detail.get("detailRows"),
        }
        report["screenshots"].append(
            cdp.screenshot("06_history_reopen_same_evidence.png")
        )

        # ---------------- Occluded control T3 ----------------
        t3 = run_round(cdp, "T3-occluded-B", "观测不足")
        t3_state = state(cdp)
        occ_t3 = t3.get("occupancy") or {}
        if not occ_t3.get("unobserved_areas"):
            raise RuntimeError("遮挡对照未给出需补拍区域")
        if not occ_t3.get("need_retake"):
            raise RuntimeError("遮挡对照未标记需补拍")
        candidate_t3 = next(
            (item for item in t3["regions"] if item.get("occupancy_candidate")), None
        )
        if candidate_t3:
            click_region(cdp, candidate_t3["id"])
            t3_detail = state(cdp)
            if "需补拍" not in " ".join(t3_detail.get("reviewButtons") or []):
                raise RuntimeError("遮挡候选缺少“需补拍”复核按钮")
            report["checks"]["occluded_control_t3_candidate"] = {
                "region": candidate_t3,
                "detail_pill": t3_detail.get("detailPill"),
                "pending_note": t3_detail.get("pendingNote"),
                "review_buttons": t3_detail.get("reviewButtons"),
            }
        report["checks"]["occluded_control_t3"] = {
            "round": t3,
            "coverage": occ_t3.get("coverage"),
            "unobserved_areas": occ_t3.get("unobserved_areas"),
            "pending_note": t3_state.get("pendingNote"),
            "reasons": t3_state.get("occupancyReasons"),
        }
        scroll_to(cdp, ".change-occupancy-result")
        report["screenshots"].append(
            cdp.screenshot("07_occluded_insufficient_retake_areas.png")
        )

        # ---------------- Outside-zone control T5 ----------------
        t5 = run_round(cdp, "T5-outside-C", "已观测范围内未发现占用")
        t5_state = state(cdp)
        if t5_state.get("candidateRows"):
            raise RuntimeError(
                f"区域外对照不应进入检修区告警列表：{t5_state.get('candidateRows')}"
            )
        if not (t5_state.get("outsideRows") or []):
            raise RuntimeError("区域外对照未在区外变化中显示")
        report["checks"]["outside_zone_control_t5"] = {
            "round": t5,
            "candidate_rows": t5_state.get("candidateRows"),
            "outside_rows": t5_state.get("outsideRows"),
            "empty_text": t5_state.get("emptyText"),
            "result_pill": t5_state.get("resultPill"),
        }
        report["screenshots"].append(cdp.screenshot("08_outside_zone_not_alerted.png"))

        # ---------------- Unit mismatch T6: need rescan + keep capture evidence ----------------
        runs_before_t6 = api_get("/api/changes/runs")
        t6 = run_round(cdp, "T6-unit-mm", "配准失败")
        detail_t6 = api_get(f"/api/changes/runs/{t6['run_id']}")
        t6_state = state(cdp)
        if detail_t6.get("status") != "failed":
            raise RuntimeError("单位错误对照应记录失败运行")
        error_t6 = detail_t6.get("error") or {}
        if not error_t6.get("need_rescan"):
            raise RuntimeError("单位错误失败原因未标记 need_rescan")
        if "单位" not in (error_t6.get("message") or ""):
            raise RuntimeError(f"单位错误原因未说明单位：{error_t6}")
        catalog_t6 = api_get("/api/changes/catalog")
        capture_t6 = next(
            (item for item in catalog_t6["captures"] if item["id"] == "T6-unit-mm"),
            None,
        )
        if capture_t6 is None:
            raise RuntimeError("单位错误采集未保留在采集清单/证据中")
        report["checks"]["unit_mismatch_t6"] = {
            "round": t6,
            "status": detail_t6.get("status"),
            "error": error_t6,
            "occupancy": detail_t6.get("occupancy"),
            "capture_retained": {
                "id": capture_t6["id"],
                "units": capture_t6.get("units"),
                "available": capture_t6.get("available"),
                "point_cloud": capture_t6.get("point_cloud"),
                "photos": len(capture_t6.get("photo_refs") or []),
            },
            "history_row": next(
                (
                    row
                    for row in t6_state.get("history") or []
                    if t6["run_id"][-6:] in row
                ),
                None,
            ),
            "failure_text": t6_state.get("failure"),
            "runs_before": len(runs_before_t6),
        }
        scroll_to(cdp, ".change-occupancy-result")
        report["screenshots"].append(cdp.screenshot("09_unit_mismatch_need_rescan.png"))

        # ---------------- Bad registration T7: need rescan + concrete reason ----------------
        t7 = run_round(cdp, "T7-bad-registration", "配准失败")
        detail_t7 = api_get(f"/api/changes/runs/{t7['run_id']}")
        occ_t7 = detail_t7.get("occupancy") or {}
        t7_state = state(cdp)
        if not occ_t7.get("need_rescan"):
            raise RuntimeError("配准失败对照未标记需重扫")
        if not any(
            "P90" in reason and "需重扫" in reason
            for reason in occ_t7.get("reasons") or []
        ):
            raise RuntimeError(f"配准失败原因缺少 P90/需重扫：{occ_t7.get('reasons')}")
        if (
            "需重扫" not in (t7_state.get("resultPill") or "")
            and "需重扫" not in (t7_state.get("occupancyFacts") or "")
            and "需重扫"
            not in (
                t7_state.get("occupancyReasons")
                and " ".join(t7_state.get("occupancyReasons"))
                or ""
            )
        ):
            raise RuntimeError("页面未显示需重扫提示")
        report["checks"]["bad_registration_t7"] = {
            "round": t7,
            "registration": occ_t7.get("registration"),
            "reasons": occ_t7.get("reasons"),
            "need_rescan": occ_t7.get("need_rescan"),
            "dom_reasons": t7_state.get("occupancyReasons"),
        }
        scroll_to(cdp, ".change-occupancy-result")
        report["screenshots"].append(
            cdp.screenshot("10_registration_failed_need_rescan.png")
        )

        # ---------------- Admin config: baseline version publish/confirm/activate ----------------
        cdp.evaluate("document.querySelector('[data-admin-config]').open = true")
        cdp.wait_js(
            "Boolean(document.querySelector('[data-action=\"publish-baseline\"]'))",
            8,
            "管理员工位配置区",
        )
        admin_before = api_get("/api/occupancy/stations/toolbox-station-01/config")
        version_count_before = len(admin_before.get("baseline_versions") or [])
        publish_disabled = cdp.evaluate(
            "document.querySelector('[data-action=\"publish-baseline\"]')?.disabled"
        )
        if not publish_disabled:
            raise RuntimeError("未勾选确认时空置基准发布按钮应禁用")
        set_select(cdp, 'select[data-field="baseline-pick"]', "T4-removed-A")
        cdp.evaluate("""(() => {
              const boxes = [...document.querySelectorAll('.change-admin input[type="checkbox"]')];
              const target = boxes.find((b) => (b.parentElement?.textContent || '').includes('我已确认该采集为检修区空置基准'));
              if (!target) throw new Error('未找到空置基准确认复选框');
              target.click();
              return target.checked;
            })()""")
        cdp.wait_js(
            "Boolean(document.querySelector('[data-action=\"publish-baseline\"]:not([disabled])'))",
            8,
            "确认后发布按钮可用",
        )
        click_text(cdp, '[data-action="publish-baseline"]', "确认并发布空置基准版本")
        cdp.wait_js(
            f"(async () => {{ const cfg = await (await fetch('/api/occupancy/stations/toolbox-station-01/config')).json(); return (cfg.baseline_versions || []).length > {version_count_before}; }})()",
            15,
            "空置基准新版本发布",
        )
        admin_after_publish = api_get(
            "/api/occupancy/stations/toolbox-station-01/config"
        )
        active_after_publish = admin_after_publish["active_baseline_version"][
            "version_id"
        ]
        if active_after_publish == "BV-0001":
            raise RuntimeError("发布后未切换到新的空置基准版本")
        if len(admin_after_publish["baseline_versions"]) != version_count_before + 1:
            raise RuntimeError("空置基准发布未保留旧版本")
        # Switch back to BV-0001 via UI button (wait until catalog refresh renders it as inactive with a button).
        cdp.wait_js(
            """(() => {
              const row = [...document.querySelectorAll('.change-baseline-row')].find((r) => (r.textContent || '').includes('BV-0001'));
              return Boolean(row && row.querySelector('button'));
            })()""",
            15,
            "基准版本列表刷新且 BV-0001 可切换",
        )
        clicked_back = cdp.evaluate("""(() => {
              const row = [...document.querySelectorAll('.change-baseline-row')].find((r) => (r.textContent || '').includes('BV-0001'));
              if (!row) return false;
              const button = row.querySelector('button');
              if (!button) return false;
              button.click();
              return true;
            })()""")
        if not clicked_back:
            raise RuntimeError("无法点击 BV-0001 设为当前基准按钮")
        cdp.wait_js(
            "(async () => { const cfg = await (await fetch('/api/occupancy/stations/toolbox-station-01/config')).json(); return cfg.active_baseline_version && cfg.active_baseline_version.version_id === 'BV-0001'; })()",
            15,
            "切回 BV-0001",
        )
        admin_restored = api_get("/api/occupancy/stations/toolbox-station-01/config")
        cdp.wait_js(
            "Boolean(document.querySelector('[data-action=\"save-station-config\"]:not([disabled])'))",
            10,
            "管理员保存按钮恢复可用",
        )
        # Saving config with a changed voxel value creates a new threshold version and keeps history.
        cdp.evaluate("document.querySelector('.change-advanced').open = true")
        threshold_version_before = admin_restored["active_thresholds"]["version_id"]
        set_input(
            cdp, '.change-advanced .change-config-grid input[type="number"]', "21"
        )
        click_text(cdp, '[data-action="save-station-config"]', "保存工位配置与阈值版本")
        cdp.wait_js(
            f"(async () => {{ const cfg = await (await fetch('/api/occupancy/stations/toolbox-station-01/config')).json(); return cfg.active_thresholds && cfg.active_thresholds.version_id !== {json.dumps(threshold_version_before)}; }})()",
            15,
            "阈值新版本保存",
        )
        admin_threshold_changed = api_get(
            "/api/occupancy/stations/toolbox-station-01/config"
        )
        cdp.wait_js(
            "Boolean(document.querySelector('[data-action=\"save-station-config\"]:not([disabled])'))",
            10,
            "阈值保存后按钮恢复可用",
        )
        # Restore original voxel value (creates another version, old versions retained).
        set_input(
            cdp, '.change-advanced .change-config-grid input[type="number"]', "20"
        )
        click_text(cdp, '[data-action="save-station-config"]', "保存工位配置与阈值版本")
        cdp.wait_js(
            f"(async () => {{ const cfg = await (await fetch('/api/occupancy/stations/toolbox-station-01/config')).json(); return cfg.active_thresholds && Number(cfg.active_thresholds.voxel_mm) === 20; }})()",
            15,
            "阈值恢复为 20 mm",
        )
        admin_threshold_restored = api_get(
            "/api/occupancy/stations/toolbox-station-01/config"
        )
        history_ids = [
            item.get("version_id")
            for item in admin_threshold_restored.get("threshold_history") or []
        ]
        if threshold_version_before not in history_ids:
            raise RuntimeError("阈值历史未保留原 TV-0001")
        if (
            admin_threshold_changed["active_thresholds"]["version_id"]
            not in history_ids
        ):
            raise RuntimeError("阈值历史未保留新版本")
        report["checks"]["admin_config_and_versions"] = {
            "baseline_versions_before": version_count_before,
            "baseline_published_version": active_after_publish,
            "baseline_versions_after": len(admin_after_publish["baseline_versions"]),
            "baseline_active_restored": admin_restored["active_baseline_version"][
                "version_id"
            ],
            "baseline_version_rows": len(admin_after_publish["baseline_versions"]),
            "threshold_version_before": threshold_version_before,
            "threshold_version_changed": admin_threshold_changed["active_thresholds"][
                "version_id"
            ],
            "threshold_version_restored": admin_threshold_restored["active_thresholds"][
                "version_id"
            ],
            "threshold_history": history_ids,
            "zone": admin_threshold_restored.get("inspection_zone"),
            "zone_in_exclude": any(
                box.get("min")
                == (admin_threshold_restored.get("inspection_zone") or {}).get("min")
                and box.get("max")
                == (admin_threshold_restored.get("inspection_zone") or {}).get("max")
                for box in admin_threshold_restored.get("exclude_rois") or []
            ),
        }
        scroll_to(cdp, ".change-baseline-list")
        report["screenshots"].append(
            cdp.screenshot("11_admin_config_baseline_versions.png")
        )

        # ---------------- Totals & console health ----------------
        time.sleep(0.4)
        total_runs = api_get("/api/changes/runs")
        occupancy_runs = [item for item in total_runs if item.get("occupancy_mode")]
        report["checks"]["occupancy_runs_summary"] = [
            {
                "id": item["id"],
                "rescan_capture_id": item["rescan_capture_id"],
                "status": item["status"],
                "occupancy_status": item.get("occupancy_status"),
                "occupancy_candidate_count": item.get("occupancy_candidate_count"),
                "baseline_version": item.get("baseline_version"),
                "threshold_version": item.get("threshold_version"),
            }
            for item in occupancy_runs[:20]
        ]
        report["checks"]["console_errors"] = cdp.console_errors
        report["checks"]["js_exceptions"] = cdp.exceptions
        report["checks"]["failed_responses"] = cdp.failed_responses
        if cdp.exceptions:
            raise RuntimeError(f"页面 JS 异常：{cdp.exceptions}")
        if cdp.failed_responses:
            raise RuntimeError(f"页面存在失败请求：{cdp.failed_responses}")
        report["ok"] = True
        report["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    except Exception as exc:  # noqa: BLE001
        report["ok"] = False
        report["error"] = f"{type(exc).__name__}: {exc}"
        if cdp is not None:
            report["checks"]["console_errors"] = cdp.console_errors
            report["checks"]["js_exceptions"] = cdp.exceptions
            report["checks"]["failed_responses"] = cdp.failed_responses
            try:
                report["screenshots"].append(cdp.screenshot("error_state.png"))
            except Exception:
                pass
    finally:
        if cdp is not None:
            cdp.close()
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except Exception:
            proc.kill()
        (OUT_DIR / "acceptance_result.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(
            json.dumps(
                {
                    "ok": report.get("ok"),
                    "error": report.get("error"),
                    "screenshots": len(report.get("screenshots", [])),
                },
                ensure_ascii=False,
            )
        )
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
