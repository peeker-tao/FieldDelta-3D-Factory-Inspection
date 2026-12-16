import sys,json,cv2,numpy as np
from pathlib import Path
root=Path(sys.argv[1])
out=Path(__file__).resolve().parents[1]/"data/motion/iris"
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
p,c=read()

# Simulated carrier in display coordinates. All dimensions in metres.
def carrier():
 pts=[];rgb=[]
 def box(x,y,z,w,h,d,col):
    for k in range(3):
        for sign in [-1,1]:
            size=np.roll([w,h,d],-k)
            a,b=[np.linspace(-s/2,s/2,max(2,int(s/.006))) for s in size[1:]]
            a,b=np.meshgrid(a,b)
            q=np.roll(np.stack([0*a+size[0]*sign/2,a,b],2),k,axis=2).reshape(-1,3)
            pts.append(q+[x,y,z])
            rgb.append(np.tile(np.array(col)*[.86,1,.93][k],(len(q),1)))
 steel=(171,182,182);yellow=(255,175,19);rubber=(26,31,34);grey=(64,79,84)
 box(0,.12,0,.69,.14,.46,rubber)
 box(0,.215,0,.71,.12,.48,yellow)
 box(0,.286,0,.68,.025,.46,steel)
 for z in (-.236,.236):
    for x in (-.225,.225):
        a=np.arange(80)*np.pi/40
        for r in np.arange(.004,.081,.004):
            pts.append(np.stack([x+r*np.cos(a),.08+r*np.sin(a),0*a+z],1))
            rgb.append(np.tile(steel if r<.041 else rubber,(len(a),1)))
    for x in (-.31,.31):box(x,.214,z*1.03,.066,.033,.01,(146,251,255))
 box(0,.453,0,.54,.31,.38,grey)
 box(0,.61,0,.565,.045,.405,yellow)
 for z in (-.19,.19):
    for x in (-.23,-.15,.15,.23):box(x,.44,z,.022,.29,.018,rubber)
    box(0,.5,z*1.03,.17,.074,.013,steel)
    for x in np.arange(-.065,.07,.014):box(x,.5,z*1.075,.006,.058,.004,rubber)
 for x in (-.27,.27):
    box(x,.48,0,.02,.076,.23,rubber)
    box(x,.47,0,.025,.032,.155,steel)
 box(-.35,.22,0,.025,.065,.21,rubber)
 box(-.37,.22,0,.017,.025,.15,(70,246,224))
 return np.concatenate(pts),np.uint8(np.concatenate(rgb))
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
def eye(i):
 E=np.array(cams[i]['extrinsics_camera_from_world'])
 return -E[:,:3].T@E[:,3]
def pos(t):
 v=np.clip((t-1)/5,0,1)
 return [.38-2.52*(v*v*(3-2*v)),.399,1.58]
def video(i,origin,focus):
 bg,depth=raster(p,c,origin,focus)
 writer=cv2.VideoWriter(str(out/f'cam{i}.webm'),cv2.VideoWriter_fourcc(*'VP80'),15,(720,480))
 assert writer.isOpened()
 for j in range(135):
    q=cart+pos(j/15)
    fg,z=raster(q,colors,origin,focus,radius=1)
    frame=np.where((z<depth)[:,:,None],fg,bg)
    writer.write(np.ascontiguousarray(frame[:,:,::-1]))
 writer.release()
cart,colors=carrier()
write('cart',cart,colors)
# Keep a single sample per lattice cell for the interactive level of detail.
keys=np.rint(p/.013).astype(np.int32)@np.array([1048576,1024,1],np.int32)
idx=np.unique(keys,return_index=True)[1]
write('static',p[idx],c[idx])
del p,c
p,c=read(True)
focus=np.array([-.85,.69,1.62])
views=[eye(0),eye(2),np.array([-1.18,1.52,3.83])]
for i,origin in enumerate(views):video(i,origin,focus)
path=np.array([pos(i/15) for i in range(135)])
in_zone=path[:,0]<-1.5
start=int(np.argmax(in_zone))
report=dict(label='IRIS-v2 实扫厂房 + 模拟运输车，非现场视频',points=len(idx),
 target='运输车 AGV-01',fps=15,path=path.round(4).tolist(),views=np.round(views,4).tolist(),
 focus=focus.tolist(),start=start/15,stop=6,end=9,travel=round(float(np.linalg.norm(path[-1]-path[0])),3),
 zone='模拟复核线 X < -1.50 米，以车体中心为准',stations=[a['station'] for a in cams[:4]])
(out/'report.json').write_text(json.dumps(report,ensure_ascii=False),encoding='utf8')
print(len(idx),len(cart),start)

