import { forwardRef, useCallback, useEffect, useImperativeHandle, useMemo, useRef, useState } from 'react';
import * as THREE from 'three';
import { PLYLoader } from 'three/addons/loaders/PLYLoader.js';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import {
  Activity,
  AlertTriangle,
  Check,
  CircleHelp,
  Eye,
  EyeOff,
  LoaderCircle,
  MapPin,
  Pause,
  Play,
  RefreshCw,
  ShieldCheck,
} from 'lucide-react';

const API = '';

type Vec3 = [number, number, number];

type MotionSource = {
  provider?: string;
  title?: string;
  author?: string;
  license?: string;
  license_url?: string;
  page_url?: string;
  url?: string;
  notes?: string;
  attribution?: string;
  is_real_footage?: boolean;
  synthetic?: boolean;
  sha256?: string;
};

type MotionCaseSummary = {
  rpm_median?: number | null;
  direction?: string | null;
  total_rotation_deg?: number | null;
  event_count?: number | null;
  max_objects_per_sample?: number | null;
  frames_with_motion?: number | null;
  peak_motion_px?: number | null;
  zone_name?: string | null;
};

type MotionCaseEntry = {
  id: string;
  kind: 'gear_rotation' | 'object_movement';
  title: string;
  subtitle: string;
  source?: MotionSource;
  video_url?: string;
  cloud_url?: string;
  cloud_points?: number;
  duration_s?: number;
  width?: number;
  height?: number;
  fps?: number;
  scale_status?: string;
  reconstruction_engine?: string;
  has_3d?: boolean;
  evidence?: string[];
  summary?: MotionCaseSummary;
  case_url?: string;
};

type GearSample = {
  t: number;
  rpm: number;
  rpm_smooth?: number;
  angle_deg: number;
  quality: number;
  motion_px: number;
  direction?: string;
};

type ObjectItem = {
  track_id: number;
  bbox_px: number[];
  centroid_px: number[];
  area_px: number;
  in_zone: boolean;
  centroid_3d: Vec3 | null;
  points_3d?: Vec3[];
};

type ObjectSample = {
  t: number;
  motion_px: number;
  camera_motion_px?: number;
  objects: ObjectItem[];
};

type CloudKeyframe = {
  index: number;
  t_s: number;
  frame_index?: number;
  url: string;
  points?: number;
  image_url?: string;
};

type Gear3D = {
  available?: boolean;
  keyframe_t_s?: number;
  center?: Vec3;
  normal?: Vec3;
  u_axis?: Vec3;
  v_axis?: Vec3;
  ring_radius?: number;
  plane_rms?: number;
  inlier_points?: number;
  sampled_points?: number;
  camera_position?: Vec3;
};

type Zone3D = {
  available?: boolean;
  min?: Vec3 | null;
  max?: Vec3 | null;
  rect_px?: number[];
  keyframe_t_s?: number;
};

type KeyframeMeta = {
  index: number;
  t_s: number;
  frame_index: number;
  image_url: string;
};

type MotionCaseFile = {
  id: string;
  kind: 'gear_rotation' | 'object_movement';
  title: string;
  subtitle: string;
  source?: MotionSource;
  video?: { path: string; url: string; duration_s?: number; width?: number; height?: number; fps?: number };
  evidence?: string[];
  defaults?: Record<string, unknown>;
  declarations?: string[];
  analysis?: {
    samples?: Array<GearSample | ObjectSample>;
    summary?: Record<string, unknown>;
    gear3d?: Gear3D;
    roi?: { center_px: number[]; radius_px: number; name?: string; note?: string };
    zone?: { name?: string; rect_px?: number[]; note?: string };
    events?: unknown[];
  };
  reconstruction?: {
    cloud_url?: string;
    cloud_keyframes?: CloudKeyframe[];
    default_cloud_keyframe?: number;
    input_signature?: string;
    cloud_points?: number;
    keyframes?: number;
    keyframes_meta?: KeyframeMeta[];
    scene_bounds?: { min: Vec3; max: Vec3; center: Vec3 };
    gear?: Gear3D | null;
    zone_3d?: Zone3D | null;
  };
};

type GearState = {
  t: number;
  rpm: number;
  quality: number;
  state: string;
  reason?: string;
};

type ObjectState = {
  t: number;
  motion_px?: number;
  object_count: number;
  total_objects: number;
  in_scope: boolean;
};

type MotionEvent = {
  type: string;
  track_id?: number;
  start_s: number;
  end_s: number;
  duration_s: number;
  peak_t: number;
  sample_count?: number;
  max_area_px?: number;
  rpm_min?: number;
  rpm_max?: number;
  rpm_median?: number;
  reason?: string;
  displacement_vggt_units?: number | null;
  zone_name?: string;
  path_3d?: Array<Vec3 | null>;
};

type MotionEvaluation = {
  kind: 'gear_rotation' | 'object_movement';
  params: Record<string, unknown>;
  states: Array<GearState | ObjectState>;
  events: MotionEvent[];
  summary: Record<string, unknown>;
  case_id?: string;
};

type MotionCaseDetail = {
  id: string;
  kind: 'gear_rotation' | 'object_movement';
  title: string;
  subtitle: string;
  source?: MotionSource;
  video?: { path: string; url: string; duration_s?: number; width?: number; height?: number; fps?: number };
  evidence: string[];
  defaults?: Record<string, unknown>;
  declarations: string[];
  declarations_note?: string;
  roi?: { center_px: number[]; radius_px: number; name?: string; note?: string };
  zone?: { name?: string; rect_px?: number[]; note?: string };
  analysis_summary?: Record<string, unknown>;
  reconstruction?: {
    engine?: string;
    model?: string;
    device?: string;
    inference_seconds?: number;
    keyframes?: number;
    cloud_points?: number;
    cloud_url?: string;
    cloud_keyframes?: CloudKeyframe[];
    default_cloud_keyframe?: number;
    input_signature?: string;
    scale_status?: string;
    coordinate_system?: string;
    cloud_frames?: number[];
    scene_bounds?: { min: Vec3; max: Vec3; center: Vec3 };
    gear?: Gear3D | null;
    zone_3d?: Zone3D | null;
    note?: string;
  };
  evaluation: MotionEvaluation;
  case_json_url: string;
};

function assetUrl(path: string): string {
  const clean = path.replace(/\\/g, '/').replace(/^\/+/, '');
  return `/${clean}`;
}

function fmt(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return '—';
  return Number(value).toFixed(digits);
}

function nearestByTime<T extends { t: number }>(samples: T[], t: number): { index: number; sample: T | null } {
  if (!samples.length) return { index: -1, sample: null };
  let lo = 0;
  let hi = samples.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (samples[mid].t < t) lo = mid + 1;
    else hi = mid;
  }
  const after = samples[lo];
  const before = samples[Math.max(0, lo - 1)];
  const chosen = Math.abs(before.t - t) <= Math.abs(after.t - t) ? before : after;
  return { index: samples.indexOf(chosen), sample: chosen };
}

function stateClass(state: string): string {
  if (state === '正常') return 'ok';
  if (state === '无法测量') return 'muted';
  if (state.includes('停止')) return 'stop';
  if (state === '反转') return 'reverse';
  if (state.includes('偏低') || state.includes('偏高')) return 'dev';
  return 'warn';
}

// ---------------------------------------------------------------------------
// 3D scene: reconstructed cloud + 3D motion annotations

type SceneData = {
  kind: 'gear_rotation' | 'object_movement';
  samples: Array<GearSample | ObjectSample>;
  gear: Gear3D | null;
  zone3d: Zone3D | null;
  events: MotionEvent[];
};

type MotionSceneHandle = {
  setTime: (t: number) => void;
  resetView: () => void;
};

type MotionSceneProps = {
  detail: MotionCaseDetail | null;
  caseData: MotionCaseFile | null;
  evaluation: MotionEvaluation | null;
  cloudUrl: string | null;
  showCloud: boolean;
  showAnnotations: boolean;
  resetKey: number;
  onCloudStatus?: (status: { state: 'loading' | 'ready' | 'error'; message?: string }) => void;
};

const ARC_SEGMENTS = 72;

const MotionScene = forwardRef<MotionSceneHandle, MotionSceneProps>(function MotionScene(
  { detail, caseData, evaluation, cloudUrl, showCloud, showAnnotations, resetKey, onCloudStatus },
  ref,
) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const rendererRef = useRef<THREE.WebGLRenderer | null>(null);
  const sceneRef = useRef<THREE.Scene | null>(null);
  const cameraRef = useRef<THREE.PerspectiveCamera | null>(null);
  const controlsRef = useRef<OrbitControls | null>(null);
  const rootRef = useRef<THREE.Group | null>(null);
  const cloudGroupRef = useRef<THREE.Group | null>(null);
  const annGroupRef = useRef<THREE.Group | null>(null);
  const pathGroupRef = useRef<THREE.Group | null>(null);
  const homeRef = useRef<{ pos: THREE.Vector3; target: THREE.Vector3 } | null>(null);
  const timeRef = useRef(0);
  const dataRef = useRef<SceneData>({ kind: 'gear_rotation', samples: [], gear: null, zone3d: null, events: [] });
  const showAnnRef = useRef(showAnnotations);
  const showCloudRef = useRef(showCloud);
  const gearRef = useRef<{
    center: THREE.Vector3;
    u: THREE.Vector3;
    v: THREE.Vector3;
    radius: number;
    marker: THREE.Mesh | null;
    arc: THREE.Line | null;
    arcBase: Float32Array | null;
    startAngle: number;
  } | null>(null);
  const objectSamplesRef = useRef<Array<{ t: number; group: THREE.Group }>>([]);
  const currentSampleRef = useRef(-1);
  const loadTokenRef = useRef(0);

  const updateTimeVisuals = useCallback((t: number) => {
    const data = dataRef.current;
    if (data.kind === 'gear_rotation') {
      const gear = gearRef.current;
      const samples = data.samples as GearSample[];
      if (!gear || !samples.length) return;
      const { index, sample } = nearestByTime(samples, t);
      if (!sample) return;
      // Linear interpolation of angle between neighboring samples for smooth playback.
      let angle = sample.angle_deg;
      const next = samples[index + 1];
      const prev = samples[index - 1];
      if (next && sample.t <= t && next.t > sample.t) {
        const ratio = Math.min(1, Math.max(0, (t - sample.t) / Math.max(next.t - sample.t, 1e-4)));
        angle = sample.angle_deg + (next.angle_deg - sample.angle_deg) * ratio;
      } else if (prev && sample.t >= t && sample.t > prev.t) {
        const ratio = Math.min(1, Math.max(0, (t - prev.t) / Math.max(sample.t - prev.t, 1e-4)));
        angle = prev.angle_deg + (sample.angle_deg - prev.angle_deg) * ratio;
      }
      const a = THREE.MathUtils.degToRad(angle);
      const pos = gear.center
        .clone()
        .addScaledVector(gear.u, Math.cos(a) * gear.radius)
        .addScaledVector(gear.v, Math.sin(a) * gear.radius);
      if (gear.marker) gear.marker.position.copy(pos);
      if (gear.arc && gear.arcBase) {
        const geom = gear.arc.geometry as THREE.BufferGeometry;
        const attr = geom.getAttribute('position') as THREE.BufferAttribute;
        const a0 = gear.startAngle;
        const span = a - a0;
        const steps = Math.max(2, Math.min(ARC_SEGMENTS, Math.ceil(Math.abs(span) / (Math.PI / 24)) + 1));
        for (let i = 0; i < ARC_SEGMENTS; i += 1) {
          const k = Math.min(1, i / (steps - 1));
          const ang = a0 + span * k;
          const p = gear.center
            .clone()
            .addScaledVector(gear.u, Math.cos(ang) * gear.radius * 0.96)
            .addScaledVector(gear.v, Math.sin(ang) * gear.radius * 0.96);
          attr.setXYZ(i, p.x, p.y, p.z);
        }
        attr.needsUpdate = true;
        geom.setDrawRange(0, steps);
      }
      return;
    }
    const samples = data.samples as ObjectSample[];
    const list = objectSamplesRef.current;
    if (!list.length || !samples.length) return;
    const { index } = nearestByTime(samples, t);
    if (index < 0 || index === currentSampleRef.current) return;
    currentSampleRef.current = index;
    for (let i = 0; i < list.length; i += 1) {
      list[i].group.visible = showAnnRef.current && i === index;
    }
  }, []);

  // Mount renderer + orbit controls
  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    const scene = new THREE.Scene();
    scene.background = new THREE.Color('#07121a');
    const camera = new THREE.PerspectiveCamera(48, host.clientWidth / Math.max(host.clientHeight, 1), 0.01, 200);
    camera.position.set(0.1, 0.05, 0.6);
    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(host.clientWidth || 800, host.clientHeight || 480);
    host.appendChild(renderer.domElement);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.08;
    controls.target.set(0, 0, 0);
    controls.update();
    const root = new THREE.Group();
    // VGGT world is OpenCV camera-0 frame (y down, z forward). Rotate 180° about X
    // so the scene sits at -Z and Three.js "up" matches the camera's up.
    root.rotation.x = Math.PI;
    scene.add(root);
    const cloudGroup = new THREE.Group();
    const annGroup = new THREE.Group();
    const pathGroup = new THREE.Group();
    root.add(cloudGroup);
    root.add(annGroup);
    root.add(pathGroup);
    scene.add(new THREE.AmbientLight('#ffffff', 1.5));
    sceneRef.current = scene;
    cameraRef.current = camera;
    controlsRef.current = controls;
    rootRef.current = root;
    cloudGroupRef.current = cloudGroup;
    annGroupRef.current = annGroup;
    pathGroupRef.current = pathGroup;
    rendererRef.current = renderer;

    const resize = () => {
      const w = host.clientWidth || 800;
      const h = host.clientHeight || 480;
      renderer.setSize(w, h);
      camera.aspect = w / Math.max(h, 1);
      camera.updateProjectionMatrix();
    };
    const observer = new ResizeObserver(resize);
    observer.observe(host);

    let raf = 0;
    const loop = () => {
      controls.update();
      updateTimeVisuals(timeRef.current);
      renderer.render(scene, camera);
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);

    return () => {
      cancelAnimationFrame(raf);
      observer.disconnect();
      controls.dispose();
      renderer.dispose();
      if (renderer.domElement.parentElement === host) host.removeChild(renderer.domElement);
      rendererRef.current = null;
      sceneRef.current = null;
      cameraRef.current = null;
      controlsRef.current = null;
    };
  }, [updateTimeVisuals]);

  // Expose imperative API
  useImperativeHandle(
    ref,
    () => ({
      setTime: (t: number) => {
        timeRef.current = t;
        updateTimeVisuals(t);
      },
      resetView: () => {
        const camera = cameraRef.current;
        const controls = controlsRef.current;
        const home = homeRef.current;
        if (!camera || !controls || !home) return;
        camera.position.copy(home.pos);
        controls.target.copy(home.target);
        controls.update();
      },
    }),
    [updateTimeVisuals],
  );

  useEffect(() => {
    showAnnRef.current = showAnnotations;
    if (annGroupRef.current) annGroupRef.current.visible = showAnnotations;
    if (pathGroupRef.current) pathGroupRef.current.visible = showAnnotations;
    updateTimeVisuals(timeRef.current);
  }, [showAnnotations, updateTimeVisuals]);

  useEffect(() => {
    showCloudRef.current = showCloud;
    if (cloudGroupRef.current) cloudGroupRef.current.visible = showCloud;
  }, [showCloud]);

  // Reset camera when requested
  useEffect(() => {
    if (resetKey <= 0) return;
    const camera = cameraRef.current;
    const controls = controlsRef.current;
    const home = homeRef.current;
    if (!camera || !controls || !home) return;
    camera.position.copy(home.pos);
    controls.target.copy(home.target);
    controls.update();
  }, [resetKey]);

  // Load reconstructed point cloud (switches with the selected VGGT keyframe)
  const fittedRef = useRef(false);
  useEffect(() => {
    const cloudGroup = cloudGroupRef.current;
    if (!cloudGroup || !cloudUrl) return;
    const token = loadTokenRef.current + 1;
    loadTokenRef.current = token;
    onCloudStatus?.({ state: 'loading' });
    const loader = new PLYLoader();
    loader.load(
      `${API}${cloudUrl}`,
      (geometry) => {
        if (loadTokenRef.current !== token) {
          geometry.dispose();
          return;
        }
        if (!geometry.getAttribute('color')) {
          const count = geometry.getAttribute('position').count;
          const colors = new Float32Array(count * 3);
          for (let i = 0; i < count; i += 1) {
            colors[i * 3] = 0.55;
            colors[i * 3 + 1] = 0.82;
            colors[i * 3 + 2] = 0.95;
          }
          geometry.setAttribute('color', new THREE.BufferAttribute(colors, 3));
        }
        const material = new THREE.PointsMaterial({
          size: 0.0032,
          vertexColors: true,
          sizeAttenuation: true,
          transparent: true,
          opacity: 0.95,
        });
        // Replace the previous cloud only when the new one is ready (no blank flicker).
        while (cloudGroup.children.length) {
          const child = cloudGroup.children.pop() as THREE.Points;
          child.geometry?.dispose();
          const oldMat = child.material as THREE.Material | THREE.Material[];
          if (Array.isArray(oldMat)) oldMat.forEach((m) => m.dispose());
          else oldMat?.dispose();
        }
        const points = new THREE.Points(geometry, material);
        points.visible = showCloudRef.current;
        cloudGroup.add(points);
        // Fit camera to reconstructed cloud bounds once per case; keyframe switches keep the view.
        if (!fittedRef.current) {
          fittedRef.current = true;
          const box = new THREE.Box3().setFromBufferAttribute(geometry.getAttribute('position') as THREE.BufferAttribute);
          const localCenter = box.getCenter(new THREE.Vector3());
          const sphere = box.getBoundingSphere(new THREE.Sphere());
          const radius = Math.max(sphere.radius, 0.12);
          // local (x, y, z) -> world (x, -y, -z) because root.rotation.x = PI
          const worldCenter = new THREE.Vector3(localCenter.x, -localCenter.y, -localCenter.z);
          const dir = new THREE.Vector3(0.18, 0.1, 1.0).normalize();
          const pos = worldCenter.clone().addScaledVector(dir, radius * 1.65);
          homeRef.current = { pos: pos.clone(), target: worldCenter.clone() };
          const camera = cameraRef.current;
          const controls = controlsRef.current;
          if (camera && controls) {
            camera.position.copy(pos);
            controls.target.copy(worldCenter);
            controls.update();
          }
        }
        onCloudStatus?.({ state: 'ready' });
      },
      undefined,
      (error) => {
        if (loadTokenRef.current !== token) return;
        onCloudStatus?.({
          state: 'error',
          message: error instanceof Error ? error.message : '点云加载失败（cloud.ply / cloud_kfNN.ply 不可用）',
        });
      },
    );
  }, [cloudUrl, onCloudStatus]);

  // Store latest data + rebuild static annotations
  useEffect(() => {
    const kind = (detail?.kind ?? caseData?.kind ?? 'gear_rotation') as 'gear_rotation' | 'object_movement';
    const compatible = Boolean(detail && caseData && caseData.id === detail.id && caseData.kind === detail.kind);
    const samples = (compatible ? caseData?.analysis?.samples ?? [] : []) as Array<GearSample | ObjectSample>;
    const gear = (caseData?.reconstruction?.gear ?? detail?.reconstruction?.gear ?? null) as Gear3D | null;
    const zone3d = (caseData?.reconstruction?.zone_3d ?? detail?.reconstruction?.zone_3d ?? null) as Zone3D | null;
    dataRef.current = { kind, samples, gear, zone3d, events: evaluation?.events ?? [] };
    const annGroup = annGroupRef.current;
    if (!annGroup) return;
    while (annGroup.children.length) {
      const child = annGroup.children.pop() as THREE.Object3D;
      const mesh = child as THREE.Mesh;
      if (mesh.geometry) mesh.geometry.dispose();
      const mat = (mesh as unknown as { material?: THREE.Material | THREE.Material[] }).material;
      if (Array.isArray(mat)) mat.forEach((m) => m.dispose());
      else mat?.dispose();
    }
    gearRef.current = null;
    objectSamplesRef.current = [];
    currentSampleRef.current = -1;

    if (kind === 'gear_rotation') {
      if (!gear?.available || !gear.center || !gear.normal || !gear.u_axis || !gear.v_axis) return;
      const center = new THREE.Vector3(...gear.center);
      const u = new THREE.Vector3(...gear.u_axis).normalize();
      const v = new THREE.Vector3(...gear.v_axis).normalize();
      const n = new THREE.Vector3(...gear.normal).normalize();
      const radius = gear.ring_radius || 0.12;
      const ringMat = new THREE.LineBasicMaterial({ color: 0x4ade80, transparent: true, opacity: 0.95 });
      const ringPts: THREE.Vector3[] = [];
      for (let i = 0; i <= 96; i += 1) {
        const a = (i / 96) * Math.PI * 2;
        ringPts.push(center.clone().addScaledVector(u, Math.cos(a) * radius).addScaledVector(v, Math.sin(a) * radius));
      }
      const ring = new THREE.Line(new THREE.BufferGeometry().setFromPoints(ringPts), ringMat);
      annGroup.add(ring);
      // Plane cross axes
      const axisMat = new THREE.LineBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.55 });
      const uLine = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints([
          center.clone().addScaledVector(u, -radius * 1.08),
          center.clone().addScaledVector(u, radius * 1.08),
        ]),
        axisMat,
      );
      const vLine = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints([
          center.clone().addScaledVector(v, -radius * 1.08),
          center.clone().addScaledVector(v, radius * 1.08),
        ]),
        axisMat,
      );
      const nLine = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints([
          center.clone(),
          center.clone().addScaledVector(n, radius * 0.55),
        ]),
        new THREE.LineBasicMaterial({ color: 0xf97316, transparent: true, opacity: 0.85 }),
      );
      annGroup.add(uLine);
      annGroup.add(vLine);
      annGroup.add(nLine);
      // Fitted plane outline square
      const sq: THREE.Vector3[] = [
        center.clone().addScaledVector(u, -radius).addScaledVector(v, -radius),
        center.clone().addScaledVector(u, radius).addScaledVector(v, -radius),
        center.clone().addScaledVector(u, radius).addScaledVector(v, radius),
        center.clone().addScaledVector(u, -radius).addScaledVector(v, radius),
      ];
      sq.push(sq[0].clone());
      annGroup.add(
        new THREE.Line(
          new THREE.BufferGeometry().setFromPoints(sq),
          new THREE.LineBasicMaterial({ color: 0x4ade80, transparent: true, opacity: 0.28 }),
        ),
      );
      const centerDot = new THREE.Mesh(
        new THREE.SphereGeometry(radius * 0.035, 12, 12),
        new THREE.MeshBasicMaterial({ color: 0x4ade80 }),
      );
      centerDot.position.copy(center);
      annGroup.add(centerDot);
      const marker = new THREE.Mesh(
        new THREE.SphereGeometry(radius * 0.075, 16, 16),
        new THREE.MeshBasicMaterial({ color: 0xfb923c }),
      );
      marker.position.copy(center.clone().addScaledVector(u, radius));
      annGroup.add(marker);
      // Dynamic swept-angle arc
      const arcBase = new Float32Array(ARC_SEGMENTS * 3);
      const arcGeom = new THREE.BufferGeometry();
      arcGeom.setAttribute('position', new THREE.BufferAttribute(arcBase, 3));
      const arcMaterial = new THREE.LineBasicMaterial({ color: 0xfb923c });
      const arc = new THREE.Line(arcGeom, arcMaterial);
      arc.frustumCulled = false;
      annGroup.add(arc);
      const gearSamples = samples as GearSample[];
      gearRef.current = {
        center,
        u,
        v,
        radius,
        marker,
        arc,
        arcBase,
        startAngle: THREE.MathUtils.degToRad(gearSamples[0]?.angle_deg ?? 0),
      };
      updateTimeVisuals(timeRef.current);
      return;
    }

    // Object movement: zone 3D box + per-sample 3D target markers
    if (zone3d?.available && zone3d.min && zone3d.max) {
      const min = new THREE.Vector3(...zone3d.min);
      const max = new THREE.Vector3(...zone3d.max);
      const size = max.clone().sub(min);
      const boxGeom = new THREE.BoxGeometry(Math.max(size.x, 0.02), Math.max(size.y, 0.02), Math.max(size.z, 0.02));
      const box = new THREE.LineSegments(
        new THREE.EdgesGeometry(boxGeom),
        new THREE.LineBasicMaterial({ color: 0x4ade80, transparent: true, opacity: 0.7 }),
      );
      box.position.copy(min.clone().add(max).multiplyScalar(0.5));
      annGroup.add(box);
      boxGeom.dispose();
    }
    const objectSamples = samples as ObjectSample[];
    objectSamples.forEach((sample, idx) => {
      const group = new THREE.Group();
      group.visible = false;
      const objects = (sample.objects || []).slice(0, 6);
      objects.forEach((obj) => {
        const color = obj.in_zone ? 0xff5a4d : 0xfbbf24;
        const points = (obj.points_3d || []).filter((p) => Array.isArray(p) && p.length === 3);
        if (points.length) {
          const flat = new Float32Array(points.length * 3);
          points.forEach((p, i) => {
            flat[i * 3] = p[0];
            flat[i * 3 + 1] = p[1];
            flat[i * 3 + 2] = p[2];
          });
          const geom = new THREE.BufferGeometry();
          geom.setAttribute('position', new THREE.BufferAttribute(flat, 3));
          const mat = new THREE.PointsMaterial({
            color,
            size: 0.0085,
            sizeAttenuation: true,
            transparent: true,
            opacity: 0.95,
          });
          group.add(new THREE.Points(geom, mat));
        }
        if (obj.centroid_3d && obj.centroid_3d.length === 3) {
          const sphere = new THREE.Mesh(
            new THREE.SphereGeometry(0.011, 14, 14),
            new THREE.MeshBasicMaterial({ color }),
          );
          sphere.position.set(obj.centroid_3d[0], obj.centroid_3d[1], obj.centroid_3d[2]);
          group.add(sphere);
          // small ring marker to emphasize the tracked centroid
          const torus = new THREE.Mesh(
            new THREE.TorusGeometry(0.02, 0.0025, 6, 24),
            new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.85 }),
          );
          torus.position.copy(sphere.position);
          torus.rotation.x = Math.PI / 2;
          group.add(torus);
        }
      });
      group.visible = idx === currentSampleRef.current && showAnnRef.current;
      annGroup.add(group);
      objectSamplesRef.current.push({ t: sample.t, group });
    });
    updateTimeVisuals(timeRef.current);
  }, [detail, caseData, evaluation?.params, updateTimeVisuals]);

  // Event 3D trajectories (object movement)
  useEffect(() => {
    const pathGroup = pathGroupRef.current;
    if (!pathGroup) return;
    while (pathGroup.children.length) {
      const child = pathGroup.children.pop() as THREE.Line;
      child.geometry?.dispose();
      (child.material as THREE.Material)?.dispose();
    }
    if (!evaluation || evaluation.kind !== 'object_movement') return;
    const events = evaluation.events || [];
    events.forEach((ev) => {
      const pts = (ev.path_3d || []).filter((p): p is Vec3 => Array.isArray(p) && p.length === 3);
      if (pts.length < 2) return;
      const vecs = pts.map((p) => new THREE.Vector3(...p));
      const line = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(vecs),
        new THREE.LineBasicMaterial({ color: 0xe879f9, transparent: true, opacity: 0.9 }),
      );
      pathGroup.add(line);
    });
  }, [evaluation]);

  return <div className="motion-canvas" ref={hostRef} />;
});

// ---------------------------------------------------------------------------
// Workspace

export function MotionWorkspace({ onToast }: { onToast: (message: string) => void }) {
  const [cases, setCases] = useState<MotionCaseEntry[]>([]);
  const [casesNote, setCasesNote] = useState<string>('');
  const [listError, setListError] = useState<string>('');
  const [selectedId, setSelectedId] = useState<string>('');
  const [detail, setDetail] = useState<MotionCaseDetail | null>(null);
  const [caseData, setCaseData] = useState<MotionCaseFile | null>(null);
  const [detailError, setDetailError] = useState<string>('');
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [evaluation, setEvaluation] = useState<MotionEvaluation | null>(null);
  const [params, setParams] = useState<Record<string, unknown>>({});
  const [evalBusy, setEvalBusy] = useState(false);
  const [evalError, setEvalError] = useState('');
  const [displayTime, setDisplayTime] = useState(0);
  const [videoDuration, setVideoDuration] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [showCloud, setShowCloud] = useState(true);
  const [cloudMode, setCloudMode] = useState<'auto' | number>('auto');
  const [showAnnotations, setShowAnnotations] = useState(true);
  const [resetKey, setResetKey] = useState(0);
  const [cloudStatus, setCloudStatus] = useState<{ state: 'loading' | 'ready' | 'error'; message?: string }>({ state: 'loading' });
  const [zoomedEvidence, setZoomedEvidence] = useState<string>('');
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const sceneRef = useRef<MotionSceneHandle | null>(null);
  const evalTimerRef = useRef<number | null>(null);

  const loadCases = useCallback(async () => {
    setListError('');
    try {
      const res = await fetch(`${API}/api/motion/cases`);
      if (!res.ok) throw new Error(`接口返回 ${res.status}`);
      const data = await res.json();
      const list: MotionCaseEntry[] = Array.isArray(data.cases) ? data.cases : [];
      setCases(list);
      setCasesNote(data.note || '');
      if (list.length && !selectedId) {
        setSelectedId(list[0].id);
      }
    } catch (error) {
      setListError(error instanceof Error ? error.message : '运动演示用例列表加载失败');
    }
  }, [selectedId]);

  useEffect(() => {
    void loadCases();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!selectedId) return;
    let cancelled = false;
    setLoadingDetail(true);
    setDetailError('');
    setEvalError('');
    setParams({});
    setZoomedEvidence('');
    setDisplayTime(0);
    setPlaying(false);
    setCloudMode('auto');
    setCloudStatus({ state: 'loading' });
    setDetail(null);
    setCaseData(null);
    setEvaluation(null);
    (async () => {
      try {
        const res = await fetch(`${API}/api/motion/cases/${encodeURIComponent(selectedId)}`);
        if (!res.ok) throw new Error(`用例接口返回 ${res.status}`);
        const payload: MotionCaseDetail = await res.json();
        if (cancelled) return;
        setDetail(payload);
        setEvaluation(payload.evaluation);
        const fileRes = await fetch(`${API}${payload.case_json_url}`);
        if (!fileRes.ok) throw new Error(`case.json 读取失败 ${fileRes.status}`);
        const file: MotionCaseFile = await fileRes.json();
        if (cancelled) return;
        setCaseData(file);
      } catch (error) {
        if (!cancelled) setDetailError(error instanceof Error ? error.message : '运动演示用例加载失败');
      } finally {
        if (!cancelled) setLoadingDetail(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [selectedId]);

  // Playback clock: imperative 3D time updates every frame, UI state throttled.
  useEffect(() => {
    let raf = 0;
    let lastUi = 0;
    const tick = () => {
      const video = videoRef.current;
      if (video) {
        const t = video.currentTime || 0;
        sceneRef.current?.setTime(t);
        const now = performance.now();
        if (now - lastUi > 90) {
          lastUi = now;
          setDisplayTime(t);
        }
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, []);

  // Debounced rule re-evaluation whenever parameters change.
  useEffect(() => {
    if (!selectedId || !detail) return;
    if (!Object.keys(params).length) return;
    if (evalTimerRef.current) window.clearTimeout(evalTimerRef.current);
    evalTimerRef.current = window.setTimeout(async () => {
      setEvalBusy(true);
      setEvalError('');
      try {
        const res = await fetch(`${API}/api/motion/cases/${encodeURIComponent(selectedId)}/evaluate`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ params }),
        });
        if (!res.ok) throw new Error(`判定接口返回 ${res.status}`);
        const result: MotionEvaluation = await res.json();
        setEvaluation(result);
      } catch (error) {
        setEvalError(error instanceof Error ? error.message : '规则判定失败');
      } finally {
        setEvalBusy(false);
      }
    }, 180);
    return () => {
      if (evalTimerRef.current) window.clearTimeout(evalTimerRef.current);
    };
  }, [params, selectedId, detail]);

  const effectiveParams = useMemo(() => {
    if (evaluation?.params) return evaluation.params;
    return detail?.defaults ?? {};
  }, [evaluation, detail]);

  const effective = useMemo(() => {
    const source = detail?.defaults ?? {};
    return { ...source, ...effectiveParams };
  }, [detail, effectiveParams]);

  const fileReady = Boolean(detail && caseData && caseData.id === detail.id && caseData.kind === detail.kind);
  const gearSamples = useMemo(
    () => ((detail?.kind === 'gear_rotation' && fileReady ? caseData?.analysis?.samples : []) ?? []) as GearSample[],
    [detail, caseData, fileReady],
  );
  const objectSamples = useMemo(
    () => ((detail?.kind === 'object_movement' && fileReady ? caseData?.analysis?.samples : []) ?? []) as ObjectSample[],
    [detail, caseData, fileReady],
  );
  const currentGearSample = useMemo(() => nearestByTime(gearSamples, displayTime).sample, [gearSamples, displayTime]);
  const currentObjectSample = useMemo(() => nearestByTime(objectSamples, displayTime).sample, [objectSamples, displayTime]);
  const currentGearState = useMemo(() => {
    if (evaluation?.kind !== 'gear_rotation') return null;
    return nearestByTime((evaluation.states as GearState[]) || [], displayTime).sample;
  }, [evaluation, displayTime]);

  const duration = useMemo(() => {
    if (videoDuration > 0) return videoDuration;
    return Number(detail?.video?.duration_s ?? 0) || 0;
  }, [videoDuration, detail]);

  const cloudKeyframes = useMemo<CloudKeyframe[]>(() => detail?.reconstruction?.cloud_keyframes ?? [], [detail]);
  const activeCloudKf = useMemo<CloudKeyframe | null>(() => {
    if (!cloudKeyframes.length) return null;
    if (cloudMode === 'auto') {
      let best = cloudKeyframes[0];
      let bestDist = Math.abs(best.t_s - displayTime);
      for (const kf of cloudKeyframes) {
        const d = Math.abs(kf.t_s - displayTime);
        if (d < bestDist) {
          best = kf;
          bestDist = d;
        }
      }
      return best;
    }
    return cloudKeyframes.find((kf) => kf.index === cloudMode) ?? cloudKeyframes[0];
  }, [cloudKeyframes, cloudMode, displayTime]);
  const activeCloudUrl = activeCloudKf?.url ?? detail?.reconstruction?.cloud_url ?? null;

  const togglePlay = useCallback(() => {
    const video = videoRef.current;
    if (!video) return;
    if (video.paused) {
      void video.play().then(() => setPlaying(true)).catch(() => setPlaying(false));
    } else {
      video.pause();
      setPlaying(false);
    }
  }, []);

  const seekTo = useCallback((t: number) => {
    const video = videoRef.current;
    if (!video) return;
    const clamped = Math.min(Math.max(t, 0), Math.max(duration - 0.02, 0));
    video.currentTime = clamped;
    setDisplayTime(clamped);
    sceneRef.current?.setTime(clamped);
  }, [duration]);

  const updateParam = useCallback((key: string, value: unknown) => {
    setParams((prev) => ({ ...prev, [key]: value }));
  }, []);

  const resetParams = useCallback(() => {
    setParams({});
    if (detail?.evaluation) setEvaluation(detail.evaluation);
    setEvalError('');
  }, [detail]);

  const param = useCallback((key: string, fallback: number) => {
    const value = effective[key];
    return typeof value === 'number' && Number.isFinite(value) ? value : fallback;
  }, [effective]);

  const states = evaluation?.states ?? [];
  const events = evaluation?.events ?? [];
  const summary = (evaluation?.summary ?? {}) as Record<string, unknown>;
  const overallStatus = String(summary.overall_status ?? '—');
  const overallDetail = String(summary.overall_detail ?? '');

  const gearRuns = useMemo(() => {
    if (evaluation?.kind !== 'gear_rotation' || !duration) return [];
    const runs: Array<{ state: string; start: number; end: number }> = [];
    let cur: { state: string; start: number; end: number } | null = null;
    (states as GearState[]).forEach((st) => {
      if (st.state === '正常') {
        if (cur) {
          runs.push(cur);
          cur = null;
        }
        return;
      }
      if (!cur || cur.state !== st.state) {
        if (cur) runs.push(cur);
        cur = { state: st.state, start: st.t, end: st.t };
      }
      cur.end = st.t;
    });
    if (cur) runs.push(cur);
    return runs;
  }, [evaluation, states, duration]);

  const eventSpans = useMemo(() => {
    if (evaluation?.kind !== 'object_movement' || !duration) return [];
    return events.map((ev) => ({
      type: ev.type,
      start: Math.max(0, ev.start_s),
      end: Math.min(duration, ev.end_s),
      peak: ev.peak_t,
    }));
  }, [evaluation, events, duration]);

  const evidence = detail?.evidence ?? [];
  const kindLabel = detail?.kind === 'gear_rotation' ? '齿轮转动' : '物体移动';

  return (
    <div className="motion-shell">
      <header className="motion-topbar">
        <div>
          <div className="eyebrow">REAL FOOTAGE · VGGT-1B · 3D MOTION ANNOTATION</div>
          <h1>真实视频三维重建 · 运动异常标注演示 <span className="scene-tag">MOTION DEMO</span></h1>
          <p className="motion-sub">
            真实公开拍摄素材 → 官方 VGGT-1B 关键帧重建 → 3D 点云/平面/区域标注 → 光流实测转速与移动目标判定。
          </p>
        </div>
        <div className="motion-top-badges">
          <span className="motion-badge real"><span />真实拍摄素材（非程序化合成）</span>
          <span className="motion-badge">VGGT-1B · 相对尺度</span>
          <span className="motion-badge">测量时间轴 = 视频时间轴</span>
          <button className="tool-button" onClick={() => void loadCases()} title="重新加载用例列表">
            <RefreshCw size={14} />刷新用例
          </button>
        </div>
      </header>

      <div className="motion-body">
        <aside className="motion-side">
          <section className="panel motion-panel">
            <div className="panel-head">
              <div><div className="eyebrow">REAL MOTION CASES</div><h2>真实运动用例</h2></div>
              <span className="quick-tag">{cases.length} 例</span>
            </div>
            {listError && (
              <div className="motion-alert"><AlertTriangle size={14} /><span>{listError}</span></div>
            )}
            {!listError && !cases.length && (
              <div className="motion-empty">
                <LoaderCircle size={16} className="spin" />
                <span>正在加载真实运动演示用例…</span>
                {casesNote && <small>{casesNote}</small>}
              </div>
            )}
            <div className="motion-case-list">
              {cases.map((entry) => {
                const active = entry.id === selectedId;
                const isGear = entry.kind === 'gear_rotation';
                return (
                  <button
                    key={entry.id}
                    className={`motion-case ${active ? 'active' : ''}`}
                    onClick={() => setSelectedId(entry.id)}
                  >
                    <span className={`motion-case-kind ${isGear ? 'gear' : 'object'}`}>{isGear ? '齿轮转动' : '物体移动'}</span>
                    <b>{entry.title}</b>
                    <small>{entry.subtitle}</small>
                    <span className="motion-case-metrics">
                      {isGear
                        ? `实测 ${fmt(entry.summary?.rpm_median, 2)} rpm · ${entry.summary?.direction ?? '—'}`
                        : `移动目标事件 ${entry.summary?.event_count ?? 0} 段 · 峰值残差 ${fmt(entry.summary?.peak_motion_px, 1)} px`}
                    </span>
                  </button>
                );
              })}
            </div>
          </section>

          {detail && (
            <>
              <section className="panel motion-panel">
                <div className="section-label"><span>真实素材来源与许可</span><span className="meta-status"><span className="live-dot" />真实视频</span></div>
                <div className="motion-kv">
                  <div><small>素材标题</small><b>{detail.source?.title ?? '—'}</b></div>
                  <div><small>提供方 / 作者</small><b>{detail.source?.provider ?? '—'} · {detail.source?.author ?? '—'}</b></div>
                  <div><small>许可</small><b>{detail.source?.license ?? '—'}</b></div>
                  <div><small>数据属性</small><b>{detail.source?.is_real_footage && !detail.source?.synthetic ? '真实拍摄素材（非合成）' : '见来源说明'}</b></div>
                  <div><small>分辨率 / 帧率</small><b>{detail.video?.width ?? '—'}×{detail.video?.height ?? '—'} · {fmt(detail.video?.fps, 2)} fps</b></div>
                  <div><small>片段时长</small><b>{fmt(detail.video?.duration_s, 2)} s</b></div>
                </div>
                <div className="motion-links">
                  {detail.source?.page_url && (
                    <a href={detail.source.page_url} target="_blank" rel="noreferrer">素材原始页面 ↗</a>
                  )}
                  {detail.source?.license_url && (
                    <a href={detail.source.license_url} target="_blank" rel="noreferrer">许可条款 ↗</a>
                  )}
                </div>
                {detail.source?.attribution && <p className="motion-attribution">{detail.source.attribution}</p>}
                {detail.source?.notes && <p className="motion-note">{detail.source.notes}</p>}
              </section>

              <section className="panel motion-panel">
                <div className="section-label"><span>三维重建（VGGT-1B）</span><span className="quick-tag">相对尺度</span></div>
                <div className="motion-kv">
                  <div><small>重建引擎</small><b>{detail.reconstruction?.engine ?? 'VGGT-1B'}</b></div>
                  <div><small>模型 / 权重</small><b>{detail.reconstruction?.model ?? 'facebook/VGGT-1B'}</b></div>
                  <div><small>推理设备 / 耗时</small><b>{detail.reconstruction?.device ?? '—'} · {fmt(detail.reconstruction?.inference_seconds, 1)} s</b></div>
                  <div><small>关键帧 / 点云</small><b>{detail.reconstruction?.keyframes ?? '—'} 帧 · {(detail.reconstruction?.cloud_points ?? 0).toLocaleString()} pts</b></div>
                  <div><small>尺度状态</small><b>{detail.reconstruction?.scale_status ?? '相对尺度（未标定）'}</b></div>
                  <div><small>坐标系</small><b>{detail.reconstruction?.coordinate_system ?? 'VGGT 场景坐标（相对尺度）'}</b></div>
                  <div><small>点云来源帧</small><b>{detail.reconstruction?.cloud_frames?.join(', ') ?? '0'}</b></div>
                  <div><small>每关键帧点云</small><b>{cloudKeyframes.length ? `${cloudKeyframes.length} 份（${cloudKeyframes.map((kf) => `KF${kf.index + 1}@${fmt(kf.t_s, 2)}s`).join(' / ')}）` : '—'}</b></div>
                  <div><small>当前显示点云</small><b>{activeCloudKf ? `KF${activeCloudKf.index + 1} · ${(activeCloudKf.points ?? 0).toLocaleString()} pts${cloudMode === 'auto' ? '（随视频关键帧）' : '（手动）'}` : '—'}</b></div>
                  <div><small>输入签名</small><b>{detail.reconstruction?.input_signature ? `${detail.reconstruction.input_signature.slice(0, 12)}…（输入变化自动重跑 VGGT）` : '—'}</b></div>
                  {detail.kind === 'gear_rotation' && detail.reconstruction?.gear?.available && (
                    <>
                      <div><small>齿轮平面拟合 RMS</small><b>{fmt(detail.reconstruction.gear.plane_rms, 4)}（相对尺度）</b></div>
                      <div><small>拟合内点 / 采样</small><b>{detail.reconstruction.gear.inlier_points ?? '—'} / {detail.reconstruction.gear.sampled_points ?? '—'}</b></div>
                      <div><small>3D 圆环半径</small><b>{fmt(detail.reconstruction.gear.ring_radius, 4)}（相对单位）</b></div>
                    </>
                  )}
                  {detail.kind === 'object_movement' && detail.reconstruction?.zone_3d?.available && (
                    <div><small>监测区 3D 包围盒</small><b>已由 VGGT 深度反投影生成（相对尺度）</b></div>
                  )}
                </div>
                {detail.reconstruction?.note && <p className="motion-note">{detail.reconstruction.note}</p>}
              </section>

              <section className="panel motion-panel">
                <div className="section-label"><span>声明与边界</span><span className="quick-tag">如实标注</span></div>
                <ul className="motion-decl">
                  {(detail.declarations || []).map((line) => (
                    <li key={line}>{line}</li>
                  ))}
                </ul>
              </section>
            </>
          )}
        </aside>

        <section className="motion-main">
          <div className="motion-stage">
            {detail && (
              <MotionScene
                ref={sceneRef}
                detail={detail}
                caseData={caseData}
                evaluation={evaluation}
                cloudUrl={activeCloudUrl}
                showCloud={showCloud}
                showAnnotations={showAnnotations}
                resetKey={resetKey}
                onCloudStatus={setCloudStatus}
              />
            )}
            {(!detail || loadingDetail) && (
              <div className="motion-canvas-overlay center">
                {detailError ? (
                  <div className="motion-alert"><AlertTriangle size={15} /><span>{detailError}</span></div>
                ) : (
                  <div className="motion-loading"><LoaderCircle size={18} className="spin" /><span>正在加载真实运动用例与三维重建…</span></div>
                )}
              </div>
            )}
            {detail && (
              <>
                <div className="scene-overlay scene-top-left">
                  <span className="view-pill"><Eye size={13} /> {kindLabel} · 3D 重建与运动标注</span>
                  <span className="coord-pill">{detail.reconstruction?.scale_status ?? '相对尺度'}</span>
                </div>
                <div className="scene-overlay scene-top-right">
                  <div className="motion-toggle-row">
                    <button className={`layer-button ${showCloud ? 'active' : ''}`} onClick={() => setShowCloud((v) => !v)}>
                      {showCloud ? <Eye size={13} /> : <EyeOff size={13} />} VGGT 点云
                    </button>
                    <button className={`layer-button ${showAnnotations ? 'active' : ''}`} onClick={() => setShowAnnotations((v) => !v)}>
                      {showAnnotations ? <Eye size={13} /> : <EyeOff size={13} />} 3D 标注
                    </button>
                    <button className="layer-button" onClick={() => setResetKey((v) => v + 1)}>
                      <RefreshCw size={13} /> 重置视角
                    </button>
                  </div>
                  {cloudKeyframes.length > 1 && (
                    <div className="motion-toggle-row motion-cloud-row">
                      <span className="motion-cloud-label">点云来源（VGGT 关键帧）</span>
                      <button
                        className={`layer-button ${cloudMode === 'auto' ? 'active' : ''}`}
                        data-cloud-mode="auto"
                        onClick={() => setCloudMode('auto')}
                      >
                        随视频
                      </button>
                      {cloudKeyframes.map((kf) => (
                        <button
                          key={kf.index}
                          className={`layer-button ${cloudMode === kf.index ? 'active' : ''}`}
                          data-cloud-kf={kf.index}
                          onClick={() => setCloudMode(kf.index)}
                        >
                          KF{kf.index + 1}
                        </button>
                      ))}
                    </div>
                  )}
                  {cloudStatus.state === 'loading' && <div className="layer-caption"><b>点云加载中…</b></div>}
                  {cloudStatus.state === 'error' && (
                    <div className="layer-caption error"><b>点云加载失败</b><span>{cloudStatus.message}</span></div>
                  )}
                </div>
                <div className="scene-overlay motion-live">
                  {detail.kind === 'gear_rotation' && (
                    <>
                      <span className="motion-live-chip">
                        t = {fmt(displayTime, 2)} s
                      </span>
                      <span className="motion-live-chip">
                        实测 {fmt(currentGearSample?.rpm_smooth ?? currentGearSample?.rpm, 3)} rpm
                      </span>
                      <span className="motion-live-chip">
                        累计角 {fmt(currentGearSample?.angle_deg, 1)}°
                      </span>
                      {currentGearState && (
                        <span className={`motion-state-chip ${stateClass(currentGearState.state)}`}>{currentGearState.state}</span>
                      )}
                    </>
                  )}
                  {detail.kind === 'object_movement' && (
                    <>
                      <span className="motion-live-chip">t = {fmt(displayTime, 2)} s</span>
                      <span className="motion-live-chip">
                        残差运动 {fmt(currentObjectSample?.motion_px, 2)} px
                      </span>
                      <span className="motion-live-chip">
                        相机位移补偿 {fmt(currentObjectSample?.camera_motion_px, 2)} px
                      </span>
                      <span className="motion-live-chip">
                        区内移动目标 {currentObjectSample ? (currentObjectSample.objects || []).filter((o) => o.in_zone).length : 0} / {currentObjectSample?.objects?.length ?? 0}
                      </span>
                    </>
                  )}
                  <span
                    className="motion-live-chip motion-cloud-chip"
                    data-cloud-kf={activeCloudKf?.index ?? ''}
                    data-cloud-mode={cloudMode === 'auto' ? 'auto' : 'manual'}
                  >
                    点云 KF{(activeCloudKf?.index ?? 0) + 1}（t={fmt(activeCloudKf?.t_s, 2)} s · {(activeCloudKf?.points ?? detail.reconstruction?.cloud_points ?? 0).toLocaleString()} pts）{cloudMode === 'auto' ? ' · 随视频关键帧' : ' · 手动选择'}
                  </span>
                </div>
                <div className="scene-overlay motion-legend">
                  {detail.kind === 'gear_rotation' ? (
                    <>
                      <span><i className="legend-dot" style={{ background: '#4ade80' }} />3D 拟合齿轮平面 / 圆环（VGGT）</span>
                      <span><i className="legend-dot" style={{ background: '#fb923c' }} />旋转相位标记与扫过角度</span>
                      <span><i className="legend-dot" style={{ background: '#38bdf8' }} />平面内 u / v 轴</span>
                    </>
                  ) : (
                    <>
                      <span><i className="legend-dot" style={{ background: '#4ade80' }} />监测区 3D 包围盒（VGGT 反投影）</span>
                      <span><i className="legend-dot" style={{ background: '#ff5a4d' }} />区内移动目标 3D 质心/点簇</span>
                      <span><i className="legend-dot" style={{ background: '#fbbf24' }} />区外移动目标</span>
                      <span><i className="legend-dot" style={{ background: '#e879f9' }} />事件 3D 轨迹</span>
                    </>
                  )}
                </div>
              </>
            )}
          </div>

          <div className="motion-video-row panel">
            <div className="motion-video-box">
              {detail && (
                <video
                  ref={videoRef}
                  src={`${API}${detail.video?.url ?? ''}`}
                  muted
                  playsInline
                  preload="metadata"
                  onLoadedMetadata={(event) => {
                    const video = event.currentTarget;
                    setVideoDuration(Number.isFinite(video.duration) ? video.duration : Number(detail.video?.duration_s ?? 0));
                  }}
                  onPlay={() => setPlaying(true)}
                  onPause={() => setPlaying(false)}
                  onEnded={() => setPlaying(false)}
                  onClick={togglePlay}
                />
              )}
              {detail && (
                <div className="motion-video-tag">
                  真实视频原片 · {detail.source?.provider ?? '公开素材'}
                </div>
              )}
            </div>
            <div className="motion-player">
              <div className="motion-player-head">
                <button className="motion-play" onClick={togglePlay} title={playing ? '暂停' : '播放'}>
                  {playing ? <Pause size={16} /> : <Play size={16} />}
                </button>
                <div className="motion-player-info">
                  <b>{detail?.title ?? '选择左侧真实运动用例'}</b>
                  <small>
                    {fmt(displayTime, 2)} s / {fmt(duration, 2)} s · {detail?.video?.width ?? '—'}×{detail?.video?.height ?? '—'} · {fmt(detail?.video?.fps, 2)} fps
                  </small>
                </div>
                {detail && (
                  <span className={`motion-state-chip ${overallStatus.includes('异常') || overallStatus.includes('检出') ? 'dev' : overallStatus.includes('正常') ? 'ok' : 'muted'}`}>
                    {overallStatus}
                  </span>
                )}
              </div>
              <div className="motion-timeline">
                <div className="motion-timeline-track">
                  {gearRuns.map((run, idx) => (
                    <span
                      key={`${run.state}-${idx}`}
                      className={`motion-span ${stateClass(run.state)}`}
                      style={{
                        left: `${(run.start / Math.max(duration, 0.01)) * 100}%`,
                        width: `${Math.max(((run.end - run.start) / Math.max(duration, 0.01)) * 100, 0.8)}%`,
                      }}
                    />
                  ))}
                  {eventSpans.map((span, idx) => (
                    <span
                      key={`${span.type}-${idx}`}
                      className="motion-span dev"
                      style={{
                        left: `${(span.start / Math.max(duration, 0.01)) * 100}%`,
                        width: `${Math.max(((span.end - span.start) / Math.max(duration, 0.01)) * 100, 0.8)}%`,
                      }}
                    />
                  ))}
                </div>
                <input
                  type="range"
                  min={0}
                  max={Math.max(duration, 0.01)}
                  step={0.01}
                  value={Math.min(displayTime, Math.max(duration, 0.01))}
                  onChange={(event) => seekTo(Number(event.target.value))}
                  aria-label="视频时间轴"
                />
                <div className="motion-timeline-marks">
                  {(caseData?.reconstruction?.keyframes_meta || []).map((kf) => (
                    <button
                      key={kf.index}
                      className="motion-kf-mark"
                      style={{ left: `${(kf.t_s / Math.max(duration, 0.01)) * 100}%` }}
                      onClick={() => seekTo(kf.t_s)}
                      title={`VGGT 关键帧 ${kf.index + 1} · ${fmt(kf.t_s, 2)} s`}
                    >
                      KF{kf.index + 1}
                    </button>
                  ))}
                </div>
              </div>
              <div className="motion-evidence-strip">
                {evidence.map((path) => {
                  const url = assetUrl(path);
                  return (
                    <button key={path} className="motion-evidence-thumb" onClick={() => setZoomedEvidence(url)} title="查看标注证据图">
                      <img src={url} alt="运动标注证据" loading="lazy" />
                    </button>
                  );
                })}
              </div>
            </div>
          </div>
        </section>

        <aside className="motion-right">
          {detail && evaluation && (
            <>
              <section className="panel motion-panel">
                <div className="panel-head">
                  <div><div className="eyebrow">RULE EVALUATION</div><h2>运动异常判定</h2></div>
                  <span className={`motion-state-chip ${overallStatus.includes('异常') || overallStatus.includes('检出') ? 'dev' : overallStatus.includes('正常') ? 'ok' : 'muted'}`}>
                    {overallStatus}
                  </span>
                </div>
                <p className="motion-overall">{overallDetail}</p>
                <div className="motion-metrics">
                  {detail.kind === 'gear_rotation' ? (
                    <>
                      <div><small>实测转速中位（视频时间轴）</small><b>{fmt(summary.measured_rpm_median as number | undefined, 3)} rpm</b></div>
                      <div><small>P10 / P90</small><b>{fmt(summary.measured_rpm_p10 as number | undefined, 3)} / {fmt(summary.measured_rpm_p90 as number | undefined, 3)}</b></div>
                      <div><small>实测方向（画面）</small><b>{String(summary.direction ?? '—')}</b></div>
                      <div><small>片段累计转角</small><b>{fmt(summary.total_rotation_deg as number | undefined, 1)}°</b></div>
                      <div><small>目标转速（可调）</small><b>{fmt(param('target_rpm', 0.45), 3)} rpm</b></div>
                      <div><small>自动基线转速</small><b>{fmt(param('baseline_rpm', 0), 3)} rpm</b></div>
                      <div><small>异常段数</small><b>{String(summary.abnormal_event_count ?? events.length)}</b></div>
                      <div><small>采样数</small><b>{String(summary.sample_count ?? states.length)}</b></div>
                    </>
                  ) : (
                    <>
                      <div><small>监测区</small><b>{String(summary.zone_name ?? detail.zone?.name ?? '—')}</b></div>
                      <div><small>事件段数</small><b>{String(summary.event_count ?? events.length)}</b></div>
                      <div><small>区内目标帧数</small><b>{String(summary.frames_with_scope_object ?? 0)} / {String(summary.sample_count ?? states.length)}</b></div>
                      <div><small>单帧最多区内目标</small><b>{String(summary.max_objects_in_scope ?? 0)}</b></div>
                      <div><small>峰值残差运动</small><b>{fmt(summary.peak_motion_px as number | undefined, 2)} px</b></div>
                      <div><small>跟踪轨迹数</small><b>{String(summary.track_count ?? '—')}</b></div>
                    </>
                  )}
                </div>
                {evalError && <div className="motion-alert"><AlertTriangle size={14} /><span>{evalError}</span></div>}
              </section>

              <section className="panel motion-panel">
                <div className="panel-head">
                  <div><div className="eyebrow">INSPECTION RULES</div><h2>判定参数（实时重算）</h2></div>
                  {evalBusy && <LoaderCircle size={15} className="spin" />}
                </div>
                {detail.kind === 'gear_rotation' ? (
                  <div className="motion-form">
                    <label>
                      <span>目标转速 target_rpm（相对视频时间轴）</span>
                      <input
                        type="number"
                        step={0.01}
                        value={param('target_rpm', 0.45)}
                        onChange={(event) => updateParam('target_rpm', Number(event.target.value))}
                      />
                    </label>
                    <label>
                      <span>转速偏差阈值 {(param('deviation_ratio', 0.25) * 100).toFixed(0)}%</span>
                      <input
                        type="range"
                        min={0.05}
                        max={1}
                        step={0.01}
                        value={param('deviation_ratio', 0.25)}
                        onChange={(event) => updateParam('deviation_ratio', Number(event.target.value))}
                      />
                    </label>
                    <label>
                      <span>停转阈值 |rpm| ≤ {param('stop_rpm_eps', 0.05).toFixed(3)}</span>
                      <input
                        type="range"
                        min={0}
                        max={0.3}
                        step={0.005}
                        value={param('stop_rpm_eps', 0.05)}
                        onChange={(event) => updateParam('stop_rpm_eps', Number(event.target.value))}
                      />
                    </label>
                    <label>
                      <span>偏差持续判定 {param('deviation_duration_s', 1).toFixed(1)} s</span>
                      <input
                        type="range"
                        min={0.1}
                        max={3}
                        step={0.1}
                        value={param('deviation_duration_s', 1)}
                        onChange={(event) => updateParam('deviation_duration_s', Number(event.target.value))}
                      />
                    </label>
                    <label>
                      <span>停转持续判定 {param('stop_duration_s', 1.5).toFixed(1)} s</span>
                      <input
                        type="range"
                        min={0.2}
                        max={4}
                        step={0.1}
                        value={param('stop_duration_s', 1.5)}
                        onChange={(event) => updateParam('stop_duration_s', Number(event.target.value))}
                      />
                    </label>
                    <div className="motion-form-actions">
                      <button
                        className="banner-action"
                        onClick={() => updateParam('target_rpm', Math.round(Number(summary.measured_rpm_median ?? 0.45) * 1000) / 1000)}
                      >
                        用实测中位转速作目标
                      </button>
                      <button className="banner-action" onClick={resetParams}>恢复默认参数</button>
                    </div>
                  </div>
                ) : (
                  <div className="motion-form">
                    <label className="motion-check">
                      <input
                        type="checkbox"
                        checked={Boolean(effective.zone_enabled ?? true)}
                        onChange={(event) => updateParam('zone_enabled', event.target.checked)}
                      />
                      <span>仅在监测区内判定（关闭后：画面内任意移动目标均计事件）</span>
                    </label>
                    <label>
                      <span>目标最小面积 {param('min_area_px', 0).toFixed(0)} px²</span>
                      <input
                        type="range"
                        min={0}
                        max={5000}
                        step={50}
                        value={param('min_area_px', 0)}
                        onChange={(event) => updateParam('min_area_px', Number(event.target.value))}
                      />
                    </label>
                    <label>
                      <span>最短持续时间 {param('min_duration_s', 0.3).toFixed(1)} s</span>
                      <input
                        type="range"
                        min={0}
                        max={2}
                        step={0.1}
                        value={param('min_duration_s', 0.3)}
                        onChange={(event) => updateParam('min_duration_s', Number(event.target.value))}
                      />
                    </label>
                    <label>
                      <span>间隙合并容差 {param('gap_tolerance_s', 0.6).toFixed(1)} s</span>
                      <input
                        type="range"
                        min={0}
                        max={1.5}
                        step={0.1}
                        value={param('gap_tolerance_s', 0.6)}
                        onChange={(event) => updateParam('gap_tolerance_s', Number(event.target.value))}
                      />
                    </label>
                    <label>
                      <span>事件标签</span>
                      <input
                        type="text"
                        value={String(effective.event_label ?? '移动目标进入监测区')}
                        onChange={(event) => updateParam('event_label', event.target.value)}
                      />
                    </label>
                    <div className="motion-form-actions">
                      <button className="banner-action" onClick={resetParams}>恢复默认参数</button>
                    </div>
                  </div>
                )}
              </section>

              <section className="panel motion-panel">
                <div className="section-label">
                  <span>判定事件（点击定位）</span>
                  <span className="alert-count">{events.length} 段</span>
                </div>
                {!events.length && (
                  <div className="motion-empty">
                    <ShieldCheck size={18} />
                    <span>当前参数下无异常事件</span>
                    <small>所有采样均落在阈值范围内</small>
                  </div>
                )}
                <div className="motion-event-list">
                  {events.map((ev, idx) => (
                    <button key={`${ev.type}-${ev.start_s}-${idx}`} className="motion-event" onClick={() => seekTo(ev.peak_t)}>
                      <span className="motion-event-head">
                        <AlertTriangle size={13} />
                        <b>{ev.type}</b>
                        <em>{fmt(ev.duration_s, 2)} s</em>
                      </span>
                      <small>
                        {fmt(ev.start_s, 2)} s → {fmt(ev.end_s, 2)} s · 峰值定位 {fmt(ev.peak_t, 2)} s
                        {ev.track_id != null ? ` · 轨迹 T${ev.track_id}` : ''}
                      </small>
                      {ev.rpm_median != null && (
                        <small>该段中位转速 {fmt(ev.rpm_median, 3)} rpm（范围 {fmt(ev.rpm_min, 3)} ~ {fmt(ev.rpm_max, 3)}）</small>
                      )}
                      {ev.max_area_px != null && (
                        <small>最大面积 {ev.max_area_px} px²{ev.displacement_vggt_units != null ? ` · 3D 位移 ${fmt(ev.displacement_vggt_units, 3)}（VGGT 相对单位）` : ''}</small>
                      )}
                      {ev.reason && <small>{ev.reason}</small>}
                    </button>
                  ))}
                </div>
              </section>

              <section className="panel motion-panel">
                <div className="section-label"><span>证据与说明</span><span className="quick-tag">可放大查看</span></div>
                <p className="motion-note">
                  {detail.declarations_note ?? '真实公开视频素材；3D 为 VGGT 相对尺度；规则为演示性巡检逻辑，非现场精度验收。'}
                </p>
                <div className="motion-evidence-grid">
                  {evidence.map((path) => {
                    const url = assetUrl(path);
                    return (
                      <button key={path} className="motion-evidence-thumb" onClick={() => setZoomedEvidence(url)}>
                        <img src={url} alt="运动标注证据" loading="lazy" />
                      </button>
                    );
                  })}
                </div>
                {detail.zone?.note && <p className="motion-note">{detail.zone.note}</p>}
                {detail.roi?.note && <p className="motion-note">{detail.roi.note}</p>}
                <button className="text-action" onClick={() => onToast('真实运动演示：VGGT 相对尺度，角速度/事件时间为视频时间轴实测；点击事件可回看视频与 3D 标注。')}>
                  <CircleHelp size={14} /> 查看演示说明
                </button>
                <div className="motion-checkline">
                  <Check size={14} /><span>已记录素材来源、许可、sha256 与重建参数</span>
                </div>
              </section>
            </>
          )}
          {!detail && !loadingDetail && (
            <section className="panel motion-panel">
              <div className="motion-empty">
                <MapPin size={18} />
                <span>请选择左侧真实运动用例</span>
                <small>真实拍摄视频 + VGGT-1B 重建 + 三维运动标注</small>
              </div>
            </section>
          )}
        </aside>
      </div>

      {zoomedEvidence && (
        <div className="motion-modal" role="dialog" aria-label="证据图放大" onClick={() => setZoomedEvidence('')}>
          <div className="motion-modal-body" onClick={(event) => event.stopPropagation()}>
            <img src={zoomedEvidence} alt="运动标注证据大图" />
            <button className="motion-modal-close" onClick={() => setZoomedEvidence('')}>×</button>
          </div>
        </div>
      )}
    </div>
  );
}

export default MotionWorkspace;
