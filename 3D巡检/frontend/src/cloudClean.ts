import * as THREE from 'three';

/**
 * Conservative point-cloud cleanup for the scene shells (LiDAR reference / VGGT
 * fused cloud). It removes only points that carry no structure:
 *   1. far outliers: beyond the robust 0.2%–99.8% bounding box (+2% pad);
 *   2. isolated specks: fewer than 5 points inside the 3×3×3 voxel
 *      neighbourhood (voxel = 0.4% of the scene diagonal, ≥ 4 cm);
 *   3. floating specks: 26-connected voxel components that are both tiny
 *      (< 32 points) and compact (extent < 0.2 m). Small but elongated fragments
 *      (pipe / cable / rail stubs) are kept on purpose so thin structure is never
 *      removed along with the noise.
 * Surfaces, pipes, cable trays and racks stay connected at that voxel scale, so
 * the reconstructed structure is preserved; only detached noise is dropped.
 */
export type CloudCleanStats = {
  raw: number;
  kept: number;
  dropped: number;
  farOutliers: number;
  isolated: number;
  fragments: number;
};

export function emptyCloudCleanStats(raw: number): CloudCleanStats {
  return { raw, kept: raw, dropped: 0, farOutliers: 0, isolated: 0, fragments: 0 };
}

const NEIGHBOR_DIRS: [number, number, number][] = [
  [1, 0, 0], [0, 1, 0], [0, 0, 1],
  [1, 1, 0], [1, -1, 0], [1, 0, 1], [1, 0, -1],
  [0, 1, 1], [0, 1, -1],
  [-1, 1, 1], [1, 1, 1], [1, 1, -1], [1, -1, 1],
];

function quantile(sorted: Float32Array, q: number): number {
  const index = Math.min(sorted.length - 1, Math.max(0, Math.round((sorted.length - 1) * q)));
  return sorted[index];
}

export function cleanPointCloudGeometry(source: THREE.BufferGeometry): { geometry: THREE.BufferGeometry; stats: CloudCleanStats } {
  const position = source.getAttribute('position') as THREE.BufferAttribute | undefined;
  const color = source.getAttribute('color') as THREE.BufferAttribute | undefined;
  const count = position?.count ?? 0;
  if (!position || !color || source.index || count < 512) {
    return { geometry: source, stats: emptyCloudCleanStats(count) };
  }
  const raw = position.array as Float32Array;
  const colorArray = color.array as Uint8Array | Float32Array | Uint16Array;
  const n = count;

  // 1. Robust bounds from an evenly spaced subsample (far specks are ignored).
  const sampleCount = Math.min(n, 48000);
  const stride = n / sampleCount;
  const sx = new Float32Array(sampleCount);
  const sy = new Float32Array(sampleCount);
  const sz = new Float32Array(sampleCount);
  for (let i = 0; i < sampleCount; i += 1) {
    const k = Math.min(n - 1, Math.floor(i * stride)) * 3;
    sx[i] = raw[k];
    sy[i] = raw[k + 1];
    sz[i] = raw[k + 2];
  }
  sx.sort();
  sy.sort();
  sz.sort();
  const loX = quantile(sx, 0.002);
  const loY = quantile(sy, 0.002);
  const loZ = quantile(sz, 0.002);
  const hiX = quantile(sx, 0.998);
  const hiY = quantile(sy, 0.998);
  const hiZ = quantile(sz, 0.998);
  const padX = Math.max((hiX - loX) * 0.02, 1e-4);
  const padY = Math.max((hiY - loY) * 0.02, 1e-4);
  const padZ = Math.max((hiZ - loZ) * 0.02, 1e-4);
  const minX = loX - padX;
  const maxX = hiX + padX;
  const minY = loY - padY;
  const maxY = hiY + padY;
  const minZ = loZ - padZ;
  const maxZ = hiZ + padZ;
  const diag = Math.hypot(maxX - minX, maxY - minY, maxZ - minZ);

  // 2. Voxel grid: density neighbourhood + 26-connected fragments.
  let cell = Math.max(diag * 0.004, 0.04);
  const maxCells = 6_000_000;
  let dimX = Math.floor((maxX - minX) / cell) + 1;
  let dimY = Math.floor((maxY - minY) / cell) + 1;
  let dimZ = Math.floor((maxZ - minZ) / cell) + 1;
  if (dimX * dimY * dimZ > maxCells) {
    const scale = Math.cbrt((dimX * dimY * dimZ) / maxCells);
    cell *= scale;
    dimX = Math.floor((maxX - minX) / cell) + 1;
    dimY = Math.floor((maxY - minY) / cell) + 1;
    dimZ = Math.floor((maxZ - minZ) / cell) + 1;
  }
  const cellCount = dimX * dimY * dimZ;
  const strideX = dimY * dimZ;
  const counts = new Int32Array(cellCount);
  const cellOf = new Int32Array(n).fill(-1);
  const invCell = 1 / cell;
  let farOutliers = 0;
  for (let i = 0; i < n; i += 1) {
    const p = i * 3;
    const x = raw[p];
    const y = raw[p + 1];
    const z = raw[p + 2];
    if (!(x >= minX && x <= maxX && y >= minY && y <= maxY && z >= minZ && z <= maxZ)) {
      farOutliers += 1;
      continue;
    }
    const ix = Math.min(dimX - 1, Math.max(0, Math.floor((x - minX) * invCell)));
    const iy = Math.min(dimY - 1, Math.max(0, Math.floor((y - minY) * invCell)));
    const iz = Math.min(dimZ - 1, Math.max(0, Math.floor((z - minZ) * invCell)));
    const lin = ix * strideX + iy * dimZ + iz;
    cellOf[i] = lin;
    counts[lin] += 1;
  }

  // 3. Drop isolated specks (fewer than 5 points in the 3×3×3 neighbourhood).
  const minNeighbours = 5;
  const dense = new Uint8Array(n);
  let isolated = 0;
  for (let i = 0; i < n; i += 1) {
    const lin = cellOf[i];
    if (lin < 0) continue;
    const iz = lin % dimZ;
    const rest = (lin - iz) / dimZ;
    const iy = rest % dimY;
    const ix = (rest - iy) / dimY;
    let total = 0;
    for (let dx = -1; dx <= 1 && total < minNeighbours; dx += 1) {
      const nx = ix + dx;
      if (nx < 0 || nx >= dimX) continue;
      const baseX = nx * strideX;
      for (let dy = -1; dy <= 1 && total < minNeighbours; dy += 1) {
        const ny = iy + dy;
        if (ny < 0 || ny >= dimY) continue;
        const base = baseX + ny * dimZ;
        for (let dz = -1; dz <= 1; dz += 1) {
          const nz = iz + dz;
          if (nz < 0 || nz >= dimZ) continue;
          total += counts[base + nz];
          if (total >= minNeighbours) break;
        }
      }
    }
    if (total >= minNeighbours) dense[i] = 1;
    else isolated += 1;
  }

  // 4. Label 26-connected voxel components and drop tiny floating fragments.
  const parent = new Int32Array(cellCount).fill(-1);
  for (let i = 0; i < n; i += 1) {
    const lin = cellOf[i];
    if (lin >= 0 && parent[lin] < 0) parent[lin] = lin;
  }
  const rootOf = (lin: number): number => {
    let root = lin;
    while (parent[root] !== root) root = parent[root];
    let cur = lin;
    while (parent[cur] !== root) {
      const next = parent[cur];
      parent[cur] = root;
      cur = next;
    }
    return root;
  };
  const visited = new Uint8Array(cellCount);
  for (let i = 0; i < n; i += 1) {
    const lin = cellOf[i];
    if (lin < 0 || visited[lin]) continue;
    visited[lin] = 1;
    const iz = lin % dimZ;
    const rest = (lin - iz) / dimZ;
    const iy = rest % dimY;
    const ix = (rest - iy) / dimY;
    for (let d = 0; d < NEIGHBOR_DIRS.length; d += 1) {
      const dir = NEIGHBOR_DIRS[d];
      const nx = ix + dir[0];
      const ny = iy + dir[1];
      const nz = iz + dir[2];
      if (nx < 0 || nx >= dimX || ny < 0 || ny >= dimY || nz < 0 || nz >= dimZ) continue;
      const nb = nx * strideX + ny * dimZ + nz;
      if (parent[nb] < 0) continue;
      const ra = rootOf(lin);
      const rb = rootOf(nb);
      if (ra !== rb) parent[rb] = ra;
    }
  }
  const rootCount = new Int32Array(cellCount);
  for (let i = 0; i < n; i += 1) {
    const lin = cellOf[i];
    if (lin < 0) continue;
    rootCount[rootOf(lin)] += 1;
  }
  // Measure the bounding extent only for tiny components; anything elongated is a
  // thin real structure (pipe / cable / rail) and is kept.
  const maxFragmentPoints = 32;
  const minFragmentExtent = 0.2;
  const fragmentExtents = new Map<number, number[]>();
  for (let i = 0; i < n; i += 1) {
    const lin = cellOf[i];
    if (lin < 0) continue;
    const root = rootOf(lin);
    if (rootCount[root] >= maxFragmentPoints) continue;
    let box = fragmentExtents.get(root);
    if (!box) {
      box = [Infinity, Infinity, Infinity, -Infinity, -Infinity, -Infinity];
      fragmentExtents.set(root, box);
    }
    const p = i * 3;
    const x = raw[p];
    const y = raw[p + 1];
    const z = raw[p + 2];
    if (x < box[0]) box[0] = x;
    if (y < box[1]) box[1] = y;
    if (z < box[2]) box[2] = z;
    if (x > box[3]) box[3] = x;
    if (y > box[4]) box[4] = y;
    if (z > box[5]) box[5] = z;
  }
  const indices = new Int32Array(n);
  let kept = 0;
  let fragments = 0;
  for (let i = 0; i < n; i += 1) {
    const lin = cellOf[i];
    if (lin < 0 || dense[i] === 0) continue;
    let drop = false;
    const root = rootOf(lin);
    if (rootCount[root] < maxFragmentPoints) {
      const box = fragmentExtents.get(root);
      if (box) {
        const extent = Math.max(box[3] - box[0], box[4] - box[1], box[5] - box[2]);
        drop = extent < minFragmentExtent;
      }
    }
    if (drop) {
      fragments += 1;
      continue;
    }
    indices[kept] = i;
    kept += 1;
  }
  const stats: CloudCleanStats = {
    raw: n,
    kept,
    dropped: n - kept,
    farOutliers,
    isolated,
    fragments,
  };
  if (kept === n || kept === 0) {
    return { geometry: source, stats };
  }

  // 5. Compact the surviving points into a fresh geometry.
  const outPos = new Float32Array(kept * 3);
  let outColor: Uint8Array | Uint16Array | Float32Array;
  if (colorArray instanceof Uint8Array) outColor = new Uint8Array(kept * 3);
  else if (colorArray instanceof Uint16Array) outColor = new Uint16Array(kept * 3);
  else if (colorArray instanceof Float32Array) outColor = new Float32Array(kept * 3);
  else outColor = new Float32Array(kept * 3);
  for (let k = 0; k < kept; k += 1) {
    const from = indices[k] * 3;
    const to = k * 3;
    outPos[to] = raw[from];
    outPos[to + 1] = raw[from + 1];
    outPos[to + 2] = raw[from + 2];
    if (outColor instanceof Float32Array) {
      outColor[to] = colorArray[from];
      outColor[to + 1] = colorArray[from + 1];
      outColor[to + 2] = colorArray[from + 2];
    } else {
      outColor[to] = Math.round(colorArray[from]);
      outColor[to + 1] = Math.round(colorArray[from + 1]);
      outColor[to + 2] = Math.round(colorArray[from + 2]);
    }
  }
  const cleaned = new THREE.BufferGeometry();
  cleaned.setAttribute('position', new THREE.BufferAttribute(outPos, 3));
  cleaned.setAttribute('color', new THREE.BufferAttribute(outColor, 3, color.normalized));
  cleaned.computeBoundingSphere();
  source.dispose();
  return { geometry: cleaned, stats };
}
