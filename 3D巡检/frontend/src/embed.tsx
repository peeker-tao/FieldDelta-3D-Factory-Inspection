import { useEffect, useState } from 'react';
import type { CSSProperties } from 'react';

/**
 * Embedded standalone demo pages live under data/motion/<name>/index.html and
 * are generated locally by scripts/build_*.py + scripts/pack_*.py. Because the
 * data/ directory is not shipped with the repository, the console asks the
 * backend whether each page exists and, when it does not, shows how to build it
 * instead of a blank iframe.
 */

const API = '';

export type EmbeddedDemoName = 'rh20t' | 'iris' | 'rgbd' | 'industrial' | 'factory' | 'arm';

export type EmbeddedDemoInfo = {
  url: string;
  available: boolean;
  size_mb: number | null;
};

export type EmbeddedDemosState = Record<string, EmbeddedDemoInfo> | null;

let requestCache: Promise<EmbeddedDemosState> | null = null;

function loadEmbeddedDemos(): Promise<EmbeddedDemosState> {
  if (!requestCache) {
    requestCache = fetch(`${API}/api/motion/embedded`)
      .then((response) => (response.ok ? response.json() : null))
      .then((payload: { items?: Record<string, EmbeddedDemoInfo> } | null) => payload?.items ?? null)
      .catch(() => null);
    void requestCache.then((value) => {
      if (!value) requestCache = null;
    });
  }
  return requestCache;
}

export function useEmbeddedDemos(): EmbeddedDemosState {
  const [state, setState] = useState<EmbeddedDemosState>(null);
  useEffect(() => {
    let alive = true;
    void loadEmbeddedDemos().then((value) => {
      if (alive) setState(value);
    });
    return () => {
      alive = false;
    };
  }, []);
  return state;
}

export const EMBEDDED_DEMO_HINTS: Record<EmbeddedDemoName, string> = {
  rh20t: '先运行 scripts/build_rh20t.py 与 scripts/pack_rh20t.py 生成 data/motion/rh20t/index.html（需本地 RH20T 数据）',
  iris: '先运行 scripts/iris_motion.py 与 scripts/pack_iris.py 生成 data/motion/iris/index.html（复用 IRIS-v2 实扫点云与台架视频）',
  rgbd: '先运行 scripts/build_rgbd_motion.py 与 scripts/pack_rgbd.py 生成 data/motion/rgbd/index.html（办公工位多视角样本）',
  industrial: '先运行 scripts/build_industrial.py 与 scripts/pack_industrial.py 生成 data/motion/industrial/index.html（IMPACT 工业拆装四机位样本）',
  factory: '先运行 scripts/factory_multiview.py 与 scripts/pack_factory.py 生成 data/motion/factory/index.html（A01 仿真多视角基准）',
  arm: '先运行 scripts/build_arm.py 与 scripts/pack_arm.py 生成 data/motion/arm/index.html',
};

export function EmbeddedDemo({
  name,
  title,
  hint,
  frameStyle,
}: {
  name: EmbeddedDemoName;
  title: string;
  hint?: string;
  frameStyle?: CSSProperties;
}) {
  const state = useEmbeddedDemos();
  const info = state?.[name];
  const frame: CSSProperties = {
    display: 'block',
    width: '100%',
    height: 'calc(100vh - 66px)',
    border: 0,
    ...frameStyle,
  };
  if (state === null) {
    return (
      <div className="embedded-state" style={frame}>
        <span>正在检查本地演示数据…</span>
      </div>
    );
  }
  if (!info?.available) {
    return (
      <div className="embedded-state missing" style={frame} role="status">
        <b>{title}</b>
        <span>当前工作区还没有生成该演示页面（data/motion/{name}/ 随仓库不提交，需要本地生成）。</span>
        <code>{hint ?? EMBEDDED_DEMO_HINTS[name]}</code>
        <small>生成后在 frontend 目录运行 <code>npm.cmd run build</code> 并刷新页面；页面本身可离线直接打开 data/motion/{name}/index.html。</small>
      </div>
    );
  }
  return <iframe title={title} src={info.url} style={frame} />;
}
