import { useEffect, useMemo, useRef, useState } from 'react';
import type { MutableRefObject, MouseEvent as ReactMouseEvent } from 'react';
import {
  Activity,
  AlertTriangle,
  Check,
  LoaderCircle,
  MapPin,
  Play,
  RefreshCw,
  RotateCcw,
  Upload,
  Video,
} from 'lucide-react';

export type GearDevice = {
  id: string;
  name: string;
  kind?: string;
  scene_id: string;
  mounted_scene_id?: string;
  coordinate_space?: string;
  anchor_display: number[];
  anchor_iris_m?: number[];
  rotation_axis: number[];
  radius_m?: number;
  teeth?: number;
  marker_angle_offset_deg?: number;
  target_rpm?: number;
  video_ids?: string[];
  source?: string;
  dataset?: string;
  synthetic?: boolean;
  notes?: string;
};
export type GearEvidenceFrame = { label?: string; t?: number; frame?: number; path: string };
export type GearEvidence = {
  frames?: GearEvidenceFrame[];
  composite?: string | null;
  time_range_s?: [number, number | null];
  alert_time_s?: number;
  recovery_time_s?: number | null;
};
export type GearVideo = {
  id: string;
  file: string;
  label: string;
  source: string;
  dataset?: string;
  synthetic?: boolean;
  notes?: string;
  fps?: number;
  width?: number;
  height?: number;
  frame_count?: number;
  duration_s?: number;
  config: Record<string, any>;
  synthetic_truth?: Record<string, any> | null;
  available?: boolean;
  url: string;
};
export type GearTimelineSample = {
  frame: number;
  t: number;
  detected: boolean;
  reason?: string | null;
  marker?: number[] | null;
  quality?: number;
  angle_deg?: number | null;
  unwrap_deg?: number | null;
  rpm?: number | null;
  rpm_reason?: string | null;
  direction?: string | null;
  condition?: string | null;
  pending_condition?: string | null;
  status: string;
  valid_ratio?: number;
  window_samples?: number;
  fit_rms_deg?: number | null;
};
export type GearEvent = {
  event_index: number;
  type: string;
  onset_time_s: number;
  alert_time_s: number;
  end_time_s: number | null;
  recovery_time_s?: number | null;
  recovered?: boolean;
  duration_s?: number;
  measured_rpm_median?: number | null;
  measured_rpm_min?: number | null;
  measured_rpm_max?: number | null;
  target_rpm?: number;
  max_deviation_ratio?: number | null;
  record_id?: string | null;
  review_status?: string;
  evidence?: GearEvidence | null;
  evidence_path?: string;
};
export type GearSyntheticSelfCheck = {
  label?: string;
  truth_note?: string;
  expected_windows?: { type: string; start_s: number; end_s: number }[];
  matched_windows?: {
    type: string;
    command_start_s: number;
    command_end_s: number;
    event_onset_s?: number;
    event_alert_s?: number;
    event_recovery_s?: number | null;
    detection_delay_s?: number;
    recovery_delay_s?: number | null;
  }[];
  false_alarm_count?: number;
  false_alarm_in_command_normal_count?: number;
  missed_alarm_count?: number;
  rpm_error_vs_command?: { median_abs_error_rpm?: number; mae_rpm?: number; p90_abs_error_rpm?: number; max_abs_error_rpm?: number } | null;
  normal_segment_rpm_error_vs_command?: { median_abs_error_rpm?: number; mae_rpm?: number; p90_abs_error_rpm?: number; max_abs_error_rpm?: number } | null;
};
export type GearRunDetail = {
  id: string;
  video_id: string;
  device_id: string;
  scene_id: string;
  label?: string;
  source?: string;
  created_at: string;
  config: Record<string, any>;
  analysis_id?: string;
  summary: Record<string, any>;
  timeline: GearTimelineSample[];
  events: GearEvent[];
  reference?: Record<string, any> | null;
  accuracy?: Record<string, any> | null;
  synthetic_self_check?: GearSyntheticSelfCheck | null;
  video?: GearVideo | null;
  device?: GearDevice | null;
  target_rpm?: number;
  event_record_ids?: string[];
  idempotent_replay?: boolean;
};
export type GearRunSummary = {
  id: string;
  video_id: string;
  device_id: string;
  scene_id: string;
  label?: string;
  source?: string;
  created_at: string;
  summary: Record<string, any>;
  event_record_ids: string[];
  target_rpm?: number;
};
export type GearPoseState = {
  deviceId: string;
  angleDeg: number;
  highlight: boolean;
  status: string;
  rpm: number | null;
  targetRpm: number;
  t: number;
  alertType: string | null;
  activeEventIndex: number | null;
  videoId: string | null;
};
export type GearDisplayState = {
  deviceId: string;
  t: number;
  duration: number;
  rpm: number | null;
  targetRpm: number;
  status: string;
  condition: string | null;
  pendingCondition: string | null;
  reason: string | null;
  highlight: boolean;
  activeEventIndex: number | null;
  alertType: string | null;
  alertTime: number | null;
  angleDeg: number;
  marker: [number, number] | null;
  validRatio: number | null;
  quality: number | null;
  direction: string | null;
  valid: boolean;
};
export type GearRecordLike = {
  id: string;
  device_id: string;
  anomaly_type: string;
  status: string;
  captured_at: string;
  evidence_path: string;
  review_status: string;
  source: string;
  details: Record<string, any>;
};

const API = '';
function newClientId() {
  const cryptoApi = globalThis.crypto as Crypto | undefined;
  if (cryptoApi && typeof cryptoApi.randomUUID === 'function') return cryptoApi.randomUUID();
  return `gear-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}
function fmtTime(iso?: string) {
  if (!iso) return '—';
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString('zh-CN', { hour12: false });
}
function mediaUrl(path?: string | null) {
  if (!path) return '';
  if (/^(https?:)?\/\//.test(path) || path.startsWith('/') || path.startsWith('data:')) return path;
  return `${API}/${path}`;
}

export type GearEvalState = {
  t: number;
  angleDeg: number;
  rpm: number | null;
  absRpm: number | null;
  direction: string | null;
  status: string;
  condition: string | null;
  pendingCondition: string | null;
  reason: string | null;
  activeEvent: GearEvent | null;
  highlight: boolean;
  targetRpm: number;
  sample: GearTimelineSample | null;
  validRatio: number | null;
  quality: number | null;
  marker: [number, number] | null;
  valid: boolean;
};

export function evaluateGearAt(run: GearRunDetail | null, t: number): GearEvalState {
  const targetRpm = Number(run?.config?.target_rpm ?? 30);
  const empty: GearEvalState = {
    t,
    angleDeg: 0,
    rpm: null,
    absRpm: null,
    direction: null,
    status: run ? '无法测量' : '待机',
    condition: null,
    pendingCondition: null,
    reason: null,
    activeEvent: null,
    highlight: false,
    targetRpm,
    sample: null,
    validRatio: null,
    quality: null,
    marker: null,
    valid: false,
  };
  if (!run || !run.timeline?.length) return empty;
  const timeline = run.timeline;
  let low = 0;
  let high = timeline.length - 1;
  let idx = 0;
  while (low <= high) {
    const mid = (low + high) >> 1;
    if (timeline[mid].t <= t + 1e-9) {
      idx = mid;
      low = mid + 1;
    } else {
      high = mid - 1;
    }
  }
  const sample = timeline[idx] ?? timeline[timeline.length - 1];
  // Angle: use last valid unwrapped sample and extrapolate with its RPM.
  let prevValid: GearTimelineSample | null = null;
  for (let i = idx; i >= 0; i -= 1) {
    if (timeline[i].unwrap_deg != null) {
      prevValid = timeline[i];
      break;
    }
  }
  let angleDeg = 0;
  if (prevValid && prevValid.unwrap_deg != null) {
    const rpm = prevValid.rpm ?? 0;
    angleDeg = prevValid.unwrap_deg + rpm * 6 * Math.max(0, t - prevValid.t);
  } else {
    const nextValid = timeline.find((item) => item.unwrap_deg != null);
    if (nextValid && nextValid.unwrap_deg != null) angleDeg = nextValid.unwrap_deg;
  }
  let activeEvent: GearEvent | null = null;
  for (const event of run.events ?? []) {
    const start = Number(event.alert_time_s ?? event.onset_time_s ?? 0);
    const end = event.end_time_s;
    if (t >= start - 1e-6 && (end == null || t < Number(end))) {
      activeEvent = event;
      break;
    }
  }
  const rpm = sample.rpm ?? null;
  const marker =
    Array.isArray(sample.marker) && sample.marker.length >= 2
      ? ([Number(sample.marker[0]), Number(sample.marker[1])] as [number, number])
      : null;
  // At the exact alert boundary the backend sample (rounded timestamps) can
  // still read "确认中"; once the event is active on the shared timeline it is
  // already a sustained alert, so project that state to the UI.
  const inActiveAlert = Boolean(activeEvent) && sample.status === '确认中';
  const status = inActiveAlert ? String(activeEvent?.type ?? '') : (sample.status ?? '无法测量');
  return {
    t,
    angleDeg,
    rpm,
    absRpm: rpm == null ? null : Math.abs(rpm),
    direction: sample.direction ?? null,
    status,
    condition: inActiveAlert ? status : (sample.condition ?? null),
    pendingCondition: inActiveAlert ? null : (sample.pending_condition ?? null),
    reason: sample.rpm_reason ?? sample.reason ?? null,
    activeEvent,
    highlight: Boolean(activeEvent),
    targetRpm,
    sample,
    validRatio: sample.valid_ratio ?? null,
    quality: sample.quality ?? null,
    marker,
    valid: Boolean(sample.detected),
  };
}

function statusClass(status: string) {
  if (status === '正常') return 'normal';
  if (status === '转速偏低' || status === '转速偏高' || status === '停止') return 'alert';
  if (status === '确认中') return 'pending';
  return 'unknown';
}
function eventClass(type: string) {
  if (type === '停止') return 'stop';
  if (type === '转速偏高') return 'high';
  return 'low';
}

function GearCurve({
  run,
  currentTime,
  onSeek,
}: {
  run: GearRunDetail;
  currentTime: number;
  onSeek: (t: number) => void;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const duration = Number(run.summary?.duration_s ?? run.video?.duration_s ?? run.timeline[run.timeline.length - 1]?.t ?? 1);
  const target = Number(run.config?.target_rpm ?? 30);
  const ratio = Number(run.config?.deviation_ratio ?? 0.2);
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    const W = 600;
    const H = 250;
    canvas.width = W;
    canvas.height = H;
    const padL = 40;
    const padR = 12;
    const padT = 16;
    const padB = 24;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;
    const rpms = run.timeline.map((sample) => (sample.rpm == null ? null : Math.abs(sample.rpm)));
    const maxRpmRaw = Math.max(target * 1.4, ...rpms.filter((v): v is number => v != null), 1);
    const maxRpm = Math.ceil(maxRpmRaw / 10) * 10;
    const xOf = (t: number) => padL + (Math.max(0, Math.min(duration, t)) / Math.max(duration, 1e-6)) * plotW;
    const yOf = (rpm: number) => padT + plotH - (Math.max(0, Math.min(maxRpm, rpm)) / maxRpm) * plotH;
    ctx.fillStyle = '#08141c';
    ctx.fillRect(0, 0, W, H);
    // allowed band and target line
    const low = target * (1 - ratio);
    const high = target * (1 + ratio);
    ctx.fillStyle = 'rgba(88,203,180,0.10)';
    ctx.fillRect(padL, yOf(high), plotW, Math.max(1, yOf(low) - yOf(high)));
    ctx.strokeStyle = 'rgba(88,203,180,0.35)';
    ctx.setLineDash([5, 5]);
    ctx.beginPath();
    ctx.moveTo(padL, yOf(target));
    ctx.lineTo(W - padR, yOf(target));
    ctx.stroke();
    ctx.setLineDash([]);
    // grid labels
    ctx.strokeStyle = '#17303a';
    ctx.lineWidth = 1;
    ctx.fillStyle = '#7f979c';
    ctx.font = '18px Consolas, monospace';
    ctx.textAlign = 'right';
    for (let i = 0; i <= 4; i += 1) {
      const value = (maxRpm / 4) * i;
      const y = yOf(value);
      ctx.beginPath();
      ctx.moveTo(padL, y);
      ctx.lineTo(W - padR, y);
      ctx.stroke();
      ctx.fillText((i === 4 ? '' : '') + value.toFixed(0), padL - 6, y + 6);
    }
    ctx.textAlign = 'left';
    ctx.fillText(`${run.video?.fps ?? 15}fps`, padL, H - 6);
    ctx.textAlign = 'right';
    ctx.fillText(`${duration.toFixed(1)}s`, W - padR, H - 6);
    // event shading
    for (const event of run.events ?? []) {
      const start = Number(event.onset_time_s ?? event.alert_time_s ?? 0);
      const end = event.end_time_s == null ? duration : Number(event.end_time_s);
      const x0 = xOf(start);
      const x1 = Math.max(x0 + 2, xOf(end));
      ctx.fillStyle = eventClass(event.type) === 'stop' ? 'rgba(244,119,111,0.20)' : eventClass(event.type) === 'high' ? 'rgba(226,175,98,0.18)' : 'rgba(244,119,111,0.16)';
      ctx.fillRect(x0, padT, x1 - x0, plotH);
      ctx.strokeStyle = eventClass(event.type) === 'stop' ? '#f4776f' : eventClass(event.type) === 'high' ? '#e2af62' : '#f4776f';
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.moveTo(xOf(Number(event.alert_time_s ?? start)), padT);
      ctx.lineTo(xOf(Number(event.alert_time_s ?? start)), padT + plotH);
      ctx.stroke();
      ctx.fillStyle = '#ffd9a1';
      ctx.textAlign = 'left';
      ctx.font = '18px Arial';
      ctx.fillText(event.type, x0 + 4, padT + 18);
    }
    // rpm trace
    ctx.lineWidth = 2.4;
    let lastPoint: [number, number] | null = null;
    for (let i = 0; i < run.timeline.length; i += 1) {
      const sample = run.timeline[i];
      if (sample.rpm == null) {
        lastPoint = null;
        continue;
      }
      const x = xOf(sample.t);
      const y = yOf(Math.abs(sample.rpm));
      if (lastPoint) {
        ctx.strokeStyle =
          sample.status === '正常' ? '#58cbb4' : sample.status === '转速偏低' || sample.status === '转速偏高' || sample.status === '停止' ? '#f4776f' : '#e2af62';
        ctx.beginPath();
        ctx.moveTo(lastPoint[0], lastPoint[1]);
        ctx.lineTo(x, y);
        ctx.stroke();
      }
      lastPoint = [x, y];
    }
    // playhead
    const px = xOf(currentTime);
    ctx.strokeStyle = '#e8f4f5';
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    ctx.moveTo(px, padT);
    ctx.lineTo(px, padT + plotH);
    ctx.stroke();
    ctx.fillStyle = '#ffd34d';
    ctx.beginPath();
    ctx.arc(px, padT + plotH, 4, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = '#9fb6b9';
    ctx.font = '17px Arial';
    ctx.textAlign = 'left';
    ctx.fillText(`目标 ${target.toFixed(0)} rpm`, padL + 4, padT + 16);
  }, [run, currentTime, duration, target, ratio]);
  return (
    <canvas
      ref={canvasRef}
      className="gear-curve"
      title="转速曲线：点击可跳转视频时间"
      onClick={(event) => {
        const rect = event.currentTarget.getBoundingClientRect();
        const rel = (event.clientX - rect.left) / Math.max(rect.width, 1);
        const padFraction = 40 / 600;
        const usable = Math.max(0.01, 1 - padFraction - 12 / 600);
        const t = ((rel - padFraction) / usable) * duration;
        onSeek(Math.max(0, Math.min(duration, t)));
      }}
    />
  );
}

const CONFIG_FIELDS: { key: string; label: string; step?: number; min?: number; max?: number }[] = [
  { key: 'target_rpm', label: '目标转速 rpm', step: 0.5, min: 0.1 },
  { key: 'deviation_ratio', label: '偏差阈值（比例，0.2=20%）', step: 0.01, min: 0.01, max: 0.95 },
  { key: 'deviation_duration_s', label: '偏差持续时间 s', step: 0.1, min: 0.1 },
  { key: 'stop_rpm_eps', label: '停止判定 rpm', step: 0.1, min: 0 },
  { key: 'stop_duration_s', label: '停止持续时间 s', step: 0.1, min: 0.2 },
  { key: 'window_sec', label: '滑动时间窗 s', step: 0.1, min: 0.1 },
  { key: 'min_window_samples', label: '窗口最少有效样本', step: 1, min: 2 },
  { key: 'min_valid_ratio', label: '窗口最低有效占比', step: 0.05, min: 0.05, max: 1 },
  { key: 'blur_var_min', label: '模糊判定阈值', step: 5, min: 0 },
];

export function GearMonitorPanel({
  devices,
  videos,
  runs,
  activeRun,
  selectedRecord,
  busy,
  seekRequest,
  poseRef,
  onRunLoaded,
  onOpenRun,
  onRecordsChanged,
  onSelectRecordById,
  onReview,
  onVideosChanged,
  onUiState,
  onToast,
  onError,
}: {
  devices: GearDevice[];
  videos: GearVideo[];
  runs: GearRunSummary[];
  activeRun: GearRunDetail | null;
  selectedRecord: GearRecordLike | null;
  busy: boolean;
  seekRequest: { nonce: number; t: number } | null;
  poseRef: MutableRefObject<GearPoseState>;
  onRunLoaded: (run: GearRunDetail) => void;
  onOpenRun: (runId: string) => Promise<void>;
  onRecordsChanged: () => Promise<void>;
  onSelectRecordById: (recordId: string) => void;
  onReview: (recordId: string, status: '待复核' | '已完成') => Promise<void>;
  onVideosChanged: () => Promise<void>;
  onUiState: (state: GearDisplayState) => void;
  onToast: (message: string) => void;
  onError: (message: string | null, api?: boolean) => void;
}) {
  const defaultDevice = devices[0] ?? null;
  const [selectedVideoId, setSelectedVideoId] = useState<string>(activeRun?.video_id ?? videos[0]?.id ?? '');
  const [config, setConfig] = useState<Record<string, any>>(() => ({ ...(videos[0]?.config ?? {}) }));
  const [pickMode, setPickMode] = useState<'none' | 'center' | 'roi'>('none');
  const [roiStart, setRoiStart] = useState<[number, number] | null>(null);
  const [selectedEventIndex, setSelectedEventIndex] = useState<number | null>(null);
  const [ui, setUi] = useState<GearDisplayState>(() => ({
    deviceId: defaultDevice?.id ?? 'GEAR-BENCH-01',
    t: 0,
    duration: 0,
    rpm: null,
    targetRpm: Number(defaultDevice?.target_rpm ?? 30),
    status: '待机',
    condition: null,
    pendingCondition: null,
    reason: null,
    highlight: false,
    activeEventIndex: null,
    alertType: null,
    alertTime: null,
    angleDeg: 0,
    marker: null,
    validRatio: null,
    quality: null,
    direction: null,
    valid: false,
  }));
  const [reference, setReference] = useState<{ timestamps_s: number[]; rpm: number[]; label: string } | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [videoSize, setVideoSize] = useState<{ width: number; height: number }>({ width: 640, height: 480 });
  const videoRef = useRef<HTMLVideoElement>(null);
  const clientKeysRef = useRef<Record<string, string>>({});
  const pendingSeekRef = useRef<{ t: number; nonce: number } | null>(null);
  const lastSeekNonceRef = useRef(-1);
  const onUiStateRef = useRef(onUiState);
  onUiStateRef.current = onUiState;
  const selectedVideo = videos.find((item) => item.id === selectedVideoId) ?? null;
  const runForVideo = activeRun && activeRun.video_id === selectedVideoId ? activeRun : null;
  const deviceForRun = activeRun?.device ?? defaultDevice;
  const activeDeviceId = deviceForRun?.id ?? defaultDevice?.id ?? 'GEAR-BENCH-01';
  const roi = (Array.isArray(config.roi) && config.roi.length === 4 ? config.roi : [150, 70, 340, 340]) as number[];
  const center = (Array.isArray(config.center) && config.center.length === 2 ? config.center : [320, 240]) as number[];
  const duration = Number(runForVideo?.summary?.duration_s ?? selectedVideo?.duration_s ?? 0);
  const recordedEvent = selectedRecord?.details?.layer === 'gear' ? (selectedRecord.details.gear as Record<string, any>) : null;

  useEffect(() => {
    if (activeRun) {
      setSelectedVideoId(activeRun.video_id);
      setConfig({ ...(activeRun.config ?? {}) });
      if (selectedRecord?.details?.layer === 'gear') {
        const idx = Number(selectedRecord.details.gear?.event_index);
        setSelectedEventIndex(Number.isFinite(idx) ? idx : null);
      }
    }
  }, [activeRun?.id, selectedRecord?.id]);

  useEffect(() => {
    if (selectedVideoId && videos.length && !videos.some((video) => video.id === selectedVideoId)) {
      setSelectedVideoId(videos[0].id);
      setConfig({ ...(videos[0].config ?? {}) });
    }
  }, [videos, selectedVideoId]);

  useEffect(() => {
    if (!videos.length) return;
    if (!selectedVideoId) {
      setSelectedVideoId(videos[0].id);
      setConfig({ ...(videos[0].config ?? {}) });
    }
  }, [videos, selectedVideoId]);

  useEffect(() => {
    if (!seekRequest || seekRequest.nonce === lastSeekNonceRef.current) return;
    lastSeekNonceRef.current = seekRequest.nonce;
    pendingSeekRef.current = seekRequest;
    const video = videoRef.current;
    if (video && Number.isFinite(video.duration)) {
      video.pause();
      video.currentTime = Math.max(0, Math.min(video.duration - 0.01, seekRequest.t));
      pendingSeekRef.current = null;
    }
  }, [seekRequest, selectedVideoId]);

  // Playback loop: drives 3D gear pose at display refresh rate and UI at ~10 Hz.
  useEffect(() => {
    let raf = 0;
    let lastUi = 0;
    const loop = () => {
      const video = videoRef.current;
      const t = video?.currentTime ?? 0;
      const deviceId = activeDeviceId;
      const targetRpm = Number(runForVideo?.config?.target_rpm ?? deviceForRun?.target_rpm ?? 30);
      const dur = Number(runForVideo?.summary?.duration_s ?? videos.find((item) => item.id === selectedVideoId)?.duration_s ?? 0);
      const now = performance.now();
      if (runForVideo) {
        const state = evaluateGearAt(runForVideo, t);
        const forcedHighlight = Boolean(
          selectedRecord?.details?.layer === 'gear' &&
            runForVideo.id === selectedRecord.details.gear?.run_id &&
            state.activeEvent,
        );
        const highlight = state.highlight || forcedHighlight;
        poseRef.current = {
          deviceId,
          angleDeg: state.angleDeg,
          highlight,
          status: state.status,
          rpm: state.rpm,
          targetRpm: state.targetRpm,
          t,
          alertType: state.activeEvent?.type ?? null,
          activeEventIndex: state.activeEvent?.event_index ?? null,
          videoId: selectedVideoId || null,
        };
        if (now - lastUi > 90) {
          lastUi = now;
          const next: GearDisplayState = {
            deviceId,
            t,
            duration: dur,
            rpm: state.rpm,
            targetRpm: state.targetRpm,
            status: state.status,
            condition: state.condition,
            pendingCondition: state.pendingCondition,
            reason: state.reason,
            highlight,
            activeEventIndex: state.activeEvent?.event_index ?? null,
            alertType: state.activeEvent?.type ?? null,
            alertTime: state.activeEvent?.alert_time_s ?? null,
            angleDeg: state.angleDeg,
            marker: state.marker,
            validRatio: state.validRatio,
            quality: state.quality,
            direction: state.direction,
            valid: state.valid,
          };
          setUi(next);
          onUiStateRef.current(next);
        }
      } else if (now - lastUi > 220) {
        lastUi = now;
        const next: GearDisplayState = {
          deviceId,
          t,
          duration: dur,
          rpm: null,
          targetRpm,
          status: '待机',
          condition: null,
          pendingCondition: null,
          reason: null,
          highlight: false,
          activeEventIndex: null,
          alertType: null,
          alertTime: null,
          angleDeg: 0,
          marker: null,
          validRatio: null,
          quality: null,
          direction: null,
          valid: false,
        };
        poseRef.current = {
          deviceId,
          angleDeg: 0,
          highlight: false,
          status: '待机',
          rpm: null,
          targetRpm,
          t,
          alertType: null,
          activeEventIndex: null,
          videoId: selectedVideoId || null,
        };
        setUi(next);
        onUiStateRef.current(next);
      }
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
  }, [runForVideo, selectedVideoId, selectedRecord, activeDeviceId, deviceForRun, poseRef, videos]);

  const headerSource = runForVideo?.source ?? selectedVideo?.source ?? deviceForRun?.source ?? '—';
  const isSynthetic = Boolean(runForVideo?.video?.synthetic ?? selectedVideo?.synthetic ?? deviceForRun?.synthetic);

  const handleSelectVideo = (videoId: string) => {
    setSelectedVideoId(videoId);
    const video = videos.find((item) => item.id === videoId);
    if (video) setConfig({ ...video.config });
    setReference(null);
    setSelectedEventIndex(null);
    setPickMode('none');
    setRoiStart(null);
  };

  const handleUploadVideo = async (file: File) => {
    setUploading(true);
    try {
      const form = new FormData();
      form.append('file', file);
      const response = await fetch(`${API}/api/gear/videos/upload`, { method: 'POST', body: form });
      if (!response.ok) throw new Error(`上传失败：HTTP ${response.status}`);
      const entry = await response.json() as GearVideo;
      await onVideosChanged();
      setSelectedVideoId(entry.id);
      setConfig({ ...entry.config });
      onToast(`已导入固定机位视频：${entry.label}（请确认 ROI / 轴心 / 目标转速后分析）`);
      onError(null);
    } catch (error) {
      onToast(error instanceof Error ? error.message : '视频上传失败');
    } finally {
      setUploading(false);
    }
  };

  const handleReferenceFile = async (file: File) => {
    try {
      const text = await file.text();
      const timestamps: number[] = [];
      const rpms: number[] = [];
      for (const line of text.split(/\r?\n/)) {
        const parts = line.trim().split(/[,;\t]/).map((part) => part.trim());
        if (parts.length < 2) continue;
        const t = Number(parts[0]);
        const rpm = Number(parts[1]);
        if (Number.isFinite(t) && Number.isFinite(rpm)) {
          timestamps.push(t);
          rpms.push(rpm);
        }
      }
      if (timestamps.length < 3) throw new Error('参考 CSV 至少需要 3 行 time_s,rpm 数据');
      setReference({ timestamps_s: timestamps, rpm: rpms, label: `参考转速 CSV：${file.name}` });
      onToast(`已载入参考转速 ${timestamps.length} 个采样点（${file.name}）`);
    } catch (error) {
      onToast(error instanceof Error ? error.message : '参考转速文件解析失败');
    }
  };

  const patchConfig = (key: string, value: any) => {
    setConfig((previous) => ({ ...previous, [key]: value }));
  };

  const handleAnalyze = async () => {
    if (!selectedVideoId || submitting || busy) return;
    const payloadConfig = { ...config };
    if (!Array.isArray(payloadConfig.roi) || payloadConfig.roi.length !== 4) {
      onToast('ROI 需要 4 个数字 [x, y, w, h]');
      return;
    }
    if (!Array.isArray(payloadConfig.center) || payloadConfig.center.length !== 2) {
      onToast('轴心需要 2 个数字 [cx, cy]');
      return;
    }
    for (const key of ['marker_hsv_lower', 'marker_hsv_upper']) {
      if (!Array.isArray(payloadConfig[key]) || payloadConfig[key].length !== 3) {
        onToast('标记 HSV 需要 3 个数字 [H, S, V]');
        return;
      }
    }
    const signature = JSON.stringify({ video_id: selectedVideoId, config: payloadConfig, reference });
    const clientKey = clientKeysRef.current[signature] ?? newClientId();
    clientKeysRef.current[signature] = clientKey;
    setSubmitting(true);
    onError(null);
    try {
      const response = await fetch(`${API}/api/gear/runs`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          video_id: selectedVideoId,
          device_id: activeDeviceId,
          config: payloadConfig,
          reference,
          client_request_id: clientKey,
        }),
      });
      if (!response.ok) {
        let detail = '';
        try {
          const body = await response.json() as { detail?: string };
          detail = typeof body?.detail === 'string' ? `：${body.detail}` : '';
        } catch {
          detail = '';
        }
        throw new Error(`接口错误：POST /api/gear/runs 返回 HTTP ${response.status}${detail}`);
      }
      const run = await response.json() as GearRunDetail;
      onRunLoaded(run);
      setSelectedEventIndex(run.events[0]?.event_index ?? null);
      await onRecordsChanged();
      const video = videoRef.current;
      if (video) {
        video.currentTime = 0;
        void video.play().catch(() => undefined);
      }
      const eventsText = run.events.length ? run.events.map((event) => `${event.type}@${event.alert_time_s?.toFixed(2)}s`).join('，') : '无持续告警';
      onToast(`分析完成：${eventsText}；已保存运行 ${run.id}${run.idempotent_replay ? '（幂等复用）' : ''}`);
    } catch (error) {
      const message = error instanceof Error ? error.message : '视频分析失败';
      if (message.includes('Failed to fetch') || error instanceof TypeError) {
        onError('连接失败：POST /api/gear/runs 未到达后端（Failed to fetch）。', false);
      } else {
        onError(message, true);
      }
      onToast(message);
    } finally {
      setSubmitting(false);
    }
  };

  const seekVideo = (t: number, play = false) => {
    const video = videoRef.current;
    if (!video) return;
    const clamped = Math.max(0, Math.min(Number.isFinite(video.duration) ? video.duration - 0.01 : t, t));
    video.currentTime = clamped;
    if (play) void video.play().catch(() => undefined);
  };

  const handleReplay = () => {
    const video = videoRef.current;
    setSelectedEventIndex(null);
    if (video) {
      video.pause();
      video.currentTime = 0;
      void video.play().catch(() => undefined);
    }
    poseRef.current = {
      ...poseRef.current,
      angleDeg: 0,
      highlight: false,
      activeEventIndex: null,
      alertType: null,
      t: 0,
    };
    onToast('已重播当前运行并清除本次显示状态；历史巡检记录保持可回查');
  };

  const handleEventClick = (event: GearEvent) => {
    setSelectedEventIndex(event.event_index);
    const t = Number(event.alert_time_s ?? event.onset_time_s ?? 0);
    seekVideo(t);
    if (event.record_id) onSelectRecordById(event.record_id);
  };

  const eventForDisplay = runForVideo?.events.find((event) => event.event_index === selectedEventIndex)
    ?? runForVideo?.events.find((event) => event.event_index === ui.activeEventIndex)
    ?? (selectedEventIndex != null ? runForVideo?.events.find((event) => event.event_index === selectedEventIndex) : null)
    ?? (recordedEvent ? runForVideo?.events.find((event) => event.record_id === selectedRecord?.id) : null)
    ?? null;
  const reviewStatus = eventForDisplay?.review_status ?? selectedRecord?.review_status ?? '待复核';

  const handleVideoClick = (event: ReactMouseEvent<HTMLDivElement>) => {
    if (pickMode === 'none') return;
    const video = videoRef.current;
    if (!video) return;
    const rect = video.getBoundingClientRect();
    const width = video.videoWidth || videoSize.width;
    const height = video.videoHeight || videoSize.height;
    const x = ((event.clientX - rect.left) / Math.max(rect.width, 1)) * width;
    const y = ((event.clientY - rect.top) / Math.max(rect.height, 1)) * height;
    if (!Number.isFinite(x) || !Number.isFinite(y)) return;
    if (pickMode === 'center') {
      patchConfig('center', [Math.round(x * 10) / 10, Math.round(y * 10) / 10]);
      setPickMode('none');
      onToast(`已设置轴心：${Math.round(x)}, ${Math.round(y)}`);
      return;
    }
    if (!roiStart) {
      setRoiStart([Math.round(x), Math.round(y)]);
      onToast('ROI 起点已记录，请点击对角线第二个角');
      return;
    }
    const x0 = Math.min(roiStart[0], Math.round(x));
    const y0 = Math.min(roiStart[1], Math.round(y));
    const w = Math.abs(Math.round(x) - roiStart[0]);
    const h = Math.abs(Math.round(y) - roiStart[1]);
    setRoiStart(null);
    setPickMode('none');
    if (w < 10 || h < 10) {
      onToast('ROI 太小，请重新框选');
      return;
    }
    patchConfig('roi', [x0, y0, w, h]);
    onToast(`已设置 ROI：[${x0}, ${y0}, ${w}, ${h}]`);
  };

  const onLoadedMetadata = () => {
    const video = videoRef.current;
    if (video && video.videoWidth && video.videoHeight) {
      setVideoSize({ width: video.videoWidth, height: video.videoHeight });
    }
    const pending = pendingSeekRef.current;
    if (video && pending) {
      pendingSeekRef.current = null;
      video.pause();
      video.currentTime = Math.max(0, Math.min(video.duration - 0.01, pending.t));
    }
  };

  const videoUrl = selectedVideoId ? `${API}/api/gear/videos/${selectedVideoId}/file` : '';
  const historyRuns = useMemo(
    () => runs.filter((run) => !selectedVideoId || run.video_id === selectedVideoId),
    [runs, selectedVideoId],
  );
  const durationForCurve = duration || Number(ui.duration) || 1;

  return (
    <section className="panel gear-panel" id="gear-panel">
      <div className="panel-head">
        <div><div className="eyebrow">DYNAMIC DEVICE · SINGLE GEAR VIDEO</div><h2>动态设备 · 齿轮视频巡检</h2></div>
        <span className={`quick-tag ${isSynthetic ? '' : 'real-tag'}`}>{isSynthetic ? '合成样例·非实测' : '导入视频'}</span>
      </div>
      {defaultDevice && (
        <div className="gear-device-card">
          <div><b>{deviceForRun?.id ?? defaultDevice.id} · {deviceForRun?.name ?? defaultDevice.name}</b><span>{deviceForRun?.scene_id ?? defaultDevice.scene_id}</span></div>
          <small>来源：{deviceForRun?.source ?? defaultDevice.source}</small>
          <small>三维锚点 {Array.isArray(deviceForRun?.anchor_display ?? defaultDevice.anchor_display) ? (deviceForRun?.anchor_display ?? defaultDevice.anchor_display).map((v: number) => Number(v).toFixed(2)).join(', ') : '—'} m · 旋转轴 {Array.isArray(deviceForRun?.rotation_axis ?? defaultDevice.rotation_axis) ? (deviceForRun?.rotation_axis ?? defaultDevice.rotation_axis).join(', ') : '—'}</small>
          <small>台架数据与 IRIS-v2 厂房点云资产来源独立；厂房点云保持原样作为三维底图。</small>
        </div>
      )}
      <div className="gear-row gear-video-row">
        <label className="gear-field grow">
          <span>固定机位视频</span>
          <select value={selectedVideoId} onChange={(event) => handleSelectVideo(event.target.value)}>
            {videos.map((video) => (
              <option key={video.id} value={video.id}>{video.label}{video.synthetic ? ' [合成]' : ''}</option>
            ))}
          </select>
        </label>
        <label className="gear-upload" title="导入固定机位视频（webm/mp4/avi/mov/mkv）">
          <Upload size={13} />{uploading ? '上传中' : '导入视频'}
          <input
            type="file"
            accept="video/*"
            onChange={(event) => {
              const file = event.target.files?.[0];
              event.currentTarget.value = '';
              if (file) void handleUploadVideo(file);
            }}
          />
        </label>
      </div>
      {selectedVideo && (
        <div className="gear-video-meta">
          <span>{selectedVideo.width}×{selectedVideo.height} · {selectedVideo.fps} fps · {selectedVideo.duration_s}s</span>
          <span>{selectedVideo.source}</span>
        </div>
      )}
      <div className="gear-config-toggle">
        <button className={`kind-pill ${pickMode === 'center' ? 'active' : ''}`} onClick={() => setPickMode(pickMode === 'center' ? 'none' : 'center')}>点选轴心</button>
        <button className={`kind-pill ${pickMode === 'roi' ? 'active' : ''}`} onClick={() => { setPickMode(pickMode === 'roi' ? 'none' : 'roi'); setRoiStart(null); }}>框选 ROI</button>
        {pickMode !== 'none' && (
          <span className="gear-pick-hint">{pickMode === 'center' ? '请在画面点击齿轮轴心' : roiStart ? '请点击 ROI 对角第二点' : '请点击 ROI 左上/起始角'}</span>
        )}
      </div>
      <div className="gear-video-wrap">
        {videoUrl ? (
          <video
            ref={videoRef}
            src={videoUrl}
            controls
            muted
            playsInline
            preload="auto"
            onLoadedMetadata={onLoadedMetadata}
            onSeeked={onLoadedMetadata}
          />
        ) : (
          <div className="gear-no-video"><Video size={20} />暂无固定机位视频，请导入</div>
        )}
        {videoUrl && (
          <div className={`gear-overlay ${pickMode !== 'none' ? 'picking' : ''}`} onClick={handleVideoClick}>
            <div
              className="gear-roi-box"
              style={{
                left: `${(roi[0] / Math.max(videoSize.width, 1)) * 100}%`,
                top: `${(roi[1] / Math.max(videoSize.height, 1)) * 100}%`,
                width: `${(roi[2] / Math.max(videoSize.width, 1)) * 100}%`,
                height: `${(roi[3] / Math.max(videoSize.height, 1)) * 100}%`,
              }}
            />
            <div
              className="gear-center-cross"
              style={{
                left: `${(center[0] / Math.max(videoSize.width, 1)) * 100}%`,
                top: `${(center[1] / Math.max(videoSize.height, 1)) * 100}%`,
              }}
            />
            {roiStart && (
              <div
                className="gear-roi-start"
                style={{
                  left: `${(roiStart[0] / Math.max(videoSize.width, 1)) * 100}%`,
                  top: `${(roiStart[1] / Math.max(videoSize.height, 1)) * 100}%`,
                }}
              />
            )}
            {runForVideo && ui.marker && (
              <div
                className="gear-marker-dot"
                style={{
                  left: `${(ui.marker[0] / Math.max(videoSize.width, 1)) * 100}%`,
                  top: `${(ui.marker[1] / Math.max(videoSize.height, 1)) * 100}%`,
                }}
                title="当前帧跟踪到的转动标记"
              />
            )}
          </div>
        )}
      </div>
      <div className="gear-config-grid">
        <label><span>ROI x</span><input type="number" value={roi[0]} onChange={(event) => patchConfig('roi', [Number(event.target.value), roi[1], roi[2], roi[3]])} /></label>
        <label><span>ROI y</span><input type="number" value={roi[1]} onChange={(event) => patchConfig('roi', [roi[0], Number(event.target.value), roi[2], roi[3]])} /></label>
        <label><span>ROI w</span><input type="number" value={roi[2]} onChange={(event) => patchConfig('roi', [roi[0], roi[1], Number(event.target.value), roi[3]])} /></label>
        <label><span>ROI h</span><input type="number" value={roi[3]} onChange={(event) => patchConfig('roi', [roi[0], roi[1], roi[2], Number(event.target.value)])} /></label>
        <label><span>轴心 x</span><input type="number" value={center[0]} onChange={(event) => patchConfig('center', [Number(event.target.value), center[1]])} /></label>
        <label><span>轴心 y</span><input type="number" value={center[1]} onChange={(event) => patchConfig('center', [center[0], Number(event.target.value)])} /></label>
        <label><span>目标转速 rpm</span><input type="number" step="0.5" value={config.target_rpm ?? 30} onChange={(event) => patchConfig('target_rpm', Number(event.target.value))} /></label>
        <label className="gear-hsv-label">
          <span>标记 HSV 下限 H,S,V</span>
          <div className="gear-hsv-row">
            {[0, 1, 2].map((index) => (
              <input
                key={`lower-${index}`}
                type="number"
                value={(Array.isArray(config.marker_hsv_lower) ? config.marker_hsv_lower : [0, 110, 110])[index]}
                onChange={(event) => {
                  const next = [...((Array.isArray(config.marker_hsv_lower) ? config.marker_hsv_lower : [0, 110, 110]) as number[])];
                  next[index] = Number(event.target.value);
                  patchConfig('marker_hsv_lower', next);
                }}
              />
            ))}
          </div>
        </label>
        <label className="gear-hsv-label">
          <span>标记 HSV 上限 H,S,V</span>
          <div className="gear-hsv-row">
            {[0, 1, 2].map((index) => (
              <input
                key={`upper-${index}`}
                type="number"
                value={(Array.isArray(config.marker_hsv_upper) ? config.marker_hsv_upper : [30, 255, 255])[index]}
                onChange={(event) => {
                  const next = [...((Array.isArray(config.marker_hsv_upper) ? config.marker_hsv_upper : [30, 255, 255]) as number[])];
                  next[index] = Number(event.target.value);
                  patchConfig('marker_hsv_upper', next);
                }}
              />
            ))}
          </div>
        </label>
      </div>
      <details className="gear-advanced">
        <summary>判定阈值（偏差阈值 / 持续时间 / 停止时长 等）</summary>
        <div className="gear-config-grid">
          {CONFIG_FIELDS.slice(1).map((field) => (
            <label key={field.key}>
              <span>{field.label}</span>
              <input
                type="number"
                step={field.step}
                min={field.min}
                max={field.max}
                value={config[field.key] ?? ''}
                onChange={(event) => patchConfig(field.key, Number(event.target.value))}
              />
            </label>
          ))}
        </div>
      </details>
      <div className="gear-row gear-ref-row">
        <label className="gear-upload" title="可选：独立编码器/转速计参考 CSV（time_s,rpm）">
          <Upload size={13} />{reference ? `参考已载入 ${reference.rpm.length} 点` : '（可选）参考转速 CSV'}
          <input
            type="file"
            accept=".csv,.txt"
            onChange={(event) => {
              const file = event.target.files?.[0];
              event.currentTarget.value = '';
              if (file) void handleReferenceFile(file);
            }}
          />
        </label>
        {reference && <button className="tool-button tiny" onClick={() => setReference(null)}>清除参考</button>}
      </div>
      <div className="gear-actions">
        <button className="primary-action" disabled={submitting || busy || !selectedVideoId} onClick={() => void handleAnalyze()}>
          {submitting ? <><LoaderCircle size={14} className="spin" />正在跟踪标记与计算转速…</> : <><Play size={14} />开始分析并开始演示</>}
        </button>
        <button className="tool-button" disabled={!runForVideo} onClick={handleReplay} title="重播当前运行并清除本次显示状态；历史记录保留">
          <RotateCcw size={14} />重播
        </button>
      </div>
      {historyRuns.length > 0 && (
        <div className="gear-history-row">
          <span>历史运行</span>
          <select
            value={activeRun && historyRuns.some((run) => run.id === activeRun.id) ? activeRun.id : ''}
            onChange={(event) => {
              if (event.target.value) void onOpenRun(event.target.value);
            }}
          >
            <option value="">选择历史运行（{historyRuns.length} 条）</option>
            {historyRuns.map((run) => (
              <option key={run.id} value={run.id}>{fmtTime(run.created_at)} · {run.summary?.event_count ?? 0} 告警 · {run.id.slice(-6)}</option>
            ))}
          </select>
        </div>
      )}
      {runForVideo ? (
        <div className="gear-result">
          <div className="gear-status-row">
            <span className={`result-badge ${ui.status === '正常' ? 'green' : ui.status === '无法测量' ? 'amber' : ui.highlight ? 'red' : 'amber'}`}>
              <i />{ui.highlight ? `${ui.alertType ?? ui.status}告警` : ui.status}
            </span>
            <b>{ui.rpm == null ? '无法测量' : `${Math.abs(ui.rpm).toFixed(1)} rpm`}</b>
            <small>目标 {ui.targetRpm.toFixed(0)} rpm · {ui.t.toFixed(2)}s / {durationForCurve.toFixed(1)}s</small>
          </div>
          {ui.status === '无法测量' && (
            <div className="gear-unmeasurable" role="status">
              <AlertTriangle size={13} />
              <span>有效观测不足：{ui.reason ?? '标记不可见/模糊/跟踪失败'} → 显示“无法测量”，不判定停转。</span>
            </div>
          )}
          {ui.status === '确认中' && (
            <div className="gear-pending" role="status">
              <Activity size={13} />
              <span>条件 {ui.pendingCondition} 持续确认中（未达到持续时间阈值前不生成持续告警）。</span>
            </div>
          )}
          {ui.highlight && ui.alertType && (
            <div className="gear-alert-banner" role="alert">
              <AlertTriangle size={14} />
              <span>
                持续告警：{ui.alertType} · 告警时间 {ui.alertTime != null ? `${ui.alertTime.toFixed(2)}s` : '—'}
                {eventForDisplay?.end_time_s != null ? ` · 恢复 ${Number(eventForDisplay.end_time_s).toFixed(2)}s` : ' · 尚未恢复'}
                {eventForDisplay?.recovered === false && eventForDisplay?.end_time_s == null ? '（视频结束时仍在告警或不可观测）' : ''}
              </span>
            </div>
          )}
          <div className="gear-metrics">
            <div><small>当前转速</small><b>{ui.rpm == null ? '无法测量' : `${Math.abs(ui.rpm).toFixed(2)} rpm`}</b></div>
            <div><small>目标转速</small><b>{ui.targetRpm.toFixed(1)} rpm</b></div>
            <div><small>方向</small><b>{ui.direction === 'ccw' ? '逆时针' : ui.direction === 'cw' ? '顺时针' : ui.direction === '静止' ? '静止' : '—'}</b></div>
            <div><small>当前状态</small><b>{ui.status}</b></div>
            <div><small>图像可观测</small><b>{ui.valid ? '是' : '否'}{ui.validRatio != null ? ` · 有效率 ${(ui.validRatio * 100).toFixed(0)}%` : ''}</b></div>
            <div><small>检测质量</small><b>{ui.quality != null ? ui.quality.toFixed(2) : '—'}</b></div>
          </div>
          <GearCurve run={runForVideo} currentTime={ui.t} onSeek={(t) => seekVideo(t)}
          />
          <div className="gear-events">
            <div className="section-label"><span>持续告警事件（每次异常仅一条）</span><span>{runForVideo.events.length} 条</span></div>
            {runForVideo.events.length ? runForVideo.events.map((event) => (
              <button
                key={event.event_index}
                className={`gear-event-row ${eventForDisplay?.event_index === event.event_index ? 'active' : ''} ${eventClass(event.type)}`}
                onClick={() => handleEventClick(event)}
              >
                <span className="gear-event-type">{event.type}</span>
                <span className="gear-event-times">
                  {Number(event.alert_time_s).toFixed(2)}s 告警 · {event.end_time_s != null ? `${Number(event.end_time_s).toFixed(2)}s 恢复` : '未恢复'} · {event.measured_rpm_median != null ? `${Number(event.measured_rpm_median).toFixed(1)} rpm` : '—'}
                </span>
                <span className={`review-pill ${event.review_status === '已完成' ? 'done' : ''}`}>{event.review_status ?? '待复核'}</span>
              </button>
            )) : (
              <div className="gear-no-event">本次运行未产生持续告警（遮挡/模糊只显示“无法测量”，不误报停转）。</div>
            )}
          </div>
          {eventForDisplay && (
            <div className="gear-evidence-box">
              <div className="section-label">
                <span>异常前后证据帧 · {eventForDisplay.type}</span>
                <span>{eventForDisplay.evidence?.time_range_s ? `${eventForDisplay.evidence.time_range_s[0]}–${eventForDisplay.evidence.time_range_s[1] ?? '—'}s` : ''}</span>
              </div>
              <div className="gear-evidence-grid">
                {(eventForDisplay.evidence?.frames ?? []).map((frame, index) => (
                  <a key={`${frame.label}-${index}`} href={mediaUrl(frame.path)} target="_blank" rel="noreferrer" className="gear-evidence-card">
                    <img src={mediaUrl(frame.path)} alt={`证据帧 ${frame.label ?? index}`} />
                    <span>{frame.label} · {frame.t != null ? `${Number(frame.t).toFixed(2)}s` : ''}</span>
                  </a>
                ))}
              </div>
              <div className="gear-evidence-meta">
                <span>测量值中位 {eventForDisplay.measured_rpm_median != null ? `${Number(eventForDisplay.measured_rpm_median).toFixed(2)} rpm` : '—'}</span>
                <span>复核状态：<b>{reviewStatus}</b></span>
                {eventForDisplay.record_id && (
                  <button
                    className="banner-action"
                    onClick={() => void onReview(eventForDisplay.record_id as string, reviewStatus === '已完成' ? '待复核' : '已完成')}
                  >
                    {reviewStatus === '已完成' ? '改回待复核' : <><Check size={12} />标记已复核</>}
                  </button>
                )}
                {eventForDisplay.record_id && (
                  <button className="banner-action" onClick={() => onSelectRecordById(eventForDisplay.record_id as string)}>
                    <MapPin size={12} />回看记录
                  </button>
                )}
              </div>
            </div>
          )}
          <div className="gear-accuracy">
            {runForVideo.reference?.metrics ? (
              <div>
                <b>独立参考转速：{runForVideo.reference.source_label}</b>
                <small>
                  时间偏移 {runForVideo.reference.offset_s}s · 对齐 {runForVideo.reference.pairs} 对 · 中位绝对误差 {runForVideo.reference.metrics.median_abs_error_rpm} rpm · MAE {runForVideo.reference.metrics.mae_rpm} rpm
                </small>
              </div>
            ) : (
              <div>
                <b>独立参考转速：未提供</b>
                <small>绝对精度（视频转速误差）字段留空 · 待接入编码器/独立转速计后实测</small>
              </div>
            )}
            {runForVideo.synthetic_self_check && (
              <div className="gear-selfcheck">
                <b>{runForVideo.synthetic_self_check.label ?? '合成指令自检（非独立参考）'}</b>
                <small>
                  误报 {runForVideo.synthetic_self_check.false_alarm_count ?? 0} 次（指令正常段 {runForVideo.synthetic_self_check.false_alarm_in_command_normal_count ?? 0}）·
                  漏报 {runForVideo.synthetic_self_check.missed_alarm_count ?? 0} 次
                  {runForVideo.synthetic_self_check.matched_windows?.map((item) => (
                    ` · ${item.type} 告警延迟 ${item.detection_delay_s ?? '—'}s${item.recovery_delay_s != null ? ` / 恢复延迟 ${item.recovery_delay_s}s` : ''}`
                  )).join('') ?? ''}
                  {runForVideo.synthetic_self_check.rpm_error_vs_command ? ` · 相对指令中位误差 ${runForVideo.synthetic_self_check.rpm_error_vs_command.median_abs_error_rpm} rpm` : ''}
                </small>
                <small className="muted">以上为生成脚本指令曲线自检，非独立传感器参考，仅用于软件联调验证。</small>
              </div>
            )}
          </div>
        </div>
      ) : (
        <div className="gear-preview-hint">
          <RefreshCw size={13} />
          <span>
            配置 ROI、轴心、转动标记 HSV 与目标转速后点击“开始分析并开始演示”。同一视频同一配置重复点击会复用同一次运行（不重复创建历史记录）；
            “重播”只清除当前显示状态，历史记录保持可回查。
          </span>
        </div>
      )}
      <div className="gear-note">
        <span>视频来源：{headerSource}{isSynthetic ? '（程序化合成，非实测台架视频；真实台架指标待实测）' : ''}</span>
      </div>
    </section>
  );
}
