import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { MutableRefObject } from 'react';
import * as THREE from 'three';
import { PLYLoader } from 'three/addons/loaders/PLYLoader.js';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import {
  Activity,
  AlertTriangle,
  Camera,
  Check,
  ChevronRight,
  CircleHelp,
  Cuboid,
  Download,
  Eye,
  Gauge,
  Layers3,
  LayoutDashboard,
  LoaderCircle,
  MapPin,
  Maximize2,
  Orbit,
  Radio,
  RefreshCw,
  ScanLine,
  Search,
  ShieldCheck,
  Thermometer,
  Video,
  Waves,
} from 'lucide-react';
import { VggtFilterPanel, presetToFilter } from './vggt';
import type { VggtCandidatesInfo, VggtFilter, VggtStats } from './vggt';
import { GearMonitorPanel } from './gear';
import type { GearDevice, GearDisplayState, GearPoseState, GearRunDetail, GearRunSummary, GearVideo } from './gear';
import { ChangeInspectionPanel, ChangeScene } from './change';
import type { ChangeCatalog, ChangeRunDetail, ChangeRunSummary, ChangeViewMode } from './change';
import { MotionWorkspace } from './motion';
import { EmbeddedDemo } from './embed';
import type { EmbeddedDemoName } from './embed';
import { AnomalyIrWorkspace, AnomalyVisWorkspace } from './anomaly';
import { ANOMALY_TABS, MOTION_TABS, OverviewPage, PillarTabs, RECONSTRUCT_TABS } from './overview';
import type { AnomalyTab, AppMode, MotionTab, PillarTab, ReconstructTab } from './overview';
import { cleanPointCloudGeometry } from './cloudClean';
import type { CloudCleanStats } from './cloudClean';

type Point = [number, number, number];
type Device = { id: string; name: string; kind: string; state: string; position: Point; color: string };
type CropDirection = { yaw_deg: number; pitch_deg: number; hfov_deg: number; vfov_deg?: number };
type Preprocess = {
  original_width: number;
  original_height: number;
  scale_x: number;
  scale_y: number;
  pad_left: number;
  pad_top: number;
  model_width?: number;
  model_height?: number;
};
type CameraFrame = {
  image: string;
  preprocess: Preprocess;
  intrinsics: number[][];
  extrinsics_camera_from_world: number[][];
  station?: string | null;
  original_panorama?: string | null;
  crop_direction?: CropDirection | null;
  depth_cache_index?: number;
  metric_camera?: { width: number; height: number; position_iris_m?: number[] } | null;
};
type ReferenceLidar = {
  label: string;
  path: string;
  source?: string;
  coordinate_system?: string;
  units?: string;
  aligned?: boolean;
  point_count?: number;
};
type PointCloudProvenance = {
  label?: string;
  source?: string;
  filter_method?: string;
  scale_status?: string;
  pose_source?: string;
  note?: string;
};
type TwoViewSample = {
  frame_a: number;
  pixel_a: [number, number];
  frame_b: number;
  pixel_b: [number, number];
};
type CameraPreset = {
  position?: number[];
  target?: number[];
  min_distance?: number;
  max_distance?: number;
  radius_m?: number;
  note?: string;
};
type Scene = {
  title: string;
  source: string;
  model?: string;
  scene_id?: string;
  scene_dir?: string;
  scale_status: string;
  coordinate_system: string;
  point_cloud: string;
  point_cloud_filter?: { relative_depth_tolerance: number };
  point_cloud_provenance?: PointCloudProvenance;
  display_transform?: { origin_iris_m?: number[]; formula?: string };
  camera_preset?: CameraPreset;
  two_view_sample?: TwoViewSample;
  asset_base?: string;
  point_count: number;
  devices: Device[];
  demo: boolean;
  reference_lidar?: ReferenceLidar;
  vggt_candidates?: VggtCandidatesInfo;
  inference?: Record<string, unknown>;
};
type AlertRecord = {
  id: string;
  device_id: string;
  anomaly_type: string;
  captured_at: string;
  evidence_path: string;
  status: string;
  x: number | null;
  y: number | null;
  z: number | null;
  review_status: string;
  source: string;
  angle: number | null;
  temperature: number | null;
  reference_temperature: number | null;
  delta: number | null;
  details: Record<string, any>;
};
type SceneLayer = 'vggt' | 'lidar';
type RecordLayer = SceneLayer | 'gear' | 'change';
type CloudStatus = {
  layer: SceneLayer | 'demo';
  status: 'loading' | 'ready' | 'error';
  url: string;
  message?: string;
  clean?: CloudCleanStats;
};
type DecodedVggtCandidates = {
  count: number;
  xyz: Float32Array;
  rgb: Uint8Array;
  confidence: Float32Array;
  density: Uint16Array;
  errs: Uint16Array;
  frames: Uint8Array;
};
type CandidateBuffers = {
  capacity: number;
  mainPos: Float32Array;
  mainCol: Uint8Array;
  singlePos: Float32Array;
  singleCol: Uint8Array;
  conflictPos: Float32Array;
  conflictCol: Uint8Array;
};
type GearVisual = {
  group: THREE.Group;
  rotor: THREE.Group;
  bodyMats: THREE.MeshStandardMaterial[];
  markerMat: THREE.MeshStandardMaterial;
  glow: THREE.Mesh;
  label: THREE.Sprite | null;
  radius: number;
  lastHighlight: boolean | null;
};

/* Point-cloud shader: round screen-space dots with a clamped pixel size so the
   cloud stays readable from both the room overview and the close-up interior
   view; colors stay in their stored sRGB look (no washed-out double gamma) and
   far points fade softly into the background. */
const CLOUD_VERTEX_SHADER = `
  attribute vec3 color;
  uniform float uSize;
  uniform float uScale;
  uniform float uMinPx;
  uniform float uMaxPx;
  uniform float uFogNear;
  uniform float uFogFar;
  varying vec3 vColor;
  varying float vFog;
  void main() {
    vColor = color;
    vec4 mvPosition = modelViewMatrix * vec4(position, 1.0);
    gl_Position = projectionMatrix * mvPosition;
    float dist = max(-mvPosition.z, 0.05);
    gl_PointSize = clamp(uSize * uScale / dist, uMinPx, uMaxPx);
    vFog = smoothstep(uFogNear, uFogFar, dist);
  }
`;
const CLOUD_FRAGMENT_SHADER = `
  uniform vec3 uFogColor;
  uniform float uBrightness;
  uniform float uSaturation;
  varying vec3 vColor;
  varying float vFog;
  vec3 linearToSrgb(vec3 c) {
    vec3 lo = c * 12.92;
    vec3 hi = 1.055 * pow(max(c, vec3(0.0)), vec3(1.0 / 2.4)) - 0.055;
    return mix(hi, lo, step(c, vec3(0.0031308)));
  }
  void main() {
    vec2 p = gl_PointCoord - 0.5;
    if (dot(p, p) > 0.25) discard;
    vec3 c = vColor;
    float lum = dot(c, vec3(0.2126, 0.7152, 0.0722));
    c = mix(vec3(lum), c, uSaturation) * uBrightness;
    c = mix(c, uFogColor, vFog);
    gl_FragColor = vec4(linearToSrgb(c), 1.0);
  }
`;
const CLOUD_FOG_COLOR = new THREE.Color('#0a1b2a');
function decodeVggtCandidates(buffer: ArrayBuffer, info: VggtCandidatesInfo): DecodedVggtCandidates {
  const plane = (name: string) => {
    const item = info.arrays.find((array) => array.name === name);
    if (!item) throw new Error(`候选点数据缺少字段 ${name}`);
    return item;
  };
  const float32 = (name: string) => {
    const item = plane(name);
    return new Float32Array(buffer, item.offset, info.count * item.components);
  };
  const uint16 = (name: string) => {
    const item = plane(name);
    return new Uint16Array(buffer, item.offset, info.count * item.components);
  };
  const uint8 = (name: string) => {
    const item = plane(name);
    return new Uint8Array(buffer, item.offset, info.count * item.components);
  };
  return {
    count: info.count,
    xyz: float32('xyz'),
    rgb: uint8('rgb'),
    confidence: float32('confidence'),
    density: uint16('density'),
    errs: uint16('errs'),
    frames: uint8('frames'),
  };
}
function disposeObject3D(object: THREE.Object3D) {
  const materials = new Set<THREE.Material>();
  object.traverse((child) => {
    const mesh = child as THREE.Mesh;
    if (mesh.geometry) mesh.geometry.dispose();
    const material = (mesh as unknown as { material?: THREE.Material | THREE.Material[] }).material;
    if (Array.isArray(material)) material.forEach((item) => materials.add(item));
    else if (material) materials.add(material);
    const sprite = child as THREE.Sprite;
    if (sprite.material?.map) sprite.material.map.dispose();
  });
  materials.forEach((material) => material.dispose());
}

/**
 * Single relative base for both dev (Vite proxy) and cache mode (FastAPI serves
 * the built frontend and the API on the same origin).
 */
const API = '';
function inspectionError(error: unknown, fallback: string) {
  if (error instanceof TypeError) {
    return '连接失败：无法访问巡检后端（/api/health 不可达），请检查服务是否启动。';
  }
  return error instanceof Error ? error.message : fallback;
}
function apiErrorMessage(status: number, label: string, detail?: unknown) {
  const suffix = typeof detail === 'string' && detail ? `：${detail}` : '';
  return `接口错误：${label} 返回 HTTP ${status}${suffix}`;
}
function newClientId() {
  const cryptoApi = globalThis.crypto as Crypto | undefined;
  if (cryptoApi && typeof cryptoApi.randomUUID === 'function') return cryptoApi.randomUUID();
  return `req-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}
function recordLayerOf(record: AlertRecord | null): RecordLayer | null {
  if (!record) return null;
  const details = record.details ?? {};
  if (details.layer === 'occupancy' || details.occupancy || details.layer === 'change' || details.change) return 'change';
  if (details.layer === 'gear' || details.gear) return 'gear';
  if (details.layer === 'lidar' || details.layer === 'vggt') return details.layer;
  if (details.two_view) return 'lidar';
  if (details.geometry_source?.coordinate_space === 'vggt_scene') return 'vggt';
  if (details.frame_index != null || details.localization_status != null) return 'vggt';
  if (typeof details.localization === 'string' && details.localization.includes('VGGT')) return 'vggt';
  return null;
}
function recordSceneId(record: AlertRecord | null): string | null {
  const value = record?.details?.scene_id;
  return typeof value === 'string' && value ? value : null;
}
function irisToDisplay(point: unknown, scene: Scene | null): Point | null {
  if (!Array.isArray(point) || point.length < 3) return null;
  const origin = scene?.display_transform?.origin_iris_m ?? [23.1589825, 12.29081165, 150.38855];
  const x = Number(point[0]);
  const y = Number(point[1]);
  const z = Number(point[2]);
  if (![x, y, z].every(Number.isFinite)) return null;
  return [x - origin[0], z - origin[2], -(y - origin[1])];
}
const fmtTime = (iso: string) => new Date(iso).toLocaleString('zh-CN', { hour12: false });
const asNumber = (value: unknown): number | null => (typeof value === 'number' && Number.isFinite(value) ? value : null);

function SceneView({
  scene,
  selected,
  focus,
  resetKey,
  layer,
  retryKey,
  onSelect,
  onCloudStatus,
  vggtFilter,
  onVggtStats,
  gearDevices,
  gearPoseRef,
  gearFocus,
  onGearClick,
  autoRotate,
  viewMode,
}: {
  scene: Scene | null;
  selected: AlertRecord | null;
  focus: number;
  resetKey: number;
  layer: SceneLayer;
  retryKey: number;
  onSelect: (device: Device) => void;
  onCloudStatus: (status: CloudStatus) => void;
  vggtFilter: VggtFilter;
  onVggtStats: (stats: VggtStats) => void;
  gearDevices: GearDevice[];
  gearPoseRef: MutableRefObject<GearPoseState>;
  gearFocus: { deviceId: string; nonce: number } | null;
  onGearClick: (deviceId: string) => void;
  autoRotate: boolean;
  viewMode: 'fit' | 'interior';
}) {
  const host = useRef<HTMLDivElement>(null);
  const cameraRef = useRef<THREE.PerspectiveCamera | null>(null);
  const rendererRef = useRef<THREE.WebGLRenderer | null>(null);
  const controlsRef = useRef<OrbitControls | null>(null);
  const roomRef = useRef<THREE.Group | null>(null);
  const pointGroupRef = useRef<THREE.Group | null>(null);
  const markersRef = useRef<THREE.Group | null>(null);
  const gridRef = useRef<THREE.GridHelper | null>(null);
  const axesRef = useRef<THREE.AxesHelper | null>(null);
  const devicesRef = useRef<Device[]>([]);
  const onSelectRef = useRef(onSelect);
  const onCloudStatusRef = useRef(onCloudStatus);
  const onVggtStatsRef = useRef(onVggtStats);
  const onGearClickRef = useRef(onGearClick);
  const selectedRef = useRef(selected);
  const focusRef = useRef(focus);
  const layerRef = useRef(layer);
  const sceneRef = useRef<Scene | null>(scene);
  const geometryCacheRef = useRef<Record<string, THREE.BufferGeometry>>({});
  const geometryCleanRef = useRef<Record<string, CloudCleanStats>>({});
  const activeGeometryRef = useRef<THREE.BufferGeometry | null>(null);
  const fitRadiusRef = useRef<number>(1);
  const fitGeometryRef = useRef<(geometry: THREE.BufferGeometry) => void>(() => undefined);
  const fitSphereRef = useRef<(center: number[], radius: number) => void>(() => undefined);
  const focusCameraRef = useRef<(target: THREE.Vector3, offset: THREE.Vector3, speed?: number) => void>(() => undefined);
  const animationRef = useRef<number | null>(null);
  const animationTokenRef = useRef(0);
  const retryHandledRef = useRef(0);
  const candidateGroupRef = useRef<THREE.Group | null>(null);
  const candidateDecodedRef = useRef<{ key: string; data: DecodedVggtCandidates } | null>(null);
  const candidateBuffersRef = useRef<CandidateBuffers | null>(null);
  const candidateFitKeyRef = useRef('');
  const gearRootRef = useRef<THREE.Group | null>(null);
  const gearItemsRef = useRef<Record<string, GearVisual>>({});
  const gearPoseRefHolder = useRef(gearPoseRef);
  const gearDevicesRef = useRef(gearDevices);
  const cloudStateRef = useRef<CloudStatus | null>(null);
  const viewModeRef = useRef<'fit' | 'interior'>(viewMode);
  const cloudScaleUniform = useRef<{ value: number }>({ value: 350 });
  const [candidateVersion, setCandidateVersion] = useState(0);
  const [cloudState, setCloudState] = useState<CloudStatus | null>(null);
  onSelectRef.current = onSelect;
  onCloudStatusRef.current = onCloudStatus;
  onVggtStatsRef.current = onVggtStats;
  onGearClickRef.current = onGearClick;
  selectedRef.current = selected;
  focusRef.current = focus;
  layerRef.current = layer;
  sceneRef.current = scene;
  gearPoseRefHolder.current = gearPoseRef;
  gearDevicesRef.current = gearDevices;
  viewModeRef.current = viewMode;
  const reportCloudStatus = useCallback((status: CloudStatus) => {
    const previous = cloudStateRef.current;
    if (
      previous &&
      previous.layer === status.layer &&
      previous.status === status.status &&
      previous.url === status.url &&
      previous.message === status.message &&
      previous.clean?.kept === status.clean?.kept &&
      previous.clean?.raw === status.clean?.raw
    ) {
      return;
    }
    cloudStateRef.current = status;
    setCloudState(status);
    onCloudStatusRef.current(status);
  }, []);

  const cancelFocusAnimation = useCallback(() => {
    animationTokenRef.current += 1;
    if (animationRef.current != null) {
      cancelAnimationFrame(animationRef.current);
      animationRef.current = null;
    }
  }, []);

  const fitGeometry = useCallback((geometry: THREE.BufferGeometry) => {
    const camera = cameraRef.current;
    const controls = controlsRef.current;
    if (!camera || !controls) return;
    cancelFocusAnimation();
    geometry.computeBoundingSphere();
    const sphere = geometry.boundingSphere;
    if (!sphere) return;
    const center = sphere.center.clone();
    const radius = Math.max(sphere.radius, 0.05);
    fitRadiusRef.current = radius;
    const preset = sceneRef.current?.demo ? undefined : sceneRef.current?.camera_preset;
    const presetPosition = Array.isArray(preset?.position) && preset?.position.length === 3 ? preset.position : null;
    const presetTarget = Array.isArray(preset?.target) && preset?.target.length === 3 ? preset.target : null;
    if (presetPosition && presetTarget && viewModeRef.current === 'interior') {
      // Scene-provided interior view (e.g. room reconstructions): keep the camera
      // inside the reconstructed volume so orbiting never leaves the shell.
      const presetRadius = Number(preset?.radius_m ?? radius);
      fitRadiusRef.current = Math.max(presetRadius, 0.05);
      controls.target.set(Number(presetTarget[0]), Number(presetTarget[1]), Number(presetTarget[2]));
      camera.position.set(Number(presetPosition[0]), Number(presetPosition[1]), Number(presetPosition[2]));
      camera.near = Math.max(radius / 1000, 0.0005);
      camera.far = Math.max(radius * 80, camera.near * 1000);
      camera.updateProjectionMatrix();
      controls.minDistance = Math.max(Number(preset?.min_distance ?? 0.15), 0.01);
      controls.maxDistance = Math.max(Number(preset?.max_distance ?? radius * 1.2), controls.minDistance + 0.1);
      controls.update();
      return;
    }
    controls.target.copy(center);
    camera.position.copy(center).add(new THREE.Vector3(radius * 1.62, radius * 1.12, radius * 1.9));
    camera.near = Math.max(radius / 1000, 0.0005);
    camera.far = Math.max(radius * 80, camera.near * 1000);
    camera.updateProjectionMatrix();
    controls.minDistance = radius * 0.03;
    controls.maxDistance = radius * 5;
    controls.update();
  }, [cancelFocusAnimation]);
  fitGeometryRef.current = fitGeometry;

  const fitSphere = useCallback((centerArr: number[], radiusRaw: number) => {
    const camera = cameraRef.current;
    const controls = controlsRef.current;
    if (!camera || !controls) return;
    cancelFocusAnimation();
    const center = new THREE.Vector3(centerArr[0] ?? 0, centerArr[1] ?? 0, centerArr[2] ?? 0);
    const radius = Math.max(radiusRaw, 0.05);
    fitRadiusRef.current = radius;
    controls.target.copy(center);
    camera.position.copy(center).add(new THREE.Vector3(radius * 1.45, radius * 0.95, radius * 1.65));
    camera.near = Math.max(radius / 1000, 0.0005);
    camera.far = Math.max(radius * 80, camera.near * 1000);
    camera.updateProjectionMatrix();
    controls.minDistance = radius * 0.01;
    controls.maxDistance = radius * 14;
    controls.update();
  }, [cancelFocusAnimation]);
  fitSphereRef.current = fitSphere;

  const focusCamera = useCallback((target: THREE.Vector3, offset: THREE.Vector3, speed = 0.07) => {
    const camera = cameraRef.current;
    const controls = controlsRef.current;
    if (!camera || !controls) return;
    cancelFocusAnimation();
    const token = animationTokenRef.current;
    const start = camera.position.clone();
    const startTarget = controls.target.clone();
    const from = target.clone().add(offset);
    camera.near = Math.max(Math.min(camera.near, offset.length() * 0.02), 0.0005);
    camera.far = Math.max(camera.far, offset.length() * 20, 200);
    camera.updateProjectionMatrix();
    controls.maxDistance = Math.max(controls.maxDistance, offset.length() * 8);
    let t = 0;
    const animate = () => {
      if (token !== animationTokenRef.current) return;
      t = Math.min(1, t + speed);
      const ease = 1 - (1 - t) ** 3;
      camera.position.lerpVectors(start, from, ease);
      controls.target.copy(startTarget).lerp(target, ease);
      if (t < 1) animationRef.current = requestAnimationFrame(animate);
      else animationRef.current = null;
    };
    animationRef.current = requestAnimationFrame(animate);
  }, [cancelFocusAnimation]);
  focusCameraRef.current = focusCamera;

  // Switching between the overall establishing view and the interior patrol view.
  useEffect(() => {
    viewModeRef.current = viewMode;
    if (activeGeometryRef.current) fitGeometryRef.current(activeGeometryRef.current);
  }, [viewMode]);

  useEffect(() => {
    if (!host.current) return;
    const root = new THREE.Scene();
    const bgCanvas = document.createElement('canvas');
    bgCanvas.width = 8;
    bgCanvas.height = 256;
    const bgCtx = bgCanvas.getContext('2d');
    let bgTexture: THREE.CanvasTexture | null = null;
    if (bgCtx) {
      const gradient = bgCtx.createLinearGradient(0, 0, 0, 256);
      gradient.addColorStop(0, '#0e2537');
      gradient.addColorStop(0.55, '#0a1a29');
      gradient.addColorStop(1, '#040b12');
      bgCtx.fillStyle = gradient;
      bgCtx.fillRect(0, 0, 8, 256);
      bgTexture = new THREE.CanvasTexture(bgCanvas);
      bgTexture.colorSpace = THREE.SRGBColorSpace;
      root.background = bgTexture;
    } else {
      root.background = new THREE.Color('#08131d');
    }
    const camera = new THREE.PerspectiveCamera(42, 1, 0.1, 100);
    camera.position.set(6.6, 5.2, 8.5);
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFShadowMap;
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    host.current.appendChild(renderer.domElement);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.08;
    controls.target.set(0, 1, 0);
    controls.maxPolarAngle = Math.PI * 0.54;
    controls.minDistance = 0.05;
    controls.maxDistance = 60;
    controlsRef.current = controls;
    root.add(new THREE.HemisphereLight('#d7efff', '#17232d', 2.4));
    const key = new THREE.DirectionalLight('#c3e3ed', 3.2);
    key.position.set(5, 9, 3);
    root.add(key);
    const grid = new THREE.GridHelper(16, 32, '#28404b', '#182a34');
    (grid.material as THREE.Material).transparent = true;
    (grid.material as THREE.Material).opacity = 0.45;
    root.add(grid);
    gridRef.current = grid;
    const axes = new THREE.AxesHelper(1.3);
    axes.position.set(-5.4, 0.02, -4.6);
    root.add(axes);
    axesRef.current = axes;
    const room = new THREE.Group();
    root.add(room);
    roomRef.current = room;
    const pointGroup = new THREE.Group();
    pointGroup.name = 'scene-point-clouds';
    root.add(pointGroup);
    pointGroupRef.current = pointGroup;
    const markerGroup = new THREE.Group();
    root.add(markerGroup);
    markersRef.current = markerGroup;
    const candidateGroup = new THREE.Group();
    candidateGroup.name = 'vggt-candidate-points';
    root.add(candidateGroup);
    candidateGroupRef.current = candidateGroup;
    const gearRoot = new THREE.Group();
    gearRoot.name = 'gear-devices';
    gearRoot.visible = false;
    root.add(gearRoot);
    gearRootRef.current = gearRoot;

    const mat = (color: string, roughness = 0.62, metalness = 0.3) => new THREE.MeshStandardMaterial({ color, roughness, metalness });
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(13, 11), mat('#111f28', 0.95, 0.05));
    floor.rotation.x = -Math.PI / 2;
    floor.position.y = -0.03;
    floor.receiveShadow = true;
    room.add(floor);
    const addBox = (x: number, y: number, z: number, sx: number, sy: number, sz: number, color: string, name?: string) => {
      const mesh = new THREE.Mesh(new THREE.BoxGeometry(sx, sy, sz), mat(color));
      mesh.position.set(x, y, z);
      mesh.castShadow = true;
      mesh.receiveShadow = true;
      if (name) mesh.name = name;
      room.add(mesh);
      return mesh;
    };
    addBox(-2.2, 0.62, -0.7, 1.65, 1.05, 1.2, '#24404a', '泵体 P-101');
    const pumpTop = new THREE.Mesh(new THREE.CylinderGeometry(0.24, 0.24, 0.28, 32), mat('#8ca9a8'));
    pumpTop.rotation.z = Math.PI / 2;
    pumpTop.position.set(-1.25, 0.63, -0.7);
    room.add(pumpTop);
    const motor = new THREE.Mesh(new THREE.CylinderGeometry(0.42, 0.42, 1.2, 32), mat('#374e58'));
    motor.rotation.z = Math.PI / 2;
    motor.position.set(-3.35, 0.58, -0.7);
    room.add(motor);
    addBox(-3.85, 0.13, -0.7, 0.65, 0.25, 1.35, '#263b44');
    const pipe = (a: THREE.Vector3, b: THREE.Vector3, r = 0.11, color = '#82969a') => {
      const delta = b.clone().sub(a);
      const mesh = new THREE.Mesh(new THREE.CylinderGeometry(r, r, delta.length(), 20), mat(color, 0.32, 0.72));
      mesh.position.copy(a).add(b).multiplyScalar(0.5);
      mesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), delta.normalize());
      room.add(mesh);
    };
    pipe(new THREE.Vector3(-1.25, 0.6, -0.7), new THREE.Vector3(-0.72, 0.6, -0.7), 0.14, '#a18c58');
    pipe(new THREE.Vector3(-0.72, 0.6, -0.7), new THREE.Vector3(-0.72, 2.3, -0.7), 0.14, '#819a9c');
    pipe(new THREE.Vector3(-0.72, 2.3, -0.7), new THREE.Vector3(1.5, 2.3, -0.7), 0.14, '#819a9c');
    pipe(new THREE.Vector3(1.5, 2.3, -0.7), new THREE.Vector3(1.5, 1.2, -0.7), 0.14, '#819a9c');
    const valve = new THREE.Mesh(new THREE.SphereGeometry(0.38, 20, 14), mat('#5c7177'));
    valve.scale.set(0.72, 1, 0.72);
    valve.position.set(0.35, 2.3, -0.7);
    room.add(valve);
    const wheel = new THREE.Mesh(new THREE.TorusGeometry(0.36, 0.035, 8, 24), mat('#d4aa5d'));
    wheel.position.set(0.35, 2.82, -0.7);
    room.add(wheel);
    const gaugeGroup = new THREE.Group();
    gaugeGroup.position.set(1.5, 1.48, -0.35);
    gaugeGroup.name = '仪表 G-201';
    const gaugeFace = new THREE.Mesh(new THREE.CylinderGeometry(0.39, 0.39, 0.13, 40), mat('#18313a', 0.25, 0.65));
    gaugeFace.rotation.x = Math.PI / 2;
    gaugeGroup.add(gaugeFace);
    const face = new THREE.Mesh(new THREE.CircleGeometry(0.33, 40), new THREE.MeshStandardMaterial({ color: '#c4d2c4', roughness: 0.8 }));
    face.position.z = 0.075;
    gaugeGroup.add(face);
    const needle = new THREE.Mesh(new THREE.BoxGeometry(0.018, 0.27, 0.018), mat('#e05d55', 0.4, 0.15));
    needle.position.set(0.02, 0.04, 0.11);
    needle.rotation.z = -0.55;
    gaugeGroup.add(needle);
    room.add(gaugeGroup);
    addBox(2.85, 0.47, 1.05, 1.18, 0.8, 1.0, '#344c54', '控制柜 C-01');

    const resize = () => {
      if (!host.current) return;
      const { width, height } = host.current.getBoundingClientRect();
      renderer.setSize(width, height, false);
      camera.aspect = width / Math.max(height, 1);
      camera.updateProjectionMatrix();
      cloudScaleUniform.current.value = Math.max(renderer.domElement.height * 0.5, 1);
    };
    const observer = new ResizeObserver(resize);
    observer.observe(host.current);
    resize();
    let pointerDown: [number, number] | null = null;
    const onDown = (ev: PointerEvent) => {
      pointerDown = [ev.clientX, ev.clientY];
    };
    const onUp = (ev: PointerEvent) => {
      if (!pointerDown || Math.hypot(ev.clientX - pointerDown[0], ev.clientY - pointerDown[1]) > 5) {
        pointerDown = null;
        return;
      }
      pointerDown = null;
      const rect = renderer.domElement.getBoundingClientRect();
      const mouse = new THREE.Vector2(
        ((ev.clientX - rect.left) / rect.width) * 2 - 1,
        -((ev.clientY - rect.top) / rect.height) * 2 + 1,
      );
      const ray = new THREE.Raycaster();
      ray.setFromCamera(mouse, camera);
      if (!sceneRef.current?.demo) {
        const gearRoot = gearRootRef.current;
        if (gearRoot && gearRoot.visible && gearRoot.children.length) {
          const hit = ray.intersectObjects(gearRoot.children, true)[0];
          if (hit) {
            let node: THREE.Object3D | null = hit.object;
            let deviceId: string | undefined;
            while (node) {
              if (typeof node.userData.gearDeviceId === 'string') {
                deviceId = node.userData.gearDeviceId;
                break;
              }
              node = node.parent;
            }
            if (deviceId) onGearClickRef.current(deviceId);
          }
        }
        return;
      }
      const targets = (roomRef.current?.children ?? []).filter((o) => o.userData.deviceId);
      const hit = ray.intersectObjects(targets, true)[0];
      if (hit) {
        const id = hit.object.userData.deviceId ?? hit.object.parent?.userData.deviceId;
        const device = devicesRef.current.find((item) => item.id === id);
        if (device) onSelectRef.current(device);
      }
    };
    renderer.domElement.addEventListener('pointerdown', onDown);
    renderer.domElement.addEventListener('pointerup', onUp);
    let frameId = 0;
    let tickCount = 0;
    const tick = () => {
      controls.update();
      const pose = gearPoseRefHolder.current.current;
      const nowMs = performance.now();
      Object.entries(gearItemsRef.current).forEach(([id, item]) => {
        const active = pose.deviceId === id;
        if (active) item.rotor.rotation.z = THREE.MathUtils.degToRad(pose.angleDeg);
        const highlight = Boolean(active && pose.highlight);
        if (item.lastHighlight !== highlight) {
          item.lastHighlight = highlight;
          item.bodyMats.forEach((material) => {
            material.emissive.set(highlight ? '#5a1712' : '#000000');
            material.emissiveIntensity = highlight ? 0.95 : 0;
          });
          item.markerMat.emissive.set(highlight ? '#ff3b30' : '#ff8c1a');
          item.markerMat.emissiveIntensity = highlight ? 1.25 : 0.45;
        }
        item.glow.visible = highlight;
        if (item.label) item.label.visible = highlight;
        if (highlight) {
          const scale = 1 + 0.055 * Math.sin(nowMs / 160);
          item.glow.scale.set(scale, scale, scale);
        }
      });
      renderer.render(root, camera);
      if (host.current && tickCount++ % 12 === 0) {
        host.current.dataset.camera = camera.position.toArray().map((v) => v.toFixed(3)).join(',');
        host.current.dataset.target = controls.target.toArray().map((v) => v.toFixed(3)).join(',');
        host.current.dataset.markers = String(markersRef.current?.children.length ?? 0);
        host.current.dataset.layer = layerRef.current;
        host.current.dataset.gear = `${pose.deviceId}|${pose.status}|${pose.rpm == null ? '' : pose.rpm.toFixed(2)}|${pose.highlight ? '1' : '0'}|${pose.angleDeg.toFixed(1)}`;
      }
      frameId = requestAnimationFrame(tick);
    };
    tick();
    cameraRef.current = camera;
    rendererRef.current = renderer;
    return () => {
      cancelAnimationFrame(frameId);
      observer.disconnect();
      renderer.domElement.removeEventListener('pointerdown', onDown);
      renderer.domElement.removeEventListener('pointerup', onUp);
      controls.dispose();
      Object.values(geometryCacheRef.current).forEach((geometry) => geometry.dispose());
      geometryCacheRef.current = {};
      geometryCleanRef.current = {};
      bgTexture?.dispose();
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, []);

  useEffect(() => {
    if (!scene) return;
    devicesRef.current = scene.devices ?? [];
    if (roomRef.current) roomRef.current.visible = scene.demo;
    if (gridRef.current) {
      gridRef.current.visible = true;
      gridRef.current.position.y = scene.demo ? 0 : -0.02;
      (gridRef.current.material as THREE.Material).opacity = scene.demo ? 0.45 : 0.26;
    }
    if (axesRef.current) axesRef.current.visible = scene.demo;
    if (!scene.demo) {
      Object.values(geometryCacheRef.current).forEach((geometry) => geometry.dispose());
      geometryCacheRef.current = {};
      geometryCleanRef.current = {};
      activeGeometryRef.current = null;
    }
    if (scene.demo) {
      const ids: Record<string, string> = { '泵体 P-101': 'P-101', '仪表 G-201': 'G-201', '控制柜 C-01': 'C-01' };
      for (const obj of roomRef.current?.children ?? []) {
        const name = obj.name || obj.children.find((child) => child.name)?.name;
        const id = obj.userData.deviceId || ids[name ?? ''];
        if (id) obj.traverse((child) => { child.userData.deviceId = id; });
      }
      roomRef.current?.children.forEach((obj) => {
        const p = obj.position;
        const id = p.x > 0.7 && p.x < 2.3 && p.y > 1.0 && p.y < 2.1 ? 'G-201' : p.x < -1.1 ? 'P-101' : p.x > 2.3 ? 'C-01' : undefined;
        if (id && !obj.userData.deviceId) obj.traverse((child) => { child.userData.deviceId = id; });
      });
    }
  }, [scene]);

  useEffect(() => {
    const pointGroup = pointGroupRef.current;
    if (!pointGroup || !scene) return;
    cancelFocusAnimation();
    pointGroup.clear();
    activeGeometryRef.current = null;
    if (markersRef.current) markersRef.current.clear();
    const candidateMode = Boolean(!scene.demo && layer === 'vggt' && scene.vggt_candidates?.enabled && scene.vggt_candidates?.count);
    if (candidateMode) {
      return () => {
        cancelFocusAnimation();
        if (markersRef.current) markersRef.current.clear();
      };
    }
    let disposed = false;
    const key: SceneLayer | 'demo' = scene.demo ? 'demo' : layer;
    const updateStatus = (status: CloudStatus) => {
      if (disposed) return;
      reportCloudStatus(status);
    };
    const addPoints = (geometry: THREE.BufferGeometry, isLidar: boolean, clean?: CloudCleanStats) => {
      if (disposed) return;
      geometry.computeBoundingSphere();
      const radius = Math.max(geometry.boundingSphere?.radius ?? 1, 0.05);
      const pointMaterial = (): THREE.Material => {
        if (scene.demo) {
          return new THREE.PointsMaterial({ size: 0.035, vertexColors: true, transparent: true, opacity: 0.85, sizeAttenuation: true });
        }
        return new THREE.ShaderMaterial({
          uniforms: {
            // Bigger dots so the 10% LiDAR sample and the VGGT cloud read as solid
            // surfaces from the room overview; near-camera scaling stays modest so
            // the interior patrol view does not turn into blobs (see cloudClean.ts).
            uSize: { value: isLidar ? Math.max(radius / 420, 0.006) : Math.max(radius / 420, 0.004) },
            uScale: cloudScaleUniform.current,
            uMinPx: { value: isLidar ? 2.2 : 2.0 },
            uMaxPx: { value: isLidar ? 7 : 6.5 },
            uFogNear: { value: radius * 1.7 },
            uFogFar: { value: radius * 7 },
            uFogColor: { value: CLOUD_FOG_COLOR.clone() },
            uBrightness: { value: isLidar ? 1.1 : 1.14 },
            uSaturation: { value: isLidar ? 1.22 : 1.18 },
          },
          vertexShader: CLOUD_VERTEX_SHADER,
          fragmentShader: CLOUD_FRAGMENT_SHADER,
        });
      };
      const material = pointMaterial();
      const points = new THREE.Points(geometry, material);
      points.name = isLidar ? 'lidar-reference-points' : 'vggt-scene-points';
      pointGroup.add(points);
      activeGeometryRef.current = geometry;
      if (!scene.demo) {
        // Set camera range from the loaded geometry before any marker focus runs.
        fitGeometryRef.current(geometry);
      }
      updateStatus({ layer: key, status: 'ready', url, clean });
    };
    const url = scene.demo
      ? `${API}/api/scene/point-cloud`
      : layer === 'lidar'
        ? `${API}/api/scene/reference-lidar`
        : `${API}/api/scene/point-cloud`;
    if (!scene.demo && layer === 'lidar' && !scene.reference_lidar) {
      updateStatus({ layer: 'lidar', status: 'error', url, message: '当前场景未配置 LiDAR 点云资产' });
      return undefined;
    }
    const cached = geometryCacheRef.current[key];
    const retryRequested = retryKey > 0 && retryHandledRef.current !== retryKey;
    if (retryRequested) retryHandledRef.current = retryKey;
    if (cached && !retryRequested) {
      updateStatus({ layer: key, status: 'loading', url });
      addPoints(cached, key === 'lidar', geometryCleanRef.current[key]);
      return () => {
        disposed = true;
        cancelFocusAnimation();
        if (pointGroup) pointGroup.clear();
        if (markersRef.current) markersRef.current.clear();
      };
    }
    if (cached) {
      // Retry requested: drop cached geometry and reload from the server.
      cached.dispose();
      delete geometryCacheRef.current[key];
      delete geometryCleanRef.current[key];
    }
    updateStatus({ layer: key, status: 'loading', url });
    new PLYLoader().load(
      url,
      (geometry) => {
        if (disposed) {
          geometry.dispose();
          return;
        }
        // Drop stray noise (far specks / isolated dots / floating fragments)
        // before caching so the fit view, markers and markers share the same
        // cleaned cloud; intact structures are kept.
        const cleaned = cleanPointCloudGeometry(geometry);
        geometryCacheRef.current[key] = cleaned.geometry;
        geometryCleanRef.current[key] = cleaned.stats;
        addPoints(cleaned.geometry, key === 'lidar', cleaned.stats);
      },
      undefined,
      (error) => {
        const message = error instanceof Error
          ? error.message
          : typeof error === 'string'
            ? error
            : '点云资源加载失败';
        updateStatus({ layer: key, status: 'error', url, message });
      },
    );
    return () => {
      disposed = true;
      cancelFocusAnimation();
      if (pointGroup) pointGroup.clear();
      if (markersRef.current) markersRef.current.clear();
    };
  }, [scene, layer, retryKey, cancelFocusAnimation, reportCloudStatus]);

  // Load tunable VGGT candidate data once per scene (plain binary planes).
  useEffect(() => {
    const currentScene = scene;
    const info = currentScene && !currentScene.demo ? currentScene.vggt_candidates : undefined;
    if (!currentScene || !info || !info.enabled || !info.count || layer !== 'vggt') return undefined;
    const key = `${currentScene.scene_id ?? currentScene.scene_dir ?? ''}`;
    if (candidateDecodedRef.current?.key === key) return undefined;
    const url = `${API}/api/scene/vggt-candidates/data`;
    const controller = new AbortController();
    let disposed = false;
    reportCloudStatus({ layer: 'vggt', status: 'loading', url });
    fetch(url, { signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        return response.arrayBuffer();
      })
      .then((buffer) => {
        if (disposed) return;
        const decoded = decodeVggtCandidates(buffer, info);
        candidateDecodedRef.current = { key, data: decoded };
        setCandidateVersion((value) => value + 1);
        if (candidateFitKeyRef.current !== key && info.bbox_display_m) {
          candidateFitKeyRef.current = key;
          fitSphereRef.current(info.bbox_display_m.center, info.bbox_display_m.radius);
        }
      })
      .catch((error: unknown) => {
        if (disposed || (error instanceof Error && error.name === 'AbortError')) return;
        reportCloudStatus({
          layer: 'vggt',
          status: 'error',
          url,
          message: error instanceof Error ? error.message : 'VGGT 候选点数据加载失败',
        });
      });
    return () => {
      disposed = true;
      controller.abort();
    };
  }, [scene, layer, retryKey, reportCloudStatus]);

  // Apply filter preset / sliders and render visible candidate points.
  useEffect(() => {
    const group = candidateGroupRef.current;
    if (!group) return undefined;
    const clearGroup = () => {
      while (group.children.length) {
        const child = group.children.pop() as THREE.Points;
        child.geometry?.dispose();
        const material = child.material as THREE.Material | THREE.Material[] | undefined;
        if (Array.isArray(material)) material.forEach((item) => item.dispose());
        else material?.dispose();
      }
    };
    const currentScene = scene;
    const info = currentScene && !currentScene.demo ? currentScene.vggt_candidates : undefined;
    const key = `${currentScene?.scene_id ?? currentScene?.scene_dir ?? ''}`;
    const decoded = candidateDecodedRef.current;
    if (layer !== 'vggt' || !info || !info.enabled || !info.count || !decoded || decoded.key !== key) {
      clearGroup();
      if (host.current) host.current.dataset.vggtVisible = '0';
      return undefined;
    }
    clearGroup();
    const data = decoded.data;
    const otherCols = Math.max(1, Number(info.other_view_columns || info.frames - 1 || 1));
    let buffers = candidateBuffersRef.current;
    if (!buffers || buffers.capacity !== data.count) {
      buffers = {
        capacity: data.count,
        mainPos: new Float32Array(data.count * 3),
        mainCol: new Uint8Array(data.count * 3),
        singlePos: new Float32Array(data.count * 3),
        singleCol: new Uint8Array(data.count * 3),
        conflictPos: new Float32Array(data.count * 3),
        conflictCol: new Uint8Array(data.count * 3),
      };
      candidateBuffersRef.current = buffers;
    }
    const tolCode = Math.round(Math.min(1, Math.max(0, vggtFilter.tolerance)) * 65534);
    const minSupport = Math.max(0, Math.round(vggtFilter.minSupport));
    const minNeighbors = Math.max(0, Math.round(vggtFilter.minNeighbors));
    let mainCount = 0;
    let singleCount = 0;
    let conflictCount = 0;
    let isolatedDropped = 0;
    const { xyz, rgb, density, errs } = data;
    for (let i = 0; i < data.count; i += 1) {
      if (density[i] < minNeighbors) {
        isolatedDropped += 1;
        continue;
      }
      let observed = 0;
      let support = 0;
      const base = i * otherCols;
      for (let k = 0; k < otherCols; k += 1) {
        const code = errs[base + k];
        if (code !== 65535) {
          observed += 1;
          if (code <= tolCode) support += 1;
        }
      }
      if (minSupport >= 1 && support < minSupport) continue;
      const src = i * 3;
      let pos: Float32Array;
      let col: Uint8Array;
      let dst: number;
      if (support >= 1) {
        pos = buffers.mainPos;
        col = buffers.mainCol;
        dst = mainCount * 3;
        mainCount += 1;
      } else if (observed === 0) {
        pos = buffers.singlePos;
        col = buffers.singleCol;
        dst = singleCount * 3;
        singleCount += 1;
      } else {
        pos = buffers.conflictPos;
        col = buffers.conflictCol;
        dst = conflictCount * 3;
        conflictCount += 1;
      }
      pos[dst] = xyz[src];
      pos[dst + 1] = xyz[src + 1];
      pos[dst + 2] = xyz[src + 2];
      if (pos === buffers.conflictPos) {
        col[dst] = Math.round(rgb[src] * 0.3 + 255 * 0.7);
        col[dst + 1] = Math.round(rgb[src + 1] * 0.3 + 132 * 0.7);
        col[dst + 2] = Math.round(rgb[src + 2] * 0.3 + 64 * 0.7);
      } else {
        col[dst] = rgb[src];
        col[dst + 1] = rgb[src + 1];
        col[dst + 2] = rgb[src + 2];
      }
    }
    const radius = Number(info.bbox_display_m?.radius ?? 2);
    const pointSize = Math.max(radius / 240, 0.0024);
    const singleOpacity = Math.max(0.1, Math.min(0.8, Number(info.presets?.find((preset) => preset.id === 'complete')?.single_view_opacity ?? 0.3)));
    const addPointsObject = (positions: Float32Array, colors: Uint8Array, used: number, opacity: number, name: string) => {
      if (!used) return;
      const geometry = new THREE.BufferGeometry();
      geometry.setAttribute('position', new THREE.BufferAttribute(positions.subarray(0, used * 3), 3));
      geometry.setAttribute('color', new THREE.BufferAttribute(colors.subarray(0, used * 3), 3, true));
      geometry.computeBoundingSphere();
      const material = new THREE.PointsMaterial({
        size: pointSize,
        vertexColors: true,
        sizeAttenuation: true,
        transparent: opacity < 1,
        opacity,
        depthWrite: opacity >= 1,
      });
      const points = new THREE.Points(geometry, material);
      points.name = name;
      group.add(points);
    };
    addPointsObject(buffers.mainPos, buffers.mainCol, mainCount, 1, 'vggt-candidate-supported');
    addPointsObject(buffers.singlePos, buffers.singleCol, singleCount, singleOpacity, 'vggt-candidate-single');
    addPointsObject(buffers.conflictPos, buffers.conflictCol, conflictCount, 0.55, 'vggt-candidate-conflict');
    const stats: VggtStats = {
      visible: mainCount + singleCount + conflictCount,
      total: data.count,
      supported: mainCount,
      single: singleCount,
      conflict: conflictCount,
      isolatedDropped,
    };
    onVggtStatsRef.current(stats);
    if (host.current) {
      host.current.dataset.vggtVisible = String(stats.visible);
      host.current.dataset.vggtPreset = vggtFilter.preset;
    }
    reportCloudStatus({ layer: 'vggt', status: 'ready', url: `${API}/api/scene/vggt-candidates/data` });
    return () => {
      clearGroup();
    };
  }, [scene, layer, vggtFilter, candidateVersion, reportCloudStatus]);

  // Build simplified gear bench models (source labelled separately from IRIS assets).
  useEffect(() => {
    const gearRoot = gearRootRef.current;
    if (!gearRoot) return undefined;
    const oldItems = Object.values(gearItemsRef.current);
    oldItems.forEach((item) => disposeObject3D(item.group));
    gearItemsRef.current = {};
    while (gearRoot.children.length) gearRoot.remove(gearRoot.children[0]);
    if (!scene || scene.demo || !gearDevices.length) {
      gearRoot.visible = false;
      return undefined;
    }
    gearRoot.visible = true;
    gearDevices.forEach((device) => {
      const radius = Math.max(Number(device.radius_m ?? 0.34), 0.05);
      const teeth = Math.max(6, Math.min(64, Math.round(Number(device.teeth ?? 14))));
      const group = new THREE.Group();
      const anchor = Array.isArray(device.anchor_display) ? device.anchor_display : [0, 0, 0];
      group.position.set(Number(anchor[0] ?? 0), Number(anchor[1] ?? 0), Number(anchor[2] ?? 0));
      group.userData.gearDeviceId = device.id;
      const axisRaw = Array.isArray(device.rotation_axis) ? device.rotation_axis : [0, 0, 1];
      const axis = new THREE.Vector3(Number(axisRaw[0] ?? 0), Number(axisRaw[1] ?? 0), Number(axisRaw[2] ?? 1));
      if (axis.lengthSq() < 1e-6) axis.set(0, 0, 1);
      axis.normalize();
      group.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), axis);
      const bodyMat = new THREE.MeshStandardMaterial({ color: '#6f939a', roughness: 0.55, metalness: 0.35, transparent: true, opacity: 0.62, depthWrite: false });
      const toothMat = new THREE.MeshStandardMaterial({ color: '#5d7f87', roughness: 0.62, metalness: 0.35, transparent: true, opacity: 0.62, depthWrite: false });
      const hubMat = new THREE.MeshStandardMaterial({ color: '#b7c9cc', roughness: 0.4, metalness: 0.6, transparent: true, opacity: 0.72, depthWrite: false });
      const markerMat = new THREE.MeshStandardMaterial({ color: '#ff9f43', roughness: 0.35, metalness: 0.2, emissive: '#ff8c1a', emissiveIntensity: 0.45 });
      const mountMat = new THREE.MeshStandardMaterial({ color: '#263942', roughness: 0.8, metalness: 0.2, transparent: true, opacity: 0.55, depthWrite: false });
      const rotor = new THREE.Group();
      group.add(rotor);
      const bodyGeo = new THREE.CylinderGeometry(radius * 0.62, radius * 0.62, 0.07, 36);
      bodyGeo.rotateX(Math.PI / 2);
      rotor.add(new THREE.Mesh(bodyGeo, bodyMat));
      const toothGeo = new THREE.BoxGeometry(radius * 0.26, radius * 0.14, 0.07);
      for (let index = 0; index < teeth; index += 1) {
        const angle = (Math.PI * 2 * index) / teeth;
        const tooth = new THREE.Mesh(toothGeo, toothMat);
        tooth.position.set(Math.cos(angle) * radius * 0.86, Math.sin(angle) * radius * 0.86, 0);
        tooth.rotation.z = angle;
        rotor.add(tooth);
      }
      const hubGeo = new THREE.CylinderGeometry(radius * 0.2, radius * 0.2, 0.12, 24);
      hubGeo.rotateX(Math.PI / 2);
      rotor.add(new THREE.Mesh(hubGeo, hubMat));
      const markerOffset = THREE.MathUtils.degToRad(Number(device.marker_angle_offset_deg ?? 0));
      const marker = new THREE.Mesh(new THREE.BoxGeometry(radius * 0.18, radius * 0.12, 0.09), markerMat);
      marker.position.set(Math.cos(markerOffset) * radius * 0.72, Math.sin(markerOffset) * radius * 0.72, 0.01);
      rotor.add(marker);
      const base = new THREE.Mesh(new THREE.BoxGeometry(radius * 0.9, radius * 0.24, 0.18), mountMat);
      base.position.set(0, -radius * 1.42, -0.1);
      group.add(base);
      const column = new THREE.Mesh(new THREE.BoxGeometry(radius * 0.28, radius * 1.2, 0.16), mountMat);
      column.position.set(0, -radius * 0.85, -0.14);
      group.add(column);
      const glow = new THREE.Mesh(
        new THREE.TorusGeometry(radius * 1.02, radius * 0.028, 8, 48),
        new THREE.MeshBasicMaterial({ color: '#ff5f57', transparent: true, opacity: 0.9, depthTest: false, depthWrite: false }),
      );
      glow.visible = false;
      glow.renderOrder = 20;
      group.add(glow);
      const canvas = document.createElement('canvas');
      canvas.width = 256;
      canvas.height = 64;
      const ctx = canvas.getContext('2d');
      let label: THREE.Sprite | null = null;
      if (ctx) {
        ctx.fillStyle = 'rgba(6,16,24,0.82)';
        ctx.fillRect(0, 0, 256, 64);
        ctx.strokeStyle = '#e2af62';
        ctx.lineWidth = 3;
        ctx.strokeRect(1.5, 1.5, 253, 61);
        ctx.fillStyle = '#e8f4f5';
        ctx.font = 'bold 24px sans-serif';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText(device.id, 128, 33);
        const texture = new THREE.CanvasTexture(canvas);
        const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: texture, transparent: true, depthTest: false }));
        sprite.position.set(0, radius * 1.42, 0.05);
        sprite.scale.set(0.48, 0.12, 1);
        sprite.visible = false;
        group.add(sprite);
        label = sprite;
      }
      group.traverse((child) => { child.userData.gearDeviceId = device.id; });
      gearRoot.add(group);
      gearItemsRef.current[device.id] = {
        group,
        rotor,
        bodyMats: [bodyMat, toothMat, hubMat],
        markerMat,
        glow,
        label,
        radius,
        lastHighlight: null,
      };
    });
    return () => undefined;
  }, [scene, gearDevices]);

  useEffect(() => {
    if (!gearFocus) return;
    const item = gearItemsRef.current[gearFocus.deviceId];
    if (!item) return;
    const target = item.group.position.clone();
    const offset = new THREE.Vector3(item.radius * 2.6, item.radius * 1.7, item.radius * 3.4);
    focusCameraRef.current(target, offset, 0.08);
  }, [gearFocus]);

  useEffect(() => {
    const controls = controlsRef.current;
    if (!controls) return;
    controls.autoRotate = autoRotate;
    controls.autoRotateSpeed = 0.9;
  }, [autoRotate]);

  useEffect(() => {
    if (scene?.demo) {
      const camera = cameraRef.current;
      const controls = controlsRef.current;
      if (camera && controls) {
        cancelFocusAnimation();
        camera.position.set(6.6, 5.2, 8.5);
        controls.target.set(0, 1, 0);
        controls.update();
      }
      return;
    }
    if (activeGeometryRef.current) fitGeometryRef.current(activeGeometryRef.current);
  }, [resetKey, scene, cancelFocusAnimation]);

  useEffect(() => {
    const camera = cameraRef.current;
    const controls = controlsRef.current;
    const markerGroup = markersRef.current;
    const currentScene = sceneRef.current;
    const alert = selectedRef.current;
    cancelFocusAnimation();
    if (markerGroup) markerGroup.clear();
    if (!camera || !controls || !markerGroup || !currentScene) return undefined;
    const addMarker = (position: THREE.Vector3, radius: number, color: string) => {
      const sphere = new THREE.Mesh(new THREE.SphereGeometry(radius, 18, 18), new THREE.MeshBasicMaterial({ color }));
      sphere.position.copy(position);
      markerGroup.add(sphere);
      const ring = new THREE.Mesh(new THREE.TorusGeometry(radius * 1.9, radius * 0.22, 8, 32), new THREE.MeshBasicMaterial({ color }));
      ring.position.copy(position);
      markerGroup.add(ring);
      const light = new THREE.PointLight(color, 14, radius * 22);
      light.position.copy(position);
      markerGroup.add(light);
    };
    const addLabel = (position: THREE.Vector3, text: string, color: string, offset: THREE.Vector3) => {
      const canvas = document.createElement('canvas');
      canvas.width = 256;
      canvas.height = 64;
      const ctx = canvas.getContext('2d');
      if (!ctx) return;
      ctx.fillStyle = 'rgba(6,16,24,0.84)';
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.strokeStyle = color;
      ctx.lineWidth = 3;
      ctx.strokeRect(1.5, 1.5, canvas.width - 3, canvas.height - 3);
      ctx.fillStyle = '#e8f4f5';
      ctx.font = 'bold 24px sans-serif';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(text, canvas.width / 2, canvas.height / 2 + 1);
      const texture = new THREE.CanvasTexture(canvas);
      const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: texture, transparent: true, depthTest: false }));
      sprite.position.copy(position).add(offset);
      sprite.scale.set(0.42, 0.105, 1);
      markerGroup.add(sprite);
    };
    const startFocusAnimation = (target: THREE.Vector3, offset: THREE.Vector3, speed = 0.055) => {
      cancelFocusAnimation();
      const token = animationTokenRef.current;
      const start = camera.position.clone();
      const startTarget = controls.target.clone();
      const from = target.clone().add(offset);
      camera.near = Math.max(Math.min(camera.near, offset.length() * 0.05), 0.001);
      camera.far = Math.max(camera.far, offset.length() * 20, 200);
      camera.updateProjectionMatrix();
      // Keep orbit limits usable around the focused marker as well.
      controls.maxDistance = Math.max(controls.maxDistance, offset.length() * 4);
      let t = 0;
      const animate = () => {
        if (token !== animationTokenRef.current) return;
        t = Math.min(1, t + speed);
        const ease = 1 - (1 - t) ** 3;
        camera.position.lerpVectors(start, from, ease);
        controls.target.copy(startTarget).lerp(target, ease);
        if (t < 1) {
          animationRef.current = requestAnimationFrame(animate);
        } else {
          animationRef.current = null;
        }
      };
      animationRef.current = requestAnimationFrame(animate);
    };
    const cleanup = () => {
      cancelFocusAnimation();
      markerGroup.clear();
    };
    if (!alert) return cleanup;
    const recordLayer = recordLayerOf(alert);
    // A record only renders in the layer that matches its coordinate space.
    if (recordLayer !== layerRef.current) return cleanup;
    // Wait until the matching cloud finished loading AND camera range was set.
    if (!cloudState || cloudState.layer !== layerRef.current || cloudState.status !== 'ready') {
      return cleanup;
    }
    if (currentScene.demo) {
      const device = currentScene.devices.find((item) => item.id === alert.device_id);
      if (!device) return cleanup;
      const target = new THREE.Vector3(...device.position);
      addMarker(target, 0.12, '#ff625c');
      startFocusAnimation(target, new THREE.Vector3(3.9, 2.4, 4.1));
      return cleanup;
    }
    if (recordLayer === 'lidar') {
      if (!alert.details?.two_view) return cleanup;
      const twoView = alert.details.two_view as Record<string, any>;
      const hitA = twoView.hit_a as Record<string, any> | undefined;
      const hitB = twoView.hit_b as Record<string, any> | undefined;
      const fused = twoView.fused as Record<string, any> | undefined;
      const pA = (hitA?.point_display_m as number[] | undefined)
        ?? irisToDisplay(hitA?.point_iris_m, currentScene);
      const pB = (hitB?.point_display_m as number[] | undefined)
        ?? irisToDisplay(hitB?.point_iris_m, currentScene);
      const pF = (fused?.point_display_m as number[] | undefined)
        ?? irisToDisplay(fused?.point_iris_m, currentScene);
      if (pA) {
        const pos = new THREE.Vector3(pA[0], pA[1], pA[2]);
        addMarker(pos, 0.07, '#ff5f57');
        addLabel(pos, 'A 独立落点', '#ff5f57', new THREE.Vector3(-0.36, 0.18, 0));
      }
      if (pB) {
        const pos = new THREE.Vector3(pB[0], pB[1], pB[2]);
        addMarker(pos, 0.04, '#35d5ff');
        addLabel(pos, 'B 独立落点', '#35d5ff', new THREE.Vector3(0.36, 0.18, 0));
      }
      if (pA && pB) {
        const lineGeometry = new THREE.BufferGeometry().setFromPoints([
          new THREE.Vector3(pA[0], pA[1], pA[2]),
          new THREE.Vector3(pB[0], pB[1], pB[2]),
        ]);
        markerGroup.add(new THREE.Line(lineGeometry, new THREE.LineBasicMaterial({ color: '#bfe9f2' })));
      }
      if (pF) {
        const pos = new THREE.Vector3(pF[0], pF[1], pF[2]);
        const ring = new THREE.Mesh(
          new THREE.TorusGeometry(0.19, 0.012, 10, 40),
          new THREE.MeshBasicMaterial({ color: '#ffd34d' }),
        );
        ring.position.copy(pos);
        markerGroup.add(ring);
        const core = new THREE.Mesh(
          new THREE.SphereGeometry(0.028, 14, 14),
          new THREE.MeshBasicMaterial({ color: '#ffd34d' }),
        );
        core.position.copy(pos);
        markerGroup.add(core);
        const fusedLight = new THREE.PointLight('#ffd34d', 10, 6);
        fusedLight.position.copy(pos);
        markerGroup.add(fusedLight);
        addLabel(pos, '融合标记', '#ffd34d', new THREE.Vector3(0, -0.24, 0));
      }
      const targetSource = pF ?? (pA && pB ? [(pA[0] + pB[0]) / 2, (pA[1] + pB[1]) / 2, (pA[2] + pB[2]) / 2] : pA ?? pB);
      if (targetSource) {
        startFocusAnimation(
          new THREE.Vector3(targetSource[0], targetSource[1], targetSource[2]),
          new THREE.Vector3(1.9, 1.05, 2.05),
          0.07,
        );
      }
      return cleanup;
    }
    if (recordLayer === 'vggt') {
      if (layerRef.current !== 'vggt') return cleanup;
      const x = asNumber(alert.x);
      const y = asNumber(alert.y);
      const z = asNumber(alert.z);
      if (x == null || y == null || z == null) return cleanup;
      const target = new THREE.Vector3(x, y, z);
      const radius = Math.max(fitRadiusRef.current, 0.05);
      addMarker(target, radius * 0.018, '#ff6b63');
      startFocusAnimation(
        target,
        new THREE.Vector3(radius * 0.55, radius * 0.32, radius * 0.62),
        0.055,
      );
      return cleanup;
    }
    return cleanup;
  }, [selected, focus, layer, scene, cloudState, cancelFocusAnimation]);

  return <div ref={host} className="scene-canvas" aria-label="可交互的三维设备间场景" />;
}

function KeyframeInspection({
  scene,
  cameras,
  activeFrame,
  setActiveFrame,
  selected,
  busy,
  deviceKind,
  setDeviceKind,
  note,
  setNote,
  threshold,
  setThreshold,
  onCreate,
}: {
  scene: Scene;
  cameras: CameraFrame[];
  activeFrame: number;
  setActiveFrame: (index: number) => void;
  selected: AlertRecord | null;
  busy: boolean;
  deviceKind: string;
  setDeviceKind: (kind: string) => void;
  note: string;
  setNote: (note: string) => void;
  threshold: number;
  setThreshold: (value: number) => void;
  onCreate: (x: number, y: number) => void;
}) {
  const activeCamera = cameras[activeFrame];
  const clicked = selected?.details?.clicked_pixel_image as unknown;
  const selectedFrame = asNumber(selected?.details?.frame_index);
  const marker = Array.isArray(clicked) && selectedFrame === activeFrame && clicked.length === 2
    ? { x: Number(clicked[0]), y: Number(clicked[1]), status: selected?.status ?? '' }
    : null;
  const width = activeCamera?.preprocess?.original_width ?? 1;
  const height = activeCamera?.preprocess?.original_height ?? 1;
  const kinds = ['阀门', '泵/机组', '仪表', '储罐/设备'];
  if (!activeCamera) {
    return (
      <section className="panel keyframe-panel">
        <div className="panel-head"><div><div className="eyebrow">VGGT KEYFRAME</div><h2>关键帧巡检</h2></div></div>
        <div className="no-selection"><Camera size={22} /><span>当前场景没有关键帧图像</span></div>
      </section>
    );
  }
  const yaw = activeCamera.crop_direction?.yaw_deg;
  const pitch = activeCamera.crop_direction?.pitch_deg;
  const hfov = activeCamera.crop_direction?.hfov_deg;
  return (
    <section className="panel keyframe-panel">
      <div className="panel-head">
        <div><div className="eyebrow">VGGT KEYFRAME · REAL IRIS-v2</div><h2>关键帧点击巡检</h2></div>
        <span className="quick-tag real-tag">真实数据</span>
      </div>
      <div className="keyframe-thumbs">
        {cameras.map((frame, index) => (
          <button
            key={`${frame.station ?? 'frame'}-${index}`}
            className={`keyframe-thumb ${activeFrame === index ? 'active' : ''}`}
            onClick={() => setActiveFrame(index)}
            title={`${frame.station ?? `帧 ${index}`} · 点击切换关键帧`}
          >
            <img src={`${API}/api/scene/source-image/${index}`} alt={`关键帧 ${index + 1}`} />
            <span>站 {String(index + 1).padStart(2, '0')}</span>
          </button>
        ))}
      </div>
      <div className="keyframe-meta">
        <b>{activeCamera.station ?? `关键帧 ${activeFrame + 1}`}</b>
        <small>{activeCamera.original_panorama ?? activeCamera.image}</small>
        {yaw != null && pitch != null && hfov != null && (
          <small>裁切方向 yaw {yaw.toFixed(1)}° · pitch {pitch.toFixed(1)}° · HFOV {hfov.toFixed(1)}°</small>
        )}
      </div>
      <div className="kind-row">
        {kinds.map((kind) => (
          <button key={kind} className={`kind-pill ${deviceKind === kind ? 'active' : ''}`} onClick={() => setDeviceKind(kind)}>{kind}</button>
        ))}
      </div>
      <div className="keyframe-image-wrap">
        <img
          className="keyframe-image"
          src={`${API}/api/scene/source-image/${activeFrame}`}
          alt={`VGGT 关键帧 ${activeFrame + 1}`}
          onClick={(event) => {
            if (busy) return;
            const image = event.currentTarget;
            const rect = image.getBoundingClientRect();
            const x = ((event.clientX - rect.left) / rect.width) * image.naturalWidth;
            const y = ((event.clientY - rect.top) / rect.height) * image.naturalHeight;
            if (Number.isFinite(x) && Number.isFinite(y)) onCreate(Math.round(x), Math.round(y));
          }}
        />
        {marker && (
          <span
            className={`click-marker ${marker.status === '待定位' ? 'pending' : ''}`}
            style={{ left: `${(marker.x / width) * 100}%`, top: `${(marker.y / height) * 100}%` }}
            title={`点击位置 ${marker.x.toFixed(0)}, ${marker.y.toFixed(0)} · ${marker.status}`}
          >
            <i />
          </span>
        )}
        {busy && <div className="image-busy"><LoaderCircle size={18} className="spin" /> 正在反投影定位…</div>}
      </div>
      <div className="keyframe-hint">
        <MapPin size={13} />
        <span>点击照片中的{deviceKind}位置创建巡检点；先做原图→深度图像素变换并检查边界，无有效深度时保留原图与点击位置并显示“待定位”。</span>
      </div>
      <div className="note-row">
        <input aria-label="巡检备注" placeholder="备注（可选，例如：东侧法兰阀门）" value={note} onChange={(event) => setNote(event.target.value)} />
        <label className="threshold-label" title="低于该深度置信度的点击将保留原图与点击位置并标记为待定位">
          置信度≥
          <input
            aria-label="深度置信度阈值"
            type="number"
            step="0.01"
            min="0"
            value={threshold}
            onChange={(event) => {
              const value = Number(event.target.value);
              if (Number.isFinite(value) && value >= 0) setThreshold(value);
            }}
          />
        </label>
        <span className="coord-chip">{scene.scale_status}</span>
      </div>
    </section>
  );
}

function TwoViewInspection({
  cameras,
  frameA,
  frameB,
  setFrameA,
  setFrameB,
  pixelA,
  pixelB,
  setPixelA,
  setPixelB,
  result,
  busy,
  onLoadSample,
  onSubmit,
}: {
  cameras: CameraFrame[];
  frameA: number;
  frameB: number;
  setFrameA: (value: number) => void;
  setFrameB: (value: number) => void;
  pixelA: [number, number] | null;
  pixelB: [number, number] | null;
  setPixelA: (value: [number, number] | null) => void;
  setPixelB: (value: [number, number] | null) => void;
  result: Record<string, any> | null;
  busy: boolean;
  onLoadSample: () => void;
  onSubmit: () => void;
}) {
  const cameraA = cameras[frameA];
  const cameraB = cameras[frameB];
  if (!cameraA || !cameraB) {
    return null;
  }
  const widthA = cameraA.metric_camera?.width ?? cameraA.preprocess?.original_width ?? 1024;
  const heightA = cameraA.metric_camera?.height ?? cameraA.preprocess?.original_height ?? 768;
  const widthB = cameraB.metric_camera?.width ?? cameraB.preprocess?.original_width ?? 1024;
  const heightB = cameraB.metric_camera?.height ?? cameraB.preprocess?.original_height ?? 768;
  const hitA = (result?.hit_a ?? null) as Record<string, any> | null;
  const hitB = (result?.hit_b ?? null) as Record<string, any> | null;
  const fused = (result?.fused ?? null) as Record<string, any> | null;
  const statusText = result ? String(result.status ?? '') : '';
  const statusClass = statusText === '双视角一致' ? 'green' : statusText === '双视角不一致' ? 'amber' : 'amber';
  const failures = Array.isArray(result?.failures) ? (result?.failures as string[]) : [];
  const reprojBtoA = result?.reproj_b_to_a_pixel as number[] | undefined;
  const reprojAtoB = result?.reproj_a_to_b_pixel as number[] | undefined;
  const fusedA = fused?.reproj_pixel_a as number[] | undefined;
  const fusedB = fused?.reproj_pixel_b as number[] | undefined;
  const pointText = (point: unknown) =>
    Array.isArray(point) && point.length >= 3
      ? `${Number(point[0]).toFixed(3)}, ${Number(point[1]).toFixed(3)}, ${Number(point[2]).toFixed(3)}`
      : '—';
  return (
    <section className="panel dual-panel">
      <div className="panel-head">
        <div><div className="eyebrow">TWO-VIEW METRIC CHECK</div><h2>双视角同部位定位验证</h2></div>
        <span className="quick-tag real-tag">IRIS 米制 LiDAR</span>
      </div>
      <div className="dual-frame-row">
        <label>
          <span>视角 A</span>
          <select value={frameA} onChange={(event) => setFrameA(Number(event.target.value))}>
            {cameras.map((frame, index) => (
              <option key={`a-${index}`} value={index} disabled={index === frameB}>
                {frame.station ?? `帧 ${index}`}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span>视角 B</span>
          <select value={frameB} onChange={(event) => setFrameB(Number(event.target.value))}>
            {cameras.map((frame, index) => (
              <option key={`b-${index}`} value={index} disabled={index === frameA}>
                {frame.station ?? `帧 ${index}`}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="dual-image-grid">
        <div className="dual-image-card">
          <div className="dual-image-head"><b>视角 A · {cameraA.station ?? frameA}</b><span>{pixelA ? `点击 ${pixelA[0].toFixed(1)}, ${pixelA[1].toFixed(1)}` : '点击画面选择部位'}</span></div>
          <div className="dual-image-wrap">
            <img
              src={`${API}/api/scene/source-image/${frameA}`}
              alt={`双视角 A ${frameA + 1}`}
              onClick={(event) => {
                if (busy) return;
                const image = event.currentTarget;
                const rect = image.getBoundingClientRect();
                const x = ((event.clientX - rect.left) / rect.width) * image.naturalWidth;
                const y = ((event.clientY - rect.top) / rect.height) * image.naturalHeight;
                if (Number.isFinite(x) && Number.isFinite(y)) setPixelA([Math.round(x * 100) / 100, Math.round(y * 100) / 100]);
              }}
            />
            {pixelA && (
              <span className="click-marker dual-a" style={{ left: `${(pixelA[0] / widthA) * 100}%`, top: `${(pixelA[1] / heightA) * 100}%` }} title={`A 点击 ${pixelA[0]}, ${pixelA[1]}`}><i /></span>
            )}
            {reprojBtoA && (
              <span className="dual-cross dual-b" style={{ left: `${(reprojBtoA[0] / widthA) * 100}%`, top: `${(reprojBtoA[1] / heightA) * 100}%` }} title={`B 候选点重投影到 A：${reprojBtoA[0]}, ${reprojBtoA[1]}`}>B</span>
            )}
            {fusedA && (
              <span className="dual-cross dual-fused" style={{ left: `${(fusedA[0] / widthA) * 100}%`, top: `${(fusedA[1] / heightA) * 100}%` }} title={`融合点重投影到 A：${fusedA[0]}, ${fusedA[1]}`}>F</span>
            )}
          </div>
        </div>
        <div className="dual-image-card">
          <div className="dual-image-head"><b>视角 B · {cameraB.station ?? frameB}</b><span>{pixelB ? `点击 ${pixelB[0].toFixed(1)}, ${pixelB[1].toFixed(1)}` : '点击同一物理部位'}</span></div>
          <div className="dual-image-wrap">
            <img
              src={`${API}/api/scene/source-image/${frameB}`}
              alt={`双视角 B ${frameB + 1}`}
              onClick={(event) => {
                if (busy) return;
                const image = event.currentTarget;
                const rect = image.getBoundingClientRect();
                const x = ((event.clientX - rect.left) / rect.width) * image.naturalWidth;
                const y = ((event.clientY - rect.top) / rect.height) * image.naturalHeight;
                if (Number.isFinite(x) && Number.isFinite(y)) setPixelB([Math.round(x * 100) / 100, Math.round(y * 100) / 100]);
              }}
            />
            {pixelB && (
              <span className="click-marker dual-b" style={{ left: `${(pixelB[0] / widthB) * 100}%`, top: `${(pixelB[1] / heightB) * 100}%` }} title={`B 点击 ${pixelB[0]}, ${pixelB[1]}`}><i /></span>
            )}
            {reprojAtoB && (
              <span className="dual-cross dual-a" style={{ left: `${(reprojAtoB[0] / widthB) * 100}%`, top: `${(reprojAtoB[1] / heightB) * 100}%` }} title={`A 候选点重投影到 B：${reprojAtoB[0]}, ${reprojAtoB[1]}`}>A</span>
            )}
            {fusedB && (
              <span className="dual-cross dual-fused" style={{ left: `${(fusedB[0] / widthB) * 100}%`, top: `${(fusedB[1] / heightB) * 100}%` }} title={`融合点重投影到 B：${fusedB[0]}, ${fusedB[1]}`}>F</span>
            )}
          </div>
        </div>
      </div>
      <div className="dual-actions">
        <button className="tool-button" onClick={onLoadSample} disabled={busy} title="填入已验证的 1018/1019 红色立柱同部位样本像素">载入同部位样本</button>
        <button className="primary-action" onClick={onSubmit} disabled={busy || !pixelA || !pixelB}>
          {busy ? <><LoaderCircle size={14} className="spin" /> 正在独立求交与校验…</> : <><ShieldCheck size={14} /> 执行双视角定位验证</>}
        </button>
      </div>
      <div className="keyframe-hint">
        <MapPin size={13} />
        <span>两个视角分别从各自点击像素发射米制射线，独立搜索最近可见深度层并拟合局部平面；先得到两个独立落点，再做间距/法向/互重投影一致性检查与表面融合。</span>
      </div>
      {result && (
        <div className="dual-result">
          <div className="dual-status-row">
            <span className={`result-badge ${statusClass}`}><i />{statusText || '校验结果'}</span>
            <b>落点差 {result.gap_mm != null ? `${Number(result.gap_mm).toFixed(2)} mm` : '—'}</b>
            <small>阈值 ≤ {Number(result.thresholds?.max_gap_mm ?? 40).toFixed(0)} mm</small>
          </div>
          {hitA && (
            <div className="dual-candidate-card a">
              <b>融合前独立落点 A</b>
              <span>{hitA.ok ? pointText(hitA.point_iris_m) : String(hitA.reason ?? '未命中')}</span>
              <small>质量 {hitA.quality != null ? Number(hitA.quality).toFixed(2) : '—'} · 重投影误差 {result.cross_reproj_b_to_a_px != null ? `${Number(result.cross_reproj_b_to_a_px).toFixed(1)} px (B→A)` : '—'}</small>
            </div>
          )}
          {hitB && (
            <div className="dual-candidate-card b">
              <b>融合前独立落点 B</b>
              <span>{hitB.ok ? pointText(hitB.point_iris_m) : String(hitB.reason ?? '未命中')}</span>
              <small>质量 {hitB.quality != null ? Number(hitB.quality).toFixed(2) : '—'} · 重投影误差 {result.cross_reproj_a_to_b_px != null ? `${Number(result.cross_reproj_a_to_b_px).toFixed(1)} px (A→B)` : '—'}</small>
            </div>
          )}
          <div className="detail-table">
            <div><span>两视角落点间距</span><b>{result.gap_mm != null ? `${Number(result.gap_mm).toFixed(2)} mm` : '—'}</b></div>
            <div><span>局部表面法向夹角</span><b>{result.normal_angle_deg != null ? `${Number(result.normal_angle_deg).toFixed(1)}°` : '—'}</b></div>
            <div><span>双向重投影误差</span><b>{result.cross_reproj_a_to_b_px != null ? `${Number(result.cross_reproj_a_to_b_px).toFixed(1)}` : '—'} / {result.cross_reproj_b_to_a_px != null ? `${Number(result.cross_reproj_b_to_a_px).toFixed(1)}` : '—'} px</b></div>
            {fused && (
              <>
                <div><span>融合标记（IRIS 米制）</span><b>{pointText(fused.point_iris_m)}</b></div>
                <div><span>融合点回贴表面距离</span><b>{fused.snap_to_surface_mm != null ? `${Number(fused.snap_to_surface_mm).toFixed(2)} mm` : '—'}</b></div>
                <div><span>融合点重投影误差</span><b>{fused.reproj_error_a_px != null ? Number(fused.reproj_error_a_px).toFixed(2) : '—'} / {fused.reproj_error_b_px != null ? Number(fused.reproj_error_b_px).toFixed(2) : '—'} px</b></div>
              </>
            )}
          </div>
          {failures.length > 0 && (
            <ul className="dual-failures">
              {failures.map((item) => <li key={item}>{item}</li>)}
            </ul>
          )}
          {Array.isArray(result.third_view_checks) && result.third_view_checks.length > 0 && (
            <div className="dual-third">
              {(result.third_view_checks as Record<string, any>[]).map((check) => (
                <div key={`third-${check.frame_index}`}>
                  <b>第三视角复核 · {String(check.station ?? check.frame_index)}</b>
                  <small>
                    {check.visible ? '可见' : '不可见'} · 投影 {Array.isArray(check.projected_pixel) ? check.projected_pixel.join(', ') : '—'}
                    {check.reproj_error_px != null ? ` · 参考误差 ${Number(check.reproj_error_px).toFixed(1)} px` : ''}
                    {check.reason ? ` · ${String(check.reason)}` : ''}
                  </small>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  );
}

function EvidenceDetail({
  selected,
  onReview,
}: {
  selected: AlertRecord;
  onReview?: (recordId: string, status: '待复核' | '已完成') => Promise<void>;
}) {
  const details = selected.details ?? {};
  const frameIndex = asNumber(details.frame_index);
  const clicked = details.clicked_pixel_image;
  const hasClick = Array.isArray(clicked) && clicked.length === 2;
  const preprocess = (details.pixel_transform ?? {}) as Preprocess;
  const width = preprocess.original_width ?? 1;
  const height = preprocess.original_height ?? 1;
  const isKeyframe = frameIndex != null;
  const isGear = details.layer === 'gear' || Boolean(details.gear);
  const gear = (details.gear ?? {}) as Record<string, any>;
  const gearEvidence = (gear.evidence ?? {}) as { frames?: { label?: string; t?: number; path: string }[]; composite?: string | null; time_range_s?: [number, number | null]; alert_time_s?: number; recovery_time_s?: number | null };
  const accuracy = (details.accuracy ?? {}) as Record<string, any>;
  const selfCheck = (details.synthetic_self_check ?? null) as Record<string, any> | null;
  const dual = (details.two_view ?? null) as Record<string, any> | null;
  const isDual = Boolean(dual);
  const mediaUrl = (path: string) => (/^(https?:)?\/\//.test(path) || path.startsWith('/') ? path : `${API}/${path}`);
  const imageUrl = isKeyframe ? `${API}/api/scene/source-image/${frameIndex}` : mediaUrl(String(selected.evidence_path ?? ''));
  const located = selected.x != null && selected.y != null && selected.z != null;
  const statusClass = isGear
    ? selected.status === '正常'
      ? 'green'
      : 'amber'
    : selected.status === '已定位' || selected.status === '正常' || selected.status === '双视角一致'
      ? 'green'
      : selected.status === '待定位' || selected.status === '双视角不一致'
        ? 'amber'
        : '';
  const coords = located
    ? `${selected.x!.toFixed(3)}, ${selected.y!.toFixed(3)}, ${selected.z!.toFixed(3)}`
    : '无三维坐标';
  const pointText = (point: unknown) =>
    Array.isArray(point) && point.length >= 3
      ? `${Number(point[0]).toFixed(3)}, ${Number(point[1]).toFixed(3)}, ${Number(point[2]).toFixed(3)}`
      : '—';
  const dualHitA = (dual?.hit_a ?? null) as Record<string, any> | null;
  const dualHitB = (dual?.hit_b ?? null) as Record<string, any> | null;
  const dualFused = (dual?.fused ?? null) as Record<string, any> | null;
  const dualFailures = Array.isArray(dual?.failures) ? (dual?.failures as string[]) : [];
  return (
    <section className="panel detail-panel">
      <div className="panel-head detail-head">
        <div><div className="eyebrow">INSPECTION EVIDENCE</div><h2>巡检记录详情</h2></div>
      </div>
      <div className="evidence-content">
        <div className="evidence-image-wrap">
          <img src={imageUrl} alt="巡检图像证据" />
          {isKeyframe && hasClick && (
            <span
              className={`click-marker small ${selected.status === '待定位' ? 'pending' : ''}`}
              style={{ left: `${(Number(clicked[0]) / width) * 100}%`, top: `${(Number(clicked[1]) / height) * 100}%` }}
            ><i /></span>
          )}
          <span className="image-label">{isGear ? 'GEAR VIDEO EVIDENCE' : isKeyframe ? 'VGGT KEYFRAME / CLICK' : isDual ? 'TWO-VIEW EVIDENCE / A | B' : 'EVIDENCE / OVERLAY'}</span>
          <button className="image-open" onClick={() => window.open(imageUrl, '_blank')} title="打开原图"><Maximize2 size={13} /></button>
        </div>
        <div className="original-link">
          <span>{isGear ? '异常前后证据帧' : '原始图像'}</span>
          <button onClick={() => window.open(imageUrl, '_blank')}>打开原图 <ChevronRight size={12} /></button>
        </div>
        <div className="evidence-title-row">
          <div><div className="evidence-device">{selected.device_id}</div><h3>{selected.anomaly_type}</h3></div>
          <span className={`result-badge ${statusClass}`}><i />{selected.status}</span>
        </div>
        <p className="evidence-note">
          {isGear
            ? `${selected.device_id} · ${String(gear.alert_type ?? selected.status)} 持续告警，视频 ${String(gear.video_label ?? '—')}（${String(gear.video_source ?? '—')}）`
            : isDual
              ? String(dual?.reason ?? details.reason ?? '双视角米制定位记录')
              : String(details.localization ?? '真实 VGGT 关键帧点击巡检记录')}
          {details.note ? ` · 备注：${String(details.note)}` : ''}
        </p>
        <div className="metric-grid">
          <div className="metric-card">
            <small>{isGear ? '告警类型' : isKeyframe ? '关键帧' : isDual ? '定位方式' : '采集时间'}</small>
            <b>{isGear ? String(gear.alert_type ?? selected.status) : isKeyframe ? `#${Number(frameIndex) + 1}` : isDual ? '双视角独立落点' : fmtTime(selected.captured_at)}</b>
          </div>
          <div className="metric-card">
            <small>{isGear ? '复核状态' : located ? '定位状态' : '降级状态'}</small>
            <b>{isGear ? selected.review_status : located ? '已定位' : selected.status}</b>
          </div>
        </div>
        <div className="location-row"><span><MapPin size={14} />{isGear ? '台架锚点 / scene_id' : isDual ? '融合三维坐标（米制）' : '三维坐标'}</span><b className={located ? '' : 'pending-text'}>{isGear ? `${coords} · ${String(details.scene_id ?? '—')}` : coords}</b></div>
        {isGear && (
          <>
            <div className="detail-table">
              <div><span>告警类型</span><b>{String(gear.alert_type ?? selected.status)}</b></div>
              <div><span>时间区间（视频时间轴）</span><b>{gear.onset_time_s != null ? `${Number(gear.onset_time_s).toFixed(2)}s` : '—'} 开始 · {gear.alert_time_s != null ? `${Number(gear.alert_time_s).toFixed(2)}s 告警` : '—'} · {gear.recovery_time_s != null ? `${Number(gear.recovery_time_s).toFixed(2)}s 恢复` : '未恢复'}</b></div>
              <div><span>测量转速（事件中位）</span><b>{gear.measured_rpm != null ? `${Number(gear.measured_rpm).toFixed(2)} rpm` : '—'}{gear.measured_rpm_min != null && gear.measured_rpm_max != null ? `（${Number(gear.measured_rpm_min).toFixed(2)}–${Number(gear.measured_rpm_max).toFixed(2)}）` : ''}</b></div>
              <div><span>目标转速</span><b>{gear.target_rpm != null ? `${Number(gear.target_rpm).toFixed(1)} rpm` : '—'}</b></div>
              <div><span>方向</span><b>{String(gear.direction ?? '—')}</b></div>
              <div><span>判定阈值</span><b>{gear.thresholds ? `偏差 ±${(Number(gear.thresholds.deviation_ratio) * 100).toFixed(0)}% 持续 ${Number(gear.thresholds.deviation_duration_s)}s；停止 ≤${Number(gear.thresholds.stop_rpm_eps)} rpm 持续 ${Number(gear.thresholds.stop_duration_s)}s` : '—'}</b></div>
              <div><span>运行 / 视频</span><b>{String(gear.run_id ?? '—')} · {String(gear.video_id ?? '—')}</b></div>
              <div><span>复核状态</span><b>{selected.review_status}</b></div>
              <div><span>设备 / 数据来源</span><b>{selected.device_id} · {selected.source}</b></div>
              <div><span>坐标系 / scene_id</span><b>{String(details.coordinate_system ?? '—')} · {String(details.scene_id ?? '—')}</b></div>
              <div><span>独立参考转速</span><b>{accuracy.independent_reference_supplied && accuracy.reference_rpm_error ? `中位误差 ${Number(accuracy.reference_rpm_error.median_abs_error_rpm).toFixed(3)} rpm` : '未提供（绝对精度字段留空，待实测）'}</b></div>
            </div>
          </>
        )}
        {isGear && (
          <>
            {Array.isArray(gearEvidence.frames) && gearEvidence.frames.length > 0 && (
              <div className="evidence-frame-list">
                {gearEvidence.frames.map((frame, index) => (
                  <a key={`${frame.label ?? index}-${frame.path}`} href={mediaUrl(frame.path)} target="_blank" rel="noreferrer">
                    <img src={mediaUrl(frame.path)} alt={frame.label ?? '证据帧'} />
                    <span>{frame.label ?? `帧 ${index + 1}`}{frame.t != null ? ` · ${Number(frame.t).toFixed(2)}s` : ''}</span>
                  </a>
                ))}
              </div>
            )}
            {selfCheck && (
              <div className="gear-selfcheck">
                <b>{String(selfCheck.label ?? '合成指令自检（非独立参考）')}</b>
                <small>
                  误报 {String(selfCheck.false_alarm_count ?? 0)} 次（指令正常段 {String(selfCheck.false_alarm_in_command_normal_count ?? 0)}）· 漏报 {String(selfCheck.missed_alarm_count ?? 0)} 次
                  {Array.isArray(selfCheck.matched_windows) && selfCheck.matched_windows.length > 0
                    ? (selfCheck.matched_windows as Record<string, any>[]).map((item) => ` · ${String(item.type)} 告警延迟 ${String(item.detection_delay_s ?? '—')}s${item.recovery_delay_s != null ? ` / 恢复延迟 ${String(item.recovery_delay_s)}s` : ''}`).join('')
                    : ''}
                  {selfCheck.rpm_error_vs_command ? ` · 合成指令中位误差 ${String((selfCheck.rpm_error_vs_command as Record<string, any>).median_abs_error_rpm)} rpm` : ''}
                </small>
                <small className="muted">以上为合成指令曲线自检，非独立传感器参考，仅用于软件联调。</small>
              </div>
            )}
            {onReview && (
              <button
                className={`review-button ${selected.review_status === '已完成' ? 'done' : ''}`}
                onClick={() => void onReview(selected.id, selected.review_status === '已完成' ? '待复核' : '已完成')}
              >
                <Check size={14} />{selected.review_status === '已完成' ? '改回待复核' : '标记已复核'}
              </button>
            )}
          </>
        )}
        {isDual && dual && (
          <>
            <div className="detail-table">
              <div><span>最终状态</span><b>{String(dual.status ?? selected.status)}</b></div>
              <div><span>两视角独立落点间距</span><b>{dual.gap_mm != null ? `${Number(dual.gap_mm).toFixed(2)} mm` : '—'}</b></div>
              <div><span>局部表面法向夹角</span><b>{dual.normal_angle_deg != null ? `${Number(dual.normal_angle_deg).toFixed(1)}°` : '—'}</b></div>
              <div><span>双向重投影误差</span><b>{dual.cross_reproj_a_to_b_px != null ? Number(dual.cross_reproj_a_to_b_px).toFixed(2) : '—'} / {dual.cross_reproj_b_to_a_px != null ? Number(dual.cross_reproj_b_to_a_px).toFixed(2) : '—'} px</b></div>
              <div><span>视角 A 点击像素</span><b>{Array.isArray(details.clicked_pixel_a) ? `${Number(details.clicked_pixel_a[0]).toFixed(1)}, ${Number(details.clicked_pixel_a[1]).toFixed(1)}` : '—'}</b></div>
              <div><span>视角 B 点击像素</span><b>{Array.isArray(details.clicked_pixel_b) ? `${Number(details.clicked_pixel_b[0]).toFixed(1)}, ${Number(details.clicked_pixel_b[1]).toFixed(1)}` : '—'}</b></div>
              <div><span>几何来源</span><b>{String(details.geometry_source?.final_marker ?? 'IRIS 米制 LiDAR')}</b></div>
              <div><span>坐标系 / 尺度</span><b>{String(details.coordinate_system ?? 'IRIS 米制世界坐标')}</b></div>
            </div>
            <div className="detail-table dual-points-table">
              <div><span>融合前独立落点 A</span><b>{dualHitA?.ok ? pointText(dualHitA.point_iris_m) : String(dualHitA?.reason ?? '未命中')}</b></div>
              <div><span>融合前独立落点 B</span><b>{dualHitB?.ok ? pointText(dualHitB.point_iris_m) : String(dualHitB?.reason ?? '未命中')}</b></div>
              <div><span>融合点（落回局部表面）</span><b>{dualFused ? pointText(dualFused.point_iris_m) : '未生成'}</b></div>
              <div><span>融合点重投影 / 回贴</span><b>{dualFused ? `${Number(dualFused.reproj_error_a_px).toFixed(2)} / ${Number(dualFused.reproj_error_b_px).toFixed(2)} px · ${Number(dualFused.snap_to_surface_mm).toFixed(2)} mm` : '—'}</b></div>
            </div>
            {dualFailures.length > 0 && (
              <ul className="dual-failures">
                {dualFailures.map((item) => <li key={item}>{item}</li>)}
              </ul>
            )}
            {Array.isArray(details.third_view_checks) && details.third_view_checks.length > 0 && (
              <div className="dual-third">
                {(details.third_view_checks as Record<string, any>[]).map((check) => (
                  <div key={`detail-third-${check.frame_index}`}>
                    <b>第三视角复核 · {String(check.station ?? check.frame_index)}</b>
                    <small>
                      {check.visible ? '可见' : '不可见'} · 投影 {Array.isArray(check.projected_pixel) ? check.projected_pixel.join(', ') : '—'}
                      {check.reproj_error_px != null ? ` · 参考误差 ${Number(check.reproj_error_px).toFixed(1)} px` : ''}
                      {check.reason ? ` · ${String(check.reason)}` : ''}
                    </small>
                  </div>
                ))}
              </div>
            )}
            {details.vggt_baseline && (
              <div className="detail-table">
                <div><span>VGGT 对照 A（场景坐标）</span><b>{(details.vggt_baseline as any).a?.status ?? '—'} · {Array.isArray((details.vggt_baseline as any).a?.point_vggt_scene) ? (details.vggt_baseline as any).a.point_vggt_scene.map((v: number) => Number(v).toFixed(3)).join(', ') : '无'}</b></div>
                <div><span>VGGT 对照 B（场景坐标）</span><b>{(details.vggt_baseline as any).b?.status ?? '—'} · {Array.isArray((details.vggt_baseline as any).b?.point_vggt_scene) ? (details.vggt_baseline as any).b.point_vggt_scene.map((v: number) => Number(v).toFixed(3)).join(', ') : '无'}</b></div>
              </div>
            )}
          </>
        )}
        {isKeyframe && (
          <div className="detail-table">
            <div><span>原图点击像素</span><b>{hasClick ? `${Number(clicked[0]).toFixed(0)}, ${Number(clicked[1]).toFixed(0)}` : '—'}</b></div>
            <div><span>深度图像素（变换后）</span><b>{Array.isArray(details.clicked_pixel_depth) ? `${details.clicked_pixel_depth[0]}, ${details.clicked_pixel_depth[1]}` : '—'}</b></div>
            <div><span>像素变换 scale / pad</span><b>{preprocess.scale_x != null ? `${preprocess.scale_x.toFixed(3)} / ${preprocess.pad_left}` : '—'}</b></div>
            <div><span>点击处深度 / 置信度</span><b>{details.depth_value_at_click != null ? `${Number(details.depth_value_at_click).toFixed(3)} / ${details.depth_confidence_at_click != null ? Number(details.depth_confidence_at_click).toFixed(2) : '—'}` : '无有效深度'}</b></div>
            <div><span>站点 / 原全景</span><b>{String(details.keyframe_station ?? '—')} · {String(details.original_panorama ?? '—')}</b></div>
            <div><span>裁切方向</span><b>{details.crop_direction ? `yaw ${details.crop_direction.yaw_deg}° · pitch ${details.crop_direction.pitch_deg}° · HFOV ${details.crop_direction.hfov_deg}°` : '—'}</b></div>
            <div><span>坐标系 / 尺度</span><b>{String(details.coordinate_system ?? '场景坐标')} · {String(details.scale_status ?? '未校准')}</b></div>
            <div><span>来源</span><b>{selected.source}</b></div>
          </div>
        )}
      </div>
    </section>
  );
}

type RouteState = { mode: AppMode; reconstruct: ReconstructTab; motion: MotionTab; anomaly: AnomalyTab };

function parseRoute(): RouteState {
  const fallback: RouteState = { mode: 'overview', reconstruct: 'vggt', motion: 'video', anomaly: 'ir' };
  if (typeof window === 'undefined') return fallback;
  const params = new URLSearchParams(window.location.search);
  const mode = params.get('mode');
  const tab = params.get('tab');
  let next: RouteState = { ...fallback };
  if (mode === 'change' || mode === 'occupancy') next = { ...next, mode: 'anomaly', anomaly: 'occupancy' };
  else if (mode === 'thermal') next = { ...next, mode: 'anomaly', anomaly: 'thermal3d' };
  else if (mode === 'vis') next = { ...next, mode: 'anomaly', anomaly: 'vis' };
  else if (mode === 'ir') next = { ...next, mode: 'anomaly', anomaly: 'ir' };
  else if (mode === 'inspect') next = { ...next, mode: 'reconstruct', reconstruct: 'vggt' };
  else if (mode === 'rgbd') next = { ...next, mode: 'reconstruct', reconstruct: params.get('sample') === 'office' ? 'rgbd' : 'industrial' };
  else if (mode === 'industrial') next = { ...next, mode: 'reconstruct', reconstruct: 'industrial' };
  else if (mode === 'factory') next = { ...next, mode: 'reconstruct', reconstruct: 'factory' };
  else if (mode === 'motion') next = { ...next, mode: 'motion', motion: 'video' };
  else if (mode === 'gear') next = { ...next, mode: 'motion', motion: 'gear' };
  else if (mode === 'iris') next = { ...next, mode: 'motion', motion: 'iris' };
  else if (mode === 'arm') next = { ...next, mode: 'motion', motion: 'arm' };
  else if (mode === 'rh20t') next = { ...next, mode: 'motion', motion: 'rh20t' };
  else if (mode === 'reconstruct' || mode === 'motion' || mode === 'anomaly' || mode === 'overview') next = { ...next, mode };
  if (next.mode === 'reconstruct' && (tab === 'vggt' || tab === 'factory' || tab === 'industrial' || tab === 'rgbd')) next.reconstruct = tab;
  if (next.mode === 'motion' && (tab === 'video' || tab === 'gear' || tab === 'iris' || tab === 'rh20t' || tab === 'arm')) next.motion = tab;
  if (next.mode === 'anomaly') {
    if (tab === 'ir' || tab === 'vis' || tab === 'occupancy' || tab === 'thermal3d') next.anomaly = tab;
    else if (tab === 'thermal') next.anomaly = 'thermal3d';
  }
  return next;
}

function App() {
  const [scene, setScene] = useState<Scene | null>(null);
  const [records, setRecords] = useState<AlertRecord[]>([]);
  const [cameras, setCameras] = useState<CameraFrame[]>([]);
  const [selectedId, setSelectedId] = useState('');
  const [activeFrame, setActiveFrame] = useState(0);
  const defaultLayerSet = useRef(false);
  const [layer, setLayer] = useState<SceneLayer>('vggt');
  const [deviceKind, setDeviceKind] = useState('阀门');
  const [note, setNote] = useState('');
  const [threshold, setThreshold] = useState(1.0);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState('');
  const [query, setQuery] = useState('');
  const [focus, setFocus] = useState(0);
  const [resetKey, setResetKey] = useState(0);
  const [sceneViewMode, setSceneViewMode] = useState<'fit' | 'interior'>('fit');
  const [autoRotate, setAutoRotate] = useState(false);
  const loadedSceneId = scene?.scene_id ?? '';
  // A different scene starts from the overall establishing view again.
  useEffect(() => {
    setSceneViewMode('fit');
  }, [loadedSceneId]);
  const [twoFrameA, setTwoFrameA] = useState(0);
  const [twoFrameB, setTwoFrameB] = useState(1);
  const [twoPixelA, setTwoPixelA] = useState<[number, number] | null>(null);
  const [twoPixelB, setTwoPixelB] = useState<[number, number] | null>(null);
  const [twoResult, setTwoResult] = useState<Record<string, any> | null>(null);
  const [connectionError, setConnectionError] = useState<string | null>(null);
  const [apiError, setApiError] = useState<string | null>(null);
  const [cloudStatus, setCloudStatus] = useState<CloudStatus | null>(null);
  const [cloudRetryKey, setCloudRetryKey] = useState(0);
  const [pendingRetry, setPendingRetry] = useState<{ label: string; run: () => void } | null>(null);
  const [vggtFilter, setVggtFilter] = useState<VggtFilter>({ preset: 'balanced', tolerance: 0.05, minSupport: 1, minNeighbors: 20 });
  const [vggtStats, setVggtStats] = useState<VggtStats | null>(null);
  const [route] = useState(parseRoute);
  const [appMode, setAppMode] = useState<AppMode>(route.mode);
  const [reconstructTab, setReconstructTab] = useState<ReconstructTab>(route.reconstruct);
  const [motionTab, setMotionTab] = useState<MotionTab>(route.motion);
  const [anomalyTab, setAnomalyTab] = useState<AnomalyTab>(route.anomaly);

  const navigate = useCallback((mode: AppMode, options?: { tab?: string }) => {
    const tab = options?.tab;
    setAppMode(mode);
    let resolvedTab: string | undefined;
    if (mode === 'reconstruct') {
      const next = (tab === 'factory' || tab === 'industrial' || tab === 'rgbd' ? tab : 'vggt') as ReconstructTab;
      setReconstructTab(next);
      resolvedTab = next;
    } else if (mode === 'motion') {
      const next = (tab === 'gear' || tab === 'iris' || tab === 'rh20t' || tab === 'arm' ? tab : 'video') as MotionTab;
      setMotionTab(next);
      resolvedTab = next;
    } else if (mode === 'anomaly') {
      const next = (tab === 'vis' || tab === 'occupancy' || tab === 'thermal3d' || tab === 'thermal' ? (tab === 'thermal' ? 'thermal3d' : tab) : 'ir') as AnomalyTab;
      setAnomalyTab(next);
      resolvedTab = next;
    }
    if (typeof window !== 'undefined') {
      const params = new URLSearchParams();
      if (mode !== 'overview') {
        params.set('mode', mode);
        if (resolvedTab) params.set('tab', resolvedTab);
      }
      const query = params.toString();
      window.history.replaceState(null, '', `${window.location.pathname}${query ? `?${query}` : ''}`);
    }
  }, []);
  const [changeCatalog, setChangeCatalog] = useState<ChangeCatalog | null>(null);
  const [changeRuns, setChangeRuns] = useState<ChangeRunSummary[]>([]);
  const [activeChangeRun, setActiveChangeRun] = useState<ChangeRunDetail | null>(null);
  const [changeSelectedRegionId, setChangeSelectedRegionId] = useState<string | null>(null);
  const [changeView, setChangeView] = useState<ChangeViewMode>('overlay');
  const [changeFocus, setChangeFocus] = useState(0);
  const [changeResetKey, setChangeResetKey] = useState(0);
  const [changeSelection, setChangeSelection] = useState({ stationId: '', baselineId: '', rescanId: '' });
  const [changeCloudStatus, setChangeCloudStatus] = useState<Record<string, { state: string; message?: string }>>({});
  const [gearDevices, setGearDevices] = useState<GearDevice[]>([]);
  const [gearVideos, setGearVideos] = useState<GearVideo[]>([]);
  const [gearRuns, setGearRuns] = useState<GearRunSummary[]>([]);
  const [activeGearRun, setActiveGearRun] = useState<GearRunDetail | null>(null);
  const [gearSeek, setGearSeek] = useState<{ nonce: number; t: number } | null>(null);
  const [gearFocus, setGearFocus] = useState<{ deviceId: string; nonce: number } | null>(null);
  const [gearUi, setGearUi] = useState<GearDisplayState>({
    deviceId: 'GEAR-BENCH-01',
    t: 0,
    duration: 0,
    rpm: null,
    targetRpm: 30,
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
  });
  const gearPoseRef = useRef<GearPoseState>({
    deviceId: 'GEAR-BENCH-01',
    angleDeg: 0,
    highlight: false,
    status: '待机',
    rpm: null,
    targetRpm: 30,
    t: 0,
    alertType: null,
    activeEventIndex: null,
    videoId: null,
  });
  const gearSeekNonceRef = useRef(0);
  const gearFocusNonceRef = useRef(0);
  const twoFramesInitialized = useRef(false);
  const twoRequestRef = useRef<{ key: string; signature: string } | null>(null);
  const keyframeRequestRef = useRef<{ key: string; signature: string } | null>(null);
  const selected = useMemo(() => records.find((item) => item.id === selectedId) ?? null, [records, selectedId]);

  const refreshGearCatalog = useCallback(async () => {
    try {
      const [deviceResponse, videoResponse, runResponse] = await Promise.all([
        fetch(`${API}/api/gear/devices`),
        fetch(`${API}/api/gear/videos`),
        fetch(`${API}/api/gear/runs`),
      ]);
      if (deviceResponse.ok) {
        const payload = await deviceResponse.json() as { devices?: GearDevice[] } | GearDevice[];
        const list = Array.isArray(payload) ? payload : payload.devices ?? [];
        setGearDevices(list);
        if (list.length && gearPoseRef.current.deviceId !== list[0].id) {
          gearPoseRef.current = {
            ...gearPoseRef.current,
            deviceId: list[0].id,
            targetRpm: Number(list[0].target_rpm ?? gearPoseRef.current.targetRpm),
          };
        }
      }
      if (videoResponse.ok) setGearVideos(await videoResponse.json() as GearVideo[]);
      if (runResponse.ok) setGearRuns(await runResponse.json() as GearRunSummary[]);
    } catch {
      // Gear catalog failure should not break the IRIS scene workflow.
    }
  }, []);

  const refreshChangeCatalog = useCallback(async () => {
    try {
      const [catalogResponse, runsResponse] = await Promise.all([
        fetch(`${API}/api/changes/catalog`),
        fetch(`${API}/api/changes/runs`),
      ]);
      if (catalogResponse.ok) setChangeCatalog(await catalogResponse.json() as ChangeCatalog);
      if (runsResponse.ok) setChangeRuns(await runsResponse.json() as ChangeRunSummary[]);
    } catch {
      // Change catalogue failure should not break the single-period workflow.
    }
  }, []);

  const readErrorDetail = async (response: Response) => {
    try {
      const body = await response.json() as { detail?: unknown };
      return typeof body?.detail === 'string' ? body.detail : undefined;
    } catch {
      return undefined;
    }
  };

  const refresh = useCallback(async () => {
    setLoading(true);
    setPendingRetry((previous) => (previous?.label === 'refresh' ? null : previous));
    try {
      let healthResponse: Response;
      try {
        healthResponse = await fetch(`${API}/api/health`);
      } catch {
        setConnectionError('连接失败：无法访问巡检后端 /api/health，请确认后端服务已启动（缓存模式：127.0.0.1:8000）。');
        setApiError(null);
        return;
      }
      if (!healthResponse.ok) {
        setConnectionError(null);
        setApiError(apiErrorMessage(healthResponse.status, 'GET /api/health', await readErrorDetail(healthResponse)));
        return;
      }
      const sceneResponse = await fetch(`${API}/api/scene`);
      if (!sceneResponse.ok) {
        setConnectionError(null);
        setApiError(apiErrorMessage(sceneResponse.status, 'GET /api/scene', await readErrorDetail(sceneResponse)));
        return;
      }
      const sceneData = await sceneResponse.json() as Scene;
      const recordResponse = await fetch(`${API}/api/inspections`);
      if (!recordResponse.ok) {
        setConnectionError(null);
        setApiError(apiErrorMessage(recordResponse.status, 'GET /api/inspections', await readErrorDetail(recordResponse)));
        return;
      }
      const recordData = await recordResponse.json() as AlertRecord[];
      let cameraData: CameraFrame[] = [];
      if (!sceneData.demo) {
        const cameraResponse = await fetch(`${API}/api/scene/cameras`);
        if (cameraResponse.ok) {
          cameraData = await cameraResponse.json() as CameraFrame[];
        } else if (cameraResponse.status !== 404) {
          setApiError(apiErrorMessage(cameraResponse.status, 'GET /api/scene/cameras', await readErrorDetail(cameraResponse)));
        }
      }
      if (!defaultLayerSet.current) {
        setLayer(!sceneData.demo && sceneData.reference_lidar?.aligned ? 'lidar' : 'vggt');
        defaultLayerSet.current = true;
      }
      setScene(sceneData);
      setRecords(recordData);
      setCameras(cameraData);
      await Promise.all([refreshGearCatalog(), refreshChangeCatalog()]);
      setActiveFrame((previous) => Math.min(previous, Math.max(cameraData.length - 1, 0)));
      if (!twoFramesInitialized.current && cameraData.length >= 2) {
        const sample = sceneData.two_view_sample;
        if (sample && sample.frame_a < cameraData.length && sample.frame_b < cameraData.length) {
          setTwoFrameA(sample.frame_a);
          setTwoFrameB(sample.frame_b);
        } else {
          const idxA = cameraData.findIndex((camera) => String(camera.station ?? '').includes('1018'));
          const idxB = cameraData.findIndex((camera) => String(camera.station ?? '').includes('1019'));
          if (idxA >= 0 && idxB >= 0) {
            setTwoFrameA(idxA);
            setTwoFrameB(idxB);
          }
        }
        twoFramesInitialized.current = true;
      }
      setConnectionError(null);
      setApiError(null);
    } catch (error) {
      if (error instanceof TypeError) {
        setConnectionError('连接失败：网络请求中断（Failed to fetch）。请检查后端服务或代理是否可用。');
        setApiError(null);
      } else {
        setConnectionError(null);
        setApiError(`接口错误：${error instanceof Error ? error.message : '请求失败'}`);
      }
    } finally {
      setLoading(false);
    }
  }, [refreshGearCatalog, refreshChangeCatalog]);
  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => {
    const presets = scene?.vggt_candidates?.presets;
    const balanced = presets?.find((preset) => preset.id === 'balanced') ?? presets?.[0];
    if (balanced) setVggtFilter(presetToFilter(balanced));
    setVggtStats(null);
  }, [scene?.scene_id]);
  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(''), 4200);
    return () => clearTimeout(timer);
  }, [toast]);

  const openGearRun = async (runId: string): Promise<GearRunDetail | null> => {
    try {
      const response = await fetch(`${API}/api/gear/runs/${encodeURIComponent(runId)}`);
      if (!response.ok) {
        const detail = await readErrorDetail(response);
        setApiError(apiErrorMessage(response.status, 'GET /api/gear/runs', detail));
        return null;
      }
      const run = await response.json() as GearRunDetail;
      setActiveGearRun(run);
      return run;
    } catch {
      setConnectionError('连接失败：GET /api/gear/runs 不可达（Failed to fetch）。');
      setApiError(null);
      return null;
    }
  };

  const handleGearRunLoaded = (run: GearRunDetail) => {
    setActiveGearRun(run);
    const summary: GearRunSummary = {
      id: run.id,
      video_id: run.video_id,
      device_id: run.device_id,
      scene_id: run.scene_id,
      label: run.label,
      source: run.source,
      created_at: run.created_at,
      summary: run.summary,
      event_record_ids: run.event_record_ids ?? [],
      target_rpm: run.target_rpm,
    };
    setGearRuns((previous) => [summary, ...previous.filter((item) => item.id !== run.id)]);
  };

  const handleGearRecordSelect = async (record: AlertRecord) => {
    navigate('motion', { tab: 'gear' });
    const gear = record.details?.gear as Record<string, any> | undefined;
    setGearFocus({ deviceId: record.device_id, nonce: ++gearFocusNonceRef.current });
    const runId = typeof gear?.run_id === 'string' ? gear.run_id : null;
    if (!runId) return;
    const run = activeGearRun?.id === runId ? activeGearRun : await openGearRun(runId);
    if (!run) return;
    setActiveGearRun(run);
    const event =
      run.events.find((item) => item.record_id === record.id) ??
      run.events.find((item) => Number(item.event_index) === Number(gear?.event_index));
    const t = Number(event?.alert_time_s ?? gear?.alert_time_s ?? event?.onset_time_s ?? 0);
    setGearSeek({ nonce: ++gearSeekNonceRef.current, t });
  };

  const handleGearClick = async (deviceId: string) => {
    navigate('motion', { tab: 'gear' });
    setGearFocus({ deviceId, nonce: ++gearFocusNonceRef.current });
    window.setTimeout(() => {
      document.getElementById('gear-panel')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }, 80);
    const summary = gearRuns.find((run) => run.device_id === deviceId) ?? gearRuns[0];
    if (summary && activeGearRun?.device_id !== deviceId) {
      const run = await openGearRun(summary.id);
      if (run) setGearSeek({ nonce: ++gearSeekNonceRef.current, t: 0 });
    }
    setToast(`已定位台架设备 ${deviceId}；右侧显示视频、当前/目标转速、转速曲线与告警`);
  };

  const handleGearReview = async (recordId: string, status: '待复核' | '已完成') => {
    try {
      const response = await fetch(`${API}/api/inspections/${recordId}/review`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ review_status: status }),
      });
      if (!response.ok) {
        const detail = await readErrorDetail(response);
        setApiError(apiErrorMessage(response.status, 'PATCH /api/inspections/review', detail));
        return;
      }
      await refresh();
      if (activeGearRun?.events?.some((item) => item.record_id === recordId)) {
        await openGearRun(activeGearRun.id);
      }
      setToast(`复核状态已更新：${status}`);
    } catch (error) {
      setToast(inspectionError(error, '复核失败'));
    }
  };

  const openChangeRun = async (runId: string): Promise<ChangeRunDetail | null> => {
    try {
      const response = await fetch(`${API}/api/changes/runs/${encodeURIComponent(runId)}`);
      if (!response.ok) {
        const detail = await readErrorDetail(response);
        setApiError(apiErrorMessage(response.status, 'GET /api/changes/runs', detail));
        return null;
      }
      const run = await response.json() as ChangeRunDetail;
      setActiveChangeRun(run);
      setChangeRuns((previous) => {
        const summary: ChangeRunSummary = {
          id: run.id,
          station_id: run.station_id,
          baseline_capture_id: run.baseline_capture_id,
          rescan_capture_id: run.rescan_capture_id,
          label: run.label,
          status: run.status,
          created_at: run.created_at,
          completed_at: run.completed_at,
          synthetic: run.synthetic,
          summary: run.summary,
          progress: run.progress,
          error_message: run.error?.message ?? null,
          report_path: run.report_path,
        };
        return [summary, ...previous.filter((item) => item.id !== run.id)];
      });
      return run;
    } catch {
      setConnectionError('连接失败：GET /api/changes/runs 不可达（Failed to fetch）。');
      setApiError(null);
      return null;
    }
  };

  const handleChangeRunUpdated = (run: ChangeRunDetail) => {
    setActiveChangeRun(run);
    setChangeRuns((previous) => {
      const summary: ChangeRunSummary = {
        id: run.id,
        station_id: run.station_id,
        baseline_capture_id: run.baseline_capture_id,
        rescan_capture_id: run.rescan_capture_id,
        label: run.label,
        status: run.status,
        created_at: run.created_at,
        completed_at: run.completed_at,
        synthetic: run.synthetic,
        summary: run.summary,
        progress: run.progress,
        error_message: run.error?.message ?? null,
        report_path: run.report_path,
      };
      return [summary, ...previous.filter((item) => item.id !== run.id)];
    });
  };

  const handleChangeRegionSelect = (regionId: string) => {
    setChangeSelectedRegionId(regionId);
    setChangeFocus((value) => value + 1);
    const region = activeChangeRun?.regions.find((item) => item.id === regionId);
    if (region?.record_id) setSelectedId(region.record_id);
  };

  const handleChangeSelectionChange = useCallback((selection: { stationId: string; baselineId: string; rescanId: string }) => {
    setChangeSelection((previous) =>
      previous.stationId === selection.stationId && previous.baselineId === selection.baselineId && previous.rescanId === selection.rescanId
        ? previous
        : selection,
    );
  }, []);

  const handleChangeCloudStatus = useCallback((status: { key: string; state: string; message?: string }) => {
    setChangeCloudStatus((previous) => ({ ...previous, [status.key]: { state: status.state, message: status.message } }));
  }, []);

  const handleChangeRecordSelect = async (record: AlertRecord) => {
    const details = record.details ?? {};
    const runId = typeof details.run_id === 'string'
      ? details.run_id
      : typeof details.change?.run_id === 'string'
        ? details.change.run_id
        : null;
    if (!runId) return;
    navigate('anomaly', { tab: 'occupancy' });
    const run = await openChangeRun(runId);
    if (!run) return;
    const regionId = typeof details.region_id === 'string'
      ? details.region_id
      : typeof details.change?.region_id === 'string'
        ? details.change.region_id
        : null;
    if (regionId) {
      setChangeSelectedRegionId(regionId);
      setChangeFocus((value) => value + 1);
      setChangeView('overlay');
    }
  };

  const selectRecord = (record: AlertRecord) => {
    setSelectedId(record.id);
    setFocus((value) => value + 1);
    const recordLayer = recordLayerOf(record);
    if (recordLayer === 'gear') {
      void handleGearRecordSelect(record);
      return;
    }
    if (recordLayer === 'change') {
      void handleChangeRecordSelect(record);
      return;
    }
    navigate('reconstruct', { tab: 'vggt' });
    const dual = record.details?.two_view as Record<string, any> | undefined;
    if (dual) {
      const frames = Array.isArray(record.details?.frames) ? (record.details.frames as Record<string, any>[]) : [];
      if (frames.length >= 2) {
        const cameraA = cameras[Number(frames[0].frame_index)];
        const cameraB = cameras[Number(frames[1].frame_index)];
        if (cameraA && cameraA.station === frames[0].station) setTwoFrameA(Number(frames[0].frame_index));
        if (cameraB && cameraB.station === frames[1].station) setTwoFrameB(Number(frames[1].frame_index));
      }
      if (Array.isArray(record.details?.clicked_pixel_a)) {
        setTwoPixelA([Number(record.details.clicked_pixel_a[0]), Number(record.details.clicked_pixel_a[1])]);
      }
      if (Array.isArray(record.details?.clicked_pixel_b)) {
        setTwoPixelB([Number(record.details.clicked_pixel_b[0]), Number(record.details.clicked_pixel_b[1])]);
      }
      setTwoResult(dual);
    } else {
      const frame = asNumber(record.details?.frame_index);
      if (frame != null) setActiveFrame(frame);
    }
    if (scene && !scene.demo) {
      const targetLayer = recordLayerOf(record);
      if (targetLayer === 'lidar' && scene.reference_lidar) {
        setLayer('lidar');
      } else if (targetLayer === 'vggt') {
        setLayer('vggt');
      }
    }
  };

  const handleSelectGearRecordById = (recordId: string) => {
    const record = records.find((item) => item.id === recordId);
    if (record) selectRecord(record);
  };

  const handleSelectChangeRecordById = (recordId: string) => {
    const record = records.find((item) => item.id === recordId);
    if (record) selectRecord(record);
  };

  const clearTwoViewResult = () => {
    setTwoResult(null);
    setPendingRetry(null);
    if (selected?.details?.two_view) setSelectedId('');
  };

  const updateTwoFrameA = (value: number) => {
    setTwoFrameA(value);
    setTwoPixelA(null);
    clearTwoViewResult();
  };
  const updateTwoFrameB = (value: number) => {
    setTwoFrameB(value);
    setTwoPixelB(null);
    clearTwoViewResult();
  };
  const updateTwoPixelA = (value: [number, number] | null) => {
    setTwoPixelA(value);
    clearTwoViewResult();
  };
  const updateTwoPixelB = (value: [number, number] | null) => {
    setTwoPixelB(value);
    clearTwoViewResult();
  };
  const loadTwoViewSample = () => {
    const sample = scene?.two_view_sample;
    if (sample) {
      setTwoFrameA(sample.frame_a);
      setTwoFrameB(sample.frame_b);
      setTwoPixelA(sample.pixel_a);
      setTwoPixelB(sample.pixel_b);
      clearTwoViewResult();
      setActiveFrame(sample.frame_a);
      setToast('已载入当前场景同部位样本（来自场景清单 two_view_sample）');
      return;
    }
    const idxA = cameras.findIndex((camera) => String(camera.station ?? '').includes('1018'));
    const idxB = cameras.findIndex((camera) => String(camera.station ?? '').includes('1019'));
    if (idxA < 0 || idxB < 0) {
      setToast('当前场景缺少 1018/1019 关键帧，无法载入样本');
      return;
    }
    setTwoFrameA(idxA);
    setTwoFrameB(idxB);
    setTwoPixelA([455, 359]);
    setTwoPixelB([250, 330]);
    clearTwoViewResult();
    setActiveFrame(idxA);
    setToast('已载入真实同部位样本：PANO_CHOP_1018 红色立柱 ↔ PANO_CHOP_1019 红色立柱');
  };

  const submitTwoView = async () => {
    if (!scene || scene.demo || !twoPixelA || !twoPixelB) return;
    if (twoFrameA === twoFrameB) {
      setToast('请选择两个不同的关键帧视角');
      return;
    }
    const sequence = String(records.length + 1).padStart(2, '0');
    const basePayload = {
      frame_a: twoFrameA,
      pixel_a_x: twoPixelA[0],
      pixel_a_y: twoPixelA[1],
      frame_b: twoFrameB,
      pixel_b_x: twoPixelB[0],
      pixel_b_y: twoPixelB[1],
      device_id: `IRIS-DUAL-${deviceKind}-${sequence}`,
      anomaly_type: `${deviceKind}双视角同部位`,
      device_kind: deviceKind,
      note: note.trim() || null,
    };
    const signature = JSON.stringify(basePayload);
    if (!twoRequestRef.current || twoRequestRef.current.signature !== signature) {
      twoRequestRef.current = { key: newClientId(), signature };
    }
    const payload = { ...basePayload, client_request_id: twoRequestRef.current.key };
    setBusy(true);
    setPendingRetry(null);
    try {
      let response: Response;
      try {
        response = await fetch(`${API}/api/inspections/two-view`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
      } catch {
        setConnectionError('连接失败：POST /api/inspections/two-view 未到达后端（Failed to fetch）。可点击“重试提交”，不会重复创建记录。');
        setPendingRetry({ label: '重试双视角提交', run: () => { void submitTwoView(); } });
        return;
      }
      if (!response.ok) {
        const detail = await readErrorDetail(response);
        setApiError(apiErrorMessage(response.status, 'POST /api/inspections/two-view', detail));
        setPendingRetry({ label: '重试双视角提交', run: () => { void submitTwoView(); } });
        return;
      }
      const record = await response.json() as AlertRecord;
      twoRequestRef.current = null;
      setConnectionError(null);
      setApiError(null);
      setPendingRetry(null);
      await refresh();
      setSelectedId(record.id);
      setFocus((value) => value + 1);
      setTwoResult((record.details?.two_view ?? null) as Record<string, any> | null);
      setLayer('lidar');
      const dual = record.details?.two_view as Record<string, any> | undefined;
      if (record.status === '双视角一致') {
        setToast(`双视角一致并已融合：落点差 ${Number(dual?.gap_mm ?? 0).toFixed(2)} mm，融合点 ${Number(record.x ?? 0).toFixed(3)}, ${Number(record.y ?? 0).toFixed(3)}, ${Number(record.z ?? 0).toFixed(3)} m`);
      } else {
        setToast(`${record.status}：${String(dual?.reason ?? '已保留两张关键帧、点击像素与独立候选点')}`);
      }
    } catch (error) {
      setToast(inspectionError(error, '双视角定位失败'));
    } finally {
      setBusy(false);
    }
  };

  const handleDeviceSelect = (device: Device) => {
    const record = records.find((item) => item.device_id === device.id);
    if (record) selectRecord(record);
  };

  const submitKeyframePayload = async (payload: Record<string, any>, signature: string) => {
    if (!keyframeRequestRef.current || keyframeRequestRef.current.signature !== signature) {
      keyframeRequestRef.current = { key: newClientId(), signature };
    }
    const body = { ...payload, client_request_id: keyframeRequestRef.current.key };
    setBusy(true);
    setPendingRetry(null);
    try {
      let response: Response;
      try {
        response = await fetch(`${API}/api/inspections/keyframe`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        });
      } catch {
        setConnectionError('连接失败：POST /api/inspections/keyframe 未到达后端（Failed to fetch）。可点击“重试提交”，不会重复创建记录。');
        setPendingRetry({ label: '重试关键帧提交', run: () => { void submitKeyframePayload(payload, signature); } });
        return;
      }
      if (!response.ok) {
        const detail = await readErrorDetail(response);
        setApiError(apiErrorMessage(response.status, 'POST /api/inspections/keyframe', detail));
        setPendingRetry({ label: '重试关键帧提交', run: () => { void submitKeyframePayload(payload, signature); } });
        return;
      }
      const record = await response.json() as AlertRecord;
      keyframeRequestRef.current = null;
      setConnectionError(null);
      setApiError(null);
      setPendingRetry(null);
      await refresh();
      setSelectedId(record.id);
      setFocus((value) => value + 1);
      setNote('');
      if (record.status === '已定位') {
        setToast(`已生成三维巡检点：${record.device_id} · 置信度 ${record.details?.depth_confidence_at_click ?? '—'}`);
      } else {
        setToast(`已保留原图与点击位置：${String(record.details?.localization ?? '待定位')}`);
      }
    } catch (error) {
      setToast(inspectionError(error, '关键帧定位失败'));
    } finally {
      setBusy(false);
    }
  };

  const createKeyframeRecord = async (pixelX: number, pixelY: number) => {
    if (!scene || scene.demo || cameras.length === 0) return;
    const sequence = String(records.length + 1).padStart(2, '0');
    const payload = {
      frame_index: activeFrame,
      pixel_x: pixelX,
      pixel_y: pixelY,
      device_id: `IRIS-A-${deviceKind}-${sequence}`,
      anomaly_type: `${deviceKind}巡检点`,
      device_kind: deviceKind,
      note: note.trim() || null,
      confidence_threshold: threshold,
    };
    const signature = JSON.stringify(payload);
    if (!keyframeRequestRef.current || keyframeRequestRef.current.signature !== signature) {
      keyframeRequestRef.current = { key: newClientId(), signature };
    }
    await submitKeyframePayload(payload, signature);
  };

  const runDemo = async (endpoint: string, label: string) => {
    setBusy(true);
    try {
      const response = await fetch(`${API}/api/demo/run/${endpoint}`, { method: 'POST' });
      if (!response.ok) throw new Error(`${label}运行失败`);
      const record = await response.json() as AlertRecord & { rgb?: AlertRecord };
      await refresh();
      const target = record.rgb ?? record;
      setSelectedId(target.id);
      setFocus((value) => value + 1);
      setToast(`${label}完成（模拟联调数据）`);
    } catch (error) {
      setToast(inspectionError(error, '模拟联调失败'));
    } finally {
      setBusy(false);
    }
  };

  const resetDemo = async () => {
    setBusy(true);
    try {
      const response = await fetch(`${API}/api/demo/reset`, { method: 'POST' });
      if (!response.ok) throw new Error('重置失败');
      setSelectedId('');
      await refresh();
      setToast('模拟记录已清空，真实 IRIS-v2/VGGT 记录保留');
    } catch (error) {
      setToast(inspectionError(error, '重置失败'));
    } finally {
      setBusy(false);
    }
  };

  const filteredRecords = records.filter((record) =>
    `${record.device_id}${record.anomaly_type}${record.status}${record.source}`.toLowerCase().includes(query.toLowerCase()),
  );
  const pendingCount = records.filter((record) => record.status === '待定位' || record.status === '双视角不一致').length;
  const reference = scene?.reference_lidar;
  const canShowLidar = Boolean(scene && !scene.demo && reference);
  const currentSceneId = scene?.scene_id ?? scene?.scene_dir?.split('/').pop() ?? null;
  const selectedSceneId = recordSceneId(selected);
  const selectedLayer = recordLayerOf(selected);
  const gearDeviceMatch = selectedLayer === 'gear' && selected ? gearDevices.find((device) => device.id === selected.device_id) ?? null : null;
  const sceneMismatch = Boolean(selected && selectedLayer !== 'gear' && selectedLayer !== 'change' && selectedSceneId && currentSceneId && selectedSceneId !== currentSceneId);
  const gearMismatch = Boolean(selected && selectedLayer === 'gear' && gearDevices.length > 0 && !gearDeviceMatch);
  const legacySceneUnknown = Boolean(
    selected &&
      !selectedSceneId &&
      currentSceneId &&
      !scene?.demo &&
      (selectedLayer === 'lidar' || selectedLayer === 'vggt'),
  );
  const sceneBlocked = sceneMismatch || legacySceneUnknown;
  const markerRecord = sceneBlocked || selectedLayer === 'change' ? null : selected;
  const selectedTransforms = (selectedState: boolean, recordLayer: RecordLayer | null) => {
    if (!selectedState) return null;
    if (recordLayer === 'lidar' && layer === 'lidar') return 'visible';
    if (recordLayer === 'vggt' && layer === 'vggt') return 'visible';
    if (recordLayer === 'gear') return 'visible';
    if (recordLayer === 'change') return 'visible';
    return 'hidden-layer';
  };
  const markerState = selectedTransforms(Boolean(selected) && !sceneBlocked, selectedLayer);
  const selectedDual = (selected?.details?.two_view ?? null) as Record<string, any> | null;
  const selectedPending = selected?.status === '待定位' || selected?.status === '双视角不一致';
  const selectedGearInfo = selectedLayer === 'gear' ? (selected?.details?.gear as Record<string, any> | undefined) : undefined;
  const changeBaselineCapture = changeCatalog?.captures.find((item) => item.id === changeSelection.baselineId) ?? null;
  const changeRescanCapture = changeCatalog?.captures.find((item) => item.id === changeSelection.rescanId) ?? null;
  const changeStation = changeCatalog?.stations.find((item) => item.id === changeSelection.stationId) ?? null;
  const changeStationSynthetic = Boolean(
    changeStation?.synthetic ||
      changeBaselineCapture?.synthetic ||
      changeRescanCapture?.synthetic ||
      activeChangeRun?.synthetic,
  );
  const changePendingRealRescan = Boolean(changeStation?.real_rescan_pending);
  const changeComparisonLabel =
    activeChangeRun?.comparison?.label ??
    activeChangeRun?.comparison_label ??
    (changeStationSynthetic
      ? '合成移位样例'
      : changePendingRealRescan
        ? changeBaselineCapture && changeRescanCapture
          ? '同一期几何对照（待补采真实复扫）'
          : '待补采真实复扫'
        : changeRescanCapture?.independent_rescan
          ? '现场双期比对'
          : '同一期几何对照');
  const changeBaselineUrl = changeBaselineCapture?.cloud_url ? `${API}${changeBaselineCapture.cloud_url}` : null;
  const changeRescanUrl = changeRescanCapture?.cloud_url ? `${API}${changeRescanCapture.cloud_url}` : null;
  const changeChangesUrl = activeChangeRun?.changes_ply_url ? `${API}${activeChangeRun.changes_ply_url}` : null;
  const changeInspectionZone = activeChangeRun?.occupancy?.inspection_zone ?? changeStation?.occupancy?.inspection_zone ?? null;
  const changeOccStatus = activeChangeRun?.occupancy?.status ?? activeChangeRun?.occupancy_status ?? activeChangeRun?.summary?.occupancy_status ?? null;
  const changeBaselineVersionLabel =
    activeChangeRun?.baseline_version ??
    (changeStation?.occupancy?.active_baseline_version && typeof changeStation.occupancy.active_baseline_version === 'object'
      ? changeStation.occupancy.active_baseline_version.version_id
      : null) ??
    changeSelection.baselineId ??
    '—';
  const selectedChangeRegion = activeChangeRun?.regions.find((item) => item.id === changeSelectedRegionId) ?? null;
  const changeCloudError = Object.entries(changeCloudStatus)
    .filter(([, item]) => item.state === 'error')
    .map(([key, item]) => `${key === 'baseline' ? '基准期' : key === 'rescan' ? '复扫期' : '变化叠加'}：${item.message ?? '点云加载失败'}`)
    .join('；');
  const locationText = selected
    ? selectedLayer === 'gear'
      ? `${String(selectedGearInfo?.alert_type ?? selected.status)} · ${selectedGearInfo?.alert_time_s != null ? `${Number(selectedGearInfo.alert_time_s).toFixed(2)}s 告警` : '—'}${selectedGearInfo?.recovery_time_s != null ? ` · ${Number(selectedGearInfo.recovery_time_s).toFixed(2)}s 恢复` : ''}`
      : selectedLayer === 'change'
        ? `变化候选 · ${String(selected.status)} · ${selected.x?.toFixed(2)}, ${selected.y?.toFixed(2)}, ${selected.z?.toFixed(2)}`
        : selected.x != null
          ? `${selected.x.toFixed(2)}, ${selected.y?.toFixed(2)}, ${selected.z?.toFixed(2)}`
          : String(selected.details?.reason ?? selected.details?.localization ?? '待定位')
    : '等待选择记录';
  const layerTitle = layer === 'lidar' && reference ? 'LiDAR 实扫 · 巡检底图' : 'VGGT 重建';
  const activeClean = cloudStatus?.status === 'ready' && cloudStatus.layer === layer ? cloudStatus.clean : undefined;
  const cleanNote = activeClean && activeClean.dropped > 0 ? `（已去除 ${activeClean.dropped.toLocaleString()} 孤立杂点）` : '';
  const displayPointCount = activeClean
    ? activeClean.kept
    : layer === 'lidar' && reference
      ? reference.point_count
      : layer === 'vggt' && vggtStats
        ? vggtStats.visible
        : scene?.point_count;
  const provenance = scene?.point_cloud_provenance;
  const layerSub = layer === 'lidar' && reference
    ? `${(activeClean?.kept ?? reference.point_count ?? 0).toLocaleString()} 点${cleanNote} · 米制 LiDAR 实扫${reference.source?.includes('10pct') ? '（10% 抽样）' : ''}`
    : scene?.demo
      ? '模拟点云代理'
      : reference?.aligned
        ? `${scene?.model ?? 'VGGT-1B'} 深度融合 · LiDAR 尺度 / 视角标定${cleanNote}`
        : provenance?.label
          ? `${provenance.label} · ${provenance.scale_status ?? scene?.scale_status ?? '未校准'}`
          : `${scene?.model ?? 'VGGT-1B'} · ${scene?.point_cloud_filter ? '去补边 · 跨视角深度筛选' : '深度反投影 PLY'}`;
  const cloudFailed = cloudStatus?.status === 'error';
  const cloudLayerName = cloudStatus?.layer === 'lidar' ? 'LiDAR 实扫巡检底图' : cloudStatus?.layer === 'vggt' ? 'VGGT 重建点云' : '场景点云';
  const isIrStage = appMode === 'anomaly' && anomalyTab === 'ir';
  const isVisStage = appMode === 'anomaly' && anomalyTab === 'vis';
  const isThermalStage = appMode === 'anomaly' && anomalyTab === 'thermal3d';
  const isMotionVideoStage = appMode === 'motion' && motionTab === 'video';
  const workspaceVariant: 'inspect' | 'gear' | 'change' | null =
    appMode === 'anomaly' && anomalyTab === 'occupancy'
      ? 'change'
      : appMode === 'motion' && motionTab === 'gear'
        ? 'gear'
        : appMode === 'reconstruct' && reconstructTab === 'vggt'
          ? 'inspect'
          : null;
  const embeddedStage: { name: EmbeddedDemoName; title: string; mode: AppMode; tab: string; tabs: PillarTab[]; note: string } | null =
    appMode === 'reconstruct' && reconstructTab === 'factory'
      ? { name: 'factory', title: 'A01 多视角点云巡检（仿真基准）', mode: 'reconstruct', tab: reconstructTab, tabs: RECONSTRUCT_TABS, note: '01 多视角重建 · 仿真多视角点云巡检基准' }
      : appMode === 'reconstruct' && reconstructTab === 'industrial'
        ? { name: 'industrial', title: '真实多视角 · 工位物体标注', mode: 'reconstruct', tab: reconstructTab, tabs: RECONSTRUCT_TABS, note: '01 多视角重建 · 真实多视角实拍样本（工位物体）' }
        : appMode === 'reconstruct' && reconstructTab === 'rgbd'
          ? { name: 'rgbd', title: '办公工位 · 书本多视角', mode: 'reconstruct', tab: reconstructTab, tabs: RECONSTRUCT_TABS, note: '01 多视角重建 · 真实多视角实拍样本（办公工位 / 书本）' }
          : appMode === 'motion' && motionTab === 'iris'
            ? { name: 'iris', title: 'IRIS-v2 · 运输车运动标注', mode: 'motion', tab: motionTab, tabs: MOTION_TABS, note: '02 运动检测 · IRIS-v2 实扫 + 运输车模拟运动标注' }
            : appMode === 'motion' && motionTab === 'rh20t'
              ? { name: 'rh20t', title: 'RH20T · 机械臂运动标注', mode: 'motion', tab: motionTab, tabs: MOTION_TABS, note: '02 运动检测 · RH20T 实拍机械臂运动标注' }
              : appMode === 'motion' && motionTab === 'arm'
                ? { name: 'arm', title: 'IRIS-v2 · 机械臂运动标注', mode: 'motion', tab: motionTab, tabs: MOTION_TABS, note: '02 运动检测 · IRIS-v2 实拍机械臂运动标注' }
                : null;
  const workspaceTabs = workspaceVariant === 'change' ? ANOMALY_TABS : workspaceVariant === 'gear' ? MOTION_TABS : RECONSTRUCT_TABS;
  const workspaceActiveTab = workspaceVariant === 'change' ? anomalyTab : workspaceVariant === 'gear' ? motionTab : reconstructTab;
  const workspaceNote =
    workspaceVariant === 'inspect' ? '01 多视角重建 · 官方 VGGT-1B：多视角关键帧 → 三维点云（含关键帧 / 双视角标注面板）'
      : workspaceVariant === 'gear' ? '02 运动检测 · 台架单齿轮视频测速、告警与 3D 姿态同步'
        : workspaceVariant === 'change' ? '03 静态异常标注 · 固定工位检修区占用：空置基准 vs 本次复扫'
          : '';

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark"><Layers3 size={19} /></div>
          <div>
            <div className="brand-title">FIELD<span> / </span>DELTA</div>
            <div className="brand-subtitle">多视角重建 · 运动检测 · 静态异常</div>
          </div>
        </div>
        <nav className="top-nav">
          <button className={`nav-item ${appMode === 'overview' ? 'active' : ''}`} onClick={() => navigate('overview')}><LayoutDashboard size={15} />总览</button>
          <span className="nav-flow" aria-hidden="true" />
          <button className={`nav-item pillar ${appMode === 'reconstruct' ? 'active' : ''}`} title="多视角图片 → 三维重建" onClick={() => navigate('reconstruct', { tab: reconstructTab === 'vggt' ? 'vggt' : reconstructTab })}><span className="nav-step">01</span><Cuboid size={15} />多视角重建 3D</button>
          <button className={`nav-item pillar ${appMode === 'motion' ? 'active' : ''}`} title="空间区域视频 → 运动检测" onClick={() => navigate('motion', { tab: motionTab })}><span className="nav-step">02</span><Video size={15} />运动检测</button>
          <button className={`nav-item pillar ${appMode === 'anomaly' ? 'active' : ''}`} title="跨模态 IR / VIS 图像 → 静态异常标注" onClick={() => navigate('anomaly', { tab: anomalyTab })}><span className="nav-step">03</span><ScanLine size={15} />静态异常标注</button>
        </nav>
        <div className="top-actions">
          <span className={`live-dot ${connectionError || apiError ? 'offline' : ''}`} />
          <span className={`live-text ${connectionError || apiError ? 'offline' : ''}`}>{connectionError ? '后端连接失败' : apiError ? '接口错误' : '系统在线'}</span>
          <span className="top-divider" />
          <span className="clock">{new Date().toLocaleDateString('zh-CN', { month: '2-digit', day: '2-digit' })}</span>
          <button className="icon-button" title="导出巡检记录（JSON）" onClick={() => window.open(`${API}/api/inspections/export`, '_blank')}><Download size={16} /></button>
          <button className="icon-button" title="刷新场景与记录" onClick={() => void refresh()}><RefreshCw size={16} /></button>
          <button className="avatar">巡</button>
        </div>
      </header>

      {(connectionError || apiError || pendingRetry) && (
        <div className={`system-banner ${connectionError ? 'connection' : 'api'}`} role="alert">
          <AlertTriangle size={15} />
          <span className="system-banner-text">
            {connectionError ?? apiError ?? '上一次提交未完成，可重试提交（使用同一请求标识，不会重复创建记录）。'}
          </span>
          {pendingRetry && (
            <button className="banner-action" disabled={busy} onClick={() => pendingRetry.run()}>{pendingRetry.label}</button>
          )}
          <button className="banner-action" disabled={busy} onClick={() => void refresh()}>重新检查连接</button>
          <button className="banner-close" onClick={() => { setConnectionError(null); setApiError(null); setPendingRetry(null); }}>×</button>
        </div>
      )}

      {appMode === 'overview' ? (
        <OverviewPage onOpen={(mode, tab) => navigate(mode, { tab })} onToast={setToast} />
      ) : isIrStage ? (
        <div className="pillar-stage">
          <PillarTabs tabs={ANOMALY_TABS} active={anomalyTab} note="03 静态异常标注 · 热像异常（IR）：红外温度矩阵热区标注、温度阈值筛选与 RGB 融合叠加" onChange={(id) => navigate('anomaly', { tab: id })} />
          <AnomalyIrWorkspace onNavigate={navigate} />
        </div>
      ) : isVisStage ? (
        <div className="pillar-stage">
          <PillarTabs tabs={ANOMALY_TABS} active={anomalyTab} note="03 静态异常标注 · 外观异常（VIS）：可见光图像上的读数越界、同部位双视角、关键帧定位与占用 / 移位标注" onChange={(id) => navigate('anomaly', { tab: id })} />
          <AnomalyVisWorkspace onNavigate={navigate} />
        </div>
      ) : isThermalStage ? (
        <div className="pillar-stage">
          <PillarTabs tabs={ANOMALY_TABS} active={anomalyTab} note="03 静态异常标注 · 循环水泵房三维热场景（517,846 点 · RGB × 红外融合 · thermal.html）" onChange={(id) => navigate('anomaly', { tab: id })} />
          <iframe className="pillar-frame" src="/thermal.html" title="循环水泵房 RGB × 红外三维热巡检" />
        </div>
      ) : isMotionVideoStage ? (
        <div className="pillar-stage">
          <PillarTabs tabs={MOTION_TABS} active={motionTab} note="02 运动检测 · 真实拍摄视频 → VGGT-1B 三维重建 → 运动目标 3D 标注与规则判定" onChange={(id) => navigate('motion', { tab: id })} />
          <MotionWorkspace onToast={setToast} />
        </div>
      ) : embeddedStage ? (
        <div className="pillar-stage">
          <PillarTabs tabs={embeddedStage.tabs} active={embeddedStage.tab} note={embeddedStage.note} onChange={(id) => navigate(embeddedStage.mode, { tab: id })} />
          <EmbeddedDemo name={embeddedStage.name} title={embeddedStage.title} frameStyle={{ flex: 1, minHeight: 0, height: 'auto' }} />
        </div>
      ) : (
      <div className="pillar-stage">
        <PillarTabs tabs={workspaceTabs} active={workspaceActiveTab} note={workspaceNote} onChange={(id) => navigate(appMode, { tab: id })} />
      <main className="workspace">
        <aside className="left-rail">
          <section className="panel asset-panel">
            <div className="panel-head">
              <div><div className="eyebrow">IRIS-v2 / ZONE A</div><h2>巡检记录</h2></div>
              <button className="icon-button tiny" onClick={() => void refresh()} title="刷新列表"><RefreshCw size={14} /></button>
            </div>
            <div className="search-box"><Search size={14} /><input aria-label="搜索记录" placeholder="搜索设备 / 类型 / 状态" value={query} onChange={(event) => setQuery(event.target.value)} /><kbd>⌘ K</kbd></div>
            {scene?.demo && (
              <>
                <div className="section-label"><span>模拟设备资产</span><span>{scene.devices.length.toString().padStart(2, '0')} 项</span></div>
                <div className="device-list">
                  {scene.devices.map((device) => (
                    <button key={device.id} className={`device-row ${selected?.device_id === device.id ? 'chosen' : ''}`} onClick={() => handleDeviceSelect(device)}>
                      <span className="device-icon" style={{ color: device.color }}><Gauge size={17} /></span>
                      <span className="device-info"><b>{device.name}</b><small>{device.id} <i>·</i> {device.kind}</small></span>
                      <span className="state-pill ok"><span />{device.state}</span>
                    </button>
                  ))}
                </div>
              </>
            )}
            {!scene?.demo && gearDevices.length > 0 && (
              <>
                <div className="section-label"><span>动态设备（台架）</span><span className="alert-count">{gearDevices.length} 项</span></div>
                <div className="device-list">
                  {gearDevices.map((device) => {
                    const active = gearUi.deviceId === device.id;
                    const statusText = active
                      ? gearUi.status === '待机'
                        ? '待机'
                        : gearUi.rpm == null
                          ? '无法测量'
                          : `${Math.abs(gearUi.rpm).toFixed(1)} rpm`
                      : '待机';
                    return (
                      <button key={device.id} className={`device-row gear-device-row ${selected?.device_id === device.id ? 'chosen' : ''}`} onClick={() => void handleGearClick(device.id)}>
                        <span className="device-icon" style={{ color: active && gearUi.highlight ? '#f4776f' : '#e2af62' }}><Gauge size={17} /></span>
                        <span className="device-info"><b>{device.id} · {device.name}</b><small>{device.scene_id} · {device.synthetic ? '合成样例视频' : '导入视频'}</small></span>
                        <span className={`state-pill ${active && gearUi.highlight ? 'alert' : 'ok'}`}><span />{statusText}</span>
                      </button>
                    );
                  })}
                </div>
              </>
            )}
            <div className="section-label alerts-label">
              <span>{scene?.demo ? '巡检记录（含模拟）' : '真实巡检记录'}</span>
              <span className="alert-count">{filteredRecords.length ? (pendingCount ? `${filteredRecords.length} 条 / ${pendingCount} 待定位` : `${filteredRecords.length} 条`) : '00'}</span>
            </div>
            <div className="alert-list">
              {loading ? (
                <div className="loading-row"><LoaderCircle size={16} className="spin" />正在同步记录</div>
              ) : filteredRecords.length ? filteredRecords.map((record) => (
                <button key={record.id} className={`alert-row ${selectedId === record.id ? 'selected' : ''}`} onClick={() => selectRecord(record)}>
                  <span className={`alert-mark ${record.status === '已定位' || record.status === '双视角一致' ? 'normal' : record.status === '待定位' || record.status === '双视角不一致' ? 'pending' : ''}`}>
                    {record.status === '待定位' || record.status === '双视角不一致' ? <MapPin size={14} /> : record.anomaly_type.includes('热') ? <Thermometer size={14} /> : <AlertTriangle size={14} />}
                  </span>
                  <span className="alert-copy">
                    <b>{record.anomaly_type} · {record.status}</b>
                    <small>{record.device_id} <i>·</i> {fmtTime(record.captured_at)}</small>
                  </span>
                  <ChevronRight size={14} className="alert-chevron" />
                </button>
              )) : (
                <div className="empty-alert"><ShieldCheck size={20} /><span>暂无巡检记录</span><small>在右侧关键帧照片中点击设备创建巡检点</small></div>
              )}
            </div>
            <div className="asset-foot"><span className="foot-pip" />{workspaceVariant === 'change' ? '检修区巡检坐标系' : '场景坐标系'} <span className="foot-dim">{workspaceVariant === 'change' ? '工位坐标 · 空置基准 vs 本次复扫' : scene?.demo ? '模拟坐标' : layer === 'lidar' ? 'IRIS 米制（双视角）' : provenance?.scale_status ? 'VGGT 按站点位置相似校准' : '未做尺度校准'}</span></div>
          </section>
          {workspaceVariant !== 'change' ? (
            <>
          <section className="panel scene-meta">
            <div className="section-label"><span>场景状态</span><span className="meta-status"><span className="live-dot" />已加载</span></div>
            <div className="meta-grid">
              <div><small>数据属性</small><b>{scene?.demo ? '模拟样例' : '真实数据'} <em>{scene?.demo ? '联调' : 'IRIS-v2'}</em></b></div>
              <div><small>资产来源</small><b>{scene?.source ?? '—'}</b></div>
              <div><small>重建引擎</small><b>{scene?.demo ? '程序化' : (scene?.model ?? 'VGGT-1B')}</b></div>
              <div><small>VGGT 来源 / 过滤</small><b>{scene?.demo ? '—' : `${provenance?.label ?? 'VGGT 过滤点云'} · ${provenance?.filter_method ?? '去补边 + 跨视角深度一致性'}`}</b></div>
              <div><small>点云数量</small><b>{displayPointCount?.toLocaleString() ?? '—'} <small>pts</small></b></div>
              <div><small>VGGT 当前可见点</small><b>{layer === 'vggt' && scene?.vggt_candidates?.enabled ? `${vggtStats ? vggtStats.visible.toLocaleString() : '—'} / ${scene.vggt_candidates.count.toLocaleString()}` : '—'}</b></div>
              <div><small>台架设备来源</small><b>{gearDevices.length ? `${gearDevices[0].id} · ${gearDevices[0].synthetic ? '程序化合成样例（非实测台架视频）' : gearDevices[0].source}` : '未配置'}</b></div>
              <div><small>尺度状态</small><b>{scene?.scale_status ?? '未校准'}</b></div>
              <div><small>LiDAR 参考</small><b>{reference ? (reference.aligned ? '已配置（米制对齐）' : '已配置（未对齐）') : '未配置'}</b></div>
            </div>
          </section>
          {workspaceVariant === 'inspect' && (
          <VggtFilterPanel
            info={scene?.vggt_candidates ?? null}
            layer={layer}
            filter={vggtFilter}
            stats={vggtStats}
            onChange={setVggtFilter}
          />
          )}
            </>
          ) : (
            <section className="panel scene-meta change-side-meta">
              <div className="section-label"><span>检修区占用巡检</span><span className="meta-status"><span className="live-dot" />{activeChangeRun ? activeChangeRun.status : '就绪'}</span></div>
              <div className="meta-grid">
                <div><small>当前工位</small><b>{changeStation?.name ?? changeSelection.stationId ?? '—'}</b></div>
                <div><small>空置基准 / 本次复扫</small><b>{changeBaselineVersionLabel} → {changeSelection.rescanId || '—'}</b></div>
                <div><small>检查结果</small><b>{changeOccStatus ?? (activeChangeRun ? `候选 ${activeChangeRun.regions.length} 处` : '尚未执行')}</b></div>
                <div><small>新增占用候选</small><b>{activeChangeRun?.occupancy?.occupancy_candidate_count ?? activeChangeRun?.occupancy_candidate_count ?? activeChangeRun?.summary?.occupancy_candidate_count ?? (changeOccStatus ? 0 : '—')}</b></div>
                <div><small>需重扫 / 需补拍</small><b>{activeChangeRun?.occupancy?.need_rescan ? '需重扫' : activeChangeRun?.occupancy?.need_retake ? '需补拍' : activeChangeRun ? '否' : '—'}</b></div>
                <div><small>基准 / 阈值版本</small><b>{activeChangeRun?.baseline_version ?? activeChangeRun?.occupancy?.baseline_version_id ?? '—'} / {activeChangeRun?.threshold_version ?? activeChangeRun?.occupancy?.threshold_version ?? '—'}</b></div>
                <div>
                  <small>数据属性 / 独立复扫</small>
                  <b>
                    {changeStationSynthetic
                      ? '合成测试数据（非实测复扫）'
                      : changePendingRealRescan
                        ? `待补采真实复扫${changeRescanCapture?.independent_rescan ? '' : '（非独立采集）'}`
                        : `真实独立复扫（${changeBaselineCapture?.station_id ?? changeStation?.id ?? '—'}）`}
                  </b>
                </div>
                <div><small>数据来源</small><b>{changeRescanCapture?.source ?? changeBaselineCapture?.source ?? changeStation?.source ?? '—'}</b></div>
                <div><small>本次采集时间</small><b>{fmtTime(changeRescanCapture?.acquired_at ?? activeChangeRun?.rescan_capture?.acquired_at ?? '')}</b></div>
                <div><small>当前视图</small><b>{changeView === 'baseline' ? '空置基准' : changeView === 'rescan' ? '本次复扫' : '变化叠加'}</b></div>
                <div><small>坐标系 / 单位</small><b>{changeStation?.coordinate_system ?? '—'} · {changeStation?.units ?? 'm'}</b></div>
              </div>
            </section>
          )}
        </aside>

        {workspaceVariant === 'change' ? (
          <section className="center-stage change-stage">
            <div className="scene-toolbar">
              <div className="scene-heading">
                <span className="scene-breadcrumb">检修区巡检 <ChevronRight size={13} /> {changeStation?.name ?? '固定工位检修区占用巡检'} <span className="scene-id-chip">{changeSelection.stationId || '—'}</span></span>
                <h1>固定工位检修区占用巡检 <span className="scene-tag">OCCUPANCY PILOT</span></h1>
              </div>
              <div className="scene-controls">
                <button className="tool-button" onClick={() => setChangeResetKey((value) => value + 1)}><Maximize2 size={14} />重置视角</button>
                <button className="tool-button" onClick={() => setToast('基准期 / 复扫期 / 变化叠加共用同一相机角度与缩放；点击候选区域可回看两期证据并复核。')}><CircleHelp size={15} /></button>
              </div>
            </div>
            <div className="scene-card change-scene-card">
              <ChangeScene
                baselineUrl={changeBaselineUrl}
                rescanUrl={changeRescanUrl}
                changesUrl={changeChangesUrl}
                matrices={activeChangeRun?.registration?.display_matrices}
                view={changeView}
                regions={activeChangeRun?.regions ?? []}
                selectedRegionId={changeSelectedRegionId}
                focusNonce={changeFocus}
                resetKey={changeResetKey}
                onRegionClick={handleChangeRegionSelect}
                onCloudStatus={handleChangeCloudStatus}
                inspectionZone={changeInspectionZone}
              />
              <div className="scene-overlay scene-top-left">
                <span className="view-pill"><Eye size={13} /> 检修区巡检 · {changeView === 'baseline' ? '空置基准' : changeView === 'rescan' ? '本次复扫' : '变化叠加'}</span>
                <span className="coord-pill">{changeStation?.coordinate_system ?? '工位米制坐标'}</span>
              </div>
              <div className="scene-overlay scene-top-right">
                <div className="layer-switch change-view-switch">
                  <button className={`layer-button ${changeView === 'baseline' ? 'active' : ''}`} onClick={() => setChangeView('baseline')}><i className="legend-dot change-baseline-dot" />空置基准</button>
                  <button className={`layer-button ${changeView === 'rescan' ? 'active' : ''}`} onClick={() => setChangeView('rescan')}><i className="legend-dot change-rescan-dot" />本次复扫</button>
                  <button className={`layer-button ${changeView === 'overlay' ? 'active' : ''}`} onClick={() => setChangeView('overlay')}><i className="legend-dot change-overlay-dot" />变化叠加</button>
                </div>
                <div className="layer-caption"><b>{activeChangeRun ? activeChangeRun.label : '等待检修区巡检'}</b><span>{changeBaselineCapture?.label ?? '未选择空置基准'} → {changeRescanCapture?.label ?? '请选择本次复扫'}{changeOccStatus ? ` · ${changeOccStatus}` : ''}</span></div>
              </div>
              <div className="scene-overlay axis-legend"><span>X</span><i /><span>Y</span><i /><span>Z</span></div>
              <div className="scene-overlay scene-bottom-left">
                <span className={`demo-chip ${changeStationSynthetic || changePendingRealRescan ? '' : 'real-chip'}`}><span />{changeStationSynthetic ? '合成测试数据（非实测复扫）' : changePendingRealRescan ? '待补采真实复扫' : '真实采集'}</span>
                <span>{changeOccStatus ?? changeComparisonLabel}</span>
                <span>{activeChangeRun ? `${activeChangeRun.regions.length} 处候选` : '等待巡检'}</span>
                <span>·</span>
                <span>{changeView === 'baseline' ? '显示空置基准点云' : changeView === 'rescan' ? '显示本次复扫点云' : '显示复扫期 + 变化叠加 + 检修区边界'}</span>
              </div>
              {changeView === 'overlay' && (
                <div className="scene-overlay change-legend">
                  <span><i className="legend-dot" style={{ background: '#9be15d' }} />检修区边界（固定工位）</span>
                  <span><i className="legend-dot change-added-dot" />新增候选（橙红）</span>
                  <span><i className="legend-dot change-removed-dot" />消失候选（青色）</span>
                  <span><i className="legend-dot change-pending-dot" />待复核（观测不足）</span>
                </div>
              )}
              {changeCloudError && (
                <div className="scene-overlay cloud-error" role="alert">
                  <div><AlertTriangle size={15} /><b>变化巡检点云加载失败</b></div>
                  <p>{changeCloudError}</p>
                  <button className="banner-action" onClick={() => { setChangeCloudStatus({}); setChangeResetKey((value) => value + 1); }}>刷新点云</button>
                </div>
              )}
              {selectedChangeRegion && (
                <div className="focus-card change-focus-card">
                  <span className="focus-kicker"><MapPin size={12} /> 当前候选</span>
                  <b>{selectedChangeRegion.id}</b>
                  <small>{selectedChangeRegion.label} · {selectedChangeRegion.review_status}{selectedChangeRegion.sightline?.label ? ` · ${selectedChangeRegion.sightline.label}` : ''}{selectedChangeRegion.in_inspection_zone === false ? ' · 检修区外' : selectedChangeRegion.occupancy_candidate ? ' · 区内占用候选' : ''}</small>
                </div>
              )}
            </div>
            <div className="scene-footer">
              <div className="footer-status">
                <span className="status-icon"><Radio size={14} /></span>
                <div><b>当前工位</b><small>{changeSelection.stationId || '未选择'}</small></div>
              </div>
              <div className="footer-status">
                <span className="status-icon"><Waves size={14} /></span>
                <div><b>两期采集 · {changeComparisonLabel}</b><small>{changeSelection.baselineId || '—'} → {changeSelection.rescanId || '—'}{changePendingRealRescan ? ' · 待补采真实复扫' : ''}</small></div>
              </div>
              <div className="footer-status">
                <span className={`status-icon ${activeChangeRun?.summary?.pending_count ? '' : 'green'}`}><Activity size={14} /></span>
                <div><b>变化候选</b><small>{activeChangeRun ? `新增 ${activeChangeRun.summary?.added_count ?? 0} · 消失 ${activeChangeRun.summary?.removed_count ?? 0} · 待复核 ${activeChangeRun.summary?.pending_count ?? 0}` : '尚未执行比对'}</small></div>
              </div>
              {activeChangeRun?.preview_url && (
                <button className="text-action" onClick={() => window.open(`${API}${activeChangeRun.preview_url}`, '_blank')}>静态预览 <ChevronRight size={13} /></button>
              )}
            </div>
          </section>
        ) : (
        <section className="center-stage">
          <div className="scene-toolbar">
            <div className="scene-heading">
              <span className="scene-breadcrumb">
                {workspaceVariant === 'gear' ? '02 运动检测' : '01 多视角重建'}
                <ChevronRight size={13} />{workspaceVariant === 'gear' ? '台架单齿轮 · 视频测速' : '多视角图片 → 3D'}
                <ChevronRight size={13} />{scene?.title ?? (scene?.demo ? '模拟工位' : '真实 Zone A')} {currentSceneId && <span className="scene-id-chip">{currentSceneId}</span>}
              </span>
              <h1>
                {workspaceVariant === 'gear' ? '台架单齿轮 · 视频运动检测' : '多视角图片 → 三维重建'}
                <span className="scene-tag">{workspaceVariant === 'gear' ? 'GEAR BENCH' : scene?.demo ? 'SIMULATED' : 'VGGT-1B'}</span>
              </h1>
            </div>
            <div className="scene-controls">
              {workspaceVariant === 'inspect' && (
                <button className="tool-button" style={{color:'#65f4c5',whiteSpace:'nowrap'}} onClick={() => navigate('motion', { tab: 'rh20t' })} title="切换到 RH20T 机械臂实拍运动标注">机械臂回放</button>
              )}
              <button className={`tool-button ${autoRotate ? 'on' : ''}`} title="切换相机自动环绕" onClick={() => setAutoRotate((value) => !value)}><Orbit size={14} />自动环绕</button>
              <button className="tool-button" onClick={() => setResetKey((value) => value + 1)}><Maximize2 size={14} />重置视角</button>
              <button className="tool-button" onClick={() => setToast(scene?.demo ? '当前显示的是程序化构建的模拟场景，用于联调，不是真实重建结果。' : (provenance?.scale_status ?? 'VGGT 点云尺度未校准，仅作对照。'))}><CircleHelp size={15} /></button>
            </div>
          </div>
          <div className="scene-card">
            <SceneView
              scene={scene}
              selected={markerRecord}
              focus={focus}
              resetKey={resetKey}
              layer={layer}
              retryKey={cloudRetryKey}
              onSelect={handleDeviceSelect}
              onCloudStatus={setCloudStatus}
              vggtFilter={vggtFilter}
              onVggtStats={setVggtStats}
              gearDevices={gearDevices}
              gearPoseRef={gearPoseRef}
              gearFocus={gearFocus}
              onGearClick={(deviceId) => { void handleGearClick(deviceId); }}
              autoRotate={autoRotate}
              viewMode={sceneViewMode}
            />
            {cloudFailed && cloudStatus && (
              <div className="scene-overlay cloud-error" role="alert">
                <div>
                  <AlertTriangle size={15} />
                  <b>{cloudLayerName}加载失败</b>
                </div>
                <p>失败资源：{cloudStatus.url}</p>
                <p>{cloudStatus.message ?? '点云文件不可用或服务中断'}</p>
                <button
                  className="banner-action"
                  onClick={() => { setCloudStatus(null); setCloudRetryKey((value) => value + 1); }}
                >
                  重试点云加载
                </button>
              </div>
            )}
            {sceneMismatch && selected && (
              <div className="scene-overlay mismatch-notice" role="status">
                <AlertTriangle size={14} />
                <span>历史记录属于场景 <b>{selectedSceneId}</b>，当前场景为 <b>{currentSceneId}</b>。记录与证据已保留；请切换到对应场景后再在三维中显示标记。</span>
              </div>
            )}
            {legacySceneUnknown && selected && (
              <div className="scene-overlay mismatch-notice" role="status">
                <AlertTriangle size={14} />
                <span>该历史记录未写入场景标识（可能来自旧场景或旧版本）。记录与证据已保留；为避免错误叠加，当前不绘制三维标记，请切到原场景查看或重新记录。</span>
              </div>
            )}
            {gearMismatch && selected && (
              <div className="scene-overlay mismatch-notice" role="status">
                <AlertTriangle size={14} />
                <span>该齿轮记录属于台架设备 <b>{selected.device_id}</b>，但当前未加载对应台架设备配置；记录与证据已保留。</span>
              </div>
            )}
            {selected && !sceneBlocked && markerState === 'hidden-layer' && (
              <div className="scene-overlay layer-marker-notice" role="status">
                <span>该记录属于 {selectedLayer === 'lidar' ? 'LiDAR 米制图层' : 'VGGT 场景图层'}，当前图层不绘制其三维标记。</span>
                {selectedLayer === 'lidar' && reference && (
                  <button className="banner-action" onClick={() => setLayer('lidar')}>切到 LiDAR 图层</button>
                )}
                {selectedLayer === 'vggt' && (
                  <button className="banner-action" onClick={() => setLayer('vggt')}>切到 VGGT 图层</button>
                )}
              </div>
            )}
            <div className="scene-overlay scene-top-left">
              <span className="view-pill"><Eye size={13} /> 3D 场景视图</span>
              <span className="coord-pill">{layer === 'lidar' && reference ? reference.coordinate_system : scene?.demo ? '场景坐标' : provenance ? 'VGGT 显示坐标（按站点位置校准）' : 'VGGT 场景坐标（未校准）'}</span>
              {scene && !scene.demo && Array.isArray(scene.camera_preset?.position) && scene.camera_preset.position.length === 3 && (
                <button
                  type="button"
                  className={`view-switch ${sceneViewMode === 'interior' ? 'on' : ''}`}
                  onClick={() => setSceneViewMode((value) => (value === 'fit' ? 'interior' : 'fit'))}
                  title={sceneViewMode === 'interior' ? '切回全景俯视视角' : (scene.camera_preset?.note ?? '进入室内巡检视角（模拟巡检员站位）')}
                >
                  <Camera size={12} />{sceneViewMode === 'interior' ? '切回全景视角' : '室内巡检视角'}
                </button>
              )}
            </div>
            <div className="scene-overlay scene-top-right">
              <div className="layer-switch">
                <button
                  className={`layer-button ${layer === 'vggt' ? 'active' : ''}`}
                  title={provenance?.note ?? 'VGGT 重建点云（场景坐标，尺度未校准）'}
                  onClick={() => { setLayer('vggt'); }}
                >
                  <i className="legend-dot reconstructed" />VGGT 重建
                </button>
                <button
                  className={`layer-button ${layer === 'lidar' ? 'active' : ''}`}
                  disabled={!canShowLidar}
                  title={canShowLidar ? '切换到彩色 LiDAR 实扫巡检底图（IRIS 米制）' : '当前场景未配置 LiDAR 参考'}
                  onClick={() => { setLayer('lidar'); }}
                >
                  <i className="legend-dot reference" />LiDAR 巡检
                </button>
              </div>
              <div className="layer-caption"><b>{layerTitle}</b><span>{layerSub}</span></div>
            </div>
            <div className="scene-overlay axis-legend"><span>X</span><i /><span>Y</span><i /><span>Z</span></div>
            <div className="scene-overlay scene-bottom-left">
              <span className="demo-chip"><span />{scene?.demo ? '模拟样例（联调）' : '真实 IRIS-v2 场景'}</span>
              <span>{displayPointCount?.toLocaleString() ?? '0'} points</span>
              <span>·</span>
              <span>{scene?.demo ? '非真实重建' : layer === 'lidar' && reference?.aligned ? '米制巡检坐标' : provenance ? 'VGGT 按站点位置相似校准' : 'VGGT 场景尺度未校准'}</span>
            </div>
            {layer === 'lidar' && reference && (
              <div className="scene-overlay lidar-warning" title={reference.coordinate_system ?? 'IRIS 场景坐标'}>
                <b>LiDAR 米制底图</b> · {reference.aligned ? '双视角相机已与 LiDAR 对齐；VGGT 按站点位置相似校准，仅作几何对照，默认巡检使用 LiDAR 实扫。' : '与 VGGT 尚未做尺度校准 / 坐标对齐，仅作几何对照，不报告厘米误差。'}
              </div>
            )}
            {selectedDual && layer === 'lidar' && (
              <div className="scene-overlay dual-scene-legend">
                <span><i className="legend-dot dual-a-dot" />A 独立落点</span>
                <span><i className="legend-dot dual-b-dot" />B 独立落点</span>
                <span><i className="legend-dot dual-f-dot" />融合标记</span>
                <b>{selectedDual.gap_mm != null ? `间距 ${Number(selectedDual.gap_mm).toFixed(2)} mm` : '未融合'}</b>
              </div>
            )}
            {selected && (
              <div className="focus-card">
                <span className="focus-kicker"><MapPin size={12} /> 当前聚焦</span>
                <b>{selected.device_id}</b>
                <small>
                  {selected.anomaly_type} · {selected.status}
                  {selectedDual
                    ? ` · 融合前落点差 ${selectedDual.gap_mm != null ? `${Number(selectedDual.gap_mm).toFixed(2)} mm` : '—'}`
                    : selectedLayer === 'gear'
                      ? ` · ${selectedGearInfo?.alert_time_s != null ? `${Number(selectedGearInfo.alert_time_s).toFixed(2)}s 告警` : ''}${selectedGearInfo?.recovery_time_s != null ? ` / ${Number(selectedGearInfo.recovery_time_s).toFixed(2)}s 恢复` : ''}`
                      : selectedPending ? ' · 无三维标记' : ''}
                </small>
              </div>
            )}
            {gearDevices.length > 0 && (
              <div className={`scene-overlay gear-live ${gearUi.highlight ? 'alert' : ''}`} role="status" title="点击定位台架设备并打开视频/转速曲线/告警" onClick={() => { void handleGearClick(gearUi.deviceId); }}>
                <span className="gear-live-head"><Activity size={12} /><b>{gearUi.deviceId}</b><em>{gearUi.status === '待机' ? '待机' : gearUi.rpm == null ? '无法测量' : `${Math.abs(gearUi.rpm).toFixed(1)} rpm`}</em></span>
                <small>目标 {gearUi.targetRpm.toFixed(0)} rpm{gearUi.highlight && gearUi.alertType ? ` · ${gearUi.alertType}告警` : ''} · 来源：台架样例（独立于 IRIS 厂房资产）</small>
              </div>
            )}
          </div>
          <div className="scene-footer">
            <div className="footer-status">
              <span className="status-icon"><Radio size={14} /></span>
              <div><b>关键帧位姿</b><small>{scene?.demo ? '演示固定视点' : `已加载 ${cameras.length} 个 VGGT 关键帧`}</small></div>
            </div>
            <div className="footer-status">
              <span className="status-icon"><Waves size={14} /></span>
              <div><b>场景尺度</b><small>{scene?.scale_status === '未校准' ? '未校准 · 保留场景坐标' : scene?.scale_status ?? '未校准'}</small></div>
            </div>
            <div className="footer-status">
              <span className={`status-icon ${selected?.status === '待定位' ? '' : 'green'}`}><Activity size={14} /></span>
              <div><b>巡检点定位</b><small>{locationText}</small></div>
            </div>
            <button className="text-action" onClick={() => window.open(`${API}/api/inspections/export`, '_blank')}>导出记录 <Download size={14} /></button>
          </div>
        </section>
        )}

        <aside className="right-rail">
          {workspaceVariant === 'change' ? (
            <ChangeInspectionPanel
              catalog={changeCatalog}
              runs={changeRuns}
              activeRun={activeChangeRun}
              selectedRegionId={changeSelectedRegionId}
              view={changeView}
              busy={busy}
              onViewChange={setChangeView}
              onSelectRegion={handleChangeRegionSelect}
              onOpenRun={openChangeRun}
              onRunUpdated={handleChangeRunUpdated}
              onCatalogChanged={refreshChangeCatalog}
              onRecordsChanged={refresh}
              onSelectionChanged={handleChangeSelectionChange}
              onSelectRecordById={handleSelectChangeRecordById}
              onToast={setToast}
            />
          ) : (
            <>
          {scene && !scene.demo && workspaceVariant === 'gear' && (
            <GearMonitorPanel
              devices={gearDevices}
              videos={gearVideos}
              runs={gearRuns}
              activeRun={activeGearRun}
              selectedRecord={selectedLayer === 'gear' ? selected : null}
              busy={busy}
              seekRequest={gearSeek}
              poseRef={gearPoseRef}
              onRunLoaded={handleGearRunLoaded}
              onOpenRun={async (runId) => { await openGearRun(runId); }}
              onRecordsChanged={async () => { await refresh(); }}
              onSelectRecordById={handleSelectGearRecordById}
              onReview={handleGearReview}
              onVideosChanged={refreshGearCatalog}
              onUiState={setGearUi}
              onToast={setToast}
              onError={(message, isApi) => {
                if (!message) {
                  setConnectionError(null);
                  setApiError(null);
                } else if (isApi === false) {
                  setConnectionError(message);
                  setApiError(null);
                } else {
                  setApiError(message);
                  setConnectionError(null);
                }
              }}
            />
          )}
          {scene && !scene.demo && workspaceVariant === 'inspect' && (
            <TwoViewInspection
              cameras={cameras}
              frameA={twoFrameA}
              frameB={twoFrameB}
              setFrameA={updateTwoFrameA}
              setFrameB={updateTwoFrameB}
              pixelA={twoPixelA}
              pixelB={twoPixelB}
              setPixelA={updateTwoPixelA}
              setPixelB={updateTwoPixelB}
              result={twoResult}
              busy={busy}
              onLoadSample={loadTwoViewSample}
              onSubmit={() => { void submitTwoView(); }}
            />
          )}
          {scene && !scene.demo && workspaceVariant === 'inspect' && (
            <KeyframeInspection
              scene={scene}
              cameras={cameras}
              activeFrame={activeFrame}
              setActiveFrame={setActiveFrame}
              selected={selected}
              busy={busy}
              deviceKind={deviceKind}
              setDeviceKind={setDeviceKind}
              note={note}
              setNote={setNote}
              threshold={threshold}
              setThreshold={setThreshold}
              onCreate={(x, y) => { void createKeyframeRecord(x, y); }}
            />
          )}
          {selected ? <EvidenceDetail selected={selected} onReview={handleGearReview} /> : (
            <section className="panel detail-panel">
              <div className="panel-head detail-head"><div><div className="eyebrow">INSPECTION EVIDENCE</div><h2>巡检记录详情</h2></div></div>
              <div className="no-selection">
                <Camera size={24} />
                <span>{scene?.demo ? '选择一条记录或模拟设备' : '在双视角面板中点击同一部位并验证'}</span>
                <small>{scene?.demo ? '模拟联调数据会标明来源' : '记录会保存两图、点击像素、融合前独立落点、间距与最终状态，并可回到三维视图查看'}</small>
              </div>
            </section>
          )}
          <section className="panel quick-panel">
            <div className="panel-head">
              <div><div className="eyebrow">SIMULATION / DEV ONLY</div><h2>模拟联调</h2></div>
              <div className="quick-head-actions">
                <button className="reset-demo" onClick={() => void resetDemo()}>清空模拟</button>
                <span className="quick-tag">非真实数据</span>
              </div>
            </div>
            <div className="action-grid">
              <button className="action-card" disabled={busy} onClick={() => void runDemo('gauge', '模拟仪表异常')}>
                <span className="action-icon mint"><Gauge size={17} /></span><b>模拟仪表异常</b><small>模拟样例 · 非实测</small>
              </button>
              <button className="action-card" disabled={busy} onClick={() => void runDemo('thermal', '模拟热像热点')}>
                <span className="action-icon amber"><Thermometer size={17} /></span><b>模拟热像热点</b><small>下一阶段 · 非实测</small>
              </button>
              <button className="action-card" disabled={busy} onClick={() => void runDemo('paired', '模拟 RGB+热像')}>
                <span className="action-icon violet"><Radio size={17} /></span><b>模拟双光配对</b><small>下一阶段 · 非实测</small>
              </button>
            </div>
            {busy && <div className="busy-line"><LoaderCircle size={13} className="spin" />处理中…</div>}
          </section>
          <div className="status-strip">
            <div><span className="strip-light" /><b>后端 API</b><small>FastAPI</small></div>
            <div><span className="strip-light" /><b>记录存储</b><small>SQLite</small></div>
            <div><span className={`strip-light ${scene?.demo ? 'amber-light' : ''}`} /><b>VGGT</b><small>{scene?.demo ? '模拟模式' : '真实推理缓存'}</small></div>
          </div>
            </>
          )}
        </aside>
      </main>
      </div>
      )}
      {toast && <div className="toast"><span className="toast-dot" />{toast}<button onClick={() => setToast('')}>×</button></div>}
    </div>
  );
}

export default App;
