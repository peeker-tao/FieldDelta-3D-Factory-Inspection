import numpy as np,tarfile,re,cv2,pickle
from pathlib import Path
import json,sys
p=Path(sys.argv[1])
out=Path(__file__).resolve().parents[1]/'data/motion/rh20t'
out.mkdir(exist_ok=True,parents=True)
class NP(pickle.Unpickler):
 def find_class(self,mod,name):
  if (mod,name) in [('numpy.core.multiarray','_reconstruct'),('numpy._core.multiarray','_reconstruct')]:return np._core.multiarray._reconstruct
  if mod=='numpy' and name in ['ndarray','dtype']:return getattr(np,name)
  raise ValueError((mod,name))
def read(f):
 with open(f,'rb') as h:
  np.lib.format.read_array_header_1_0(h) if np.lib.format.read_magic(h)==(1,0) else None
  return NP(h).load().item()
cams=sorted(f.name.split('_')[0] for f in p.glob('*color.mp4'))
K=read(p/'1641554004542_intrinsics.npy');E=read(p/'1641554004542_extrinsics.npy')
def cap(i,kind):return cv2.VideoCapture(str(p/(cams[i]+'_'+kind+'.mp4')))
def depth(a):
 b=cv2.cvtColor(a,cv2.COLOR_BGR2GRAY).astype('uint16')
 return b[:360]+256*b[360:]
ids=[0,1,3,4,5,6,9]
ts={i:np.load(p/(cams[i]+'_timestamps.npy')) for i in ids}
def cloud(i,b):
 k=cams[i];d=cv2.medianBlur(depth(b),5)
 spread=cv2.dilate(d,None)-cv2.erode(d,None)
 y,x=np.nonzero((d>210)&(d<1500)&(spread<54))

 P=(np.column_stack((x*2,y*2,np.ones_like(y)))@np.linalg.inv(K[k][:3,:3]).T)*(d[y,x,None]/1000)
 H=E[k][0];P=(P-H[:3,3])@H[:3,:3]
 a=(np.abs(P[:,0])<.75)&(P[:,1]>-.88)&(P[:,1]<.67)&(P[:,2]>-.13)&(P[:,2]<.85)
 return P[a],y[a],x[a]
t0=1641554305000

# World is Z-up, browser Y-up. Quantise the measured samples to millimetres.
def visual(a):return a[..., [1,2,0]]
def pack(a,b,step,limit):
 key=np.floor((a+1)*1000/step).astype('int32')@np.array([1,1024,1048576])
 idx=np.unique(key,return_index=True)[1]
 if len(idx)>limit:idx=idx[np.linspace(0,len(idx)-1,limit,dtype=int)]
 return np.hstack((np.rint(visual(a[idx])*1000).astype('<i2',order='C').view('u1'),b[idx,::-1])).tobytes()
rng=np.random.default_rng(18)
video=[1,5,4,9]
captures={i:(cap(i,'color'),cap(i,'depth')) for i in ids}
writers=[cv2.VideoWriter(str(out/f'cam{j}.webm'),cv2.VideoWriter_fourcc(*'VP80'),10,(320,180)) for j in range(4)]
prev={};cache={};fixed=[];frames=[];motion=open(out/'motion.bin','wb')
for n in range(90):
 t=t0+12500+n*100
 points=[];colors=[];lags=[]
 for i in ids:
  j=int(abs(ts[i]-t).argmin());lag=int(ts[i][j]-t);lags.append(lag)
  assert abs(lag)<=80
  if prev.get(i)!=j:
   for c in captures[i]:
    if i not in prev:c.set(1,j)
    else:
     for _ in range(prev[i]+1,j):c.grab()
   prev[i]=j
   rgb,d=[c.read()[1] for c in captures[i]]
   cache[i]=rgb,d
  rgb,d=cache[i]
  if i in video:
   z=video.index(i);writers[z].write(rgb)
   if n==16:cv2.imwrite(str(out/f'kf{z}.jpg'),rgb)
  a,y,x=cloud(i,d);b=rgb[y//2,x//2]
  X,Y,Z=a.T
  # Workcell ROI includes the swept links and tool. The fixed pedestal is below this volume.
  arm=(abs(X+.2)<.245)&(Y>-.29)&(Y<.635)&(Z>np.where(Y>.27,.181,.097))
  if i==9:
   B,G,R=b.astype('f').T
   patch=a[arm&(Y<.12)&(Z>.34)&(R>G*1.6)&(R>B*1.5)&(R>85)]
   assert len(patch)>45
   wrist=np.median(patch,0)
  if n in [0,35,65,87]:
   use=(~arm)&(X<.45)&(X>-.62)&(Y>-.65)&(Z>-.035)&(Z<.55)
   fixed.append((a[use][::2],b[use][::2]))
  points.append(a[arm]);colors.append(b[arm])
 a=np.vstack(points);b=np.vstack(colors)
 # Remove isolated depth speckles using local sample density in 18 mm cells.
 v=np.floor((a+1)/.018).astype('int32')@np.array([1,128,16384])
 _,ix,cnt=np.unique(v,return_inverse=True,return_counts=True)
 ok=(cnt[ix.ravel()]>=8)&(np.abs(a[:,0]+.20)<.20)
 payload=pack(a[ok],b[ok],3.5,53000)
 frames.append(dict(t=n/10,timestamp_ms=t,offset=motion.tell()//9,count=len(payload)//9,wrist=visual(wrist).round(4).tolist(),lag_ms=lags))
 motion.write(payload)
 if n%20==0:print(n,frames[-1],flush=True)
motion.close()
for w in writers:w.release()
static=pack(*[np.vstack(q) for q in zip(*fixed)],3,640000)
(out/'static.bin').write_bytes(static)
h=np.array([f['wrist'][1] for f in frames]);h=np.median(np.lib.stride_tricks.sliding_window_view(np.pad(h,2,mode='edge'),5),axis=1)
low=int(h.argmin());start=int(np.flatnonzero(h<h[:6].mean()-.012)[0]);end=int(np.flatnonzero(h<h[low]+.012)[-1])
events=[[0,'高位观察'],[start,'向下接近'],[low,'腕部最低'],[end+1,'回升'],[89,'片段结束']]
for n,f in enumerate(frames):
 f['state']=next(s for j,s in reversed(events) if n>=j)
 f['drop']=round((h[:6].mean()-h[n])*1000)
def project(i,w):
 k=cams[i];H=E[k][0];q=K[k][:3,:3]@(H[:3,:3]@np.array(w)[[2,0,1]]+H[:3,3])
 return (q[:2]/q[2]/4).round(1).tolist()
for f in frames:f['uv']=[project(i,f['wrist']) for i in video]
report=dict(source='RH20T / task_0001_user_0014_scene_0001_cfg_0006',url='https://rh20t.github.io/',license='CC BY-SA 4.0',calib='1641554004542',fps=10,stations=[cams[i] for i in video],cameras=[cams[i] for i in ids],fixed=len(static)//9,frames=frames,events=events,method='固定工位空间分区，逐帧重投影实测深度。腕部位置取侧视橙色外壳点中位数，下降量经五帧中值滤波。非按钮触发读数。')
(out/'report.json').write_text(json.dumps(report,ensure_ascii=False),encoding='utf8')
print(events,h.round(3),flush=True)

