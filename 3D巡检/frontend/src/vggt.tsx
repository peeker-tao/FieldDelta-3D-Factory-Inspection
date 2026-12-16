import { Activity, AlertTriangle, Layers3, SlidersHorizontal } from 'lucide-react';

export type VggtPreset = {
  id: string;
  label: string;
  cross_view_tolerance: number;
  min_support: number;
  min_neighbors: number;
  single_view_opacity?: number;
  description?: string;
};
export type VggtArrayPlane = {
  name: string;
  dtype: string;
  components: number;
  offset: number;
  bytes: number;
};
export type VggtCandidatesInfo = {
  enabled?: boolean;
  count: number;
  byte_length: number;
  frames: number;
  other_view_columns: number;
  data_url: string;
  meta_url?: string;
  binary?: string;
  arrays: VggtArrayPlane[];
  presets: VggtPreset[];
  preset_stats?: { id: string; label: string; visible: number; supported: number; single_view: number; conflict: number; isolated_dropped: number }[];
  density?: { definition?: string; voxel_m?: number };
  error_encoding?: { sentinel_unobservable: number; scale: number; formula?: string };
  bbox_display_m?: { min: number[]; max: number[]; center: number[]; radius: number };
  note?: string;
};
export type VggtFilter = {
  preset: string;
  tolerance: number;
  minSupport: number;
  minNeighbors: number;
};
export type VggtStats = {
  visible: number;
  total: number;
  supported: number;
  single: number;
  conflict: number;
  isolatedDropped: number;
};

export function presetToFilter(preset: VggtPreset): VggtFilter {
  return {
    preset: preset.id,
    tolerance: preset.cross_view_tolerance,
    minSupport: preset.min_support,
    minNeighbors: preset.min_neighbors,
  };
}

export function VggtFilterPanel({
  info,
  layer,
  filter,
  stats,
  onChange,
}: {
  info: VggtCandidatesInfo | null;
  layer: 'vggt' | 'lidar';
  filter: VggtFilter;
  stats: VggtStats | null;
  onChange: (next: VggtFilter) => void;
}) {
  if (!info || !info.enabled) {
    return (
      <section className="panel vggt-filter-panel">
        <div className="panel-head">
          <div><div className="eyebrow">VGGT TUNABLE CLOUD</div><h2>VGGT 点云调节</h2></div>
        </div>
        <div className="vggt-empty">
          当前场景没有导出逐帧可调候选点（vggt_candidates）。
          <br />
          多视角深度融合场景（如 iris2-zoneA-plant）的 VGGT 图层直接显示已按站点位姿与 LiDAR 尺度标定后的融合点云（cloud.ply），不再提供逐帧候选调参。
        </div>
      </section>
    );
  }
  const presets = info.presets ?? [];
  const density = info.density?.voxel_m ?? 0.02;
  const isCustom = !presets.some(
    (preset) =>
      preset.id === filter.preset &&
      Math.abs(preset.cross_view_tolerance - filter.tolerance) < 1e-9 &&
      preset.min_support === filter.minSupport &&
      preset.min_neighbors === filter.minNeighbors,
  );
  const patch = (partial: Partial<VggtFilter>) => onChange({ ...filter, ...partial, preset: 'custom' });
  const total = info.count;
  return (
    <section className="panel vggt-filter-panel">
      <div className="panel-head">
        <div><div className="eyebrow">VGGT TUNABLE CLOUD</div><h2>VGGT 点云调节</h2></div>
        <span className="quick-tag">{layer === 'vggt' ? 'VGGT 图层生效中' : '切到 VGGT 图层生效'}</span>
      </div>
      <div className="vggt-presets">
        {presets.map((preset) => (
          <button
            key={preset.id}
            className={`kind-pill ${filter.preset === preset.id && !isCustom ? 'active' : ''}`}
            title={preset.description}
            onClick={() => onChange(presetToFilter(preset))}
          >
            {preset.label}
          </button>
        ))}
        {isCustom && <span className="kind-pill active">自定义</span>}
      </div>
      <div className="vggt-sliders">
        <label>
          <span>跨视角深度容差</span>
          <b>{(filter.tolerance * 100).toFixed(1)}%</b>
          <input
            type="range"
            min={0.5}
            max={20}
            step={0.5}
            value={Math.min(20, Math.max(0.5, filter.tolerance * 100))}
            onChange={(event) => patch({ tolerance: Number(event.target.value) / 100 })}
          />
        </label>
        <label>
          <span>最低支持视角数</span>
          <b>{filter.minSupport}</b>
          <input
            type="range"
            min={0}
            max={Math.max(1, info.other_view_columns)}
            step={1}
            value={filter.minSupport}
            onChange={(event) => patch({ minSupport: Number(event.target.value) })}
          />
        </label>
        <label>
          <span>孤立点过滤（邻域最少邻居数）</span>
          <b>{filter.minNeighbors}</b>
          <input
            type="range"
            min={0}
            max={200}
            step={5}
            value={Math.min(200, filter.minNeighbors)}
            onChange={(event) => patch({ minNeighbors: Number(event.target.value) })}
          />
        </label>
      </div>
      <div className="vggt-stats">
        <div><small>当前可见点数</small><b>{stats ? stats.visible.toLocaleString() : '—'} <em>/ {total.toLocaleString()}</em></b></div>
        <div><small>支持视角一致</small><b className="ok">{stats ? stats.supported.toLocaleString() : '—'}</b></div>
        <div><small>单视角可见（其他视角不可见/无有效深度）</small><b className="single">{stats ? stats.single.toLocaleString() : '—'}</b></div>
        <div><small>深度冲突（其他视角可见但超出容差）</small><b className="conflict">{stats ? stats.conflict.toLocaleString() : '—'}</b></div>
        <div><small>孤立点被过滤</small><b>{stats ? stats.isolatedDropped.toLocaleString() : '—'}</b></div>
      </div>
      <div className="vggt-legend">
        <span><i className="vggt-dot supported" />支持一致</span>
        <span><i className="vggt-dot single" />单视角可见（完整模式低透明度）</span>
        <span><i className="vggt-dot conflict" />深度冲突（橙色）</span>
      </div>
      <div className="keyframe-hint">
        <SlidersHorizontal size={13} />
        <span>
          邻域密度按 {Math.round(density * 1000)} mm 体素 3×3×3 邻域候选点数（不含自身）计算；预处理补边与无效深度始终排除。
          调节仅更新当前可见点并复用已加载缓存，历史巡检记录坐标与定位数据保持不变。
        </span>
      </div>
      <div className="vggt-note">
        <Activity size={12} /> <span>预设：{presets.map((preset) => preset.label).join(' / ')}；单视角可见点仅在“完整”模式以低透明度显示。</span>
      </div>
      {layer !== 'vggt' && (
        <div className="vggt-warn"><AlertTriangle size={12} /> 当前显示 {layer === 'lidar' ? 'LiDAR' : '其他'} 图层；切到“VGGT 重建”后应用上述过滤参数。</div>
      )}
      <div className="vggt-note muted">
        <Layers3 size={12} /> 数据来源：{info.binary ?? 'VGGT 深度缓存'}（{info.count.toLocaleString()} 候选点，{info.frames} 视角）
      </div>
    </section>
  );
}
