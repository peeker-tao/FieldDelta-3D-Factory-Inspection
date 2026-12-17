import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  Camera,
  Crosshair,
  Cuboid,
  Eye,
  Flame,
  Image as ImageIcon,
  Layers3,
  LoaderCircle,
  RefreshCw,
  ScanLine,
  Thermometer,
} from 'lucide-react';
import { PUMP_VIDEO, PumpVideoPlayer } from './anomalyVideo';
import type { AppMode } from './overview';

/* ------------------------------------------------------------------ types */

type Tag = { label: string; kind: string };

type Hotspot = {
  box: [number, number, number, number];
  name: string;
  peak: number;
  avg: number;
  rise: number;
  area: number;
};

type AltImage = { label: string; src: string };

type IrSample = {
  id: string;
  series: string;
  group: string;
  title: string;
  subtitle: string;
  peak: number;
  frame: number | null;
  time_s: number | null;
  width: number;
  height: number;
  ir: string;
  rgb: string | null;
  alt_images?: AltImage[];
  temp_min: number;
  temp_max: number;
  threshold: { min: number; max: number; default: number; unit: string };
  rows: Record<string, Hotspot[]>;
  tags: Tag[];
  facts: [string, string][];
  declaration: string;
};

type Marker = { x: number; y: number; r?: number; label?: string; kind?: string };

type VisImage = {
  label: string;
  src: string;
  width: number;
  height: number;
  markers: Marker[];
  caption?: string;
};

type VisSample = {
  id: string;
  group: string;
  title: string;
  subtitle: string;
  category: string;
  images: VisImage[];
  facts: [string, string][];
  tags: Tag[];
  declaration: string;
  action?: { label: string; mode: string; tab: string };
};

type SamplePack = {
  generated_at: string;
  palette: string[];
  ir: IrSample[];
  vis: VisSample[];
};

type NavigateFn = (mode: AppMode, options?: { tab?: string }) => void;

/* -------------------------------------------------------------- data hook */

let packPromise: Promise<SamplePack | null> | null = null;

function loadPack(): Promise<SamplePack | null> {
  if (!packPromise) {
    packPromise = fetch('/anomaly/samples.json')
      .then((response) => (response.ok ? (response.json() as Promise<SamplePack>) : null))
      .catch(() => null);
    void packPromise.then((value) => {
      if (!value) packPromise = null;
    });
  }
  return packPromise;
}

function useSamplePack() {
  const [pack, setPack] = useState<SamplePack | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);

  const reload = useCallback(async () => {
    setLoading(true);
    setError('');
    const value = await loadPack();
    if (value) {
      setPack(value);
    } else {
      setError('样例索引 /anomaly/samples.json 读取失败');
    }
    setLoading(false);
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  return { pack, error, loading, reload };
}

function tagClass(kind: string) {
  if (kind === 'synthetic') return 'tag synthetic';
  if (kind === 'real') return 'tag real';
  if (kind === 'ir') return 'tag ir';
  if (kind === 'vis') return 'tag vis';
  return 'tag';
}

function LoadingBlock({ error, loading, onRetry }: { error: string; loading: boolean; onRetry: () => void }) {
  if (!loading && !error) return null;
  return (
    <div className="anomaly-loading">
      {error ? (
        <>
          <AlertTriangle size={16} />
          <span>{error}</span>
          <button type="button" className="banner-action" onClick={onRetry}>
            <RefreshCw size={12} />重试
          </button>
        </>
      ) : (
        <>
          <LoaderCircle size={16} className="spin" />
          <span>正在加载静态异常样例…</span>
        </>
      )}
    </div>
  );
}

/* ----------------------------------------------------- IR thermal workspace */

function buildGradient(palette: string[]) {
  if (!palette.length) return '';
  const n = palette.length;
  const stops: string[] = [];
  const steps = 16;
  for (let i = 0; i <= steps; i += 1) {
    const color = palette[Math.round((i / steps) * (n - 1))];
    stops.push(`${color} ${((i / steps) * 100).toFixed(1)}%`);
  }
  return `linear-gradient(90deg, ${stops.join(', ')})`;
}

function nearestThreshold(sample: IrSample, value: number) {
  const keys = Object.keys(sample.rows)
    .map((key) => Number(key))
    .filter((key) => Number.isFinite(key))
    .sort((a, b) => a - b);
  if (!keys.length) return value;
  let best = keys[0];
  for (const key of keys) {
    if (Math.abs(key - value) < Math.abs(best - value)) best = key;
  }
  return best;
}

export function AnomalyIrWorkspace({ onNavigate }: { onNavigate: NavigateFn }) {
  const { pack, error, loading, reload } = useSamplePack();
  const samples = pack?.ir ?? [];
  const [selectedId, setSelectedId] = useState('');
  const [view, setView] = useState<'ir' | 'rgb' | 'fuse'>('ir');
  const [fuseAlpha, setFuseAlpha] = useState(0.45);
  const [showBoxes, setShowBoxes] = useState(true);
  const [threshold, setThreshold] = useState<number | null>(null);
  const [hotIndex, setHotIndex] = useState(0);

  useEffect(() => {
    if (!samples.length) return;
    if (!selectedId || (!samples.some((s) => s.id === selectedId) && selectedId !== PUMP_VIDEO.id)) {
      setSelectedId(PUMP_VIDEO.id);
    }
  }, [samples, selectedId]);

  const sample = samples.find((s) => s.id === selectedId) ?? null;
  const isVideo = selectedId === PUMP_VIDEO.id;
  const videoKeyframes = useMemo(() => {
    const map: Record<number, { frame: number; subtitle: string; hotspots: Hotspot[] }> = {};
    for (const item of samples) {
      if (item.series === 'pump' && item.frame != null) {
        map[item.frame] = {
          frame: item.frame,
          subtitle: item.subtitle,
          hotspots: item.rows['58'] ?? [],
        };
      }
    }
    return map;
  }, [samples]);

  useEffect(() => {
    if (!sample) return;
    setThreshold(sample.threshold.default);
    setHotIndex(0);
    setView('ir');
  }, [sample?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (isVideo) {
      document.getElementById('anomaly-main-scroll')?.scrollTo({ top: 0 });
    }
  }, [isVideo]);

  const hasVis = Boolean(sample?.rgb);
  useEffect(() => {
    if (sample && !hasVis && view !== 'ir') setView('ir');
  }, [sample, hasVis, view]);

  const effectiveThreshold = sample ? nearestThreshold(sample, threshold ?? sample.threshold.default) : 0;
  const hotspots = sample ? sample.rows[String(effectiveThreshold)] ?? [] : [];
  const gradient = useMemo(() => buildGradient(pack?.palette ?? []), [pack]);
  const pumpFrames = samples.filter((s) => s.series === 'pump');

  useEffect(() => {
    if (hotIndex >= hotspots.length) setHotIndex(0);
  }, [hotspots, hotIndex]);

  if (loading || error || !pack) {
    return (
      <div className="anomaly-shell">
        <LoadingBlock error={error} loading={loading} onRetry={reload} />
      </div>
    );
  }

  const rgbOpacity = view === 'rgb' ? 1 : view === 'fuse' ? fuseAlpha : 0;
  const irOpacity = view === 'rgb' ? 0 : 1;

  return (
    <div className="anomaly-shell anomaly-ir">
      <aside className="anomaly-side">
        <section className="panel anomaly-list-panel">
          <div className="panel-head">
            <div>
              <div className="eyebrow">IR THERMAL ANOMALY</div>
              <h2>热像异常样例</h2>
            </div>
            <span className="quick-tag">{samples.length} 例 + 视频</span>
          </div>
          <div className="anomaly-list">
            <button
              type="button"
              className={`anomaly-card anomaly-card-video ${isVideo ? 'active' : ''}`}
              onClick={() => setSelectedId(PUMP_VIDEO.id)}
              title="播放泵房 120 帧同步双路视频序列（IR 红外参考视频 + RGB 可见光视频）"
            >
              <span className="anomaly-thumb">
                <img src="/anomaly/ir/pump_ir_F060.jpg" alt="泵房同步双路视频序列" loading="lazy" />
                <i className="anomaly-play">▶</i>
              </span>
              <span className="anomaly-card-copy">
                <b>泵房同步双路视频序列（120 帧）</b>
                <small>IR 红外参考视频 + RGB 可见光视频 · 15 fps · 8.0 s</small>
                <span className="anomaly-card-meta">双路并排 / 红外 / 可见光 / 融合 · 关键帧热区标注</span>
              </span>
            </button>
            <button
              type="button"
              className="anomaly-card anomaly-card-3d"
              onClick={() => onNavigate('anomaly', { tab: 'thermal3d' })}
              title="打开泵房三维热场景：可见光 RGB 三维点云 + 同机位红外参考图"
            >
              <span className="anomaly-thumb">
                <img src="/anomaly/ir/pump_ir_F060.jpg" alt="泵房三维场景 + 红外参考图" loading="lazy" />
              </span>
              <span className="anomaly-card-copy">
                <b>泵房三维场景 + 红外参考图</b>
                <small>可见光 RGB 三维点云 × 7 张同机位红外参考图</small>
                <span className="anomaly-card-meta">三维温度着色 / 融合 / 热区检测 · 点击三维点读温度</span>
              </span>
            </button>
            {samples.map((item) => (
              <button
                key={item.id}
                type="button"
                className={`anomaly-card ${item.id === selectedId ? 'active' : ''}`}
                onClick={() => setSelectedId(item.id)}
              >
                <span className="anomaly-thumb">
                  <img src={item.ir} alt={item.title} loading="lazy" />
                </span>
                <span className="anomaly-card-copy">
                  <b>{item.title}</b>
                  <small>{item.group}</small>
                  <span className="anomaly-card-meta">
                    {item.peak ? `${item.peak.toFixed(1)} °C 峰值` : item.subtitle}
                  </span>
                </span>
              </button>
            ))}
          </div>
        </section>
        <section className="panel anomaly-side-note">
          <div className="section-label"><span>样例说明</span><span className="meta-status"><span className="live-dot" />{samples.length} 例</span></div>
          <p>
            左侧样例均为内置离线数据。首项「泵房同步双路视频序列」为 120 帧、15 fps 的模拟红外温度视频与同机位
            可见光 RGB 视频逐帧配对（1036×588，同一内参 / 视点 / 时间轴），可双路并排、单独查看红外或可见光、
            或按透明度融合，并在 7 个关键帧（F000/F020/F040/F060/F080/F100/F119）查看热区数值。
            「泵房三维场景 + 红外参考图」演示 517,846 点可见光 RGB 三维点云与 7 张同机位红外参考图叠加，
            点击三维点可读出该点温度。下方 8 个 2D 样例为 7 个关键帧成对图像与 1 例模拟热像热点温度矩阵。
          </p>
          <div className="anomaly-actions">
            <button type="button" className="anomaly-link" onClick={() => setSelectedId(PUMP_VIDEO.id)}>
              <Flame size={13} />播放泵房同步双路视频序列<ArrowRight size={12} />
            </button>
            <button type="button" className="anomaly-link" onClick={() => onNavigate('anomaly', { tab: 'thermal3d' })}>
              <Layers3 size={13} />打开泵房三维热场景（517,846 点）<ArrowRight size={12} />
            </button>
          </div>
        </section>
      </aside>

      <section className="anomaly-main">
        {isVideo && <PumpVideoPlayer keyframes={videoKeyframes} onNavigate={onNavigate} />}
        {sample && !isVideo && (
          <>
            <div className="anomaly-head">
              <div className="anomaly-head-copy">
                <span className="eyebrow">{sample.group}</span>
                <h2>{sample.title}<span className="anomaly-cat">{sample.frame != null ? `帧 #${sample.frame} · ${sample.time_s?.toFixed(2) ?? '0.00'} s` : '模拟温度矩阵'}</span></h2>
                <p>{sample.subtitle}</p>
              </div>
              <div className="anomaly-modes">
                <div className="anomaly-mode-group" role="group" aria-label="显示模式">
                  <button type="button" className={view === 'ir' ? 'active' : ''} onClick={() => setView('ir')}>
                    <Flame size={13} />红外 IR
                  </button>
                  <button type="button" className={view === 'rgb' ? 'active' : ''} disabled={!hasVis} title={hasVis ? '同机位 RGB 可见光图' : '该样例仅提供模拟温度矩阵，无同机位可见光图'} onClick={() => setView('rgb')}>
                    <ImageIcon size={13} />可见光 RGB
                  </button>
                  <button type="button" className={view === 'fuse' ? 'active' : ''} disabled={!hasVis} title={hasVis ? 'RGB 与红外叠加融合' : '该样例无可叠加的可见光图'} onClick={() => setView('fuse')}>
                    <Layers3 size={13} />融合
                  </button>
                </div>
                <button type="button" className={`anomaly-toggle ${showBoxes ? 'on' : ''}`} onClick={() => setShowBoxes((v) => !v)}>
                  <Crosshair size={13} />{showBoxes ? '隐藏标注' : '显示标注'}
                </button>
              </div>
            </div>

            <div className="ir-stage-card">
              <div
                className="ir-stage"
                style={{
                  aspectRatio: `${sample.width} / ${sample.height}`,
                  maxWidth: `calc(54vh * ${(sample.width / sample.height).toFixed(4)})`,
                }}
              >
                <img className="ir-layer" src={sample.ir} alt={`${sample.title} 红外热像`} style={{ opacity: irOpacity }} draggable={false} />
                {sample.rgb && (
                  <img className="ir-layer" src={sample.rgb} alt={`${sample.title} 可见光图`} style={{ opacity: rgbOpacity }} draggable={false} />
                )}
                {showBoxes && hotspots.map((hot, index) => {
                  const [x, y, w, h] = hot.box;
                  const active = index === hotIndex;
                  return (
                    <div
                      key={`${hot.name}-${index}`}
                      className={`ir-box ${active ? 'active' : ''}`}
                      style={{
                        left: `${(x / sample.width) * 100}%`,
                        top: `${(y / sample.height) * 100}%`,
                        width: `${(w / sample.width) * 100}%`,
                        height: `${(h / sample.height) * 100}%`,
                        minWidth: 18,
                        minHeight: 18,
                      }}
                      onClick={() => setHotIndex(index)}
                    >
                      <span className="ir-box-tag">{hot.name.split(' ')[0]} · {hot.peak.toFixed(1)}°C</span>
                    </div>
                  );
                })}
                <span className="ir-stage-mode">
                  {view === 'ir' ? '红外热像（伪彩温度图）' : view === 'rgb' ? '可见光 RGB（同机位）' : `融合（RGB ${Math.round(fuseAlpha * 100)}% / 红外 ${Math.round((1 - fuseAlpha) * 100)}%）`}
                </span>
              </div>
              <div className="ir-stage-foot">
                <div className="ir-colorbar">
                  <span className="ir-cb-label">{sample.temp_min.toFixed(0)} °C</span>
                  <div className="ir-cb-track">
                    <div className="ir-cb-bar" style={{ background: gradient }} />
                    <span className="ir-cb-mid">{((sample.temp_min + sample.temp_max) / 2).toFixed(0)} °C</span>
                  </div>
                  <span className="ir-cb-label">{sample.temp_max.toFixed(0)} °C</span>
                </div>
                {view === 'fuse' && (
                  <label className="ir-alpha">
                    红外透明度
                    <input type="range" min={0} max={100} value={Math.round((1 - fuseAlpha) * 100)} onChange={(event) => setFuseAlpha(1 - Number(event.target.value) / 100)} />
                    <b>{Math.round((1 - fuseAlpha) * 100)}%</b>
                  </label>
                )}
                <span className="ir-stage-hint">固定色标 {sample.temp_min.toFixed(0)}–{sample.temp_max.toFixed(0)} °C · {sample.width}×{sample.height}</span>
              </div>
            </div>

            {sample.alt_images && sample.alt_images.length > 0 && (
              <div className="anomaly-alt-row">
                <span className="anomaly-alt-label"><ImageIcon size={13} />原始数据图：</span>
                {sample.alt_images.map((alt) => (
                  <button key={alt.src} type="button" className="anomaly-alt" onClick={() => window.open(alt.src, '_blank', 'noopener,noreferrer')}>
                    <img src={alt.src} alt={alt.label} loading="lazy" />
                    <span>{alt.label}</span>
                  </button>
                ))}
              </div>
            )}

            {sample.series === 'pump' && pumpFrames.length > 1 && (
              <div className="anomaly-filmstrip">
                <span className="anomaly-filmstrip-label"><Camera size={13} />关键帧序列（7 帧）</span>
                <div className="anomaly-filmstrip-list">
                  {pumpFrames.map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      className={`anomaly-frame ${item.id === selectedId ? 'active' : ''}`}
                      onClick={() => { setSelectedId(item.id); }}
                      title={`${item.title} · ${item.subtitle}`}
                    >
                      <img src={item.ir} alt={item.title} loading="lazy" />
                      <b>F{String(item.frame).padStart(3, '0')}</b>
                      <small>{item.time_s?.toFixed(2)} s</small>
                    </button>
                  ))}
                </div>
              </div>
            )}
          </>
        )}
      </section>

      {isVideo && (
        <aside className="anomaly-info">
          <section className="panel anomaly-kv-panel">
            <div className="section-label"><span>视频序列信息与数据属性</span><span className="meta-status"><span className="live-dot" />离线内置</span></div>
            <div className="anomaly-tags">
              <span className="tag ir">IR 红外温度</span>
              <span className="tag vis">RGB 可见光</span>
              <span className="tag synthetic">合成场景</span>
              <span className="tag synthetic">模拟温度矩阵</span>
            </div>
            <div className="anomaly-kv">
              <div><small>视频规格</small><b>120 帧 · 15 fps · 8.0 s · 1036×588</b></div>
              <div><small>两路通道</small><b>IR 红外参考视频（伪彩温度）+ RGB 可见光视频</b></div>
              <div><small>同步方式</small><b>同一内参、同一视点、同一时间轴逐帧配对</b></div>
              <div><small>红外视频</small><b>模拟温度矩阵 16–86 °C，inferno 伪彩逐帧渲染</b></div>
              <div><small>关键帧</small><b>F000 / F020 / F040 / F060 / F080 / F100 / F119</b></div>
              <div><small>三维映射</small><b>关键帧温度逐像素映射到 517,846 点 RGB 点云</b></div>
              <div><small>视频来源</small><b>由 scripts/thermal_rgb 确定性渲染生成；关键帧与页面内嵌图一致</b></div>
            </div>
          </section>
          <section className="panel anomaly-decl-panel">
            <div className="section-label"><span>数据声明</span><span className="quick-tag">如实标注</span></div>
            <p className="anomaly-decl">
              泵房为程序化合成场景；红外视频来自同机位模拟温度矩阵（相对预设正常工况的温升），并非实测红外视频；
              可见光视频为同一场景的程序化渲染。两路视频用于演示红外 / 可见光双路复核、融合与关键帧热区标注。
            </p>
            <div className="anomaly-actions">
              <button type="button" className="anomaly-link primary" onClick={() => onNavigate('anomaly', { tab: 'thermal3d' })}>
                <Layers3 size={13} />在泵房三维热场景中查看<ArrowRight size={12} />
              </button>
              <button type="button" className="anomaly-link" onClick={() => setSelectedId('pump-F060')}>
                <ImageIcon size={13} />查看 F060 关键帧图像<ArrowRight size={12} />
              </button>
            </div>
          </section>
        </aside>
      )}
      {sample && (
        <aside className="anomaly-info">
          <section className="panel anomaly-threshold-panel">
            <div className="section-label"><span>温度阈值</span><span className="anomaly-temp-badge"><Thermometer size={12} />{effectiveThreshold} °C</span></div>
            <input
              type="range"
              className="anomaly-slider"
              min={sample.threshold.min}
              max={sample.threshold.max}
              step={1}
              value={effectiveThreshold}
              onChange={(event) => setThreshold(Number(event.target.value))}
            />
            <div className="anomaly-slider-ends">
              <small>{sample.threshold.min} °C</small>
              <small>拖动筛选热区（≥ 阈值的像素聚类）</small>
              <small>{sample.threshold.max} °C</small>
            </div>
            <div className="anomaly-hot-head">
              <span>当前阈值下热区</span>
              <b>{hotspots.length} 处</b>
            </div>
            {hotspots.length ? (
              <div className="anomaly-hot-list">
                {hotspots.map((hot, index) => (
                  <button
                    key={`${hot.name}-${index}`}
                    type="button"
                    className={`anomaly-hot ${index === hotIndex ? 'active' : ''}`}
                    onClick={() => setHotIndex(index)}
                  >
                    <span className="anomaly-hot-head-row">
                      <b>{hot.name}</b>
                      <strong>{hot.peak.toFixed(1)} °C</strong>
                    </span>
                    <span className="anomaly-hot-meta">
                      均值 {hot.avg.toFixed(1)} °C · 温升 +{hot.rise.toFixed(1)} °C · {hot.area} px
                    </span>
                    <span className="anomaly-hot-meta">
                      框位置 [{hot.box[0]}, {hot.box[1]}, {hot.box[2]} × {hot.box[3]}]
                    </span>
                  </button>
                ))}
              </div>
            ) : (
              <div className="anomaly-hot-empty">当前阈值 {effectiveThreshold} °C 下未检出热区，可降低阈值查看。</div>
            )}
          </section>

          <section className="panel anomaly-kv-panel">
            <div className="section-label"><span>样例信息与数据属性</span><span className="meta-status"><span className="live-dot" />离线内置</span></div>
            <div className="anomaly-tags">
              {sample.tags.map((tag) => (
                <span key={tag.label} className={tagClass(tag.kind)}>{tag.label}</span>
              ))}
            </div>
            <div className="anomaly-kv">
              {sample.facts.map(([label, value]) => (
                <div key={label}><small>{label}</small><b>{value}</b></div>
              ))}
            </div>
          </section>

          <section className="panel anomaly-decl-panel">
            <div className="section-label"><span>数据声明</span><span className="quick-tag">如实标注</span></div>
            <p className="anomaly-decl">{sample.declaration}</p>
            <div className="anomaly-actions">
              <button type="button" className="anomaly-link" onClick={() => onNavigate('anomaly', { tab: 'vis' })}>
                <ScanLine size={13} />查看外观异常 VIS 样例<ArrowRight size={12} />
              </button>
            </div>
          </section>
        </aside>
      )}
    </div>
  );
}

/* ------------------------------------------------------- VIS appearance tab */

export function AnomalyVisWorkspace({ onNavigate }: { onNavigate: NavigateFn }) {
  const { pack, error, loading, reload } = useSamplePack();
  const samples = pack?.vis ?? [];
  const [selectedId, setSelectedId] = useState('');

  useEffect(() => {
    if (!samples.length) return;
    if (!samples.some((s) => s.id === selectedId)) {
      setSelectedId(samples[0].id);
    }
  }, [samples, selectedId]);

  const sample = samples.find((s) => s.id === selectedId) ?? null;

  if (loading || error || !pack) {
    return (
      <div className="anomaly-shell">
        <LoadingBlock error={error} loading={loading} onRetry={reload} />
      </div>
    );
  }

  return (
    <div className="anomaly-shell anomaly-vis">
      <aside className="anomaly-side">
        <section className="panel anomaly-list-panel">
          <div className="panel-head">
            <div>
              <div className="eyebrow">VIS APPEARANCE ANOMALY</div>
              <h2>外观异常样例</h2>
            </div>
            <span className="quick-tag">{samples.length} 例</span>
          </div>
          <div className="anomaly-list">
            {samples.map((item) => (
              <button
                key={item.id}
                type="button"
                className={`anomaly-card ${item.id === selectedId ? 'active' : ''}`}
                onClick={() => setSelectedId(item.id)}
              >
                <span className="anomaly-thumb">
                  <img src={item.images[0].src} alt={item.title} loading="lazy" />
                </span>
                <span className="anomaly-card-copy">
                  <b>{item.title}</b>
                  <small>{item.group}</small>
                  <span className="anomaly-card-tags">
                    {item.tags.slice(0, 2).map((tag) => (
                      <i key={tag.label} className={tagClass(tag.kind)}>{tag.label}</i>
                    ))}
                  </span>
                </span>
              </button>
            ))}
          </div>
        </section>
        <section className="panel anomaly-side-note">
          <div className="section-label"><span>样例说明</span><span className="meta-status"><span className="live-dot" />{samples.length} 例</span></div>
          <p>
            可见光（VIS）静态异常标注样例：仪表读数越界（模拟仪表）、双视角同部位米制定位（真实 IRIS-v2）、
            关键帧点击三维定位（真实 IRIS-v2）、检修区占用 / 移位变化（合成对照）。标注点与框均按图像坐标叠加显示，
            每例均注明真实 / 模拟 / 合成属性。
          </p>
          <button type="button" className="anomaly-link" onClick={() => onNavigate('reconstruct', { tab: 'vggt' })}>
            <Cuboid size={13} />进入 VGGT 重建工作台（关键帧 / 双视角标注）<ArrowRight size={12} />
          </button>
        </section>
      </aside>

      <section className="anomaly-main">
        {sample && (
          <>
            <div className="anomaly-head">
              <div className="anomaly-head-copy">
                <span className="eyebrow">{sample.group}</span>
                <h2>{sample.title}<span className="anomaly-cat">{sample.category}</span></h2>
                <p>{sample.subtitle}</p>
              </div>
              <div className="anomaly-tags anomaly-head-tags">
                {sample.tags.map((tag) => (
                  <span key={tag.label} className={tagClass(tag.kind)}>{tag.label}</span>
                ))}
              </div>
            </div>

            <div className={`vis-grid ${sample.images.length > 1 ? 'two' : 'one'}`}>
              {sample.images.map((image, index) => (
                <figure key={`${image.src}-${index}`} className="vis-card">
                  <figcaption className="vis-card-head">
                    <span className="vis-card-index">{String.fromCharCode(65 + index)}</span>
                    <b>{image.label}</b>
                    <small>{image.width}×{image.height}</small>
                  </figcaption>
                  <div className="vis-img-wrap" style={{ aspectRatio: `${image.width} / ${image.height}` }}>
                    <img src={image.src} alt={image.label} draggable={false} />
                    {image.markers.map((marker, mIndex) => {
                      const radius = (marker.r ?? 0.04) * 100;
                      return (
                        <span
                          key={`${marker.label ?? 'm'}-${mIndex}`}
                          className={`vis-marker ${marker.kind ?? 'a'}`}
                          style={{ left: `${marker.x * 100}%`, top: `${marker.y * 100}%`, width: `${radius * 2}%` }}
                        >
                          {marker.label && <i>{marker.label}</i>}
                        </span>
                      );
                    })}
                  </div>
                  {image.caption && <p className="vis-card-caption">{image.caption}</p>}
                </figure>
              ))}
            </div>
          </>
        )}
      </section>

      {sample && (
        <aside className="anomaly-info">
          <section className="panel anomaly-kv-panel">
            <div className="section-label"><span>标注结果与数据属性</span><span className="meta-status"><span className="live-dot" />离线内置</span></div>
            <div className="anomaly-kv">
              {sample.facts.map(([label, value]) => (
                <div key={label}><small>{label}</small><b>{value}</b></div>
              ))}
            </div>
          </section>

          <section className="panel anomaly-decl-panel">
            <div className="section-label"><span>数据声明</span><span className="quick-tag">如实标注</span></div>
            <p className="anomaly-decl">{sample.declaration}</p>
            <div className="anomaly-actions">
              {sample.action && (
                <button
                  type="button"
                  className="anomaly-link primary"
                  onClick={() => onNavigate(sample.action!.mode as AppMode, { tab: sample.action!.tab })}
                >
                  <Layers3 size={13} />{sample.action.label}<ArrowRight size={12} />
                </button>
              )}
              <button type="button" className="anomaly-link" onClick={() => onNavigate('anomaly', { tab: 'ir' })}>
                <Flame size={13} />查看热像异常 IR 样例<ArrowRight size={12} />
              </button>
            </div>
          </section>

          <section className="panel anomaly-kv-panel">
            <div className="section-label"><span>图像文件</span><span className="quick-tag">离线可用</span></div>
            <div className="anomaly-file-list">
              {sample.images.map((image) => (
                <button key={image.src} type="button" className="anomaly-file" onClick={() => window.open(image.src, '_blank', 'noopener,noreferrer')}>
                  <Eye size={12} />
                  <span>{image.src}</span>
                </button>
              ))}
            </div>
          </section>
        </aside>
      )}
    </div>
  );
}
