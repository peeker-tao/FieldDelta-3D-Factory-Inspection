import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { CSSProperties } from 'react';
import {
  ArrowRight,
  ChevronLeft,
  ChevronRight,
  Flame,
  Image as ImageIcon,
  Layers3,
  Pause,
  Play,
  SkipBack,
  SkipForward,
} from 'lucide-react';
import type { AppMode } from './overview';

export const PUMP_VIDEO = {
  id: 'pump-video',
  ir: '/anomaly/video/pump_ir.mp4',
  rgb: '/anomaly/video/pump_rgb.mp4',
  fps: 15,
  frames: 120,
  width: 1036,
  height: 588,
  keyframes: [0, 20, 40, 60, 80, 100, 119],
};

type VideoHotspot = {
  box: [number, number, number, number];
  name: string;
  peak: number;
  avg: number;
  rise: number;
  area: number;
};

type KeyframeInfo = {
  frame: number;
  subtitle: string;
  hotspots: VideoHotspot[];
};

type PumpVideoPlayerProps = {
  keyframes: Record<number, KeyframeInfo>;
  onNavigate: (mode: AppMode, options?: { tab?: string }) => void;
};

function fmtFrame(frame: number, fps: number) {
  return { label: `F${String(frame).padStart(3, '0')}`, time: (frame / fps).toFixed(2) };
}

export function PumpVideoPlayer({ keyframes, onNavigate }: PumpVideoPlayerProps) {
  const irRef = useRef<HTMLVideoElement | null>(null);
  const rgbRef = useRef<HTMLVideoElement | null>(null);
  const [playing, setPlaying] = useState(false);
  const [frame, setFrame] = useState(0);
  const [mode, setMode] = useState<'dual' | 'ir' | 'rgb' | 'fuse'>('dual');
  const [fuseAlpha, setFuseAlpha] = useState(0.45);
  const [failed, setFailed] = useState(false);

  const { fps, frames } = PUMP_VIDEO;
  const info = fmtFrame(frame, fps);
  const keyframeInfo = keyframes[frame] ?? null;
  const nearestKey = useMemo(() => {
    let best = PUMP_VIDEO.keyframes[0];
    for (const key of PUMP_VIDEO.keyframes) {
      if (Math.abs(key - frame) < Math.abs(best - frame)) best = key;
    }
    return best;
  }, [frame]);

  // The IR video is the master clock for the RGB video. Seeking a paused video
  // right before play() makes Chromium abort the pending play, so RGB is always
  // (re)started from the `seeked` event instead of immediately after a seek.
  const alignRgb = useCallback((time: number, force = false) => {
    const rgb = rgbRef.current;
    if (!rgb) return;
    const start = () => {
      const target = rgbRef.current;
      if (target) void target.play().catch(() => undefined);
    };
    if (force || Math.abs(rgb.currentTime - time) > 0.3) {
      if (rgb.readyState < 1) {
        rgb.addEventListener('loadedmetadata', () => alignRgb(time, true), { once: true });
        return;
      }
      try {
        rgb.currentTime = time;
      } catch {
        return;
      }
      rgb.addEventListener('seeked', start, { once: true });
    } else if (rgb.paused) {
      start();
    }
  }, []);

  useEffect(() => {
    const ir = irRef.current;
    const rgb = rgbRef.current;
    if (!ir) return;
    const onTime = () => {
      const t = ir.currentTime || 0;
      const nextFrame = Math.min(frames - 1, Math.max(0, Math.round(t * fps)));
      setFrame(nextFrame);
      if (!ir.paused) alignRgb(t);
    };
    const onPlay = () => {
      setPlaying(true);
      setFailed(false);
      alignRgb(ir.currentTime, true);
    };
    const onPause = () => {
      setPlaying(false);
      if (rgb) {
        rgb.pause();
        try {
          rgb.currentTime = ir.currentTime;
        } catch {
          // ignore seek-before-metadata errors
        }
      }
    };
    ir.addEventListener('timeupdate', onTime);
    ir.addEventListener('play', onPlay);
    ir.addEventListener('pause', onPause);
    ir.addEventListener('ended', onPause);
    return () => {
      ir.removeEventListener('timeupdate', onTime);
      ir.removeEventListener('play', onPlay);
      ir.removeEventListener('pause', onPause);
      ir.removeEventListener('ended', onPause);
    };
  }, [fps, frames, alignRgb]);

  const seek = useCallback((nextFrame: number) => {
    const clamped = Math.min(frames - 1, Math.max(0, Math.round(nextFrame)));
    const time = clamped / fps;
    const ir = irRef.current;
    const rgb = rgbRef.current;
    if (ir && ir.readyState >= 1) ir.currentTime = time;
    if (rgb && rgb.readyState >= 1) rgb.currentTime = time;
    setFrame(clamped);
  }, [fps, frames]);

  const togglePlay = useCallback(() => {
    const ir = irRef.current;
    if (!ir) return;
    if (playing) {
      ir.pause();
      rgbRef.current?.pause();
      setPlaying(false);
      return;
    }
    const start = () => {
      void irRef.current?.play().catch(() => setFailed(true));
    };
    if (ir.ended || ir.currentTime >= (frames - 1) / fps) {
      // Restarting after the end: wait for the seek to settle, otherwise the
      // pending play() is aborted by Chromium.
      ir.addEventListener('seeked', start, { once: true });
      seek(0);
    } else {
      start();
    }
  }, [playing, frames, fps, seek]);

  const stepKeyframe = useCallback((direction: 1 | -1) => {
    const ordered = [...PUMP_VIDEO.keyframes].sort((a, b) => a - b);
    if (direction > 0) {
      const next = ordered.find((key) => key > frame) ?? ordered[ordered.length - 1];
      seek(next);
    } else {
      const prev = [...ordered].reverse().find((key) => key < frame) ?? ordered[0];
      seek(prev);
    }
  }, [frame, seek]);

  return (
    <div className="pump-video">
      <div className="anomaly-head">
        <div className="anomaly-head-copy">
          <span className="eyebrow">循环水泵房 · 120 帧同步双路视频（合成场景）</span>
          <h2>
            泵房同步双路视频序列
            <span className="anomaly-cat">IR 红外参考视频 + RGB 可见光视频 · {fps} fps · {frames} 帧 · {(frames / fps).toFixed(1)} s</span>
          </h2>
          <p>
            同一内参、同一视点、同一时间轴的模拟红外温度视频与可见光 RGB 视频逐帧配对；当前帧 {info.label} · {info.time} s。
            {keyframeInfo ? ` 关键帧热区：${keyframeInfo.hotspots.map((h) => `${h.name} ${h.peak.toFixed(1)}°C`).join(' / ')}` : ' 温度阈值热区标注仅在 7 个关键帧采样（F000/F020/F040/F060/F080/F100/F119）。'}
          </p>
        </div>
        <div className="anomaly-modes">
          <div className="anomaly-mode-group" role="group" aria-label="视频显示模式">
            <button type="button" className={mode === 'dual' ? 'active' : ''} onClick={() => setMode('dual')}>
              <Layers3 size={13} />双路并排
            </button>
            <button type="button" className={mode === 'ir' ? 'active' : ''} onClick={() => setMode('ir')}>
              <Flame size={13} />红外 IR
            </button>
            <button type="button" className={mode === 'rgb' ? 'active' : ''} onClick={() => setMode('rgb')}>
              <ImageIcon size={13} />可见光 RGB
            </button>
            <button type="button" className={mode === 'fuse' ? 'active' : ''} onClick={() => setMode('fuse')}>
              <Layers3 size={13} />融合
            </button>
          </div>
        </div>
      </div>

      <div
        className={`pump-video-stage mode-${mode}`}
        style={{ '--fuse': fuseAlpha } as CSSProperties}
      >
        <div className="pump-video-pair">
          <figure className="pump-video-pane pane-ir">
            <figcaption><span className="ref-tag ir">IR 红外参考视频</span><span>温度来源 · 伪彩 16–86 °C（模拟温度矩阵）</span></figcaption>
            <div className="pump-video-frame">
              <video ref={irRef} src={PUMP_VIDEO.ir} muted playsInline preload="auto" width={PUMP_VIDEO.width} height={PUMP_VIDEO.height} />
              <span className="ir-stage-mode">
                {mode === 'dual' ? '双路并排（同步播放）' : mode === 'ir' ? '红外参考视频（伪彩温度）' : mode === 'rgb' ? '可见光 RGB 视频（同机位）' : `融合（IR 红外 + RGB ${Math.round(fuseAlpha * 100)}%）`}
              </span>
            </div>
          </figure>
          <figure className="pump-video-pane pane-rgb">
            <figcaption><span className="ref-tag rgb">RGB 可见光视频</span><span>三维建模来源 · 同机位可见光</span></figcaption>
            <div className="pump-video-frame">
              <video ref={rgbRef} src={PUMP_VIDEO.rgb} muted playsInline preload="auto" width={PUMP_VIDEO.width} height={PUMP_VIDEO.height} />
              {mode !== 'dual' && mode !== 'fuse' && <span className="ir-stage-mode">可见光 RGB 视频（同机位）</span>}
            </div>
          </figure>
        </div>
      </div>

      <div className="pump-video-controls">
        <button type="button" className="pump-video-btn primary" onClick={togglePlay}>
          {playing ? <Pause size={14} /> : <Play size={14} />}{playing ? '暂停' : '播放'}
        </button>
        <button type="button" className="pump-video-btn" onClick={() => seek(0)} title="回到第 0 帧"><SkipBack size={14} /></button>
        <button type="button" className="pump-video-btn" onClick={() => stepKeyframe(-1)} title="上一关键帧"><ChevronLeft size={14} />上一关键帧</button>
        <button type="button" className="pump-video-btn" onClick={() => stepKeyframe(1)} title="下一关键帧">下一关键帧<ChevronRight size={14} /></button>
        <button type="button" className="pump-video-btn" onClick={() => seek(frames - 1)} title="跳到最后一帧"><SkipForward size={14} /></button>
        <div className="pump-video-timeline">
          <input
            type="range"
            aria-label="视频帧"
            min={0}
            max={frames - 1}
            step={1}
            value={frame}
            onChange={(event) => seek(Number(event.target.value))}
          />
          <div className="pump-video-ticks" aria-hidden="true">
            {PUMP_VIDEO.keyframes.map((key) => (
              <button
                key={key}
                type="button"
                className={`pump-video-tick ${frame === key ? 'active' : ''}`}
                style={{ left: `${(key / (frames - 1)) * 100}%` }}
                title={`关键帧 F${String(key).padStart(3, '0')}`}
                onClick={() => seek(key)}
              >
                <i />F{String(key).padStart(3, '0')}
              </button>
            ))}
          </div>
        </div>
        <span className="pump-video-readout">{info.label} · {info.time} s</span>
        {mode === 'fuse' && (
          <label className="ir-alpha">
            RGB 透明度
            <input type="range" min={0} max={100} value={Math.round(fuseAlpha * 100)} onChange={(event) => setFuseAlpha(Number(event.target.value) / 100)} />
            <b>{Math.round(fuseAlpha * 100)}%</b>
          </label>
        )}
      </div>
      {failed && (
        <div className="pump-video-warn">视频文件未能播放（请检查 /anomaly/video/pump_ir.mp4 与 pump_rgb.mp4 是否存在，或浏览器是否支持 H.264 视频）。</div>
      )}

      <div className="pump-video-foot">
        <div className="pump-video-keyinfo">
          <b>当前帧 {info.label}</b>
          {keyframeInfo ? (
            <>
              <span>{keyframeInfo.subtitle}</span>
              <ul>
                {keyframeInfo.hotspots.map((hot, index) => (
                  <li key={`${hot.name}-${index}`}>
                    <strong>{hot.name}</strong> 峰值 {hot.peak.toFixed(1)} °C · 均值 {hot.avg.toFixed(1)} °C · 温升 +{hot.rise.toFixed(1)} °C · {hot.area} px
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <span>
              当前帧不是 7 个采样关键帧之一；最近的采样关键帧为 F{String(nearestKey).padStart(3, '0')}（
              <button type="button" className="pump-video-inline" onClick={() => seek(nearestKey)}>跳转到该关键帧</button>）。
              视频画面为 120 帧全部内容，温度伪彩逐帧渲染；热区数值统计在 7 个关键帧给出。
            </span>
          )}
        </div>
        <div className="pump-video-actions">
          <button type="button" className="anomaly-link primary" onClick={() => onNavigate('anomaly', { tab: 'thermal3d' })}>
            <Layers3 size={13} />在泵房三维热场景中查看<ArrowRight size={12} />
          </button>
        </div>
      </div>
    </div>
  );
}
