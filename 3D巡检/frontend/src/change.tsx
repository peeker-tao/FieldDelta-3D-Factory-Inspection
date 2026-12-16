import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import * as THREE from 'three';
import { PLYLoader } from 'three/addons/loaders/PLYLoader.js';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import {
  AlertTriangle,
  Check,
  ChevronRight,
  Clock,
  Crosshair,
  Eye,
  Image as ImageIcon,
  Layers3,
  LoaderCircle,
  MapPin,
  RefreshCw,
  RotateCcw,
  Upload,
  X,
} from 'lucide-react';

export type ChangePhotoRef = { path: string; url: string; available?: boolean };

export type ChangeCapture = {
  id: string;
  station_id: string;
  period?: string;
  label: string;
  acquired_at?: string;
  source?: string;
  dataset?: string;
  device_type?: string;
  route?: string | null;
  route_label?: string;
  standpoint?: string | null;
  independent_rescan?: boolean;
  independent_rescan_label?: string;
  acquisition_id?: string | null;
  same_period_group?: string | null;
  synthetic?: boolean;
  point_cloud?: string;
  point_count?: number;
  photos?: string[];
  photo_refs?: ChangePhotoRef[];
  coordinate_system?: string;
  units?: string;
  camera_poses?: Record<string, any>[];
  occluded_rois?: Record<string, any>[];
  transform?: Record<string, any> | null;
  note?: string;
  available?: boolean;
  cloud_url?: string;
  bbox_m?: { min: number[]; max: number[] };
  station_synthetic?: boolean;
};

export type OccupancyBox = { name?: string; min: number[]; max: number[] };

export type OccupancyBaselineVersion = {
  version: number;
  version_id: string;
  capture_id: string;
  label?: string;
  confirmed_empty?: boolean;
  confirmed_at?: string;
  confirmed_by?: string;
  note?: string;
  active?: boolean;
  previous_active?: string | null;
  capture_acquired_at?: string;
  capture_device_type?: string;
  capture_source?: string;
};

export type OccupancyThresholds = {
  voxel_mm?: number;
  tolerance_mm?: number;
  min_voxels?: number;
  registration_mode?: string;
  max_registration_p90_m?: number;
  visibility_check?: boolean;
  version?: number;
  version_id?: string;
  updated_at?: string | null;
  note?: string;
};

export type OccupancyStationConfig = {
  enabled?: boolean;
  inspection_zone?: OccupancyBox | null;
  capture_standpoints?: { id?: string; description?: string; position?: number[] }[];
  control_points?: { id?: string; position_m?: number[]; description?: string }[];
  control_point_tolerance_m?: number;
  acquisition_route?: string;
  common_roi?: number[] | null;
  registration_reference_rois?: OccupancyBox[];
  exclude_rois?: OccupancyBox[];
  thresholds?: OccupancyThresholds | null;
  threshold_history?: OccupancyThresholds[];
  baseline_versions?: OccupancyBaselineVersion[];
  active_baseline_version?: OccupancyBaselineVersion | string | null;
  active_thresholds?: OccupancyThresholds | null;
  active_baseline_capture?: ChangeCapture | null;
  captures?: ChangeCapture[];
  capture_count?: number;
  route_label?: string;
  pending_setup?: boolean;
  station_synthetic?: boolean;
  station_status_label?: string;
  real_rescan_pending?: boolean;
  note?: string;
};

export type OccupancySightline = {
  status?: 'visible' | 'foreground_occluded' | 'insufficient' | 'unverified' | string;
  label?: string;
  pending_review?: boolean;
  reasons?: string[];
  observed_fraction?: number | null;
  foreground_fraction?: number | null;
  compared_samples?: number;
  cameras_used?: number;
  method?: string;
  occluded_rois?: string[];
  partially_occluded?: boolean;
  samples?: number;
};

export type OccupancyResult = {
  enabled?: boolean;
  mode?: string;
  status?: string;
  status_label?: string;
  need_rescan?: boolean;
  need_retake?: boolean;
  reasons?: string[];
  inspection_zone?: OccupancyBox | null;
  baseline_version?: OccupancyBaselineVersion | Record<string, any> | null;
  baseline_version_id?: string | null;
  baseline_capture_id?: string | null;
  baseline_acquired_at?: string | null;
  threshold_version?: string | null;
  thresholds?: OccupancyThresholds | null;
  threshold_note?: string | null;
  capture_standpoints?: { id?: string; description?: string; position?: number[] }[];
  control_points?: { id?: string; position_m?: number[]; description?: string }[];
  control_point_tolerance_m?: number;
  control_point_check?: { configured?: boolean; ok?: boolean; tolerance_m?: number; max_residual_m?: number; points?: any[]; note?: string } | null;
  acquisition_route?: string;
  acquisition_route_label?: string;
  rescan_route_label?: string;
  station_id?: string;
  station_name?: string;
  rescan_capture_id?: string | null;
  rescan_acquired_at?: string | null;
  rescan_source?: string | null;
  rescan_device_type?: string | null;
  rescan_standpoint?: string | null;
  registration?: { quality?: string; p90_m?: number; median_m?: number; max_p90_m?: number; mode?: string } | null;
  coverage?: { observed_ratio?: number; unobserved_ratio?: number; zone_voxels?: number; observed_voxels?: number; unobserved_voxels?: number; method?: string; has_depth_evidence?: boolean } | null;
  unobserved_areas?: { name: string; voxels: number; center_m: number[]; min_m: number[]; max_m: number[] }[];
  observed_ratio?: number;
  unobserved_ratio?: number;
  occupancy_candidate_count?: number;
  occupancy_candidate_ids?: string[];
  visible_candidate_count?: number;
  outside_change_count?: number;
  outside_change_ids?: string[];
  removed_in_zone_count?: number;
  retake_candidate_ids?: string[];
  sightline_method?: string;
  has_visibility_evidence?: boolean;
  review_statuses?: string[];
  note?: string;
};

export type ChangeStation = {
  id: string;
  name: string;
  source?: string;
  dataset?: string;
  synthetic?: boolean;
  coordinate_system?: string;
  units?: string;
  common_roi?: number[];
  registration_reference_rois?: { name: string; min: number[]; max: number[] }[];
  exclude_rois?: { name: string; min: number[]; max: number[] }[];
  default_params?: Record<string, any>;
  default_baseline_id?: string;
  default_rescan_id?: string;
  demo_rescan_ids?: Record<string, string>;
  truth?: Record<string, any> | null;
  real_rescan_pending?: boolean;
  status_label?: string;
  pending_rescan_text?: string;
  capture_count?: number;
  independent_rescan_count?: number;
  data_dir?: string;
  required_files?: string[];
  planned_captures?: Record<string, any>[];
  formal_params?: Record<string, any> | null;
  threshold_calibration?: Record<string, any> | null;
  occupancy?: OccupancyStationConfig | null;
  note?: string;
};

export type ChangeCatalog = {
  stations: ChangeStation[];
  captures: ChangeCapture[];
  default_params: Record<string, any>;
  review_statuses: string[];
  engine_version: number;
  note?: string;
};

export type ChangeRegion = {
  id: string;
  region_id?: string;
  run_id?: string;
  kind: 'added' | 'removed';
  label: string;
  center_m: number[];
  min_m: number[];
  max_m: number[];
  voxel_count?: number;
  params?: { voxel_mm?: number; tolerance_mm?: number; min_voxels?: number };
  review_status: string;
  pending_review?: boolean;
  pending_reason?: string | null;
  visibility?: {
    status?: string;
    reasons?: string[];
    pending_review?: boolean;
    baseline_visible?: boolean | null;
    rescan_visible?: boolean | null;
    method?: string;
    occluded_rois?: string[];
    sightline?: OccupancySightline;
    in_inspection_zone?: boolean;
    zone_scope?: string;
    occupancy_candidate?: boolean;
    recommended_review?: string;
    partially_occluded?: boolean;
    partial_unobserved?: boolean;
    unobserved_areas?: string[];
  } | null;
  sightline?: OccupancySightline | null;
  in_inspection_zone?: boolean | null;
  zone_scope?: string | null;
  occupancy_candidate?: boolean | null;
  recommended_review?: string | null;
  evidence?: {
    baseline_image?: string;
    rescan_image?: string;
    overlay_image?: string;
    baseline_image_url?: string;
    rescan_image_url?: string;
    overlay_image_url?: string;
    photos_baseline?: ChangePhotoRef[];
    photos_rescan?: ChangePhotoRef[];
    camera?: Record<string, any>;
  } | null;
  record_id?: string | null;
  note?: string | null;
  reviewed_at?: string | null;
  pair?: {
    role: string;
    paired_region_id: string;
    displacement_m?: number;
    delta_m?: number[];
    confirmed_at?: string;
    note?: string | null;
  } | null;
};

export type ChangeRunSummary = {
  id: string;
  station_id: string;
  baseline_capture_id: string;
  rescan_capture_id: string;
  label?: string;
  status: string;
  created_at: string;
  completed_at?: string | null;
  synthetic?: boolean;
  comparison_kind?: string;
  comparison_label?: string;
  independent_rescan?: boolean;
  occupancy_mode?: boolean;
  occupancy_status?: string | null;
  baseline_version?: string | null;
  threshold_version?: string | null;
  occupancy_candidate_count?: number | null;
  unobserved_ratio?: number | null;
  summary?: Record<string, any>;
  progress?: { stage?: string; percent?: number; message?: string; failed?: boolean };
  error_message?: string | null;
  report_path?: string | null;
};

export type ChangeRunDetail = ChangeRunSummary & {
  station?: ChangeStation | null;
  baseline_capture?: ChangeCapture | null;
  rescan_capture?: ChangeCapture | null;
  comparison?: {
    kind?: string;
    label?: string;
    full_label?: string;
    note?: string;
    is_field_two_period?: boolean;
    is_same_period_comparison?: boolean;
    is_synthetic?: boolean;
    independent_rescan?: boolean;
  } | null;
  comparison_kind?: string;
  comparison_label?: string;
  independent_rescan?: boolean;
  occupancy_mode?: boolean;
  occupancy_status?: string | null;
  occupancy?: OccupancyResult | null;
  baseline_version?: string | null;
  threshold_version?: string | null;
  station_formal_params?: Record<string, any> | null;
  threshold_calibration?: Record<string, any> | null;
  params: Record<string, any>;
  common_roi: number[];
  reference_rois?: { name: string; min: number[]; max: number[] }[];
  exclude_rois?: { name: string; min: number[]; max: number[] }[];
  occluded_rois?: { name: string; min: number[]; max: number[] }[];
  registration?: Record<string, any> | null;
  error?: { stage?: string; code?: string; message?: string; issues?: { code: string; message: string }[] } | null;
  regions: ChangeRegion[];
  added_candidates?: ChangeRegion[];
  removed_candidates?: ChangeRegion[];
  pairs?: Record<string, any>[];
  record_ids?: string[];
  report_url?: string;
  changes_ply_url?: string;
  preview_url?: string;
  idempotent_replay?: boolean;
};

export type ChangePrecheckIssue = { code?: string; message: string };
export type ChangePrecheck = {
  ok: boolean;
  stage?: string;
  message?: string;
  issues?: ChangePrecheckIssue[];
  warnings?: ChangePrecheckIssue[];
  resolved?: {
    station?: ChangeStation;
    baseline?: ChangeCapture;
    rescan?: ChangeCapture;
    comparison?: { kind?: string; label?: string; note?: string; independent_rescan?: boolean } | null;
    comparison_label?: string;
    independent_rescan?: boolean;
    pending_real_rescan_label?: string | null;
    params?: Record<string, any>;
    common_roi?: number[];
    reference_rois?: { name: string; min: number[]; max: number[] }[];
    exclude_rois?: { name: string; min: number[]; max: number[] }[];
    occluded_rois?: { name: string; min: number[]; max: number[] }[];
    coverage?: Record<string, any>;
    registration?: Record<string, any>;
  } | null;
};

export type ChangeViewMode = 'baseline' | 'rescan' | 'overlay';

const API = '';
const fmtTime = (iso?: string | null) => {
  if (!iso) return '—';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString('zh-CN', { hour12: false });
};

function assetUrl(path?: string | null) {
  if (!path) return null;
  if (/^(https?:)?\/\//.test(path) || path.startsWith('blob:') || path.startsWith('data:')) return path;
  return path.startsWith('/') ? path : `/${path}`;
}

function coordText(values?: number[] | null) {
  if (!Array.isArray(values)) return '—';
  return values.map((value) => Number(value).toFixed(3)).join(', ');
}

function statusTag(region: ChangeRegion) {
  if (region.review_status === '确认变化' || region.review_status === '确认占用' || region.review_status === '判为误报' || region.review_status === '需补拍') return region.review_status;
  if (region.sightline?.label) return `${region.review_status || '待复核'} · ${region.sightline.label}`;
  if (region.pending_review) return '待复核 · 观测不足';
  return region.review_status || '待复核';
}

function occupancyReviewClass(status: string, pending?: boolean) {
  if (status === '确认占用' || status === '确认变化') return 'confirmed';
  if (status === '判为误报') return 'false-positive';
  if (status === '需补拍') return 'retake';
  if (pending) return 'pending';
  return 'open';
}

function captureSourceLabel(capture?: ChangeCapture | null) {
  if (!capture) return '—';
  if (capture.synthetic) return '合成移位样例';
  if (capture.independent_rescan) return '真实独立复扫';
  return '真实同一期/非独立复扫';
}

function captureIndependentText(capture?: ChangeCapture | null) {
  if (!capture) return '—';
  if (capture.independent_rescan) return '是（独立复扫）';
  if (capture.synthetic) return '否（合成移位样例，非实测复扫）';
  return '否（同一期/非独立复扫）';
}

function comparisonTextOf(run?: ChangeRunDetail | null, baseline?: ChangeCapture | null, rescan?: ChangeCapture | null) {
  if (run?.comparison?.label) return run.comparison.label;
  if (run?.comparison_label) return run.comparison_label;
  if (run?.summary?.comparison_label) return String(run.summary.comparison_label);
  if (run?.synthetic || baseline?.synthetic || rescan?.synthetic) return '合成移位样例';
  if (rescan?.independent_rescan && baseline && rescan && baseline.station_id === rescan.station_id) return '现场双期比对';
  if (run) return '同一期几何对照';
  return '—';
}

// ---------------------------------------------------------------------------
// 3D scene for the three views (baseline / rescan / overlay)

type RegionVisual = {
  regionId: string;
  kind: string;
  center: THREE.Vector3;
  size: THREE.Vector3;
  box: THREE.LineSegments;
  hit: THREE.Mesh;
  marker: THREE.Mesh;
  ring: THREE.Mesh;
};

export function ChangeScene({
  baselineUrl,
  rescanUrl,
  changesUrl,
  matrices,
  view,
  regions,
  selectedRegionId,
  focusNonce,
  resetKey,
  onRegionClick,
  onCloudStatus,
  inspectionZone,
}: {
  baselineUrl: string | null;
  rescanUrl: string | null;
  changesUrl: string | null;
  matrices?: { baseline: number[][]; rescan: number[][] };
  view: ChangeViewMode;
  regions: ChangeRegion[];
  selectedRegionId: string | null;
  focusNonce: number;
  resetKey: number;
  onRegionClick: (regionId: string) => void;
  onCloudStatus?: (status: { key: string; state: 'idle' | 'loading' | 'ready' | 'error'; message?: string }) => void;
  inspectionZone?: OccupancyBox | null;
}) {
  const hostRef = useRef<HTMLDivElement>(null);
  const cameraRef = useRef<THREE.PerspectiveCamera | null>(null);
  const controlsRef = useRef<OrbitControls | null>(null);
  const rootRef = useRef<THREE.Group | null>(null);
  const baselineRef = useRef<THREE.Points | null>(null);
  const rescanRef = useRef<THREE.Points | null>(null);
  const changesRef = useRef<THREE.Points | null>(null);
  const cloudGroupRef = useRef<THREE.Group | null>(null);
  const regionRootRef = useRef<THREE.Group | null>(null);
  const regionVisualsRef = useRef<Record<string, RegionVisual>>({});
  const markerElsRef = useRef<Record<string, HTMLButtonElement | null>>({});
  const boundsRef = useRef<{ min: THREE.Vector3; max: THREE.Vector3; hasBaseline: boolean; hasRescan: boolean }>({
    min: new THREE.Vector3(Infinity, Infinity, Infinity),
    max: new THREE.Vector3(-Infinity, -Infinity, -Infinity),
    hasBaseline: false,
    hasRescan: false,
  });
  const viewRef = useRef(view);
  const regionsRef = useRef(regions);
  const selectedRef = useRef(selectedRegionId);
  const animationRef = useRef<number | null>(null);
  const animationTokenRef = useRef(0);
  const pairKeyRef = useRef('');
  const resetHandledRef = useRef(resetKey);
  const onRegionClickRef = useRef(onRegionClick);
  const onCloudStatusRef = useRef(onCloudStatus);
  const cloudStateRef = useRef<Record<string, 'idle' | 'loading' | 'ready' | 'error'>>({});
  const fitRef = useRef<() => void>(() => undefined);
  const focusRef = useRef<(regionId: string) => void>(() => undefined);
  const zoneRef = useRef<THREE.Group | null>(null);
  const [markerVersion, setMarkerVersion] = useState(0);
  const zoneKey = inspectionZone ? JSON.stringify([inspectionZone.min, inspectionZone.max]) : '';

  viewRef.current = view;
  regionsRef.current = regions;
  selectedRef.current = selectedRegionId;
  onRegionClickRef.current = onRegionClick;
  onCloudStatusRef.current = onCloudStatus;

  const emitCloudStatus = useCallback((key: string, state: 'idle' | 'loading' | 'ready' | 'error', message?: string) => {
    cloudStateRef.current = { ...cloudStateRef.current, [key]: state };
    onCloudStatusRef.current?.({ key, state, message });
    if (hostRef.current) {
      const flags = ['baseline', 'rescan', 'changes']
        .map((name) => (cloudStateRef.current[name] === 'ready' ? '1' : cloudStateRef.current[name] === 'error' ? 'E' : '0'))
        .join('');
      hostRef.current.dataset.changeClouds = flags;
    }
  }, []);

  const cancelFocusAnimation = useCallback(() => {
    animationTokenRef.current += 1;
    if (animationRef.current != null) {
      cancelAnimationFrame(animationRef.current);
      animationRef.current = null;
    }
  }, []);

  const animateCamera = useCallback((target: THREE.Vector3, offset: THREE.Vector3, speed = 0.08) => {
    const camera = cameraRef.current;
    const controls = controlsRef.current;
    if (!camera || !controls) return;
    cancelFocusAnimation();
    const token = animationTokenRef.current;
    const startPos = camera.position.clone();
    const startTarget = controls.target.clone();
    const endPos = target.clone().add(offset);
    camera.near = Math.max(Math.min(camera.near, offset.length() * 0.05), 0.005);
    camera.far = Math.max(camera.far, offset.length() * 30, 200);
    camera.updateProjectionMatrix();
    controls.maxDistance = Math.max(controls.maxDistance, offset.length() * 5, 20);
    let t = 0;
    const step = () => {
      if (token !== animationTokenRef.current) return;
      t = Math.min(1, t + speed);
      const ease = 1 - (1 - t) ** 3;
      camera.position.lerpVectors(startPos, endPos, ease);
      controls.target.copy(startTarget).lerp(target, ease);
      if (t < 1) animationRef.current = requestAnimationFrame(step);
      else animationRef.current = null;
    };
    animationRef.current = requestAnimationFrame(step);
  }, [cancelFocusAnimation]);

  // Mount renderer + controls (mounted once; view switches never recreate it so
  // camera angle and zoom persist across baseline / rescan / overlay).
  useEffect(() => {
    const host = hostRef.current;
    if (!host) return undefined;
    const scene = new THREE.Scene();
    scene.background = new THREE.Color('#08131c');
    const camera = new THREE.PerspectiveCamera(50, host.clientWidth / Math.max(host.clientHeight, 1), 0.01, 400);
    camera.position.set(2.4, 2.0, 3.2);
    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setSize(host.clientWidth, host.clientHeight);
    renderer.domElement.style.display = 'block';
    host.appendChild(renderer.domElement);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.08;
    controls.minDistance = 0.25;
    controls.maxDistance = 60;
    controls.target.set(0, 0.4, 0);
    const root = new THREE.Group();
    root.name = 'change-root';
    scene.add(root);
    const cloudGroup = new THREE.Group();
    cloudGroup.name = 'change-clouds';
    root.add(cloudGroup);
    const regionRoot = new THREE.Group();
    regionRoot.name = 'change-regions';
    root.add(regionRoot);
    scene.add(new THREE.AmbientLight('#ffffff', 1.4));
    const grid = new THREE.GridHelper(8, 32, '#1c3540', '#122630');
    grid.position.y = -0.002;
    root.add(grid);
    rootRef.current = root;
    cloudGroupRef.current = cloudGroup;
    regionRootRef.current = regionRoot;
    cameraRef.current = camera;
    controlsRef.current = controls;

    const visualInteractive = (regionId: string) => {
      if (viewRef.current === 'overlay') return true;
      return selectedRef.current === regionId;
    };
    const pointer = { down: null as [number, number] | null };
    const onDown = (event: PointerEvent) => {
      pointer.down = [event.clientX, event.clientY];
    };
    const onUp = (event: PointerEvent) => {
      if (!pointer.down || Math.hypot(event.clientX - pointer.down[0], event.clientY - pointer.down[1]) > 5) {
        pointer.down = null;
        return;
      }
      pointer.down = null;
      const rect = renderer.domElement.getBoundingClientRect();
      const mouse = new THREE.Vector2(
        ((event.clientX - rect.left) / rect.width) * 2 - 1,
        -((event.clientY - rect.top) / rect.height) * 2 + 1,
      );
      const raycaster = new THREE.Raycaster();
      raycaster.setFromCamera(mouse, camera);
      const hits = Object.values(regionVisualsRef.current)
        .map((visual) => ({ visual, hit: raycaster.intersectObject(visual.hit, false)[0] }))
        .filter((item) => item.hit && visualInteractive(item.visual.regionId))
        .sort((a, b) => (a.hit!.distance - b.hit!.distance));
      if (hits.length) onRegionClickRef.current(hits[0].visual.regionId);
    };
    renderer.domElement.addEventListener('pointerdown', onDown);
    renderer.domElement.addEventListener('pointerup', onUp);

    const observer = new ResizeObserver(() => {
      const width = host.clientWidth;
      const height = Math.max(host.clientHeight, 1);
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
      renderer.setSize(width, height);
    });
    observer.observe(host);

    let frame = 0;
    let tickCount = 0;
    const projected = new THREE.Vector3();
    const tick = () => {
      controls.update();
      // Project region markers to HTML buttons over the canvas.
      for (const region of regionsRef.current) {
        const el = markerElsRef.current[region.id];
        if (!el) continue;
        const show = viewRef.current === 'overlay' || selectedRef.current === region.id;
        if (!show) {
          el.style.display = 'none';
          continue;
        }
        projected.set(region.center_m[0], region.center_m[1], region.center_m[2]).project(camera);
        if (projected.z > 1 || projected.z < -1) {
          el.style.display = 'none';
          continue;
        }
        const rect = renderer.domElement.getBoundingClientRect();
        const left = (projected.x * 0.5 + 0.5) * rect.width;
        const top = (-projected.y * 0.5 + 0.5) * rect.height;
        el.style.display = 'flex';
        el.style.left = `${left}px`;
        el.style.top = `${top}px`;
      }
      renderer.render(scene, camera);
      if (host && tickCount++ % 10 === 0) {
        host.dataset.changeView = viewRef.current;
        host.dataset.changeRegions = String(regionsRef.current.length);
        host.dataset.changeSelected = selectedRef.current ?? '';
        host.dataset.changeCamera = camera.position.toArray().map((v) => v.toFixed(3)).join(',');
        host.dataset.changeTarget = controls.target.toArray().map((v) => v.toFixed(3)).join(',');
      }
      frame = requestAnimationFrame(tick);
    };
    tick();

    const fit = () => {
      const bounds = boundsRef.current;
      const regions = regionsRef.current;
      let min = bounds.min.clone();
      let max = bounds.max.clone();
      let valid = Number.isFinite(min.x) && Number.isFinite(max.x);
      if (!valid && regions.length) {
        min = new THREE.Vector3(Infinity, Infinity, Infinity);
        max = new THREE.Vector3(-Infinity, -Infinity, -Infinity);
        for (const region of regions) {
          min.x = Math.min(min.x, region.min_m[0]);
          min.y = Math.min(min.y, region.min_m[1]);
          min.z = Math.min(min.z, region.min_m[2]);
          max.x = Math.max(max.x, region.max_m[0]);
          max.y = Math.max(max.y, region.max_m[1]);
          max.z = Math.max(max.z, region.max_m[2]);
        }
        valid = true;
      }
      if (!valid) return;
      const center = min.clone().add(max).multiplyScalar(0.5);
      const radius = Math.max(max.clone().sub(min).length() * 0.5, 0.35);
      const offset = new THREE.Vector3(radius * 1.55, radius * 1.15, radius * 2.0);
      camera.position.copy(center.clone().add(offset));
      controls.target.copy(center);
      camera.near = Math.max(radius * 0.01, 0.005);
      camera.far = Math.max(radius * 80, 200);
      camera.updateProjectionMatrix();
      controls.maxDistance = Math.max(radius * 12, 20);
      controls.update();
    };
    const focusRegion = (regionId: string) => {
      const region = regionsRef.current.find((item) => item.id === regionId);
      if (!region) return;
      const min = new THREE.Vector3(...(region.min_m as [number, number, number]));
      const max = new THREE.Vector3(...(region.max_m as [number, number, number]));
      const center = min.clone().add(max).multiplyScalar(0.5);
      const size = Math.max(max.clone().sub(min).length(), 0.2);
      const distance = Math.max(size * 2.1, 1.15);
      animateCamera(center, new THREE.Vector3(distance * 0.72, distance * 0.55, distance * 1.05), 0.12);
    };
    fitRef.current = fit;
    focusRef.current = focusRegion;

    return () => {
      cancelFocusAnimation();
      cancelAnimationFrame(frame);
      observer.disconnect();
      renderer.domElement.removeEventListener('pointerdown', onDown);
      renderer.domElement.removeEventListener('pointerup', onUp);
      controls.dispose();
      renderer.dispose();
      if (renderer.domElement.parentElement === host) host.removeChild(renderer.domElement);
      regionRoot.clear();
      regionVisualsRef.current = {};
      cameraRef.current = null;
      controlsRef.current = null;
      rootRef.current = null;
      cloudGroupRef.current = null;
      regionRootRef.current = null;
      baselineRef.current = null;
      rescanRef.current = null;
      changesRef.current = null;
    };
  }, [animateCamera, cancelFocusAnimation]);

  // View switching only changes visibility/opacity, never touches the camera.
  const applyViewVisibility = (key: 'baseline' | 'rescan' | 'changes', mode: ChangeViewMode) => {
    const baseline = baselineRef.current;
    const rescan = rescanRef.current;
    const changes = changesRef.current;
    if (baseline) {
      baseline.visible = mode === 'baseline' || mode === 'overlay';
      const material = baseline.material as THREE.PointsMaterial;
      material.opacity = mode === 'baseline' ? 1 : 0.35;
      material.transparent = material.opacity < 1;
      material.depthWrite = material.opacity >= 1;
      material.needsUpdate = true;
    }
    if (rescan) {
      rescan.visible = mode === 'rescan' || mode === 'overlay';
      const material = rescan.material as THREE.PointsMaterial;
      material.opacity = mode === 'rescan' ? 1 : 0.78;
      material.transparent = material.opacity < 1;
      material.depthWrite = material.opacity >= 1;
      material.needsUpdate = true;
    }
    if (changes) {
      changes.visible = mode === 'overlay';
      if (key === 'changes') changes.name = `change-changes-${mode}`;
    }
  };

  // Load PLY clouds; keep camera unchanged when only the view mode toggles.
  useEffect(() => {
    const cloudGroup = cloudGroupRef.current;
    if (!cloudGroup) return undefined;
    let cancelled = false;
    const loader = new PLYLoader();
    const loadOne = (key: 'baseline' | 'rescan' | 'changes', url: string | null, sizeFactor: number, opacity: number) => {
      if (!url) {
        emitCloudStatus(key, 'idle');
        return;
      }
      emitCloudStatus(key, 'loading');
      loader.load(
        url,
        (geometry) => {
          if (cancelled) {
            geometry.dispose();
            return;
          }
          const transform = key === 'changes' ? undefined : matrices?.[key];
          if (transform) geometry.applyMatrix4(new THREE.Matrix4().fromArray(transform.flat()).transpose());
          geometry.computeBoundingSphere();
          const material = new THREE.PointsMaterial({
            size: 2.1 * sizeFactor,
            vertexColors: geometry.hasAttribute('color'),
            color: geometry.hasAttribute('color') ? '#ffffff' : key === 'baseline' ? '#8fb9c4' : key === 'rescan' ? '#e2c27d' : '#ff7658',
            sizeAttenuation: false,
            transparent: opacity < 1,
            opacity,
            depthWrite: opacity >= 1,
          });
          const points = new THREE.Points(geometry, material);
          points.name = `change-${key}`;
          points.frustumCulled = false;
          if (key === 'baseline') {
            const old = baselineRef.current;
            if (old && old.parent) {
              old.parent.remove(old);
              old.geometry.dispose();
              (old.material as THREE.Material).dispose();
            }
            baselineRef.current = points;
            boundsRef.current.hasBaseline = true;
            const sphere = geometry.boundingSphere;
            if (sphere) {
              const box = new THREE.Box3().setFromBufferAttribute(geometry.getAttribute('position') as THREE.BufferAttribute);
              boundsRef.current.min.min(box.min);
              boundsRef.current.max.max(box.max);
            }
          } else if (key === 'rescan') {
            const old = rescanRef.current;
            if (old && old.parent) {
              old.parent.remove(old);
              old.geometry.dispose();
              (old.material as THREE.Material).dispose();
            }
            rescanRef.current = points;
            boundsRef.current.hasRescan = true;
            const box = new THREE.Box3().setFromBufferAttribute(geometry.getAttribute('position') as THREE.BufferAttribute);
            boundsRef.current.min.min(box.min);
            boundsRef.current.max.max(box.max);
          } else {
            const old = changesRef.current;
            if (old && old.parent) {
              old.parent.remove(old);
              old.geometry.dispose();
              (old.material as THREE.Material).dispose();
            }
            changesRef.current = points;
          }
          cloudGroup.add(points);
          emitCloudStatus(key, 'ready');
          applyViewVisibility(key, viewRef.current);
          const pairKey = `${baselineUrl ?? ''}|${rescanUrl ?? ''}`;
          if (pairKeyRef.current !== pairKey && boundsRef.current.hasBaseline && boundsRef.current.hasRescan) {
            pairKeyRef.current = pairKey;
            fitRef.current();
          }
        },
        undefined,
        () => {
          if (cancelled) return;
          emitCloudStatus(key, 'error', `点云加载失败：${url}`);
        },
      );
    };
    boundsRef.current = { min: new THREE.Vector3(Infinity, Infinity, Infinity), max: new THREE.Vector3(-Infinity, -Infinity, -Infinity), hasBaseline: false, hasRescan: false };
    pairKeyRef.current = '';
    if (baselineRef.current) {
      baselineRef.current.parent?.remove(baselineRef.current);
      baselineRef.current.geometry.dispose();
      (baselineRef.current.material as THREE.Material).dispose();
      baselineRef.current = null;
    }
    if (rescanRef.current) {
      rescanRef.current.parent?.remove(rescanRef.current);
      rescanRef.current.geometry.dispose();
      (rescanRef.current.material as THREE.Material).dispose();
      rescanRef.current = null;
    }
    if (changesRef.current) {
      changesRef.current.parent?.remove(changesRef.current);
      changesRef.current.geometry.dispose();
      (changesRef.current.material as THREE.Material).dispose();
      changesRef.current = null;
    }
    loadOne('baseline', baselineUrl, 1, viewRef.current === 'baseline' ? 1 : 0.9);
    loadOne('rescan', rescanUrl, 1, viewRef.current === 'rescan' ? 1 : 0.9);
    loadOne('changes', changesUrl, 1.65, 1);
    return () => {
      cancelled = true;
    };
  }, [baselineUrl, rescanUrl, changesUrl, matrices, emitCloudStatus]);

  useEffect(() => {
    applyViewVisibility('baseline', view);
    applyViewVisibility('rescan', view);
    applyViewVisibility('changes', view);
    for (const visual of Object.values(regionVisualsRef.current)) {
      const selected = visual.regionId === selectedRef.current;
      const visibleInMode = view === 'overlay' || selected;
      visual.box.visible = visibleInMode;
      visual.marker.visible = visibleInMode;
      visual.ring.visible = visibleInMode;
      visual.hit.visible = view === 'overlay';
      const material = visual.box.material as THREE.LineBasicMaterial;
      if (selected) material.color.set('#ffe066');
      else material.color.set(visual.kind === 'added' ? '#ff7658' : '#52d8e5');
    }
    if (hostRef.current) hostRef.current.dataset.changeView = view;
  }, [view, selectedRegionId, regions]);

  // Build region boxes + markers when regions change.
  useEffect(() => {
    const regionRoot = regionRootRef.current;
    if (!regionRoot) return;
    while (regionRoot.children.length) {
      const child = regionRoot.children.pop();
      if (!child) continue;
      child.traverse((node) => {
        const mesh = node as THREE.Mesh;
        if (mesh.geometry) mesh.geometry.dispose();
        const material = (mesh as unknown as { material?: THREE.Material | THREE.Material[] }).material;
        if (Array.isArray(material)) material.forEach((item) => item.dispose());
        else material?.dispose();
      });
    }
    regionVisualsRef.current = {};
    for (const region of regions) {
      const min = new THREE.Vector3(...(region.min_m as [number, number, number]));
      const max = new THREE.Vector3(...(region.max_m as [number, number, number]));
      const center = min.clone().add(max).multiplyScalar(0.5);
      const size = max.clone().sub(min);
      const color = region.kind === 'added' ? '#ff7658' : '#52d8e5';
      const boxGeometry = new THREE.BoxGeometry(Math.max(size.x, 0.02), Math.max(size.y, 0.02), Math.max(size.z, 0.02));
      const box = new THREE.LineSegments(
        new THREE.EdgesGeometry(boxGeometry),
        new THREE.LineBasicMaterial({ color, transparent: true, opacity: 0.95 }),
      );
      box.position.copy(center);
      boxGeometry.dispose();
      const marker = new THREE.Mesh(
        new THREE.SphereGeometry(Math.max(size.length() * 0.04, 0.025), 12, 12),
        new THREE.MeshBasicMaterial({ color }),
      );
      marker.position.copy(center);
      const ring = new THREE.Mesh(
        new THREE.TorusGeometry(Math.max(size.length() * 0.09, 0.06), 0.012, 8, 32),
        new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.85 }),
      );
      ring.position.copy(center);
      const hit = new THREE.Mesh(
        new THREE.BoxGeometry(Math.max(size.x, 0.08) * 1.12, Math.max(size.y, 0.08) * 1.12, Math.max(size.z, 0.08) * 1.12),
        new THREE.MeshBasicMaterial({ transparent: true, opacity: 0, depthWrite: false }),
      );
      hit.position.copy(center);
      hit.userData.regionId = region.id;
      regionRoot.add(box, marker, ring, hit);
      regionVisualsRef.current[region.id] = { regionId: region.id, kind: region.kind, center, size, box: box as THREE.LineSegments, hit, marker: marker as THREE.Mesh, ring: ring as THREE.Mesh };
    }
    // Apply current visibility.
    for (const visual of Object.values(regionVisualsRef.current)) {
      const selected = visual.regionId === selectedRef.current;
      const visibleInMode = viewRef.current === 'overlay' || selected;
      visual.box.visible = visibleInMode;
      visual.marker.visible = visibleInMode;
      visual.ring.visible = visibleInMode;
      visual.hit.visible = viewRef.current === 'overlay';
    }
    setMarkerVersion((value) => value + 1);
  }, [regions]);

  // Focus on selected region bbox when requested.
  useEffect(() => {
    if (!selectedRegionId) return;
    const visual = regionVisualsRef.current[selectedRegionId];
    if (visual) {
      const size = Math.max(visual.size.length(), 0.2);
      const distance = Math.max(size * 2.1, 1.15);
      animateCamera(visual.center, new THREE.Vector3(distance * 0.72, distance * 0.55, distance * 1.05), 0.14);
      return;
    }
    focusRef.current(selectedRegionId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusNonce]);

  useEffect(() => {
    if (resetKey === resetHandledRef.current) return;
    resetHandledRef.current = resetKey;
    fitRef.current();
  }, [resetKey]);

  useEffect(() => {
    if (!selectedRegionId) return;
    const visual = regionVisualsRef.current[selectedRegionId];
    if (!visual) return;
    for (const item of Object.values(regionVisualsRef.current)) {
      const selected = item.regionId === selectedRegionId;
      const visibleInMode = viewRef.current === 'overlay' || selected;
      item.box.visible = visibleInMode;
      item.marker.visible = visibleInMode;
      item.ring.visible = visibleInMode;
      item.hit.visible = viewRef.current === 'overlay';
      const material = item.box.material as THREE.LineBasicMaterial;
      material.color.set(selected ? '#ffe066' : item.kind === 'added' ? '#ff7658' : '#52d8e5');
    }
  }, [selectedRegionId]);

  // Draw the fixed inspection-zone boundary (maintenance bay) in the scene.
  useEffect(() => {
    const root = rootRef.current;
    if (!root) return undefined;
    if (zoneRef.current) {
      root.remove(zoneRef.current);
      zoneRef.current.traverse((node) => {
        const mesh = node as THREE.Mesh;
        if (mesh.geometry) mesh.geometry.dispose();
        const material = (mesh as unknown as { material?: THREE.Material | THREE.Material[] }).material;
        if (Array.isArray(material)) material.forEach((item) => item.dispose());
        else material?.dispose();
      });
      zoneRef.current = null;
    }
    if (!inspectionZone || !Array.isArray(inspectionZone.min) || !Array.isArray(inspectionZone.max)) {
      if (hostRef.current) hostRef.current.dataset.changeZone = '0';
      return undefined;
    }
    const min = new THREE.Vector3(...(inspectionZone.min as [number, number, number]));
    const max = new THREE.Vector3(...(inspectionZone.max as [number, number, number]));
    const center = min.clone().add(max).multiplyScalar(0.5);
    const size = max.clone().sub(min);
    const group = new THREE.Group();
    group.name = 'inspection-zone';
    const geometry = new THREE.BoxGeometry(Math.max(size.x, 0.02), Math.max(size.y, 0.02), Math.max(size.z, 0.02));
    const edges = new THREE.LineSegments(
      new THREE.EdgesGeometry(geometry),
      new THREE.LineBasicMaterial({ color: '#9be15d', transparent: true, opacity: 0.95 }),
    );
    edges.position.copy(center);
    const fill = new THREE.Mesh(
      geometry,
      new THREE.MeshBasicMaterial({ color: '#9be15d', transparent: true, opacity: 0.08, depthWrite: false }),
    );
    fill.position.copy(center);
    group.add(edges, fill);
    root.add(group);
    zoneRef.current = group;
    if (hostRef.current) {
      hostRef.current.dataset.changeZone = '1';
      hostRef.current.dataset.changeZoneMin = inspectionZone.min.join(',');
      hostRef.current.dataset.changeZoneMax = inspectionZone.max.join(',');
    }
    return undefined;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [zoneKey]);

  return (
    <div className="change-scene-host" ref={hostRef} data-change-view={view} data-change-selected={selectedRegionId ?? ''}>
      <div className="change-change-markers">
        {regions.map((region) => (
          <button
            key={`${region.id}-${markerVersion}`}
            type="button"
            ref={(el) => {
              markerElsRef.current[region.id] = el;
            }}
            className={`change-change-marker ${region.kind} ${selectedRegionId === region.id ? 'selected' : ''} ${region.pending_review ? 'pending' : ''}`}
            data-change-region={region.id}
            onClick={(event) => {
              event.stopPropagation();
              onRegionClick(region.id);
            }}
            title={`${region.id} ${region.label} · ${statusTag(region)}`}
            style={{ display: 'none' }}
          >
            <span className="marker-dot" />
            <span>{region.id.split('-').slice(-1)[0]} {region.label}{region.pending_review ? '·待复核' : ''}</span>
          </button>
        ))}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Change inspection panel (captures, precheck, run progress, regions, evidence)

export function ChangeInspectionPanel({
  catalog,
  runs,
  activeRun,
  selectedRegionId,
  view,
  busy,
  onViewChange,
  onSelectRegion,
  onOpenRun,
  onRunUpdated,
  onCatalogChanged,
  onRecordsChanged,
  onSelectionChanged,
  onSelectRecordById,
  onToast,
}: {
  catalog: ChangeCatalog | null;
  runs: ChangeRunSummary[];
  activeRun: ChangeRunDetail | null;
  selectedRegionId: string | null;
  view: ChangeViewMode;
  busy?: boolean;
  onViewChange: (view: ChangeViewMode) => void;
  onSelectRegion: (regionId: string) => void;
  onOpenRun: (runId: string) => Promise<ChangeRunDetail | null>;
  onRunUpdated: (run: ChangeRunDetail) => void;
  onCatalogChanged: () => Promise<void>;
  onRecordsChanged: () => Promise<void>;
  onSelectionChanged: (selection: { stationId: string; baselineId: string; rescanId: string }) => void;
  onSelectRecordById: (recordId: string) => void;
  onToast: (message: string) => void;
}) {
  const stations = catalog?.stations ?? [];
  const captures = catalog?.captures ?? [];
  const [stationId, setStationId] = useState('');
  const [baselineId, setBaselineId] = useState('');
  const [rescanId, setRescanId] = useState('');
  const [roi, setRoi] = useState<number[]>([-1.7, 0, -1.3, 1.65, 1.9, 1.2]);
  const [voxelMm, setVoxelMm] = useState(20);
  const [toleranceMm, setToleranceMm] = useState(60);
  const [minVoxels, setMinVoxels] = useState(8);
  const [registrationMode, setRegistrationMode] = useState<'pre_registered' | 'refine'>('pre_registered');
  const [visibilityCheck, setVisibilityCheck] = useState(true);
  const [precheck, setPrecheck] = useState<ChangePrecheck | null>(null);
  const [checking, setChecking] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [progress, setProgress] = useState<{ stage?: string; percent?: number; message?: string; failed?: boolean } | null>(null);
  const [failure, setFailure] = useState<{ stage?: string; message: string; issues: ChangePrecheckIssue[] } | null>(null);
  const [reviewBusy, setReviewBusy] = useState(false);
  const [calibrationBusy, setCalibrationBusy] = useState(false);
  const [pairTargetId, setPairTargetId] = useState('');
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [occBusy, setOccBusy] = useState(false);
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [adminBusy, setAdminBusy] = useState(false);
  const [adminZone, setAdminZone] = useState<number[]>([0.05, 0, 0.02, 0.85, 0.45, 0.68]);
  const [adminRefs, setAdminRefs] = useState('[]');
  const [adminExcludes, setAdminExcludes] = useState('[]');
  const [adminStandpoints, setAdminStandpoints] = useState('[]');
  const [adminControls, setAdminControls] = useState('[]');
  const [adminControlTolerance, setAdminControlTolerance] = useState(0.08);
  const [adminRoute, setAdminRoute] = useState('pre_registered_ply');
  const [adminNote, setAdminNote] = useState('');
  const [baselinePick, setBaselinePick] = useState('');
  const [baselineConfirm, setBaselineConfirm] = useState(false);
  const [baselineNote, setBaselineNote] = useState('');
  const requestKeyRef = useRef<{ key: string; signature: string } | null>(null);
  const pollTokenRef = useRef(0);
  const precheckTokenRef = useRef(0);

  const station = useMemo(() => stations.find((item) => item.id === stationId) ?? null, [stations, stationId]);
  const occupancyConfig = station?.occupancy ?? null;
  const occEnabled = Boolean(occupancyConfig?.enabled);
  const activeBaselineVersion = useMemo(() => {
    const value = occupancyConfig?.active_baseline_version;
    return value && typeof value === 'object' ? value : null;
  }, [occupancyConfig]);
  const activeThresholds = occupancyConfig?.active_thresholds ?? occupancyConfig?.thresholds ?? null;
  const occInspectionZone = activeRun?.occupancy?.inspection_zone ?? occupancyConfig?.inspection_zone ?? null;
  const stationCaptures = useMemo(() => captures.filter((item) => item.station_id === stationId), [captures, stationId]);
  const baselineCapture = useMemo(() => captures.find((item) => item.id === baselineId) ?? null, [captures, baselineId]);
  const rescanCapture = useMemo(() => captures.find((item) => item.id === rescanId) ?? null, [captures, rescanId]);
  const baselineOptions = useMemo(() => stationCaptures.filter((item) => item.id !== rescanId), [stationCaptures, rescanId]);
  const rescanOptions = useMemo(() => stationCaptures.filter((item) => item.id !== baselineId), [stationCaptures, baselineId]);
  const stationRuns = useMemo(
    () => runs.filter((item) => !stationId || item.station_id === stationId),
    [runs, stationId],
  );
  const activeRegions = activeRun?.regions ?? [];
  const isOccRun = Boolean(activeRun?.occupancy_mode || activeRun?.occupancy);
  const occupancyResult = activeRun?.occupancy ?? null;
  const occCandidates = activeRegions.filter((item) => item.occupancy_candidate || (item.in_inspection_zone && item.kind === 'added' && isOccRun));
  const occInZoneOther = activeRegions.filter((item) => !occCandidates.includes(item) && item.in_inspection_zone !== false);
  const occOutside = activeRegions.filter((item) => item.in_inspection_zone === false);
  const selectedRegion = activeRegions.find((item) => item.id === selectedRegionId) ?? null;
  const addedRegions = activeRegions.filter((item) => item.kind === 'added');
  const removedRegions = activeRegions.filter((item) => item.kind === 'removed');
  const moveHints: Array<{added_region_id: string; removed_region_id: string; displacement_m: number; shape_overlap: number; delta_m: number[]}> = activeRun?.summary?.movement_hints ?? [];
  const suggestion = moveHints.find(hint =>
    [hint.added_region_id, hint.removed_region_id].includes(selectedRegion?.id ?? '') &&
    !activeRegions.some(r => r.pair && [hint.added_region_id, hint.removed_region_id].includes(r.id))
  );
  useEffect(() => { setPairTargetId(''); }, [selectedRegionId, activeRun?.id]);
  const oppositeRegions = selectedRegion
    ? activeRegions.filter((item) => item.kind !== selectedRegion.kind)
    : [];
  const activeRunning = activeRun && (activeRun.status === 'queued' || activeRun.status === 'running');

  const applyStation = useCallback((nextStation: ChangeStation) => {
    setStationId(nextStation.id);
    const list = captures.filter((item) => item.station_id === nextStation.id);
    const occ = nextStation.occupancy ?? null;
    const occVersion = occ?.active_baseline_version && typeof occ.active_baseline_version === 'object' ? occ.active_baseline_version : null;
    const occBaselineId = occVersion?.capture_id ?? occ?.active_baseline_capture?.id ?? '';
    const base = list.find((item) => item.id === occBaselineId) ?? list.find((item) => item.id === nextStation.default_baseline_id) ?? list[0] ?? null;
    const resc =
      (occ?.enabled
        ? list.find((item) => item.id === 'T1-static-A' && item.id !== base?.id) ??
          list.find((item) => item.id === nextStation.demo_rescan_ids?.static && item.id !== base?.id) ??
          list.find((item) => item.id !== base?.id)
        : null) ??
      list.find((item) => item.id === nextStation.default_rescan_id) ??
      list.find((item) => item.id !== base?.id) ??
      null;
    setBaselineId(base?.id ?? '');
    setRescanId(resc?.id ?? '');
    if (Array.isArray(nextStation.common_roi) && nextStation.common_roi.length === 6) setRoi([...nextStation.common_roi]);
    const defaults = {
      ...(catalog?.default_params ?? {}),
      ...(nextStation.default_params ?? {}),
      ...(nextStation.formal_params ?? {}),
      ...(occ?.active_thresholds ?? occ?.thresholds ?? {}),
    };
    setVoxelMm(Number(defaults.voxel_mm ?? 20));
    setToleranceMm(Number(defaults.tolerance_mm ?? 60));
    setMinVoxels(Number(defaults.min_voxels ?? 8));
    setRegistrationMode(defaults.registration_mode === 'refine' ? 'refine' : 'pre_registered');
    setVisibilityCheck(defaults.visibility_check !== false);
    if (occ) {
      const zone = occ.inspection_zone;
      setAdminZone(zone && Array.isArray(zone.min) && Array.isArray(zone.max) ? [...zone.min, ...zone.max] : [-0.5, 0, -0.5, 0.5, 0.5, 0.5]);
      setAdminRefs(JSON.stringify(occ.registration_reference_rois ?? nextStation.registration_reference_rois ?? [], null, 2));
      setAdminExcludes(JSON.stringify(occ.exclude_rois ?? nextStation.exclude_rois ?? [], null, 2));
      setAdminStandpoints(JSON.stringify(occ.capture_standpoints ?? [], null, 2));
      setAdminControls(JSON.stringify(occ.control_points ?? [], null, 2));
      setAdminControlTolerance(Number(occ.control_point_tolerance_m ?? 0.08));
      setAdminRoute(String(occ.acquisition_route ?? 'pre_registered_ply'));
      setAdminNote(String(occ.note ?? ''));
    }
    setPrecheck(null);
    setFailure(null);
    setProgress(null);
    setPairTargetId('');
  }, [captures, catalog]);

  useEffect(() => {
    if (!catalog || stationId) return;
    const preferred =
      catalog.stations.find((item) => item.id === 'toolbox-station-01' && item.occupancy?.enabled) ??
      catalog.stations.find((item) => item.occupancy?.enabled) ??
      catalog.stations.find((item) => item.id === 'toolbox-station-01') ??
      catalog.stations[0];
    if (preferred) applyStation(preferred);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [catalog, stationId]);

  // Opening a historical run syncs the form to that run's captures/parameters.
  useEffect(() => {
    if (!activeRun) return;
    setStationId(activeRun.station_id);
    setBaselineId(activeRun.baseline_capture_id);
    setRescanId(activeRun.rescan_capture_id);
    if (Array.isArray(activeRun.common_roi) && activeRun.common_roi.length === 6) setRoi([...activeRun.common_roi]);
    setVoxelMm(Number(activeRun.params?.voxel_mm ?? 20));
    setToleranceMm(Number(activeRun.params?.tolerance_mm ?? 60));
    setMinVoxels(Number(activeRun.params?.min_voxels ?? 8));
    setRegistrationMode(activeRun.params?.registration_mode === 'refine' ? 'refine' : 'pre_registered');
    setVisibilityCheck(activeRun.params?.visibility_check !== false);
    setFailure(activeRun.error ? { stage: activeRun.error.stage, message: activeRun.error.message ?? '比对失败', issues: activeRun.error.issues ?? [] } : null);
    setProgress(activeRun.status === 'completed' ? { stage: '完成', percent: 100, message: '比对完成' } : activeRun.progress ?? null);
    setPairTargetId('');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeRun?.id]);

  useEffect(() => {
    if (activeRun?.status === 'failed' && activeRun.error) {
      setFailure({
        stage: activeRun.error.stage,
        message: activeRun.error.message ?? '比对失败',
        issues: activeRun.error.issues ?? [],
      });
    }
    if (activeRun?.progress) setProgress(activeRun.progress);
  }, [activeRun?.status, activeRun?.error, activeRun?.progress]);

  useEffect(() => {
    if (!stationId || !baselineId || !rescanId) return;
    onSelectionChanged({ stationId, baselineId, rescanId });
  }, [stationId, baselineId, rescanId, onSelectionChanged]);

  const payloadBase = useMemo(
    () => ({
      station_id: stationId || undefined,
      baseline_capture_id: baselineId,
      rescan_capture_id: rescanId,
      common_roi: roi,
      voxel_mm: voxelMm,
      tolerance_mm: toleranceMm,
      min_voxels: minVoxels,
      registration_mode: registrationMode,
      visibility_check: visibilityCheck,
    }),
    [stationId, baselineId, rescanId, roi, voxelMm, toleranceMm, minVoxels, registrationMode, visibilityCheck],
  );

  const runPrecheck = useCallback(async () => {
    if (!baselineId || !rescanId || !stationId) return;
    const token = ++precheckTokenRef.current;
    setChecking(true);
    try {
      const response = await fetch(`${API}/api/changes/precheck`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payloadBase),
      });
      if (!response.ok) {
        let detail = '';
        try {
          const body = (await response.json()) as { detail?: unknown };
          detail = typeof body?.detail === 'string' ? body.detail : JSON.stringify(body?.detail ?? '');
        } catch {
          detail = '';
        }
        if (token === precheckTokenRef.current) {
          setPrecheck({ ok: false, stage: '预检接口', message: `预检失败：HTTP ${response.status}${detail ? `：${detail}` : ''}`, issues: [] });
        }
        return;
      }
      const result = (await response.json()) as ChangePrecheck;
      if (token === precheckTokenRef.current) setPrecheck(result);
    } catch (error) {
      if (token === precheckTokenRef.current) {
        setPrecheck({
          ok: false,
          stage: '连接失败',
          message: `预检请求未到达后端：${error instanceof Error ? error.message : '网络错误'}`,
          issues: [],
        });
      }
    } finally {
      if (token === precheckTokenRef.current) setChecking(false);
    }
  }, [baselineId, rescanId, stationId, payloadBase]);

  useEffect(() => {
    if (!stationId || !baselineId || !rescanId) return;
    if (occEnabled) return;
    const timer = window.setTimeout(() => {
      void runPrecheck();
    }, 420);
    return () => window.clearTimeout(timer);
  }, [stationId, baselineId, rescanId, occEnabled, runPrecheck]);

  const handleStart = async () => {
    if (!baselineId || !rescanId || submitting) return;
    setSubmitting(true);
    setFailure(null);
    setProgress({ stage: '提交比对', percent: 3, message: '正在提交采集与参数…' });
    const signature = JSON.stringify(payloadBase);
    if (!requestKeyRef.current || requestKeyRef.current.signature !== signature) {
      requestKeyRef.current = { key: `change-${Date.now()}-${Math.random().toString(16).slice(2)}`, signature };
    }
    const pollToken = ++pollTokenRef.current;
    try {
      const response = await fetch(`${API}/api/changes/runs`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...payloadBase, client_request_id: requestKeyRef.current.key }),
      });
      if (!response.ok) {
        let detailPayload: any = null;
        let detailText = '';
        try {
          const body = await response.json() as { detail?: any };
          detailPayload = body?.detail;
          if (typeof detailPayload === 'string') detailText = detailPayload;
        } catch {
          detailText = '';
        }
        if (detailPayload && typeof detailPayload === 'object' && Array.isArray(detailPayload.issues)) {
          setFailure({
            stage: detailPayload.stage ?? '校验失败',
            message: detailPayload.message ?? `HTTP ${response.status}`,
            issues: detailPayload.issues,
          });
        } else {
          setFailure({
            stage: '接口错误',
            message: `POST /api/changes/runs 返回 HTTP ${response.status}${detailText ? `：${detailText}` : ''}`,
            issues: [],
          });
        }
        setProgress(null);
        return;
      }
      let run = (await response.json()) as ChangeRunDetail;
      onRunUpdated(run);
      if (run.idempotent_replay) {
        onToast('同一数据与参数已有历史比对记录，已复用原运行（未重复创建记录）');
      }
      pollTokenRef.current = pollToken;
      let guard = 0;
      while (run.status === 'queued' || run.status === 'running') {
        guard += 1;
        if (guard > 1800) break;
        await new Promise((resolve) => window.setTimeout(resolve, 260));
        if (pollTokenRef.current !== pollToken) return;
        const pollResponse = await fetch(`${API}/api/changes/runs/${run.id}`);
        if (!pollResponse.ok) continue;
        run = (await pollResponse.json()) as ChangeRunDetail;
        onRunUpdated(run);
        setProgress(run.progress ?? null);
      }
      if (run.status === 'completed') {
        setFailure(null);
        setProgress(run.progress ?? { stage: '完成', percent: 100, message: '比对完成' });
        onToast(
          `比对完成：新增候选 ${run.summary?.added_count ?? 0} 处 · 消失候选 ${run.summary?.removed_count ?? 0} 处 · 待复核 ${run.summary?.pending_count ?? 0} 处`,
        );
        const hasSelectedRegion = run.regions.some((item) => item.id === selectedRegionId);
        if (run.regions.length && !hasSelectedRegion) {
          const preferred =
            run.regions.find((item) => item.kind === 'added' && !item.pending_review) ??
            run.regions.find((item) => !item.pending_review) ??
            run.regions[0];
          onSelectRegion(preferred.id);
        }
        await onRecordsChanged();
        await onCatalogChanged();
      } else if (run.status === 'failed') {
        setProgress(run.progress ?? { stage: run.error?.stage, percent: 100, message: run.error?.message ?? '比对失败', failed: true });
        setFailure({
          stage: run.error?.stage ?? '处理失败',
          message: run.error?.message ?? '比对失败',
          issues: run.error?.issues ?? [],
        });
        onToast(`比对失败：${run.error?.message ?? '请查看失败原因'}`);
        await onCatalogChanged();
      }
    } catch (error) {
      setProgress(null);
      setFailure({
        stage: '连接失败',
        message: `POST /api/changes/runs 未到达后端（Failed to fetch）：${error instanceof Error ? error.message : '网络错误'}`,
        issues: [],
      });
    } finally {
      setSubmitting(false);
    }
  };

  const handleOccStart = async () => {
    if (!stationId || !rescanId || occBusy || submitting) return;
    if (!activeBaselineVersion && !occupancyConfig?.active_baseline_capture) {
      onToast('该工位尚未确认空置基准，请管理员先在工位配置中发布并确认空置基准');
      return;
    }
    setOccBusy(true);
    setFailure(null);
    setProgress({ stage: '提交检修区巡检', percent: 3, message: '自动选用该工位当前有效空置基准与阈值版本…' });
    const requestKey = `occ-${Date.now()}-${Math.random().toString(16).slice(2)}`;
    try {
      const response = await fetch(`${API}/api/occupancy/inspect`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          station_id: stationId,
          rescan_capture_id: rescanId,
          client_request_id: requestKey,
          voxel_mm: voxelMm,
          tolerance_mm: toleranceMm,
          min_voxels: minVoxels,
          registration_mode: registrationMode,
          visibility_check: visibilityCheck,
        }),
      });
      if (!response.ok) {
        let detailPayload: any = null;
        try {
          const body = (await response.json()) as { detail?: any };
          detailPayload = body?.detail;
        } catch {
          detailPayload = null;
        }
        if (detailPayload && typeof detailPayload === 'object' && Array.isArray(detailPayload.issues)) {
          setFailure({ stage: detailPayload.stage ?? '校验失败', message: detailPayload.message ?? `HTTP ${response.status}`, issues: detailPayload.issues });
        } else {
          setFailure({
            stage: '接口错误',
            message: `POST /api/occupancy/inspect 返回 HTTP ${response.status}${detailPayload ? `：${typeof detailPayload === 'string' ? detailPayload : detailPayload.message ?? ''}` : ''}`,
            issues: [],
          });
        }
        setProgress(null);
        return;
      }
      let run = (await response.json()) as ChangeRunDetail;
      onRunUpdated(run);
      setProgress(run.progress ?? null);
      let guard = 0;
      while (run.status === 'queued' || run.status === 'running') {
        guard += 1;
        if (guard > 1800) break;
        await new Promise((resolve) => window.setTimeout(resolve, 260));
        const pollResponse = await fetch(`${API}/api/changes/runs/${run.id}`);
        if (!pollResponse.ok) continue;
        run = (await pollResponse.json()) as ChangeRunDetail;
        onRunUpdated(run);
        setProgress(run.progress ?? null);
      }
      if (run.status === 'completed') {
        setFailure(null);
        const occ = run.occupancy;
        setProgress(run.progress ?? { stage: '完成', percent: 100, message: '检修区巡检完成' });
        onToast(`检修区巡检完成：${occ?.status ?? '完成'} · 占用候选 ${occ?.occupancy_candidate_count ?? 0} 处 · 需补拍区域 ${occ?.unobserved_areas?.length ?? 0} 处`);
        const preferred =
          run.regions.find((item) => item.occupancy_candidate && item.sightline?.status === 'visible') ??
          run.regions.find((item) => item.occupancy_candidate) ??
          run.regions.find((item) => item.in_inspection_zone !== false) ??
          run.regions[0];
        if (preferred) onSelectRegion(preferred.id);
        await onRecordsChanged();
        await onCatalogChanged();
      } else if (run.status === 'failed') {
        const occ = run.occupancy;
        setProgress(run.progress ?? { stage: run.error?.stage, percent: 100, message: run.error?.message ?? '需重扫', failed: true });
        setFailure({
          stage: occ?.status ?? run.error?.stage ?? '需重扫',
          message: run.error?.message ?? '需重扫：请检查采集单位/共同覆盖/固定参考区配准后重新导入',
          issues: [
            ...(run.error?.issues ?? []),
            ...((occ?.reasons ?? []).map((reason) => ({ code: 'occupancy', message: reason }))),
          ],
        });
        onToast(`需重扫：${run.error?.message ?? occ?.status ?? '请查看失败原因'}（本次采集证据已保留）`);
        await onCatalogChanged();
      }
    } catch (error) {
      setProgress(null);
      setFailure({ stage: '连接失败', message: `POST /api/occupancy/inspect 未到达后端：${error instanceof Error ? error.message : '网络错误'}`, issues: [] });
    } finally {
      setOccBusy(false);
    }
  };

  const handleSaveOccupancyConfig = async () => {
    if (!stationId || adminBusy) return;
    let refs: any; let excludes: any; let standpoints: any; let controls: any;
    try {
      refs = JSON.parse(adminRefs);
      excludes = JSON.parse(adminExcludes);
      standpoints = JSON.parse(adminStandpoints);
      controls = JSON.parse(adminControls);
    } catch (error) {
      onToast(`工位配置 JSON 格式无效：${error instanceof Error ? error.message : '解析失败'}`);
      return;
    }
    if (adminZone.length !== 6 || adminZone.some((value) => !Number.isFinite(Number(value)))) {
      onToast('检修区边界需要 6 个有效数字（xmin ymin zmin xmax ymax zmax）');
      return;
    }
    setAdminBusy(true);
    try {
      const response = await fetch(`${API}/api/occupancy/stations/${encodeURIComponent(stationId)}/config`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          enabled: true,
          inspection_zone: {
            name: occupancyConfig?.inspection_zone?.name ?? '检修区',
            min: adminZone.slice(0, 3).map(Number),
            max: adminZone.slice(3).map(Number),
          },
          common_roi: roi,
          registration_reference_rois: refs,
          exclude_rois: excludes,
          capture_standpoints: standpoints,
          control_points: controls,
          control_point_tolerance_m: adminControlTolerance,
          acquisition_route: adminRoute,
          thresholds: {
            voxel_mm: voxelMm,
            tolerance_mm: toleranceMm,
            min_voxels: minVoxels,
            registration_mode: registrationMode,
            visibility_check: visibilityCheck,
            note: '管理员在检修区配置中保存',
          },
          note: adminNote,
        }),
      });
      if (!response.ok) {
        let detail = '';
        try {
          const body = (await response.json()) as { detail?: any };
          detail = typeof body?.detail === 'string' ? body.detail : body?.detail?.message ?? JSON.stringify(body?.detail ?? '');
        } catch { detail = ''; }
        onToast(`工位配置保存失败：HTTP ${response.status}${detail ? `：${detail}` : ''}`);
        return;
      }
      const saved = (await response.json()) as OccupancyStationConfig;
      onToast(`工位配置已保存 · 阈值版本 ${saved.active_thresholds?.version_id ?? saved.thresholds?.version_id ?? '—'}（旧版本保留在阈值历史中）`);
      await onCatalogChanged();
    } catch (error) {
      onToast(`工位配置保存失败：${error instanceof Error ? error.message : '网络错误'}`);
    } finally {
      setAdminBusy(false);
    }
  };

  const handlePublishBaseline = async () => {
    if (!stationId || adminBusy) return;
    if (!baselinePick) { onToast('请选择作为空置基准的采集'); return; }
    if (!baselineConfirm) { onToast('更新空置基准需要明确确认：请勾选“我已确认该采集为检修区空置基准”'); return; }
    setAdminBusy(true);
    try {
      const response = await fetch(`${API}/api/occupancy/stations/${encodeURIComponent(stationId)}/baselines`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ capture_id: baselinePick, confirm: true, activate: true, note: baselineNote, confirmed_by: '管理员' }),
      });
      if (!response.ok) {
        let detail = '';
        try {
          const body = (await response.json()) as { detail?: any };
          detail = typeof body?.detail === 'string' ? body.detail : body?.detail?.message ?? JSON.stringify(body?.detail ?? '');
        } catch { detail = ''; }
        onToast(`空置基准发布失败：HTTP ${response.status}${detail ? `：${detail}` : ''}`);
        return;
      }
      const saved = (await response.json()) as OccupancyStationConfig;
      const version = saved.active_baseline_version && typeof saved.active_baseline_version === 'object' ? saved.active_baseline_version : null;
      setBaselinePick('');
      setBaselineConfirm(false);
      setBaselineNote('');
      if (version?.capture_id) setBaselineId(version.capture_id);
      onToast(`已发布并确认空置基准版本 ${version?.version_id ?? '—'}（旧版本保留，历史记录可追溯）`);
      await onCatalogChanged();
    } catch (error) {
      onToast(`空置基准发布失败：${error instanceof Error ? error.message : '网络错误'}`);
    } finally {
      setAdminBusy(false);
    }
  };

  const handleActivateBaseline = async (versionId: string) => {
    if (!stationId || adminBusy) return;
    setAdminBusy(true);
    try {
      const response = await fetch(`${API}/api/occupancy/stations/${encodeURIComponent(stationId)}/baselines/${encodeURIComponent(versionId)}/activate`, { method: 'POST' });
      if (!response.ok) { onToast(`切换空置基准失败：HTTP ${response.status}`); return; }
      const saved = (await response.json()) as OccupancyStationConfig;
      const version = saved.active_baseline_version && typeof saved.active_baseline_version === 'object' ? saved.active_baseline_version : null;
      if (version?.capture_id) setBaselineId(version.capture_id);
      onToast(`当前有效空置基准已切换为 ${versionId}`);
      await onCatalogChanged();
    } catch (error) {
      onToast(`切换空置基准失败：${error instanceof Error ? error.message : '网络错误'}`);
    } finally {
      setAdminBusy(false);
    }
  };

  const handleReview = async (status: string) => {
    if (!activeRun || !selectedRegion || reviewBusy) return;
    setReviewBusy(true);
    try {
      const response = await fetch(
        `${API}/api/changes/runs/${encodeURIComponent(activeRun.id)}/regions/${encodeURIComponent(selectedRegion.id)}/review`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ review_status: status }),
        },
      );
      if (!response.ok) {
        let detail = '';
        try {
          const body = (await response.json()) as { detail?: unknown };
          detail = typeof body?.detail === 'string' ? body.detail : '';
        } catch {
          detail = '';
        }
        onToast(`复核保存失败：HTTP ${response.status}${detail ? `：${detail}` : ''}`);
        return;
      }
      const updated = (await response.json()) as ChangeRunDetail;
      onRunUpdated(updated);
      onToast(`候选 ${selectedRegion.id} 复核状态已保存：${status}`);
      await onRecordsChanged();
      await onCatalogChanged();
    } catch (error) {
      onToast(`复核保存失败：${error instanceof Error ? error.message : '网络错误'}`);
    } finally {
      setReviewBusy(false);
    }
  };

  const handlePair = async () => {
    if (!activeRun || !selectedRegion || !pairTargetId) return;
    const addedId = selectedRegion.kind === 'added' ? selectedRegion.id : pairTargetId;
    const removedId = selectedRegion.kind === 'removed' ? selectedRegion.id : pairTargetId;
    setReviewBusy(true);
    try {
      const response = await fetch(`${API}/api/changes/runs/${encodeURIComponent(activeRun.id)}/move-pairs`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ added_region_id: addedId, removed_region_id: removedId }),
      });
      if (!response.ok) {
        let detail = '';
        try {
          const body = (await response.json()) as { detail?: unknown };
          detail = typeof body?.detail === 'string' ? body.detail : '';
        } catch {
          detail = '';
        }
        onToast(`确认移位关系失败：HTTP ${response.status}${detail ? `：${detail}` : ''}`);
        return;
      }
      const updated = (await response.json()) as ChangeRunDetail;
      onRunUpdated(updated);
      setPairTargetId('');
      const pair = updated.pairs?.find((item) => item.added_region_id === addedId && item.removed_region_id === removedId);
      onToast(`已确认一增一减属于同一次移位：中心位移 ${Number(pair?.displacement_m ?? 0).toFixed(3)} m`);
      await onCatalogChanged();
    } catch (error) {
      onToast(`确认移位关系失败：${error instanceof Error ? error.message : '网络错误'}`);
    } finally {
      setReviewBusy(false);
    }
  };

  const handleSaveThresholds = async () => {
    if (!activeRun || activeRun.status !== 'completed' || calibrationBusy) return;
    setCalibrationBusy(true);
    try {
      const response = await fetch(
        `${API}/api/changes/stations/${encodeURIComponent(activeRun.station_id)}/thresholds`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ source_run_id: activeRun.id }),
        },
      );
      if (!response.ok) {
        let detail = '';
        try {
          const body = (await response.json()) as { detail?: unknown };
          detail = typeof body?.detail === 'string' ? body.detail : JSON.stringify(body?.detail ?? '');
        } catch {
          detail = '';
        }
        onToast(`正式阈值保存失败：HTTP ${response.status}${detail ? `：${detail}` : ''}`);
        return;
      }
      const saved = (await response.json()) as { calibration?: Record<string, any> };
      const params = saved.calibration?.params ?? {};
      onToast(
        `已保存正式阈值：体素 ${params.voxel_mm ?? '—'} mm / 容差 ${params.tolerance_mm ?? '—'} mm / 最小 ${params.min_voxels ?? '—'} 体素 · 静止误报 ${saved.calibration?.static_false_alarm_regions ?? 0} 处`,
      );
      await onCatalogChanged();
    } catch (error) {
      onToast(`正式阈值保存失败：${error instanceof Error ? error.message : '网络错误'}`);
    } finally {
      setCalibrationBusy(false);
    }
  };

  const handleUpload = async (form: HTMLFormElement) => {
    const formData = new FormData(form);
    const file = formData.get('file');
    if (!(file instanceof File) || !file.name) {
      setUploadError('请选择已配准的米制 PLY 文件');
      return;
    }
    setUploading(true);
    setUploadError(null);
    try {
      const response = await fetch(`${API}/api/changes/captures/upload`, { method: 'POST', body: formData });
      if (!response.ok) {
        let detail = '';
        try {
          const body = (await response.json()) as { detail?: any };
          if (typeof body?.detail === 'string') detail = body.detail;
          else if (body?.detail?.issues) detail = body.detail.issues.map((item: any) => item.message).join('；');
          else if (body?.detail?.message) detail = body.detail.message;
        } catch {
          detail = '';
        }
        setUploadError(`导入失败：HTTP ${response.status}${detail ? `：${detail}` : ''}`);
        return;
      }
      const capture = (await response.json()) as ChangeCapture;
      await onCatalogChanged();
      if (capture.period === 'T0') setBaselineId(capture.id);
      else setRescanId(capture.id);
      form.reset();
      onToast(`已导入采集：${capture.label}（${capture.point_count ?? 0} 点，保留原始文件）`);
    } catch (error) {
      setUploadError(`导入失败：${error instanceof Error ? error.message : '网络错误'}`);
    } finally {
      setUploading(false);
    }
  };

  const applyDemoPair = (rescanCaptureId: string) => {
    if (!rescanCaptureId) return;
    setRescanId(rescanCaptureId);
  };

  const captureCard = (capture: ChangeCapture | null, role: string) => {
    if (!capture) return null;
    return (
      <div className="change-capture-card">
        <div className="change-capture-head">
          <b>{role}：{capture.label}</b>
          <span className={`change-tag ${capture.synthetic ? 'synthetic' : 'real'}`}>
            {captureSourceLabel(capture)}
          </span>
        </div>
        <small>采集 ID {capture.id} · 工位编号 {capture.station_id} · 采集时间 {fmtTime(capture.acquired_at)}</small>
        <small>数据来源：{capture.source ?? '—'} · 设备类型：{capture.device_type ?? '—'}</small>
        <small>是否独立复扫：{captureIndependentText(capture)}{capture.acquisition_id ? ` · 采集批次 ${capture.acquisition_id}` : ''}</small>
        <small>坐标系：{capture.coordinate_system ?? '—'} · 单位 {capture.units ?? '—'} · {capture.point_count?.toLocaleString() ?? '—'} 点</small>
        {capture.photo_refs && capture.photo_refs.length > 0 && (
          <div className="change-capture-photos">
            {capture.photo_refs.filter((photo) => photo.available !== false).slice(0, 2).map((photo) => (
              <a key={photo.path} href={assetUrl(photo.url) ?? '#'} target="_blank" rel="noreferrer" title={photo.path}>
                <img src={assetUrl(photo.url) ?? ''} alt={capture.label} />
              </a>
            ))}
            <span>{capture.photo_refs.length} 张{capture.synthetic ? ' · 合成样例照片' : ' · 现场照片'}</span>
          </div>
        )}
        {capture.note && <small className="muted">{capture.note}</small>}
      </div>
    );
  };

  const renderRegionRow = (region: ChangeRegion) => (
    <button
      key={region.id}
      type="button"
      className={`change-region-row ${region.kind} ${selectedRegionId === region.id ? 'active' : ''} ${region.pending_review ? 'pending' : ''} ${region.occupancy_candidate ? 'occupancy-candidate' : ''} ${region.in_inspection_zone === false ? 'outside-zone' : ''}`}
      onClick={() => onSelectRegion(region.id)}
      data-region-id={region.id}
      data-occupancy-candidate={region.occupancy_candidate ? '1' : '0'}
      data-zone-scope={region.zone_scope ?? ''}
    >
      <span className={`change-region-kind ${region.kind}`}>{region.occupancy_candidate ? '区内占用候选' : region.in_inspection_zone === false ? '区外变化' : region.label}</span>
      <span className="change-region-copy">
        <b>{region.id.split('-').slice(-1)[0]} · {coordText(region.center_m)} m</b>
        <small>
          {region.voxel_count ?? '—'} 体素 · {coordText(region.min_m)} → {coordText(region.max_m)}
          {region.sightline?.label ? ` · 视线 ${region.sightline.label}` : ''}
          {region.in_inspection_zone === false ? ' · 检修区外' : ''}
          {region.pair ? ' · 已确认移位配对' : ''}
        </small>
      </span>
      <span className={`change-review-pill ${occupancyReviewClass(region.review_status, region.pending_review)}`}>
        {statusTag(region)}
      </span>
    </button>
  );

  const registration = activeRun?.registration ?? precheck?.resolved?.registration ?? null;
  const evidence = selectedRegion?.evidence ?? null;
  const baselinePhotos = evidence?.photos_baseline ?? activeRun?.baseline_capture?.photo_refs ?? [];
  const rescanPhotos = evidence?.photos_rescan ?? activeRun?.rescan_capture?.photo_refs ?? [];
  const activeComparison = comparisonTextOf(activeRun, activeRun?.baseline_capture ?? baselineCapture, activeRun?.rescan_capture ?? rescanCapture);
  const calibration = station?.threshold_calibration ?? null;
  const formalParams = station?.formal_params ?? null;

  return (
    <section className="panel change-panel">
      <div className="panel-head">
        <div><div className="eyebrow">FIXED-STATION OCCUPANCY PILOT</div><h2>检修区占用巡检</h2></div>
        <span className="quick-tag">{activeRun?.synthetic || station?.synthetic ? '含合成测试数据' : '真实采集'}</span>
      </div>

      <div className="change-row">
        <label className="change-field grow">
          <span>工位</span>
          <select
            value={stationId}
            onChange={(event) => {
              const next = stations.find((item) => item.id === event.target.value);
              if (next) applyStation(next);
            }}
          >
            {stations.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}{item.synthetic ? ' [合成移位样例]' : item.real_rescan_pending ? ' [待补采真实复扫]' : ' [真实独立复扫]'}
              </option>
            ))}
          </select>
        </label>
      </div>
      {station && (
        <div className="change-station-note">
          <small><b>{station.id}</b> · {station.source}</small>
          <small>{station.note}</small>
          <small>
            数据属性：{station.synthetic ? '合成移位样例（非实测复扫）' : station.real_rescan_pending ? '真实单期资产 · 待补采真实复扫' : '真实独立复扫'}
            {station.capture_count != null ? ` · 已登记采集 ${station.capture_count} 期` : ''}
            {station.independent_rescan_count != null ? ` · 独立复扫 ${station.independent_rescan_count} 期` : ''}
          </small>
          {station.real_rescan_pending && (
            <div className="change-pending-rescan" role="status">
              <b><AlertTriangle size={12} /> {station.status_label ?? '待补采真实复扫'}</b>
              <small>{station.pending_rescan_text}</small>
              {station.data_dir && <small>三期数据目录：{station.data_dir}</small>}
              {station.required_files && station.required_files.length > 0 && (
                <details>
                  <summary>所需文件清单（{station.required_files.length} 项）</summary>
                  <ul>
                    {station.required_files.map((item) => <li key={item}><code>{item}</code></li>)}
                  </ul>
                </details>
              )}
              {station.planned_captures && station.planned_captures.length > 0 && (
                <details>
                  <summary>三期采集计划（T0 / T1 / T2）</summary>
                  <ul>
                    {station.planned_captures.map((item) => (
                      <li key={String(item.period)}>
                        <b>{String(item.period)} {String(item.role)}</b> · {item.independent_rescan ? '独立复扫' : '基准期'} · 需：{Array.isArray(item.required) ? item.required.join('、') : '—'}
                      </li>
                    ))}
                  </ul>
                </details>
              )}
            </div>
          )}
        </div>
      )}

      {station && occEnabled && occupancyConfig && (
        <div className="change-occupancy-summary" data-occupancy-summary>
          <div className="change-section-title"><span>工位已配置（系统自动选用）</span><span>{activeBaselineVersion?.version_id ?? '未确认基准'}</span></div>
          {activeBaselineVersion ? (
            <small>
              <b>有效空置基准：</b>{activeBaselineVersion.version_id} · {activeBaselineVersion.label ?? activeBaselineVersion.capture_id}
              {' '}· 采集时间 {fmtTime(activeBaselineVersion.capture_acquired_at ?? occupancyConfig.active_baseline_capture?.acquired_at)}
              {' '}· 确认人 {activeBaselineVersion.confirmed_by ?? '—'} · {fmtTime(activeBaselineVersion.confirmed_at)}
            </small>
          ) : (
            <div className="change-pending-rescan" role="status"><b><AlertTriangle size={12} /> 尚未确认空置基准</b><small>请管理员在下述工位配置中选择采集并明确确认发布空置基准版本。</small></div>
          )}
          <small>
            <b>有效阈值：</b>{activeThresholds?.version_id ?? '默认参数'} · 体素 {activeThresholds?.voxel_mm ?? '—'} mm / 容差 {activeThresholds?.tolerance_mm ?? '—'} mm / 最小 {activeThresholds?.min_voxels ?? '—'} 体素 / 配准 {activeThresholds?.registration_mode ?? '—'} / 参考区残差阈值 P90 {activeThresholds?.max_registration_p90_m ?? '—'} m
            {activeThresholds?.note ? ` · ${activeThresholds.note}` : ''}
          </small>
          <small>
            <b>检修区：</b>{occupancyConfig.inspection_zone ? `[${occupancyConfig.inspection_zone.min.map((v) => Number(v).toFixed(2)).join(', ')}] → [${occupancyConfig.inspection_zone.max.map((v) => Number(v).toFixed(2)).join(', ')}] m` : '未设置'}
            {' '}· <b>采集路线：</b>{occupancyConfig.route_label ?? occupancyConfig.acquisition_route ?? '—'}
            {' '}· <b>固定控制点：</b>{(occupancyConfig.control_points ?? []).length} 个（容差 {occupancyConfig.control_point_tolerance_m ?? 0.08} m）
          </small>
          <small>{(occupancyConfig.capture_standpoints ?? []).length > 0 ? `采集站位说明：${(occupancyConfig.capture_standpoints ?? []).map((item) => `${item.id ?? ''} ${item.description ?? ''}`).join('；')}` : '采集站位说明未填写'}</small>
        </div>
      )}

      {occEnabled ? (
        <>
          <div className="change-row">
            <label className="change-field grow">
              <span>本次复扫采集（只选工位、导入或选择本次复扫）</span>
              <select value={rescanId} onChange={(event) => setRescanId(event.target.value)} data-field="occupancy-rescan">
                {(occupancyConfig?.captures ?? stationCaptures).filter((item) => item.id !== (activeBaselineVersion?.capture_id ?? occupancyConfig?.active_baseline_capture?.id)).length === 0 && (
                  <option value="">暂无复扫采集（请在下方导入已配准米制 PLY）</option>
                )}
                {(occupancyConfig?.captures ?? stationCaptures)
                  .filter((item) => item.id !== (activeBaselineVersion?.capture_id ?? occupancyConfig?.active_baseline_capture?.id))
                  .map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.label}{item.synthetic ? ' [合成]' : item.independent_rescan ? ' [独立采集]' : ''} · {fmtTime(item.acquired_at)}
                    </option>
                  ))}
              </select>
            </label>
          </div>
          {station && Object.entries(station.demo_rescan_ids ?? {}).length > 0 && (
            <div className="change-demo-buttons">
              <span>联调对照轮次（合成，非实测）：</span>
              {Object.entries(station.demo_rescan_ids ?? {}).map(([key, captureId]) => (
                <button
                  key={key}
                  type="button"
                  className={`kind-pill ${rescanId === captureId ? 'active' : ''}`}
                  onClick={() => applyDemoPair(captureId)}
                  title={`选择 ${captureId}`}
                >
                  {{
                    static: '空置对照',
                    change: '占用对照（区内）',
                    occluded: '遮挡对照',
                    removed: '移除对照',
                    outside_zone: '区域外对照',
                    unit_mismatch: '单位错误（需重扫）',
                    bad_registration: '配准失败（需重扫）',
                  }[key] ?? key}
                </button>
              ))}
            </div>
          )}
        </>
      ) : (
        <>
          <div className="change-row">
            <label className="change-field grow">
              <span>基准期（T0）</span>
              <select value={baselineId} onChange={(event) => setBaselineId(event.target.value)}>
                {baselineOptions.length === 0 && <option value="">暂无采集（{station?.real_rescan_pending ? '待补采真实复扫' : '未登记'}）</option>}
                {baselineOptions.map((item) => (
                  <option key={item.id} value={item.id}>{item.label}{item.synthetic ? ' [合成]' : item.independent_rescan ? ' [独立采集]' : ' [单期/非独立]'}</option>
                ))}
              </select>
            </label>
            <label className="change-field grow">
              <span>复扫期</span>
              <select value={rescanId} onChange={(event) => setRescanId(event.target.value)}>
                {rescanOptions.length === 0 && <option value="">暂无采集（{station?.real_rescan_pending ? '待补采真实复扫' : '未登记'}）</option>}
                {rescanOptions.map((item) => (
                  <option key={item.id} value={item.id}>{item.label}{item.synthetic ? ' [合成]' : item.independent_rescan ? ' [独立复扫]' : ' [同一期/非独立]'}</option>
                ))}
              </select>
            </label>
          </div>
          {station && Object.entries(station.demo_rescan_ids ?? {}).length > 0 && (
            <div className="change-demo-buttons">
              <span>演示复扫：</span>
              {Object.entries(station.demo_rescan_ids ?? {}).map(([key, captureId]) => (
                <button
                  key={key}
                  type="button"
                  className={`kind-pill ${rescanId === captureId ? 'active' : ''}`}
                  onClick={() => applyDemoPair(captureId)}
                  title={`选择 ${captureId}`}
                >
                  {key === 'static' ? 'T1 静止对照（合成）' : key === 'change' ? 'T2 合成移位样例' : key === 'occluded' ? 'T3 遮挡对照（合成）' : key}
                </button>
              ))}
            </div>
          )}
        </>
      )}

      {captureCard(occEnabled ? (occupancyConfig?.active_baseline_capture ?? baselineCapture) : baselineCapture, occEnabled ? '空置基准（自动）' : '基准期')}
      {captureCard(rescanCapture, occEnabled ? '本次复扫' : '复扫期')}

      <div className="change-view-buttons">
        {(['baseline', 'rescan', 'overlay'] as ChangeViewMode[]).map((item) => (
          <button
            key={item}
            type="button"
            className={`change-view-button ${view === item ? 'active' : ''}`}
            onClick={() => onViewChange(item)}
          >
            {item === 'baseline' ? '基准期' : item === 'rescan' ? '复扫期' : '变化叠加'}
          </button>
        ))}
      </div>

      <details className="change-advanced" open={advancedOpen} onToggle={(event) => setAdvancedOpen(event.currentTarget.open)}>
        <summary>高级设置（体素大小 / 容差 / 配准模式 / 共同范围；点云单位在导入表单，VGGT 参数在“独立演示”入口）</summary>
      <div className="change-config-grid">
        <label><span>体素大小 mm</span><input type="number" min={2} step={1} value={voxelMm} onChange={(event) => setVoxelMm(Number(event.target.value))} /></label>
        <label><span>距离容差 mm</span><input type="number" min={5} step={5} value={toleranceMm} onChange={(event) => setToleranceMm(Number(event.target.value))} /></label>
        <label><span>最小区域（体素）</span><input type="number" min={1} step={1} value={minVoxels} onChange={(event) => setMinVoxels(Number(event.target.value))} /></label>
        <label>
          <span>配准模式</span>
          <select value={registrationMode} onChange={(event) => setRegistrationMode(event.target.value === 'refine' ? 'refine' : 'pre_registered')}>
            <option value="pre_registered">预配准（检查固定参考区残差）</option>
            <option value="refine">固定参考区刚性精修</option>
          </select>
        </label>
      </div>
      <div className="change-roi-grid">
        {['xmin', 'ymin', 'zmin', 'xmax', 'ymax', 'zmax'].map((axis, index) => (
          <label key={axis}>
            <span>{axis}</span>
            <input
              type="number"
              step={0.05}
              value={roi[index]}
              onChange={(event) => {
                const next = [...roi];
                next[index] = Number(event.target.value);
                setRoi(next);
              }}
            />
          </label>
        ))}
      </div>
      <label className="change-checkline">
        <input type="checkbox" checked={visibilityCheck} onChange={(event) => setVisibilityCheck(event.target.checked)} />
        启用相机视野 / 遮挡可见性检查（仅一期可见或遮挡区域进入“待复核”）
      </label>
        {occEnabled ? (
          <div className="change-actions">
            <button type="button" className="tool-button" disabled={submitting || busy} onClick={() => void handleStart()}>
              {submitting ? <LoaderCircle size={14} className="spin" /> : <Layers3 size={14} />}通用两期比对（独立演示/高级）
            </button>
            <small className="muted">日常巡检请直接点下方“开始检修区巡检”，系统自动选用当前有效空置基准与阈值。</small>
          </div>
        ) : null}
      </details>

      {occEnabled ? (
        <div className="change-actions">
          <button type="button" className="tool-button" disabled={checking || submitting || occBusy} onClick={() => void runPrecheck()}>
            {checking ? <LoaderCircle size={13} className="spin" /> : <RefreshCw size={13} />}检查采集信息
          </button>
          <button
            type="button"
            className="primary-action"
            disabled={occBusy || submitting || busy || !stationId || !rescanId}
            onClick={() => void handleOccStart()}
            data-action="start-occupancy"
          >
            {occBusy ? <><LoaderCircle size={14} className="spin" />检修区巡检中…</> : <><Layers3 size={14} />开始检修区巡检</>}
          </button>
        </div>
      ) : (
        <div className="change-actions">
          <button type="button" className="tool-button" disabled={checking || submitting} onClick={() => void runPrecheck()}>
            {checking ? <LoaderCircle size={13} className="spin" /> : <RefreshCw size={13} />}检查采集信息
          </button>
          <button type="button" className="primary-action" disabled={submitting || busy || !baselineId || !rescanId || baselineId === rescanId} onClick={() => void handleStart()}>
            {submitting ? <><LoaderCircle size={14} className="spin" />两期比对中…</> : <><Layers3 size={14} />开始两期比对</>}
          </button>
        </div>
      )}

      {precheck && !submitting && (
        <div className={`change-precheck ${precheck.ok ? 'ok' : 'bad'}`}>
          <div className="change-precheck-head">
            {precheck.ok ? <Check size={13} /> : <AlertTriangle size={13} />}
            <b>{precheck.ok ? '预检通过' : `预检未通过 · ${precheck.stage ?? '校验'}`}</b>
            <span>{precheck.message}</span>
          </div>
          {!precheck.ok && (precheck.issues ?? []).length > 0 && (
            <ul className="change-issue-list">
              {(precheck.issues ?? []).map((issue, index) => (
                <li key={`${issue.code ?? 'issue'}-${index}`}><code>{issue.code ?? 'issue'}</code>{issue.message}</li>
              ))}
            </ul>
          )}
          {(precheck.warnings ?? []).length > 0 && (
            <ul className="change-warning-list">
              {(precheck.warnings ?? []).map((warning, index) => (
                <li key={`${warning.code ?? 'warning'}-${index}`}>{warning.message}</li>
              ))}
            </ul>
          )}
          {precheck.ok && precheck.resolved && (
            <div className="change-precheck-details">
              <small>共同范围覆盖：基准期 {precheck.resolved.coverage?.baseline_in_roi?.toLocaleString?.() ?? '—'} 点 / 复扫期 {precheck.resolved.coverage?.rescan_in_roi?.toLocaleString?.() ?? '—'} 点</small>
              <small>
                比对类型：{precheck.resolved.comparison?.label ?? precheck.resolved.comparison_label ?? '—'} · 是否独立复扫：{precheck.resolved.independent_rescan ? '是（独立复扫）' : '否'}
                {precheck.resolved.comparison?.note ? ` · ${precheck.resolved.comparison.note}` : ''}
              </small>
              <small>固定参考区：{(precheck.resolved.reference_rois ?? []).map((item) => item.name).join('、') || '—'}</small>
              <small>排除区：{(precheck.resolved.exclude_rois ?? []).map((item) => item.name).join('、') || '无'}</small>
              {precheck.resolved.registration && (
                <small>
                  配准：{precheck.resolved.registration.mode} · 质量 {precheck.resolved.registration.quality === 'ok' ? '通过' : '需复核'} · 残差 P90 {Number(precheck.resolved.registration.residuals?.p90_m ?? 0).toFixed(4)} m（阈值 {precheck.resolved.registration.quality_threshold_p90_m} m）
                </small>
              )}
            </div>
          )}
        </div>
      )}

      {(progress || submitting) && (
        <div className={`change-progress ${progress?.failed || failure ? 'failed' : ''}`}>
          <div className="change-progress-head">
            <span>{progress?.stage ?? '处理中'}</span>
            <b>{Math.round(Number(progress?.percent ?? 0))}%</b>
          </div>
          <div className="change-progress-bar"><i style={{ width: `${Math.max(2, Math.min(100, Number(progress?.percent ?? 0)))}%` }} /></div>
          <small>{progress?.message ?? '正在处理…'}</small>
        </div>
      )}

      {failure && (
        <div className="change-failure" role="alert">
          <div className="change-failure-head"><AlertTriangle size={13} /><b>比对失败 · {failure.stage ?? '处理失败'}</b></div>
          <p>{failure.message}</p>
          {failure.issues.length > 0 && (
            <ul className="change-issue-list">
              {failure.issues.map((issue, index) => (
                <li key={`${issue.code ?? 'fail'}-${index}`}><code>{issue.code ?? 'error'}</code>{issue.message}</li>
              ))}
            </ul>
          )}
          <small>原始采集清单与点云文件均已保留，未做修改或删除。</small>
        </div>
      )}

      {stationRuns.length > 0 && (
        <div className="change-history">
          <div className="change-section-title"><span>历史比对</span><span>{stationRuns.length} 条</span></div>
          <div className="change-history-list">
            {stationRuns.slice(0, 8).map((run) => (
              <button
                key={run.id}
                type="button"
                className={`change-history-row ${activeRun?.id === run.id ? 'active' : ''}`}
                onClick={async () => {
                  const detail = await onOpenRun(run.id);
                  if (detail?.regions.length) onSelectRegion(detail.regions[0].id);
                }}
              >
                <span className={`change-history-status ${run.status}`}>
                  {run.status === 'completed' ? '完成' : run.status === 'failed' ? '失败' : run.status === 'running' ? '运行中' : '排队'}
                </span>
                <span className="change-history-copy">
                  <b>{run.baseline_capture_id} → {run.rescan_capture_id}</b>
                  <small>
                    {fmtTime(run.created_at)} · {run.occupancy_mode
                      ? `${run.occupancy_status ?? run.summary?.occupancy_status ?? '检修区巡检'} · 占用候选 ${run.summary?.occupancy_candidate_count ?? run.occupancy_candidate_count ?? 0} · 基准 ${run.baseline_version ?? run.summary?.baseline_version ?? '—'} / 阈值 ${run.threshold_version ?? run.summary?.threshold_version ?? '—'}`
                      : `新增 ${run.summary?.added_count ?? '—'} / 消失 ${run.summary?.removed_count ?? '—'} · ${run.comparison_label ?? run.summary?.comparison_label ?? (run.synthetic ? '合成移位样例' : '—')}`}
                    {' '}· {run.id.slice(-6)}
                  </small>
                </span>
                <ChevronRight size={13} />
              </button>
            ))}
          </div>
        </div>
      )}

      {activeRun && (
        <div className="change-result">
          <div className="change-section-title">
            <span>{isOccRun ? '检修区巡检结果' : '比对结果'} · {activeRun.id}</span>
            <span className={`change-tag ${activeRun.synthetic ? 'synthetic' : 'real'}`}>{isOccRun ? (occupancyResult?.status ?? activeRun.occupancy_status ?? '检修区巡检') : activeComparison}</span>
          </div>
          {isOccRun && (
            <div className={`change-occupancy-result ${occupancyResult?.status === '配准失败' || occupancyResult?.need_rescan ? 'failed' : ''}`} data-occupancy-status={occupancyResult?.status ?? activeRun.occupancy_status ?? ''}>
              <div className="change-occupancy-status">
                <span className={`occ-status-pill ${occupancyResult?.status === '检出占用候选' ? 'candidate' : occupancyResult?.status === '观测不足' ? 'insufficient' : occupancyResult?.status === '配准失败' ? 'failed' : 'empty'}`}>
                  {occupancyResult?.status ?? activeRun.occupancy_status ?? '—'}
                </span>
                {(occupancyResult?.need_rescan || activeRun.occupancy_status === '配准失败') && <span className="occ-warning-pill"><AlertTriangle size={12} />需重扫</span>}
                {occupancyResult?.need_retake && <span className="occ-warning-pill">需补拍</span>}
              </div>
              <div className="change-occupancy-metrics">
                <span>检出占用候选 {occupancyResult?.occupancy_candidate_count ?? occCandidates.length}</span>
                <span>区外变化 {occupancyResult?.outside_change_count ?? occOutside.length}</span>
                <span>区内移除 {occupancyResult?.removed_in_zone_count ?? 0}</span>
                <span>已观测 {occupancyResult?.observed_ratio != null ? `${(Number(occupancyResult.observed_ratio) * 100).toFixed(0)}%` : '—'}</span>
                <span>未观测 {occupancyResult?.unobserved_ratio != null ? `${(Number(occupancyResult.unobserved_ratio) * 100).toFixed(0)}%` : '—'}</span>
                <span>需补拍区域 {(occupancyResult?.unobserved_areas ?? []).length}</span>
              </div>
              {(occupancyResult?.reasons ?? []).length > 0 && (
                <ul className="change-occupancy-reasons">
                  {(occupancyResult?.reasons ?? []).map((reason, index) => <li key={`occ-reason-${index}`}>{reason}</li>)}
                </ul>
              )}
              {(occupancyResult?.unobserved_areas ?? []).length > 0 && (
                <div className="change-pending-note">
                  <AlertTriangle size={13} />
                  <span>
                    需补拍区域：
                    {(occupancyResult?.unobserved_areas ?? []).map((area) => `${area.name}（${area.voxels} 体素，中心 ${coordText(area.center_m)}）`).join('；')}
                    {' '}· 未观测区域不计为空置。
                  </span>
                </div>
              )}
              <div className="change-occupancy-facts">
                <small><b>工位 / 采集：</b>{activeRun.station?.name ?? occupancyResult?.station_name ?? activeRun.station_id} · 本次采集时间 {fmtTime(occupancyResult?.rescan_acquired_at ?? activeRun.rescan_capture?.acquired_at)} · 设备 {occupancyResult?.rescan_device_type ?? activeRun.rescan_capture?.device_type ?? '—'} · 来源 {occupancyResult?.rescan_source ?? activeRun.rescan_capture?.source ?? '—'}</small>
                <small><b>采集路线：</b>{occupancyResult?.acquisition_route_label ?? occupancyResult?.rescan_route_label ?? '—'} · 站位 {occupancyResult?.rescan_standpoint ?? activeRun.rescan_capture?.standpoint ?? '—'}</small>
                <small><b>空置基准版本：</b>{activeRun.baseline_version ?? occupancyResult?.baseline_version_id ?? '—'} · 采集 {occupancyResult?.baseline_capture_id ?? activeRun.baseline_capture_id} · {fmtTime(occupancyResult?.baseline_acquired_at ?? activeRun.baseline_capture?.acquired_at)}</small>
                <small><b>阈值版本：</b>{activeRun.threshold_version ?? occupancyResult?.threshold_version ?? '—'} · 体素 {occupancyResult?.thresholds?.voxel_mm ?? activeRun.params?.voxel_mm} mm / 容差 {occupancyResult?.thresholds?.tolerance_mm ?? activeRun.params?.tolerance_mm} mm / 最小 {occupancyResult?.thresholds?.min_voxels ?? activeRun.params?.min_voxels} 体素</small>
                <small><b>固定参考区配准：</b>{(occupancyResult?.registration?.quality ?? registration?.quality) === 'ok' ? '通过' : '未通过/需重扫'} · 残差 P90 {Number(occupancyResult?.registration?.p90_m ?? registration?.residuals?.p90_m ?? 0).toFixed(4)} m（阈值 {occupancyResult?.registration?.max_p90_m ?? registration?.quality_threshold_p90_m ?? '—'} m）</small>
                <small><b>控制点：</b>{occupancyResult?.control_point_check?.configured ? (occupancyResult.control_point_check.ok ? `通过（最大最近表面距离 ${occupancyResult.control_point_check.max_residual_m} m / 容差 ${occupancyResult.control_point_check.tolerance_m} m）` : `未通过（最大 ${occupancyResult.control_point_check.max_residual_m} m / 容差 ${occupancyResult.control_point_check.tolerance_m} m）`) : '未配置（phone→VGGT 路线建议配置固定控制点）'}</small>
                <small><b>视线/遮挡证据：</b>{occupancyResult?.sightline_method ?? '—'} · 未观测区域不作为空置依据</small>
              </div>
            </div>
          )}
          <div className="change-result-meta">
            <small>{activeRun.label} · {fmtTime(activeRun.created_at)}</small>
            <small><b>比对类型：</b>{activeComparison} · 工位编号 {activeRun.station_id} · 是否独立复扫：{activeRun.independent_rescan ? '是（独立复扫）' : '否'}</small>
            <small>
              基准期：{activeRun.baseline_capture?.source ?? '—'} · 采集时间 {fmtTime(activeRun.baseline_capture?.acquired_at)} · 独立复扫 {captureIndependentText(activeRun.baseline_capture)}
            </small>
            <small>
              复扫期：{activeRun.rescan_capture?.source ?? '—'} · 采集时间 {fmtTime(activeRun.rescan_capture?.acquired_at)} · 独立复扫 {captureIndependentText(activeRun.rescan_capture)}
            </small>
            {activeRun.completed_at && <small>完成于 {fmtTime(activeRun.completed_at)} · 耗时 {activeRun.summary?.duration_ms != null ? `${Number(activeRun.summary.duration_ms).toFixed(0)} ms` : '—'}</small>}
            {registration && (
              <small>
                配准 {registration.mode === 'refine' ? '刚性精修' : '预配准'} · 质量 {registration.quality === 'ok' ? '通过' : '需复核'} · 固定参考区残差中位 {Number(registration.residuals?.median_m ?? 0).toFixed(4)} m / P90 {Number(registration.residuals?.p90_m ?? 0).toFixed(4)} m（阈值 {Number(registration.quality_threshold_p90_m ?? 0).toFixed(3)} m）
              </small>
            )}
            {registration?.note && <small className="muted">{registration.note}</small>}
          </div>
          <div className="change-summary-chips">
            {isOccRun ? (
              <>
                <span className="chip added">检出占用候选 {occupancyResult?.occupancy_candidate_count ?? occCandidates.length}</span>
                <span className="chip removed">区外变化 {occupancyResult?.outside_change_count ?? occOutside.length}</span>
                <span className="chip">空置基准 {activeRun.baseline_version ?? occupancyResult?.baseline_version_id ?? '—'}</span>
                <span className="chip">阈值 {activeRun.threshold_version ?? occupancyResult?.threshold_version ?? '—'}</span>
                <span className="chip">参数 {activeRun.params?.voxel_mm ?? occupancyResult?.thresholds?.voxel_mm} mm / {activeRun.params?.tolerance_mm ?? occupancyResult?.thresholds?.tolerance_mm} mm / {activeRun.params?.min_voxels ?? occupancyResult?.thresholds?.min_voxels}</span>
              </>
            ) : (
              <>
                <span className="chip added">新增候选 {activeRun.summary?.added_count ?? addedRegions.length}</span>
                <span className="chip removed">消失候选 {activeRun.summary?.removed_count ?? removedRegions.length}</span>
                <span className="chip pending">待复核 {activeRun.summary?.pending_count ?? activeRegions.filter((item) => item.pending_review).length}</span>
                <span className="chip">参数 {activeRun.params?.voxel_mm} mm / {activeRun.params?.tolerance_mm} mm / {activeRun.params?.min_voxels}</span>
                <span className="chip">类型 {activeComparison}</span>
              </>
            )}
            {activeRun.changes_ply_url && (
              <a className="chip link" href={`${API}${activeRun.changes_ply_url}`} target="_blank" rel="noreferrer">changes.ply</a>
            )}
            {activeRun.preview_url && (
              <a className="chip link" href={`${API}${activeRun.preview_url}`} target="_blank" rel="noreferrer">双期点云复核</a>
            )}
          </div>
          {activeRun.status === 'completed' && !isOccRun && (
            <div className="change-calibration">
              {calibration ? (
                <small>
                  <b>正式阈值（T0→T1 标定）：</b>体素 {calibration.params?.voxel_mm} mm / 容差 {calibration.params?.tolerance_mm} mm / 最小 {calibration.params?.min_voxels} 体素
                  {' '}· 固定参考区残差中位 {Number(calibration.registration_residuals?.median_m ?? 0).toFixed(4)} m / P90 {Number(calibration.registration_residuals?.p90_m ?? 0).toFixed(4)} m
                  {' '}· 静止误报 {calibration.static_false_alarm_regions ?? 0} 处 · 来源运行 {calibration.source_run_id ?? '—'}
                </small>
              ) : (
                <small className="muted">
                  尚未保存正式阈值{formalParams ? `；工位当前正式阈值：体素 ${formalParams.voxel_mm} mm / 容差 ${formalParams.tolerance_mm} mm / 最小 ${formalParams.min_voxels} 体素` : '。建议先跑 T0→T1 静止对照，再点击右侧按钮保存。'}
                </small>
              )}
              <button
                type="button"
                className="tool-button"
                disabled={calibrationBusy || submitting}
                onClick={() => void handleSaveThresholds()}
                data-action="save-thresholds"
              >
                {calibrationBusy ? <LoaderCircle size={13} className="spin" /> : <Check size={13} />}
                保存当前参数为正式阈值（T0→T1 标定）
              </button>
            </div>
          )}
          {activeRun.regions.length === 0 && activeRun.status === 'completed' && (
            <div className="change-empty">
              {isOccRun
                ? `${occupancyResult?.status ?? '已观测范围内未发现占用'}：检修区在当前已观测范围内未检出占用候选${(occupancyResult?.unobserved_areas ?? []).length ? '（存在需补拍区域）' : ''}。`
                : '当前参数下未产生候选变化区域（静止复扫 0 误报，或可放宽参数后重试）。'}
            </div>
          )}
          {isOccRun ? (
            <>
              <div className="change-section-title"><span>检修区占用候选（优先显示）</span><span>{occCandidates.length} 处</span></div>
              <div className="change-region-list">
                {occCandidates.map(renderRegionRow)}
              </div>
              {occInZoneOther.length > 0 && (
                <>
                  <div className="change-section-title"><span>检修区内其他变化 / 移除</span><span>{occInZoneOther.length} 处</span></div>
                  <div className="change-region-list">{occInZoneOther.map(renderRegionRow)}</div>
                </>
              )}
              {occOutside.length > 0 && (
                <div className="change-outside-section" data-outside-changes>
                  <div className="change-section-title"><span>检修区外变化（仅三维对照，不计入检修区告警）</span><span>{occOutside.length} 处</span></div>
                  <div className="change-region-list">{occOutside.map(renderRegionRow)}</div>
                </div>
              )}
            </>
          ) : (
            <div className="change-region-list">
              {activeRun.regions.map(renderRegionRow)}
            </div>
          )}

          {selectedRegion && (
            <div className="change-region-detail">
              <div className="change-region-title">
                <div>
                  <span className={`change-region-kind ${selectedRegion.kind}`}>{selectedRegion.occupancy_candidate ? '区内占用候选' : selectedRegion.in_inspection_zone === false ? '区外变化' : selectedRegion.label}</span>
                  <b>{selectedRegion.id}</b>
                </div>
                <span className={`change-review-pill ${occupancyReviewClass(selectedRegion.review_status, selectedRegion.pending_review)}`}>
                  {statusTag(selectedRegion)}
                </span>
              </div>
              {selectedRegion.pending_reason && (
                <div className="change-pending-note">
                  <AlertTriangle size={13} />
                  <span>{selectedRegion.pending_reason}</span>
                </div>
              )}
              <div className="change-detail-table">
                <div><span>唯一编号 / 类型</span><b>{selectedRegion.id} · {selectedRegion.label}</b></div>
                <div><span>中心坐标（m）</span><b>{coordText(selectedRegion.center_m)}</b></div>
                <div><span>包围盒（m）</span><b>{coordText(selectedRegion.min_m)} → {coordText(selectedRegion.max_m)}</b></div>
                <div><span>区域体素数</span><b>{selectedRegion.voxel_count ?? '—'}</b></div>
                <div><span>采用参数</span><b>体素 {selectedRegion.params?.voxel_mm ?? activeRun.params?.voxel_mm} mm · 容差 {selectedRegion.params?.tolerance_mm ?? activeRun.params?.tolerance_mm} mm · 最小区域 {selectedRegion.params?.min_voxels ?? activeRun.params?.min_voxels} 体素</b></div>
                <div>
                  <span>可见性 / 遮挡</span>
                  <b>
                    {selectedRegion.visibility
                      ? `${selectedRegion.visibility.status ?? '—'} · 基准期${selectedRegion.visibility.baseline_visible === true ? '可见' : selectedRegion.visibility.baseline_visible === false ? '不可见' : '无位姿'} / 复扫期${selectedRegion.visibility.rescan_visible === true ? '可见' : selectedRegion.visibility.rescan_visible === false ? '不可见' : '无位姿'}${(selectedRegion.visibility.occluded_rois ?? []).length ? ` · 遮挡区 ${selectedRegion.visibility.occluded_rois?.join('、')}` : ''}`
                      : '—'}
                  </b>
                </div>
                <div>
                  <span>检修区 / 位置属性</span>
                  <b>
                    {selectedRegion.in_inspection_zone === false ? '检修区外（仅三维对照，不进入告警列表）' : selectedRegion.in_inspection_zone ? '检修区内（占用告警列表）' : '—'}
                    {' '}· 区域边界 {coordText(selectedRegion.min_m)} → {coordText(selectedRegion.max_m)} m · 来源 {activeRun.rescan_capture?.source ?? '—'} · 时间 {fmtTime(activeRun.rescan_capture?.acquired_at)}
                  </b>
                </div>
                {isOccRun && (
                  <div>
                    <span>视线 / 遮挡判断</span>
                    <b>
                      {selectedRegion.sightline?.label ?? '—'}
                      {selectedRegion.sightline?.observed_fraction != null ? ` · 可见采样比 ${(Number(selectedRegion.sightline.observed_fraction) * 100).toFixed(0)}%` : ''}
                      {selectedRegion.sightline?.foreground_fraction != null && Number(selectedRegion.sightline.foreground_fraction) > 0 ? ` · 前景遮挡比 ${(Number(selectedRegion.sightline.foreground_fraction) * 100).toFixed(0)}%` : ''}
                      {selectedRegion.sightline?.method ? ` · 方法 ${selectedRegion.sightline.method}` : ''}
                      {selectedRegion.recommended_review ? ` · 建议 ${selectedRegion.recommended_review}` : ''}
                    </b>
                  </div>
                )}
                <div><span>复核状态</span><b>{selectedRegion.review_status}{selectedRegion.reviewed_at ? ` · ${fmtTime(selectedRegion.reviewed_at)}` : ''}</b></div>
                {selectedRegion.record_id && (
                  <div>
                    <span>巡检历史记录</span>
                    <b>
                      <button type="button" className="link-button" onClick={() => onSelectRecordById(selectedRegion.record_id!)}>在记录列表中打开 {selectedRegion.record_id.slice(0, 8)}…</button>
                    </b>
                  </div>
                )}
              </div>

              <div className="change-review-actions">
                {isOccRun ? (
                  <>
                    <button type="button" className={`change-review-button confirm ${selectedRegion.review_status === '确认占用' ? 'active' : ''}`} disabled={reviewBusy} onClick={() => void handleReview('确认占用')}>
                      <Check size={13} />确认占用
                    </button>
                    <button type="button" className={`change-review-button false ${selectedRegion.review_status === '判为误报' ? 'active' : ''}`} disabled={reviewBusy} onClick={() => void handleReview('判为误报')}>
                      <X size={13} />判为误报
                    </button>
                    <button type="button" className={`change-review-button retake ${selectedRegion.review_status === '需补拍' ? 'active' : ''}`} disabled={reviewBusy} onClick={() => void handleReview('需补拍')}>
                      <AlertTriangle size={13} />需补拍
                    </button>
                  </>
                ) : (
                  <>
                    <button type="button" className={`change-review-button confirm ${selectedRegion.review_status === '确认变化' ? 'active' : ''}`} disabled={reviewBusy} onClick={() => void handleReview('确认变化')}>
                      <Check size={13} />确认变化
                    </button>
                    <button type="button" className={`change-review-button false ${selectedRegion.review_status === '判为误报' ? 'active' : ''}`} disabled={reviewBusy} onClick={() => void handleReview('判为误报')}>
                      <X size={13} />判为误报
                    </button>
                  </>
                )}
                <button type="button" className={`change-review-button open ${selectedRegion.review_status === '待复核' ? 'active' : ''}`} disabled={reviewBusy} onClick={() => void handleReview('待复核')}>
                  <Clock size={13} />待复核
                </button>
              </div>

              {(selectedRegion.pair || oppositeRegions.length > 0) && (
                <div className="change-pair-box">
                  <b>一增一减同一次移位确认</b>
                  {suggestion && <>
                    <p>疑似平移 {suggestion.displacement_m.toFixed(3)} m · 形状重叠 {(100 * suggestion.shape_overlap).toFixed(1)}%</p>
                    <small>从消失区到新增区 ΔXYZ（m） {suggestion.delta_m.join(', ')}。请核对物体身份。</small>
                    <button type="button" className="tool-button" onClick={() => setPairTargetId(
                      selectedRegion.kind === 'added' ? suggestion.removed_region_id : suggestion.added_region_id
                    )}>选用建议配对</button>
                  </>}
                  {selectedRegion.pair ? (
                    <small>
                      已确认与 {selectedRegion.pair.paired_region_id} 属于同一次移位 · 中心位移 {Number(selectedRegion.pair.displacement_m ?? 0).toFixed(3)} m
                      {Array.isArray(selectedRegion.pair.delta_m) ? `（Δ ${selectedRegion.pair.delta_m.map((v) => Number(v).toFixed(3)).join(', ')} m）` : ''}
                      {' '}· {fmtTime(selectedRegion.pair.confirmed_at)}
                    </small>
                  ) : (
                    <div className="change-pair-row">
                      <select value={pairTargetId} onChange={(event) => setPairTargetId(event.target.value)}>
                        <option value="">选择另一类候选（{selectedRegion.kind === 'added' ? '消失候选' : '新增候选'}）</option>
                        {oppositeRegions.map((item) => (
                          <option key={item.id} value={item.id}>{item.id} · {coordText(item.center_m)} m</option>
                        ))}
                      </select>
                      <button type="button" className="tool-button" disabled={!pairTargetId || reviewBusy} onClick={() => void handlePair()}>确认同一次移位</button>
                    </div>
                  )}
                  <small className="muted">位移为两个候选区域中心坐标差，由巡检人员确认；不是独立测量误差。</small>
                </div>
              )}

              <div className="change-evidence-box">
                <div className="change-section-title"><span>同视角点云截图</span><span>两期相同相机角度</span></div>
                <div className="change-evidence-grid three">
                  {[
                    { label: '基准期', url: evidence?.baseline_image_url ?? assetUrl(evidence?.baseline_image) },
                    { label: '复扫期', url: evidence?.rescan_image_url ?? assetUrl(evidence?.rescan_image) },
                    { label: '变化叠加', url: evidence?.overlay_image_url ?? assetUrl(evidence?.overlay_image) },
                  ].map((item) => (
                    <a key={item.label} className="change-evidence-card" href={item.url ?? '#'} target="_blank" rel="noreferrer">
                      {item.url ? <img src={item.url} alt={`${selectedRegion.id} ${item.label}同视角点云截图`} /> : <div className="change-evidence-placeholder"><ImageIcon size={16} /></div>}
                      <span>{item.label}</span>
                    </a>
                  ))}
                </div>
                {(baselinePhotos.length > 0 || rescanPhotos.length > 0) && (
                  <>
                    <div className="change-section-title"><span>现场照片 / 合成样例照片</span><span>两期采集证据</span></div>
                    <div className="change-evidence-grid two">
                      {baselinePhotos.slice(0, 2).map((photo) => (
                        <a key={`base-${photo.path}`} className="change-photo-card" href={assetUrl(photo.url) ?? '#'} target="_blank" rel="noreferrer">
                          <img src={assetUrl(photo.url) ?? ''} alt="基准期照片" />
                          <span>基准期 · {fmtTime(activeRun.baseline_capture?.acquired_at)}{activeRun.baseline_capture?.synthetic ? ' · 合成' : ''}</span>
                        </a>
                      ))}
                      {rescanPhotos.slice(0, 2).map((photo) => (
                        <a key={`rescan-${photo.path}`} className="change-photo-card" href={assetUrl(photo.url) ?? '#'} target="_blank" rel="noreferrer">
                          <img src={assetUrl(photo.url) ?? ''} alt="复扫期照片" />
                          <span>复扫期 · {fmtTime(activeRun.rescan_capture?.acquired_at)}{activeRun.rescan_capture?.synthetic ? ' · 合成' : ''}</span>
                        </a>
                      ))}
                    </div>
                  </>
                )}
                <div className="change-evidence-meta">
                  <small><Clock size={11} /> 基准期 {fmtTime(activeRun.baseline_capture?.acquired_at)} · {activeRun.baseline_capture?.source ?? '—'} · 工位 {activeRun.baseline_capture?.station_id ?? activeRun.station_id} · 独立复扫：{captureIndependentText(activeRun.baseline_capture)}</small>
                  <small><Clock size={11} /> 复扫期 {fmtTime(activeRun.rescan_capture?.acquired_at)} · {activeRun.rescan_capture?.source ?? '—'} · 工位 {activeRun.rescan_capture?.station_id ?? activeRun.station_id} · 独立复扫：{captureIndependentText(activeRun.rescan_capture)}</small>
                  <small><MapPin size={11} /> 区域中心 {coordText(selectedRegion.center_m)} m · 包围盒 {coordText(selectedRegion.min_m)} → {coordText(selectedRegion.max_m)}</small>
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      <details className="change-upload">
        <summary><Upload size={13} />导入本次复扫 / 采集登记（已配准米制 PLY；保留原图与来源）</summary>
        <form
          onSubmit={(event) => {
            event.preventDefault();
            void handleUpload(event.currentTarget);
          }}
        >
          <div className="change-config-grid">
            <label><span>目标工位</span>
              <select name="station_id" defaultValue={stationId}>
                {stations.map((item) => <option key={item.id} value={item.id}>{item.id}</option>)}
              </select>
            </label>
            <label><span>期次</span>
              <select name="period" defaultValue="T1">
                <option value="T0">T0（基准期）</option>
                <option value="T1">T1（复扫期）</option>
                <option value="T2">T2</option>
                <option value="T3">T3</option>
              </select>
            </label>
            <label><span>采集 ID（可空）</span><input name="capture_id" placeholder="自动生成" /></label>
            <label><span>标签</span><input name="label" placeholder="例如 T2 现场复扫" required /></label>
            <label><span>采集时间</span><input name="acquired_at" placeholder="默认当前时间" /></label>
            <label><span>数据来源</span><input name="source" placeholder="现场真实采集 / 合成改名" /></label>
            <label><span>设备类型</span><input name="device_type" placeholder="LiDAR / RGB-D / 手机多视角照片+VGGT" /></label>
            <label><span>采集路线</span>
              <select name="route" defaultValue="pre_registered_ply">
                <option value="pre_registered_ply">已配准米制 PLY（直接导入）</option>
                <option value="lidar">现场 LiDAR 采集</option>
                <option value="photo_vggt">手机/多视角照片 → 每期独立 VGGT → 固定控制点统一坐标与尺度</option>
              </select>
            </label>
            <label><span>采集站位（可空）</span><input name="standpoint" placeholder="例如 S1" /></label>
            <label><span>采集批次号</span><input name="acquisition_id" placeholder="独立复扫需填写独立批次号" /></label>
            <label><span>坐标系</span><input name="coordinate_system" placeholder="默认使用工位坐标系" /></label>
            <label><span>单位</span><input name="units" defaultValue="m" /></label>
          </div>
          <div className="change-upload-row">
            <label className="change-checkline"><input type="checkbox" name="synthetic" value="true" />标记为合成测试数据（非实测复扫）</label>
            <label className="change-checkline"><input type="checkbox" name="independent_rescan" value="true" />标记为独立复扫（真实独立采集）</label>
            <label className="change-checkline" title="仍会登记本次采集作为证据，但检修区巡检会显示需重扫"><input type="checkbox" name="allow_non_metric" value="true" />单位非米制时仍登记为证据（巡检时需重扫）</label>
            <input type="file" name="file" accept=".ply" required />
          </div>
          <small className="muted">手机照片路线：每次采集需用该次照片独立运行 VGGT 建图，不得复用同一批照片；再用工位固定控制点校验共同坐标与尺度后导出米制 PLY。（VGGT 调节见顶部“独立演示”入口）</small>
          <div className="change-upload-row">
            <label className="change-field grow"><span>现场证据照片（可多选，保留原图）</span><input type="file" name="photo_files" accept="image/png,image/jpeg,image/webp" multiple /></label>
          </div>
          <div className="change-upload-row">
            <label className="change-field grow"><span>备注</span><input name="note" placeholder="可选" /></label>
            <button type="submit" className="tool-button" disabled={uploading}>{uploading ? <LoaderCircle size={13} className="spin" /> : <Upload size={13} />}上传并登记采集</button>
          </div>
          {uploadError && <div className="change-failure" role="alert"><p>{uploadError}</p><small>原始 PLY 文件已保留在 data/changes/uploads。</small></div>}
        </form>
      </details>

      {station && occupancyConfig && (
        <details className="change-admin" data-admin-config>
          <summary>工位配置（管理员一次性设置：检修区 / 参考区 / 站位 / 控制点 / 阈值 / 空置基准）</summary>
          <div className="change-admin-section">
            <div className="change-section-title"><span>检修区边界（工位米制坐标，m）</span><span>移动物品不参与配准参考</span></div>
            <div className="change-roi-grid">
              {['xmin', 'ymin', 'zmin', 'xmax', 'ymax', 'zmax'].map((axis, index) => (
                <label key={`zone-${axis}`}>
                  <span>{axis}</span>
                  <input
                    type="number"
                    step={0.05}
                    value={adminZone[index] ?? 0}
                    onChange={(event) => {
                      const next = [...adminZone];
                      next[index] = Number(event.target.value);
                      setAdminZone(next);
                    }}
                  />
                </label>
              ))}
            </div>
            <div className="change-config-grid">
              <label><span>采集路线</span>
                <select value={adminRoute} onChange={(event) => setAdminRoute(event.target.value)}>
                  <option value="pre_registered_ply">已配准米制 PLY（直接导入）</option>
                  <option value="lidar">现场 LiDAR 采集</option>
                  <option value="photo_vggt">手机/多视角照片 → 每期独立 VGGT → 固定控制点统一坐标与尺度</option>
                </select>
              </label>
              <label><span>控制点容差 m</span><input type="number" min={0.001} max={2} step={0.01} value={adminControlTolerance} onChange={(event) => setAdminControlTolerance(Number(event.target.value))} /></label>
              <label className="grow"><span>工位配置备注</span><input value={adminNote} onChange={(event) => setAdminNote(event.target.value)} /></label>
            </div>
            <details>
              <summary>固定配准参考区（JSON，墙面/地面/固定支架；至少 1 个）</summary>
              <textarea rows={4} value={adminRefs} onChange={(event) => setAdminRefs(event.target.value)} spellCheck={false} />
            </details>
            <details>
              <summary>配准排除区（JSON，检修区自动追加为排除区）</summary>
              <textarea rows={3} value={adminExcludes} onChange={(event) => setAdminExcludes(event.target.value)} spellCheck={false} />
            </details>
            <details>
              <summary>采集站位说明（JSON）</summary>
              <textarea rows={3} value={adminStandpoints} onChange={(event) => setAdminStandpoints(event.target.value)} spellCheck={false} />
            </details>
            <details>
              <summary>固定控制点（JSON，phone→VGGT 路线用于校验共同坐标与尺度）</summary>
              <textarea rows={3} value={adminControls} onChange={(event) => setAdminControls(event.target.value)} spellCheck={false} />
            </details>
            <div className="change-actions">
              <button type="button" className="primary-action" disabled={adminBusy} onClick={() => void handleSaveOccupancyConfig()} data-action="save-station-config">
                {adminBusy ? <LoaderCircle size={14} className="spin" /> : <Check size={14} />}保存工位配置与阈值版本（共用上方高级设置参数）
              </button>
            </div>
            <small className="muted">保存阈值会生成新的 TV-xxxx 版本并保留旧版本；空置基准更新必须明确确认并保留旧版本，历史运行仍可追溯当时使用的基准与阈值。</small>
          </div>

          <div className="change-admin-section">
            <div className="change-section-title"><span>空置基准版本</span><span>已确认 {occupancyConfig.baseline_versions?.length ?? 0} 个版本</span></div>
            <div className="change-row">
              <label className="change-field grow"><span>选择作为空置基准的采集</span>
                <select value={baselinePick} data-field="baseline-pick" onChange={(event) => setBaselinePick(event.target.value)}>
                  <option value="">请选择采集（需管理员确认后发布）</option>
                  {(occupancyConfig.captures ?? stationCaptures).map((item) => (
                    <option key={item.id} value={item.id}>{item.label} · {item.id}</option>
                  ))}
                </select>
              </label>
              <label className="change-field grow"><span>基准说明（可空）</span><input value={baselineNote} onChange={(event) => setBaselineNote(event.target.value)} /></label>
            </div>
            <label className="change-checkline">
              <input type="checkbox" checked={baselineConfirm} onChange={(event) => setBaselineConfirm(event.target.checked)} />
              我已确认该采集为检修区空置基准（发布后成为新的 BV-xxxx 版本，旧版本保留）
            </label>
            <div className="change-actions">
              <button type="button" className="tool-button" disabled={adminBusy || !baselinePick || !baselineConfirm} onClick={() => void handlePublishBaseline()} data-action="publish-baseline">
                <Check size={13} />确认并发布空置基准版本
              </button>
            </div>
            <div className="change-baseline-list">
              {(occupancyConfig.baseline_versions ?? []).length === 0 && <small className="muted">尚未发布空置基准版本。</small>}
              {(occupancyConfig.baseline_versions ?? []).map((version) => (
                <div key={version.version_id} className={`change-baseline-row ${version.version_id === activeBaselineVersion?.version_id ? 'active' : ''}`}>
                  <b>{version.version_id}</b>
                  <small>{version.label ?? version.capture_id} · 采集 {fmtTime(version.capture_acquired_at)} · 确认人 {version.confirmed_by ?? '—'} · {fmtTime(version.confirmed_at)}</small>
                  <small>确认空置：{version.confirmed_empty ? '是' : '否'} · 来源 {version.capture_source ?? '—'}{version.note ? ` · ${version.note}` : ''}</small>
                  {version.version_id === activeBaselineVersion?.version_id ? (
                    <span className="change-tag real">当前有效</span>
                  ) : (
                    <button type="button" className="tool-button" disabled={adminBusy} onClick={() => void handleActivateBaseline(version.version_id)}>设为当前基准</button>
                  )}
                </div>
              ))}
            </div>
          </div>

          <div className="change-admin-section">
            <div className="change-section-title"><span>阈值历史版本</span><span>当前 {activeThresholds?.version_id ?? '—'}</span></div>
            {(occupancyConfig.threshold_history ?? []).length === 0 && <small className="muted">暂无阈值历史（尚未保存过工位阈值）。</small>}
            {(occupancyConfig.threshold_history ?? []).map((item) => (
              <small key={`tv-${item.version_id ?? item.version}`} className="change-threshold-row">
                <b>{item.version_id ?? `TV-${item.version ?? 0}`}</b> · 体素 {item.voxel_mm} mm / 容差 {item.tolerance_mm} mm / 最小 {item.min_voxels} 体素 / 配准 {item.registration_mode} · P90 阈值 {item.max_registration_p90_m} m {item.note ? `· ${item.note}` : ''}
              </small>
            ))}
          </div>
        </details>
      )}

      <small className="muted change-demo-entry-note">独立演示入口（顶部导航“独立演示”）：IRIS 单期场景、VGGT 重建对照、双视角与齿轮台架；上述合成轮次仅用于软件联调，不代表现场检出率/误报/精度。</small>
    </section>
  );
}
