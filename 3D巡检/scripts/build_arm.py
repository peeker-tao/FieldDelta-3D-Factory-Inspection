import sys,json,cv2,numpy as np
from pathlib import Path
root=Path(sys.argv[1])
out=Path(__file__).resolve().parents[1]/"data/motion/arm"
out.mkdir(parents=True,exist_ok=True)
cfg=json.loads((root/'data/scenes/iris2-zoneA-plant/scene.json').read_text(encoding='utf8'))
cams=cfg['cameras']
def project(i,p):
 c=cams[i];E=np.array(c['extrinsics_camera_from_world'])
 q=(p@E[:,:3].T+E[:,3])@np.array(c['metric_camera']['intrinsics']).T
 return q[:,:2]/q[:,2:],q[:,2]
def read(wide=False):
 f=open(root/'data/raw/iris2/zoneA_lidar_density_10pct_full.ply','rb')
 while f.readline().strip()!=b'end_header':pass
 d=np.memmap(f,dtype=[('p','3f'),('c','3u1'),('n','3f')],offset=f.tell(),mode='r')
 x,y,z=d['p'].T
 j=slice(None) if wide else np.where((x>19300)&(x<25000)&(y>7600)&(y<12100)&(z>150750)&(z<153400))[0]
 p=(d['p'][j]/1000-np.array(cfg['display_transform']['origin_iris_m'],np.float32))[:,[0,2,1]]*np.float32([1,1,-1])
 return p,d['c'][j]
def write(name,q,colors):
 rec=np.empty(len(q),dtype=[('xyz','<i2',3),('c','u1',3)])
 rec['xyz']=np.rint(q*1000);rec['c']=colors
 rec.tofile(out/(name+'.bin'))
# Depth-test circular point splats, including near-camera occluders.
def raster(q,rgb,eye,at,width=720,height=480,radius=2):
 f=at-eye;f/=np.linalg.norm(f)
 right=np.cross(f,[0,1,0]);right/=np.linalg.norm(right)
 R=np.stack([right,np.cross(f,right),f])
 zbuf=np.full((height,width),np.inf,np.float32)
 target=np.zeros((height,width,3),np.uint8)
 for i in range(0,len(q),500000):
    view=(q[i:i+500000]-eye)@R.T
    z=view[:,2];uv=view[:,:2]*530/np.maximum(z[:,None],.05)+[width/2,height/2]
    x,y=np.int32(np.rint(uv)).T
    pick=np.where((z>.15)&(x>=0)&(x<width)&(y>=0)&(y<height))[0]
    j=pick[np.argsort(-z[pick])]
    a,b=y[j],x[j];m=z[j]<zbuf[a,b]
    zbuf[a[m],b[m]]=z[j[m]]
    target[a[m],b[m]]=rgb[i+j[m]]
 # screen-space splat footprint, use the nearest visible sample
 depth=zbuf.copy();color=target.copy()
 for u,v in [(0,1),(0,-1),(1,0),(-1,0),(1,1),(-1,1),(1,-1),(-1,-1)]:
    z=np.roll(depth,(v,u),(0,1))
    mask=(z+.012<zbuf)
    zbuf[mask]=z[mask];target[mask]=np.roll(color,(v,u),(0,1))[mask]
 # Expand under-sampled point footprints where a ray is still empty.
 for step in ((1,2,3) if radius==2 else (1,)):
    still=~np.isfinite(zbuf)
    for axis in [0,1]:
        for delta in [step,-step]:
            other=np.roll(zbuf,delta,axis)
            mask=still&(other<zbuf)
            zbuf[mask]=other[mask];target[mask]=np.roll(target,delta,axis)[mask]
 return target,zbuf

orange=(252,126,19);dark=(35,46,56);gold=(255,176,41);silver=(181,199,202);aqua=(34,223,196)
groups={}
def emit(q,color,shade=1):
 groups.setdefault(group,[]).append((np.float32(q),np.uint8(np.array(color)*np.broadcast_to(shade,(len(q),))[:,None])))
def box(x,y,z,w,h,d,c,step=.009):
 for k in range(3):
  s=np.roll([w,h,d],-k)
  a,b=np.meshgrid(*[np.linspace(-v/2,v/2,max(2,int(v/step)+1)) for v in s[1:]])
  for side in [-1,1]:
   emit(np.roll(np.stack([0*a+side*s[0]/2,a,b],2),k,axis=2).reshape(-1,3)+[x,y,z],c,[.82,1,.91][k])
def cyl(x,y,z,r,length,c,axis=1,step=.007):
 a=np.arange(0,2*np.pi,step/r)
 for mode in (0,1,-1):
  theta,h=np.meshgrid(a,np.linspace(-length/2,length/2,max(2,int(length/step)+1)) if not mode else np.linspace(.001,r,max(2,int(r/step)+1)))
  radius=h if mode else r
  q=np.stack([radius*np.cos(theta),h*0+mode*length/2 if mode else h,radius*np.sin(theta)],2)
  emit(np.roll(q,axis-1,axis=2).reshape(-1,3)+[x,y,z],c,.89 if mode else .78+.2*np.cos(theta.ravel()-.6))
group='fixed'
cyl(0,.025,0,.20,.05,dark);cyl(0,.16,0,.137,.22,silver);cyl(0,.285,0,.164,.05,dark)
for x in [-.62,.62]:
 box(x,.035,.41,.35,.07,.32,dark)
 box(x,.225,.41,.195,.32,.18,silver)
 box(x,.405,.41,.355,.05,.32,dark)
 box(x,.44,.41,.32,.02,.29,gold)
 for j in [-1,1]:box(x+j*.129,.46,.41,.018,.026,.21,silver)
group='turret'
cyl(0,-.23,0,.143,.12,orange)
box(0,-.109,0,.175,.19,.178,orange)
cyl(-.105,-.08,0,.063,.13,dark,0)
for group,L in [('upper',.51),('lower',.49)]:
 w=.116 if group=='upper' else .092
 box(L/2,0,0,L-.06,w,w,orange,.006)
 box(L*.47,.012,w/2+.002,L*.49,.026,.005,dark,.005)
 box(L*.47,.012,-w/2-.002,L*.49,.026,.005,dark,.005)
 cyl(0,0,0,w*.82,w*1.84,orange,2)
 cyl(0,0,0,w*.61,w*2.05,dark,2)
 cyl(0,0,0,w*.4,w*2.13,silver,2)
 cyl(0,0,0,w*.17,w*2.2,dark,2)
group='wrist'
cyl(0,0,0,.067,.137,dark,2)
cyl(0,-.062,0,.05,.065,silver)
cyl(0,-.102,0,.058,.018,aqua)
box(0,-.136,0,.25,.055,.09,dark,.005)
for group in ['left','right']:
 box(0,0,0,.023,.112,.072,silver,.004)
 box(0,-.041,0,.027,.034,.078,dark,.004)
group='part'
cyl(0,0,0,.082,.11,aqua,step=.004)
cyl(0,.048,0,.087,.018,silver,step=.004)
cyl(0,.059,0,.042,.008,dark,step=.004)
cyl(0,.064,0,.025,.006,aqua,step=.004)
base=np.array([-1.26,.402,1.52])
S=base+[0,.6,0]
def mat(t,R=np.eye(3)):return np.column_stack([R,t])
def poses(t):
 def blend(a,b):
  q=np.clip((t-a)/(b-a),0,1)
  return q*q*(3-2*q)
 move=blend(2.6,5.2)
 drop=blend(.2,1.3)-blend(1.8,2.6)+blend(5.2,6.1)-blend(6.6,7.6)
 grip=blend(1.3,1.8)-blend(6.1,6.6)
 center=base+[-.62+1.24*move,.505+.31*(1-drop),.41+.15*np.sin(move*np.pi)]
 W=center+[0,.215,0]
 h=W-S;h[1]=0;h/=np.linalg.norm(h)
 up=np.array([0,1,0]);side=np.cross(h,up)
 d=W-S;D=np.linalg.norm(d);u=d/D
 along=(D**2+.51**2-.49**2)/(2*D)
 E=S+u*along+np.cross(side,u)*np.sqrt(.51**2-along**2)
 assert abs(np.linalg.norm(E-S)-.51)<1e-6 and abs(np.linalg.norm(W-E)-.49)<1e-6
 def orient(v):return np.stack([v,np.cross(side,v),side],1)
 part=center.copy();part[1]=base[1]+.505+.31*(blend(1.8,2.6)-blend(5.2,6.1))
 gap=.133-.0375*grip
 mats=[mat(base),mat(S,orient(h)),mat(S,orient((E-S)/.51)),mat(E,orient((W-E)/.49)),mat(W),mat(W+[-gap,-.201,0]),mat(W+[gap,-.201,0]),mat(part)]
 return dict(m=np.round(mats,6).tolist(),tip=center.round(5).tolist(),elbow=E.round(5).tolist(),gap=round(float(2000*(gap-.0135))),held=bool(1.8<=t<6.6))
pieces=[]
for g,cloud in groups.items():
 q,col=map(np.concatenate,zip(*cloud));pieces.append((q,col))
q,col=map(np.concatenate,zip(*pieces));write('robot',q,col)
frames=[poses(i/15) for i in range(135)]
def coords(f):
 return np.concatenate([q@M[:,:3].T+M[:,3] for (q,c),M in zip(pieces,np.float32(f['m']))])
plant=root/'data/scenes/iris2-zoneA-plant/cloud.ply'
with open(plant,'rb') as file:
 while file.readline().strip()!=b'end_header':pass
 scan=np.fromfile(file,dtype=[('p','3f'),('c','3u1')])
write('static',scan['p'],scan['c'])
focus=np.array([-1.26,1.05,1.75])
views=np.array([[-1.35,1.74,3.41],[-3.55,1.67,1.64],[.88,1.86,1.53]])
report=dict(source='IRIS-v2 Zone A VGGT 厂房点云，视频背景使用同坐标系激光扫描。ARM-01 为仿真，非实测。',groups=list(groups),sizes=[len(q) for q,c in pieces],frames=frames,path=[f['tip'] for f in frames],views=views.tolist(),focus=focus.tolist(),stations=[a['station'] for a in cams[:4]])
(out/'report.json').write_text(json.dumps(report,ensure_ascii=False),encoding='utf8')
print(report['sizes'],flush=True)
p,c=read(True)
for i,origin in enumerate(views):
 bg,depth=raster(p,c,origin,focus)
 writer=cv2.VideoWriter(str(out/f'cam{i}.webm'),cv2.VideoWriter_fourcc(*'VP80'),15,(720,480))
 assert writer.isOpened()
 for f in frames:
    fg,z=raster(coords(f),col,origin,focus,radius=1)
    writer.write(np.ascontiguousarray(np.where((z<depth)[:,:,None],fg,bg)[:,:,::-1]))
 writer.release()
 print(i,flush=True)

