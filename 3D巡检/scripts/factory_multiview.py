"""Synthetic calibrated RGB-D benchmark. Only decoded images enter the fusion stage."""
from pathlib import Path
import numpy as np, cv2, json, base64, zipfile
root=Path(__file__).resolve().parents[1]
out=root/'data/motion/factory'
out.mkdir(parents=True,exist_ok=True)
W,H,F=800,600,745
K=[[F,0,W/2],[0,F,H/2],[0,0,1]]
def scene(after):
    faces=[]
    def face(points,c):
        p=np.asarray(points,float)
        n=np.cross(p[1]-p[0],p[2]-p[0])
        n/=np.linalg.norm(n)
        faces.append((p,np.uint8(np.array(c)*(.76+.24*abs(n@[.35,.87,.32])))))
    def box(x,y,z,w,h,d,c):
        for i in range(3):
            for s in (-1,1):
                q=np.roll([[s,-1,-1],[s,1,-1],[s,1,1],[s,-1,1]],i,axis=1)
                face(q*[w/2,h/2,d/2]+[x,y,z],c)
    def cylinder(x,y,z,r,h,c,axis=1):
        t=np.arange(16)*np.pi/8
        q=np.stack([r*np.cos(t),t*0,r*np.sin(t)],1)
        def cap(s):
            return np.roll(q+[0,h*s/2,0],axis-1,axis=1)+[x,y,z]
        a,b=cap(-1),cap(1)
        face(a,c);face(b,c)
        for i in range(16):face([a[i-1],a[i],b[i],b[i-1]],c)
    steel=(153,182,199); dark=(45,66,85); white=(212,227,232); teal=(28,154,152)
    yellow=(255,196,44); blue=(38,105,244); red=(235,58,47)
    box(0,-.042,0,6,.08,4.4,(75,94,111))
    for x in (-2.73,2.73):box(x,0,0,.045,.006,4,yellow)
    for z in (-2,2):box(0,0,z,5.5,.006,.045,yellow)
    for x in np.arange(-2.5,2.6,.45):box(x,.002,1.05,.25,.006,.036,white)
    for x in (-2.14,0,2.14):
        for z in (-.43,.43):
            box(x,.4,z,.11,.8,.11,steel);box(x,.05,z,.22,.1,.21,dark)
        box(x,.28,0,.09,.08,.88,dark)
    for z in (-.52,.52):
        box(0,.78,z,4.8,.22,.08,teal)
        box(0,.87,z,4.8,.035,.095,steel)
        box(0,.32,z,4.42,.08,.07,dark)
        for x in np.arange(-2.25,2.35,.3):cylinder(x,.78,z,.024,.10,white,2)
    for x in np.arange(-2.31,2.4,.15):cylinder(x,.84,0,.068,.97,steel,2)
    for x in (-1.75,1.55):
        box(x,.9,-1.44,1.08,1.8,.68,white)
        box(x,1.84,-1.44,1.14,.09,.72,teal)
        box(x,.12,-1.44,1.12,.24,.72,dark)
        for i in range(6):box(x,.42+i*.062,-1.09,.7,.026,.025,dark)
        box(x,1.36,-1.08,.63,.42,.05,dark)
        box(x,1.36,-1.048,.54,.32,.02,(42,193,209))
        for i in range(3):cylinder(x-.2+i*.2,1,-1.06,.047,.09,[teal,yellow,dark][i],2)
        cylinder(x+.33,1.99,-1.45,.05,.23,dark)
        cylinder(x+.33,2.17,-1.45,.062,.16,(60,210,138))
    for z in (-.64,.64):
        box(-.32,1.02,z,.16,2.04,.16,dark)
        box(-.32,.08,z,.35,.16,.33,steel)
    box(-.32,2.05,0,.36,.24,1.55,teal)
    box(-.32,1.81,0,.25,.28,.27,steel)
    cylinder(-.32,1.62,0,.092,.16,dark)
    # A tote on the rollers, a detachable guard panel, and an aisle obstruction.
    x=1.67 if after else 1.05
    box(x,1.118,0,.59,.42,.65,blue)
    box(x,1.33,0,.64,.06,.70,blue)
    if not after:
        box(-1.4,1.09,.60,1.25,.46,.06,yellow)
        for x in (-1.95,-.85):box(x,.92,.60,.07,.45,.085,yellow)
    if after:
        box(.63,.284,1.52,.68,.56,.55,red)
        box(.63,.58,1.52,.72,.06,.59,red)
    return faces

def cameras():
    for i in range(12):
        angle=i*np.pi/4
        eye=np.array([7.5*np.sin(angle),4.6,7.5*np.cos(angle)]) if i<8 else np.array([2.7*np.sin(angle*2),9,2.7*np.cos(angle*2)])
        f=np.array([0,.73,0])-eye
        f/=np.linalg.norm(f)
        r=np.cross(f,[0,1,0]);r/=np.linalg.norm(r)
        yield dict(eye=eye.tolist(),R=np.array([r,np.cross(f,r),f]).tolist(),K=K)
def render(faces,cam):
    rgb=np.zeros((H,W,3),np.uint8)
    depth=np.full((H,W),np.inf,np.float32)
    for points,color in faces:
        p=(points-cam['eye'])@np.array(cam['R']).T
        uv=np.rint(p[:,:2]*F/p[:,2:]+[W/2,H/2]).astype(np.int32)
        x,y,w,h=cv2.boundingRect(uv)
        mask=cv2.fillConvexPoly(np.zeros((h,w),np.uint8),uv-np.int32([x,y]),1)
        v,u=np.nonzero(mask);v+=y;u+=x
        ok=(u>=0)&(u<W)&(v>=0)&(v<H)
        u,v=u[ok],v[ok]
        n=np.cross(p[1]-p[0],p[2]-p[0])
        den=n[0]*(u-W/2)/F+n[1]*(v-H/2)/F+n[2]
        d=(p[0]@n)/np.where(abs(den)>1e-8,den,1e-8)
        ok=(d>0)&(d<depth[v,u])&(d>=p[:,2].min()-.015)&(d<=p[:,2].max()+.015)
        depth[v[ok],u[ok]]=d[ok]
        rgb[v[ok],u[ok]]=color
    return rgb,np.uint16(np.rint(np.where(np.isfinite(depth),depth,0)*1000))
def generate():
    (out/'cameras.json').write_text(json.dumps(dict(depth_unit='mm',world_unit='m',up='Y',views=list(cameras())),indent=2))
    for phase in ('before','after'):
        faces=scene(phase=='after')
        for i,cam in enumerate(cameras()):
            rgb,d=render(faces,cam)
            cv2.imwrite(str(out/f'{phase}{i}.png'),rgb[:,:,::-1])
            cv2.imwrite(str(out/f'{phase}{i}_depth.png'),d)


def fuse(phase,cams):
    samples=[]
    for i,cam in enumerate(cams):
        depth=cv2.imread(str(out/f'{phase}{i}_depth.png'),-1)
        rgb=cv2.imread(str(out/f'{phase}{i}.png'))[:,:,::-1]
        v,u=np.nonzero(depth)
        rays=np.stack([u,v,np.ones_like(v)],1)@np.linalg.inv(cam['K']).T
        xyz=(rays*depth[v,u,None]/1000)@cam['R']+cam['eye']
        cells=np.rint(xyz/.015).astype(np.int64)+512
        ids=cells@np.array([1024**2,1024,1])
        keys,j=np.unique(ids,return_index=True)
        samples.append((keys,xyz[j],rgb[v[j],u[j]]))
    keys,p,c=map(np.concatenate,zip(*samples))
    _,j,counts=np.unique(keys,return_index=True,return_counts=True)
    idx=j[counts>=2]
    p,c=p[idx],c[idx]
    # Instance cues from a registered palette for this synthetic workstation.
    r,g,b=c.astype(float).T
    labels=np.zeros(len(p),np.uint8)
    labels[(b>1.8*g)&(g>2*r)]=1
    labels[(r>g*1.18)&(g>3*b)&(p[:,1]>.5)&(p[:,2]>.25)]=2
    labels[(r>g*3)&(r>b*3)]=3
    return p,c,labels

def visible_free(xyz,phase,cams):
    votes=np.zeros(len(xyz),int)
    for i,cam in enumerate(cams):
        d=cv2.imread(str(out/f'{phase}{i}_depth.png'),-1)/1000
        q=((xyz-cam['eye'])@np.array(cam['R']).T)@np.array(cam['K']).T
        u,v=np.rint(q[:,:2]/q[:,2:]).astype(int).T
        valid=(u>=0)&(v>=0)&(u<d.shape[1])&(v<d.shape[0])
        votes[valid]+=d[v[valid],u[valid]]>q[valid,2]+.045
    return float(np.mean(votes>=2))

def inspect(clouds,cams):
    events=[]
    inventory=[('蓝色料箱','输送线右段','对照工单核实放置位置和输送状态。'),('黄色防护板','输送线前侧左段','核实是否拆卸或检修，交由现场负责人确认。'),('红色箱体','前侧通行区','确认是否为临时堆放，复核通道占用。')]
    for i,(name,zone,action) in enumerate(inventory,1):
        pts=[p[l==i] for p,c,l in clouds]
        if max(map(len,pts))<100: continue
        bounds=[np.percentile(p,[.5,99.5],axis=0) if len(p)>=100 else None for p in pts]
        a,b=[np.round(x.mean(0),3) if x is not None else None for x in bounds]
        shift=None
        if a is not None and b is not None:
            shift=np.round(b-a,3)
            if np.linalg.norm(shift)<.05:continue
            kind='移位'
        elif a is not None: kind='缺失'
        else: kind='新增'
        support=[visible_free(p,phase,cams) for p,phase in zip(pts,['after','before']) if len(p)>=100]
        ratio=min(support)
        if ratio<.25:kind='遮挡待核'
        events.append(dict(id=i,name=name,zone=zone,kind=kind,action=action,
            before=None if a is None else a.tolist(),after=None if b is None else b.tolist(),
            bounds=[None if x is None else np.round(x,3).tolist() for x in bounds],
            delta=None if shift is None else shift.tolist(),counts=list(map(len,pts)),free_pct=round(100*ratio,1)))
    return events
def export():
    cams=json.loads((out/'cameras.json').read_text())['views']
    clouds=[fuse(k,cams) for k in ['before','after']]
    events=inspect(clouds,cams)
    assert not inspect([clouds[0],clouds[0]],cams)
    report=dict(source='工位 A01 · 仿真 RGB-D，单位米，Y 向上',views=len(cams),points=[len(p) for p,c,l in clouds],events=events)
    assert [e['kind'] for e in events]==['移位','缺失','新增'] and abs(events[0]['delta'][0]-.62)<.02
    print(report)
    (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    for phase,(p,c,l) in zip(['before','after'],clouds):
        rec=np.empty(len(p),dtype=[('xyz','<i2',3),('rgb','u1',3),('label','u1')])
        rec['xyz']=np.rint(p*1000)
        rec['rgb']=c
        rec['label']=l
        rec.tofile(out/(phase+'.bin'))
        header=f'ply\nformat binary_little_endian 1.0\ncomment units millimeters\nelement vertex {len(p)}\nproperty short x\nproperty short y\nproperty short z\nproperty uchar red\nproperty uchar green\nproperty uchar blue\nproperty uchar class_id\nend_header\n'
        (out/(phase+'.ply')).write_bytes(header.encode()+rec.tobytes())
    with zipfile.ZipFile(out/'A01.zip','w',compression=8) as z:
        for file in out.iterdir():
            if file.suffix in ['.png','.json','.ply']:z.write(file,file.name)
        z.write(__file__,Path(__file__).name)
if __name__=='__main__':
    generate()
    export()

