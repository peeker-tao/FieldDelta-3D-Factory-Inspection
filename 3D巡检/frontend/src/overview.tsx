import { useCallback, useEffect, useState } from 'react';
import type { CSSProperties, ReactNode } from 'react';
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  ArrowUpRight,
  Cuboid,
  Database,
  Download,
  Layers3,
  LoaderCircle,
  Play,
  RefreshCw,
  ScanLine,
  ShieldCheck,
  Thermometer,
  Video,
} from 'lucide-react';

export type AppMode = 'overview' | 'reconstruct' | 'motion' | 'anomaly';
export type ReconstructTab = 'vggt' | 'factory' | 'industrial' | 'rgbd';
export type MotionTab = 'video' | 'gear' | 'iris' | 'rh20t' | 'arm';
export type AnomalyTab = 'ir' | 'vis' | 'occupancy' | 'thermal3d';

export type PillarTab = { id: string; label: string; hint?: string };

export const RECONSTRUCT_TABS: PillarTab[] = [
  { id: 'vggt', label: 'VGGT 重建工作台', hint: 'IRIS-v2 Zone A · 多视角 → 融合点云' },
  { id: 'factory', label: 'A01 多视角点云巡检', hint: '仿真多视角基准' },
  { id: 'industrial', label: '工位物体 · 四机位', hint: '真实多视角样本' },
  { id: 'rgbd', label: '办公工位 · 书本', hint: '真实多视角样本' },
];

export const MOTION_TABS: PillarTab[] = [
  { id: 'video', label: '真实视频 3D 运动标注', hint: '5 个真实拍摄用例' },
  { id: 'gear', label: '台架单齿轮 · 视频测速', hint: '转速 / 告警 / 3D 姿态' },
  { id: 'iris', label: 'IRIS 三机位 · 运输车', hint: '实扫 + 运输车模拟' },
  { id: 'rh20t', label: '机械臂 · RH20T', hint: '真实实拍运动标注' },
  { id: 'arm', label: '机械臂 · IRIS', hint: 'IRIS-v2 实拍运动标注' },
];

export const ANOMALY_TABS: PillarTab[] = [
  { id: 'ir', label: '热像异常 · IR 温度', hint: '泵房 7 关键帧 + 模拟热像' },
  { id: 'vis', label: '外观异常 · VIS 可见光', hint: '仪表 / 阀门 / 工位（真实＋模拟）' },
  { id: 'occupancy', label: '检修区占用 · 基线对比', hint: '空置基准 vs 本次复扫' },
  { id: 'thermal3d', label: '泵房三维热场景', hint: '517,846 点 · RGB × 红外' },
];

type TabStripProps = {
  tabs: PillarTab[];
  active: string;
  note?: string;
  onChange: (id: string) => void;
};

/** Shared sub-navigation bar used inside each of the three capability pillars. */
export function PillarTabs({ tabs, active, note, onChange }: TabStripProps) {
  return (
    <div className="pillar-bar">
      <div className="pillar-tabs" role="tablist">
        {tabs.map((tab) => (
          <button
            key={tab.id}
            type="button"
            role="tab"
            aria-selected={tab.id === active}
            className={`pillar-tab ${tab.id === active ? 'active' : ''}`}
            onClick={() => onChange(tab.id)}
          >
            <b>{tab.label}</b>
            {tab.hint && <small>{tab.hint}</small>}
          </button>
        ))}
      </div>
      {note && <span className="pillar-note">{note}</span>}
    </div>
  );
}

type SceneInfo = {
  scene_id?: string;
  title?: string;
  demo?: boolean;
  model?: string;
  point_count?: number;
  scale_status?: string;
  cameras?: unknown[];
};

type MotionCase = {
  id: string;
  kind?: string;
  title?: string;
  subtitle?: string;
};

type EmbeddedItems = Record<string, { url: string; available: boolean; size_mb: number | null }>;

type OverviewData = {
  scene: SceneInfo | null;
  motionCases: MotionCase[];
  motionAvailable: boolean;
  embedded: EmbeddedItems | null;
  gearVideos: number | null;
  gearRuns: number | null;
  changeRuns: { total: number; completed: number } | null;
  occupancyStations: number | null;
  inspections: { total: number; reviewed: number } | null;
  anomalySamples: { ir: number; vis: number } | null;
};

const EMPTY_DATA: OverviewData = {
  scene: null,
  motionCases: [],
  motionAvailable: false,
  embedded: null,
  gearVideos: null,
  gearRuns: null,
  changeRuns: null,
  occupancyStations: null,
  inspections: null,
  anomalySamples: null,
};

async function getJson<T>(path: string): Promise<T | null> {
  try {
    const response = await fetch(path);
    if (!response.ok) return null;
    return (await response.json()) as T;
  } catch {
    return null;
  }
}

type OpenFn = (mode: AppMode, tab?: string) => void;

type SampleItem = {
  title: string;
  meta: string;
  mode: AppMode;
  tab: string;
  badge: string;
  kind: 'real' | 'synthetic' | 'sim';
  available?: boolean;
};

type PillarCardProps = {
  step: string;
  accent: string;
  icon: ReactNode;
  title: string;
  subtitle: string;
  description: string;
  chips: string[];
  samples: SampleItem[];
  cta: string;
  ctaTarget: { mode: AppMode; tab: string };
  onOpen: OpenFn;
};

function PillarCard({ step, accent, icon, title, subtitle, description, chips, samples, cta, ctaTarget, onOpen }: PillarCardProps) {
  const style = { '--accent': accent } as CSSProperties;
  return (
    <article className="pillar-card" style={style}>
      <div className="pillar-card-head">
        <span className="pillar-icon">{icon}</span>
        <div>
          <span className="pillar-step">{step}</span>
          <h2>{title}</h2>
          <span className="pillar-sub">{subtitle}</span>
        </div>
      </div>
      <p className="pillar-desc">{description}</p>
      <div className="pillar-chips">
        {chips.map((chip) => (
          <span key={chip} className="pillar-chip">{chip}</span>
        ))}
      </div>
      <div className="pillar-samples">
        {samples.map((sample) => (
          <button
            key={`${sample.mode}-${sample.tab}-${sample.title}`}
            type="button"
            className="sample-row"
            disabled={sample.available === false}
            title={sample.available === false ? '该演示页面在当前数据目录中未生成' : `打开：${sample.title}`}
            onClick={() => onOpen(sample.mode, sample.tab)}
          >
            <span className="sample-row-main">
              <b>{sample.title}</b>
              <small>{sample.meta}</small>
            </span>
            <span className={`sample-badge ${sample.kind}`}>{sample.available === false ? '未生成' : sample.badge}</span>
            <ArrowRight size={13} className="sample-arrow" />
          </button>
        ))}
      </div>
      <button type="button" className="pillar-cta" onClick={() => onOpen(ctaTarget.mode, ctaTarget.tab)}>
        <Play size={13} />{cta}<ArrowRight size={13} />
      </button>
    </article>
  );
}

export function OverviewPage({ onOpen, onToast }: { onOpen: OpenFn; onToast: (message: string) => void }) {
  const [data, setData] = useState<OverviewData>(EMPTY_DATA);
  const [loaded, setLoaded] = useState(false);
  const [failed, setFailed] = useState(false);

  const load = useCallback(async () => {
    const [scene, motion, embedded, gearVideos, gearRuns, changes, stations, summary, anomaly] = await Promise.all([
      getJson<SceneInfo>('/api/scene'),
      getJson<{ cases?: MotionCase[]; available?: boolean | string }>('/api/motion/cases'),
      getJson<{ items?: EmbeddedItems }>('/api/motion/embedded'),
      getJson<unknown[]>('/api/gear/videos'),
      getJson<unknown[]>('/api/gear/runs'),
      getJson<Array<{ id: string; status?: string }>>('/api/changes/runs'),
      getJson<unknown[]>('/api/occupancy/stations'),
      getJson<{ total?: number; reviewed?: number }>('/api/inspections/summary'),
      getJson<{ ir?: unknown[]; vis?: unknown[] }>('/anomaly/samples.json'),
    ]);
    const next: OverviewData = {
      scene,
      motionCases: Array.isArray(motion?.cases) ? motion.cases : [],
      motionAvailable: Boolean(motion),
      embedded: embedded?.items ?? null,
      gearVideos: Array.isArray(gearVideos) ? gearVideos.length : null,
      gearRuns: Array.isArray(gearRuns) ? gearRuns.length : null,
      changeRuns: Array.isArray(changes)
        ? { total: changes.length, completed: changes.filter((item) => item.status === 'completed').length }
        : null,
      occupancyStations: Array.isArray(stations) ? stations.length : null,
      inspections: summary && typeof summary.total === 'number'
        ? { total: summary.total, reviewed: Number(summary.reviewed ?? 0) }
        : null,
      anomalySamples: anomaly && (Array.isArray(anomaly.ir) || Array.isArray(anomaly.vis))
        ? { ir: anomaly.ir?.length ?? 0, vis: anomaly.vis?.length ?? 0 }
        : null,
    };
    setData(next);
    setFailed(scene === null && motion === null && changes === null && summary === null);
    setLoaded(true);
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const embeddedAvail = (name: string) => data.embedded?.[name]?.available !== false;

  const sceneId = data.scene?.scene_id ?? 'iris2-zoneA-plant';
  const pointCount = data.scene && !data.scene.demo && typeof data.scene.point_count === 'number' ? data.scene.point_count : null;
  const cameraCount = Array.isArray(data.scene?.cameras) ? data.scene.cameras.length : null;
  const motionCount = data.motionAvailable ? data.motionCases.length : null;

  const pointStat = pointCount != null ? `${(pointCount / 10000).toFixed(0)} 万` : '—';
  const pointLabel = pointCount != null ? `${pointCount.toLocaleString()} 点` : '点云—';
  const cameraLabel = cameraCount != null ? `${cameraCount} 关键帧` : '多关键帧';
  const motionLabel = motionCount != null ? `${motionCount} 例` : '—';
  const gearVideoLabel = data.gearVideos != null ? `${data.gearVideos} 段` : '—';
  const gearRunLabel = data.gearRuns != null ? `${data.gearRuns} 次` : '—';
  const changeLabel = data.changeRuns ? `${data.changeRuns.total} 次比对（${data.changeRuns.completed} 完成）` : '基线对比';
  const inspectionLabel = data.inspections ? `${data.inspections.total} 条巡检记录` : '巡检记录';
  const stationLabel = data.occupancyStations != null ? `${data.occupancyStations} 个工位` : '固定工位';
  const irCount = data.anomalySamples?.ir ?? 8;
  const visCount = data.anomalySamples?.vis ?? 4;
  const anomalyTotal = irCount + visCount;

  const samplesReconstruct: SampleItem[] = [
    {
      title: 'IRIS-v2 Zone A · VGGT 三维重建工作台',
      meta: `${cameraLabel}融合 · ${pointLabel} · 可按跨视角支持度实时筛选`,
      mode: 'reconstruct', tab: 'vggt', badge: '真实', kind: 'real',
    },
    {
      title: 'A01 多视角点云巡检',
      meta: '仿真多视角基准 · 独立离线页面（factory）',
      mode: 'reconstruct', tab: 'factory', badge: '仿真', kind: 'sim', available: embeddedAvail('factory'),
    },
    {
      title: '工位物体 · 四机位实拍',
      meta: '真实多视角开箱样本 · 工位物体标注（industrial）',
      mode: 'reconstruct', tab: 'industrial', badge: '真实', kind: 'real', available: embeddedAvail('industrial'),
    },
    {
      title: '办公工位 · 书本多视角',
      meta: '真实多视角样本 · 桌面物体标注（rgbd）',
      mode: 'reconstruct', tab: 'rgbd', badge: '真实', kind: 'real', available: embeddedAvail('rgbd'),
    },
  ];

  const samplesMotion: SampleItem[] = [
    {
      title: '真实视频 3D 运动标注',
      meta: `${motionLabel}真实拍摄 · 齿轮转动测量 / 物体移动事件`,
      mode: 'motion', tab: 'video', badge: '真实', kind: 'real',
    },
    {
      title: '台架单齿轮 · 视频测速与告警',
      meta: `${gearVideoLabel}样例视频 · ${gearRunLabel}分析 · 3D 齿轮姿态同步`,
      mode: 'motion', tab: 'gear', badge: '合成', kind: 'synthetic',
    },
    {
      title: 'IRIS 三机位 · 运输车运动',
      meta: 'IRIS-v2 实扫点云 · 运输车模拟运动标注（iris）',
      mode: 'motion', tab: 'iris', badge: '实扫+模拟', kind: 'sim', available: embeddedAvail('iris'),
    },
    {
      title: '机械臂 · RH20T 实拍',
      meta: 'RH20T 真实实拍 · 机械臂运动标注（rh20t）',
      mode: 'motion', tab: 'rh20t', badge: '真实', kind: 'real', available: embeddedAvail('rh20t'),
    },
    {
      title: '机械臂 · IRIS 实拍',
      meta: 'IRIS-v2 实拍 · 机械臂运动标注（arm）',
      mode: 'motion', tab: 'arm', badge: '真实', kind: 'real', available: embeddedAvail('arm'),
    },
  ];

  const samplesAnomaly: SampleItem[] = [
    {
      title: '热像异常 · IR 温度矩阵与热区标注',
      meta: `${irCount} 例：泵房 7 关键帧（IR + RGB）+ 模拟热像热点 · 阈值滑块 / 融合叠加`,
      mode: 'anomaly', tab: 'ir', badge: 'IR + 合成', kind: 'synthetic',
    },
    {
      title: '外观异常 · VIS 可见光标注',
      meta: `${visCount} 例：仪表读数越界 / 双视角同部位 / 关键帧定位 / 工位移位`,
      mode: 'anomaly', tab: 'vis', badge: 'VIS + 真实', kind: 'real',
    },
    {
      title: '检修区占用巡检 · 空置基准 vs 复扫',
      meta: `${stationLabel} · ${changeLabel} · 占用候选复核`,
      mode: 'anomaly', tab: 'occupancy', badge: '合成复扫', kind: 'synthetic',
    },
    {
      title: '泵房三维热场景 · RGB × 红外融合',
      meta: '517,846 点三维热场景 · 巡检轨迹 · 热区检测（thermal.html）',
      mode: 'anomaly', tab: 'thermal3d', badge: '合成场景', kind: 'synthetic',
    },
  ];

  return (
    <div className="overview">
      <section className="overview-hero">
        <div className="overview-hero-copy">
          <span className="overview-eyebrow"><Layers3 size={13} />FIELDDELTA · INDUSTRIAL SCENE DIGITAL INSPECTION</span>
          <h1>多视角重建 · 空间运动检测 · 跨模态静态异常标注</h1>
          <p className="overview-lead">
            输入同一空间的多视角图像重建三维场景；用该空间区域的视频检测动态目标与运动异常；
            再以跨模态图像（红外 IR 温度矩阵 + 可见光 VIS 图像）标注温度、外观、占用等静态异常。
          </p>
          <div className="overview-flow" aria-label="处理流程">
            <span className="flow-node input">多视角图片</span>
            <ArrowRight size={13} className="flow-arrow" />
            <span className="flow-node accent1">三维重建</span>
            <ArrowRight size={13} className="flow-arrow" />
            <span className="flow-node input">空间区域视频</span>
            <ArrowRight size={13} className="flow-arrow" />
            <span className="flow-node accent2">运动检测</span>
            <ArrowRight size={13} className="flow-arrow" />
            <span className="flow-node input">IR / VIS 图像</span>
            <ArrowRight size={13} className="flow-arrow" />
            <span className="flow-node accent3">静态异常标注</span>
          </div>
          <div className="overview-cta">
            <button type="button" className="ov-primary" onClick={() => onOpen('reconstruct', 'vggt')}>
              <Cuboid size={15} />从多视角图片重建 3D<ArrowRight size={14} />
            </button>
            <button type="button" className="ov-ghost" onClick={() => onOpen('motion', 'video')}>
              <Video size={15} />视频运动检测
            </button>
            <button type="button" className="ov-ghost" onClick={() => onOpen('anomaly', 'ir')}>
              <Thermometer size={15} />跨模态静态异常
            </button>
          </div>
        </div>

        <div className="overview-hero-side">
          <div className="overview-stats">
            <div className="ov-stat">
              <span className="ov-stat-icon mint"><Cuboid size={15} /></span>
              <small>多视角三维重建</small>
              <b>{pointStat}<em>点</em></b>
              <span className="ov-stat-sub">{sceneId} · {cameraLabel}</span>
            </div>
            <div className="ov-stat">
              <span className="ov-stat-icon amber"><Video size={15} /></span>
              <small>真实视频运动用例</small>
              <b>{motionLabel}</b>
              <span className="ov-stat-sub">齿轮转动 / 物体移动 · 真实拍摄</span>
            </div>
            <div className="ov-stat">
              <span className="ov-stat-icon amber"><Activity size={15} /></span>
              <small>台架齿轮视频分析</small>
              <b>{gearVideoLabel}<em>视频</em></b>
              <span className="ov-stat-sub">{gearRunLabel}分析 · 合成样例视频</span>
            </div>
            <div className="ov-stat">
              <span className="ov-stat-icon red"><ScanLine size={15} /></span>
              <small>跨模态静态异常样例</small>
              <b>{anomalyTotal}<em>例</em></b>
              <span className="ov-stat-sub">IR 热像 {irCount} · VIS 外观 {visCount} · {data.inspections ? `${data.inspections.total} 条记录` : '巡检记录'}</span>
            </div>
          </div>
          <div className="ov-side-foot">
            <span><Database size={12} />离线数据 · 本地服务</span>
            <button type="button" className="note-action" onClick={() => { void load(); onToast('样例统计已刷新'); }}>
              <RefreshCw size={12} />刷新统计
            </button>
          </div>
        </div>
      </section>

      {failed && (
        <div className="overview-warn" role="alert">
          <AlertTriangle size={14} />
          <span>无法读取样例统计（本地接口不可达）。仍可进入各工作台查看本地已打包的样例数据，或点击“刷新统计”重试。</span>
        </div>
      )}

      <section className="overview-pillars">
        <PillarCard
          step="STEP 01"
          accent="#58cbb4"
          icon={<Cuboid size={21} />}
          title="多视角图片 → 三维重建"
          subtitle="MULTI-VIEW IMAGES TO 3D"
          description="输入同一空间的多视角图像，由官方 VGGT-1B 推理几何与深度，结合 IRIS 站点位姿与 LiDAR 尺度标定融合为三维点云；可按跨视角深度一致性、支持度与邻域密度实时筛选。"
          chips={['官方 VGGT-1B', cameraLabel, pointLabel, 'VGGT / LiDAR 图层对照']}
          samples={samplesReconstruct}
          cta="进入三维重建工作台"
          ctaTarget={{ mode: 'reconstruct', tab: 'vggt' }}
          onOpen={onOpen}
        />
        <PillarCard
          step="STEP 02"
          accent="#e2af62"
          icon={<Video size={21} />}
          title="空间视频 → 运动检测"
          subtitle="VIDEO MOTION DETECTION IN 3D"
          description="输入该空间区域的视频，在重建的三维点云上定位运动组件：实测齿轮转速、方向与累计转角，提取移动目标的 3D 轨迹、事件时段与峰值，并按规则阈值实时判定与告警。"
          chips={['真实拍摄用例', '齿轮转动 / 物体移动', '3D 标注与轨迹', '台架转速告警', '多机位实拍']}
          samples={samplesMotion}
          cta="进入运动检测工作台"
          ctaTarget={{ mode: 'motion', tab: 'video' }}
          onOpen={onOpen}
        />
        <PillarCard
          step="STEP 03"
          accent="#f4776f"
          icon={<ScanLine size={21} />}
          title="跨模态图像 → 静态异常标注"
          subtitle="IR + VIS STATIC ANOMALY ANNOTATION"
          description="融合红外（IR）温度矩阵与可见光（VIS）图像：在热像上按温度阈值框出热区并叠加到同机位 RGB；在可见光图像上对仪表读数、设备部位与检修区占用 / 移位做关键帧、双视角与基线对比标注，并保留人工复核记录。"
          chips={['IR 温度矩阵', 'VIS 可见光', 'RGB × 红外融合', '空置基准对比', '人工复核']}
          samples={samplesAnomaly}
          cta="进入静态异常工作台"
          ctaTarget={{ mode: 'anomaly', tab: 'ir' }}
          onOpen={onOpen}
        />
      </section>

      <div className="overview-note">
        <span><ShieldCheck size={13} />真实 / 合成 / 仿真样例均在卡片与各页面内如实标注，不混用数据来源</span>
        <div className="overview-note-actions">
          {!loaded && <span className="note-loading"><LoaderCircle size={12} className="spin" />正在同步样例统计</span>}
          <button type="button" className="note-action" onClick={() => window.open('/api/inspections/export', '_blank')}>
            <Download size={12} />导出巡检记录
          </button>
          <button type="button" className="note-action" onClick={() => window.open('/thermal.html', '_blank', 'noopener,noreferrer')}>
            <ArrowUpRight size={12} />独立打开热巡检页
          </button>
        </div>
      </div>
    </div>
  );
}
