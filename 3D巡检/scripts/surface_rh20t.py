"""Run with NumPy + SciPy after build_rh20t.py. Keep estimates separate from sensor returns."""
import numpy as np,json
from scipy import ndimage as ndi
from pathlib import Path
p=Path(__file__).resolve().parents[1]/'data/motion/rh20t'
r=json.loads((p/'report.json').read_text(encoding='utf8'))
raw=np.memmap(p/'motion.bin',dtype=[('p','<i2',3),('c','u1',3)],mode='r')
def complete(q):
 # Only close near measured 3-D support, never bridge tool to worktop.
 step=5
 pts=q['p'].astype('f')
 lo=pts.min(0)-95
 cell=np.rint((pts-lo)/step).astype(int)
 shape=cell.max(0)+20
 mask=np.zeros(shape,bool)
 idx=tuple(cell.T)
 mask[idx]=1
 # Minimum support over neighbouring cells, independent of grid boundaries.
 support=ndi.uniform_filter(mask.astype('f'),7)[idx]*343
 keep=support>=12
 mask[:]=0;mask[tuple(cell[keep].T)]=1
 # Remove isolated returns before surface estimation.
 labels,n=ndi.label(ndi.maximum_filter(mask,3),np.ones((3,3,3)))
 count=np.bincount(labels[mask],minlength=n+1)
 use=keep&(count[labels[tuple(cell.T)]]>180)
 cell=cell[use];q=q[use]
 mask[:]=0;mask[tuple(cell.T)]=1
 q_clean=q
 # Restrict interpolation to the forearm and upper links, leave the thin tool as measured.
 # Approximate a rolling ball with 75 mm radius. Erode less than dilation for thin surfaces.
 d,ind=ndi.distance_transform_edt(~mask,return_indices=True)
 inside=ndi.distance_transform_edt(d<=15)>14.1
 field=ndi.gaussian_filter(inside.astype('f'),1.05)
 surf=(field>=.41)&(ndi.minimum_filter(field,3)<.41)&(d>1.2)&(d<16)
 xyz=np.array(np.nonzero(surf)).T
 xyz=xyz[((xyz[:,1]*step+lo[1])>300)|((xyz[:,0]*step+lo[0])>265)]
 # Use only one shell layer projected to the smoothed boundary.
 I=tuple(xyz.T)
 normals=np.stack([ndi.sobel(field,k)[I] for k in range(3)],1)
 normals/=np.maximum(.001,np.linalg.norm(normals,axis=1,keepdims=True))
 xyz=xyz+normals*(.42-field[I])[:,None]*2.8
 values=np.zeros(shape,np.int32);values[tuple(cell.T)]=np.arange(len(cell))
 color=q['c'][values[tuple(ind[(slice(None),)+I])]]
 shade=.84-.16*(normals@np.array([-.4,.8,.42]))
 rgb=np.clip(color*shade[:,None],0,255).astype('u1')
 idx=np.arange(len(xyz))
 if len(idx)>30000:idx=idx[np.linspace(0,len(idx)-1,30000,dtype=int)]
 return q_clean.tobytes(),np.column_stack([np.rint(xyz[idx]*step+lo).astype('<i2',order='C').view('u1'),rgb[idx]]).tobytes()
from concurrent.futures import ThreadPoolExecutor
def frame(f):
 return complete(raw[f['offset']:f['offset']+f['count']])
with ThreadPoolExecutor(3) as pool,open(p/'clean.bin','wb') as clean,open(p/'estimated.bin','wb') as w:
 for i,(f,(samples,payload)) in enumerate(zip(r['frames'],pool.map(frame,r['frames']))):
  f['clean_offset']=clean.tell()//9;f['clean_count']=len(samples)//9;clean.write(samples)
  f['estimated_offset']=w.tell()//9;f['estimated_count']=len(payload)//9
  w.write(payload)
  if i%10==0: print(i,f['estimated_count'],flush=True)
r['surface_note']='独立估算层，按帧在实测点附近做三维形态闭合，仅供观察。位移和事件仅取原始深度。'
(p/'report.json').write_text(json.dumps(r,ensure_ascii=False),encoding='utf8')

