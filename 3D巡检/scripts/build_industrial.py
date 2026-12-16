from pathlib import Path
import cv2,numpy as np,json
p=Path('data/impact')
cams=json.load(open(p/'cameras.json'))
names=['top','front','left','right']
def project(q,k):
 a=cams[k]
 v=(q-np.float32(a['eye']))@np.float32(a['R']).T
 return v[:,:2]/v[:,2,None]*a['f']+[400,225]
def grid(lo,hi,step):
 return np.stack(np.meshgrid(*[np.arange(l,h,step) for l,h in zip(lo,hi)],indexing='ij'),-1).reshape(-1,3).astype('f')
def pixel(q,k):
 u,v=np.rint(project(q,k)).astype(int).T
 return v.clip(0,449),u.clip(0,799)
def sample():
    readers=[cv2.VideoCapture(str(p/(name+'.mp4'))) for name in names]
    for i in range(122):
        yield [cv2.resize(r.read()[1],(800,450),interpolation=cv2.INTER_AREA)[:,:,::-1].copy() for r in readers]
def bins(rgb):
    r,g,b=rgb.astype('f').transpose(2,0,1)
    red=(r>1.65*g)&(r>1.48*b)&(r>49)
    blue=(b>1.52*r)&(b>1.26*g)&(b>39)
    return (red|blue).astype('uint8')
def static(start,empty):
    # Desk points are back-projected from the reference view onto the fitted support plane.
    flat=grid([-.496,0,-.269],[.496,.001,.266],.0021)
    v,u=pixel(flat,0);c=start[0][v,u]
    area=(u>342)&(u<641)&(v>277)&(v<419)
    c[area]=empty[0][v[area],u[area]]
    keep=np.ones(len(flat),bool)
    # Lift the saturated tool handles just above the flat work instruction sheet.
    tools=(u<335)&(u>193)&(v>270)&(v<343)&(c.mean(1)<120)
    flat[tools,1]=.012
    q=grid([-.108,.001,-.015],[.387,.16,.211],.003)
    score=[];cc=[]
    for k in range(4):
        mask=cv2.morphologyEx(bins(empty[k]),cv2.MORPH_CLOSE,np.ones((9,9),np.uint8))
        px=pixel(q,k)
        score.append(cv2.dilate(mask,np.ones((5,5),np.uint8))[px])
        cc.append(empty[k][px])
    hits=np.sum(score,0)
    use=(score[0]>0)&(hits>=3)
    # The exterior is supported by three or more views. Leave the tray openings visible.
    h=q[use];cols=np.array(cc)[:,use,:]
    xx,yy,zz=h.T
    idx=np.rint((h-q[0])/.003).astype(int)
    a=np.zeros(idx.max(0)+3,bool);idx+=1;a[tuple(idx.T)]=True
    edge=sum(np.roll(a,n,axis=k).astype('u1') for k in (0,2) for n in (1,-1))[tuple(idx.T)]<4
    edge|=(yy<.006)|((xx>.05)&(np.abs((xx-.067)%.073-.0365)>.033))
    pick=np.argmax(np.ptp(cols.astype(float),axis=2),axis=0)
    col=cols[pick,np.arange(len(h))]
    # Smooth mask edge gaps with a template fitted to the observed tray footprints.
    for flag in [xx<.05,xx>=.05]:
        samples=col[flag]
        red= np.median(xx[flag])>.05
        valid=samples[:,0]>samples[:,2]*1.5 if red else samples[:,2]>samples[:,0]*1.5
        palette=np.median(samples[valid],axis=0)
        bad=flag & ((col[:,0]<col[:,2]*1.2) if red else (col[:,2]<col[:,0]*1.2))
        col[bad]=palette
    return np.vstack([flat[keep],h[edge]]),np.vstack([c[keep],col[edge]])
def projection_map(q):
    return [(v*800+u).astype(np.int32) for v,u in (pixel(q,k) for k in range(4))]
def carve(q,px,ms,slack):
    # Require support in the top camera and at least one independent side view.
    j=np.flatnonzero(cv2.dilate(ms[0].astype('u1'),np.ones((5,5),'u1')).ravel()[px[0]])
    dist=np.array([cv2.distanceTransform(np.uint8(~ms[k]),cv2.DIST_L2,3).ravel()[px[k][j]] for k in [1,2,3]])
    dist.sort(axis=0)
    ok=(dist[0]<=slack)&(dist[1]<=slack*2)
    if ok.sum()<140:ok=(dist[0]<=slack)&(dist[1]<=slack*4)
    if ok.sum()<90:ok=dist[0]<=slack
    return j[ok]
def skin(rgb):
    r,g,b=rgb.astype('f').transpose(2,0,1)
    return (r>70)&(r>1.12*g)&(r<2.15*g)&(r>1.13*b)&(g>.86*b)&(g<1.58*b)
def color(q,rgb,ms):
    cols=np.stack([rgb[k][pixel(q,k)] for k in range(4)])
    votes=np.stack([ms[k][pixel(q,k)] for k in range(4)])
    return cols[np.argmax(votes,0),np.arange(len(q))]
def sub(q,j,maxn):
    if len(j)>maxn:j=j[np.linspace(0,len(j)-1,maxn,dtype=int)]
    return q[j]
def write(name,pts,colors):
    a=np.empty(len(pts),dtype=[('xyz','<i2',3),('rgb','3u1')])
    a['xyz']=np.rint(pts*10000);a['rgb']=colors
    (out/name).write_bytes(a.tobytes())
out=Path('data/motion/industrial')
out.mkdir(parents=True,exist_ok=True)
def generate():
    masks=np.load(p/'industrial_masks.npz')
    part=grid([-.145,.006,-.27],[.213,.351,.245],.004)
    arm=grid([-.27,.01,-.285],[.305,.363,.23],.006)
    pp,ap=projection_map(part),projection_map(arm)
    pts=[];cols=[];frames=[];offset=0
    videos=[cv2.VideoWriter(str(out/(s+'.webm')),cv2.VideoWriter_fourcc(*'VP80'),15,(800,450)) for s in names]
    for i,rgb in enumerate(sample()):
        if i==0:start=rgb
        if i==110:
            fixed,c=static(start,rgb);write('room.bin',fixed,c)
        if i%2:continue
        if i==0 or i==110:
            for k,img in enumerate(rgb):cv2.imwrite(str(out/f'{names[k]}{i}.jpg'),img[:,:,::-1])
        for w,frame in zip(videos,rgb):w.write(np.ascontiguousarray(frame[:,:,::-1]))
        ms=[masks[k][i] for k in names]
        skinms=[]
        for k,(a,b) in enumerate(zip(rgb,ms)):
            change=np.max(cv2.absdiff(a,start[k]),axis=2)>27
            hand=skin(a)&~b&change
            hand=cv2.morphologyEx(hand.astype('u1'),cv2.MORPH_OPEN,np.ones((5,5),'u1'))
            skinms.append(hand>0)
        obj=sub(part,carve(part,pp,ms,6),3600)
        aj=carve(arm,ap,skinms,3)
        if len(aj):
            hits=np.sum([cv2.dilate(x.astype('u1'),np.ones((7,7),'u1')).ravel()[uv[aj]] for x,uv in zip(skinms,ap)],0)
            aj=aj[(hits>=3)&(arm[aj,1]>.028)]
        arms=sub(arm,aj,8400)
        if not len(obj): print('missing',i);continue
        meta=[]
        for q,mask in [(obj,ms),(arms,skinms)]:
            pts.append(q);cols.append(color(q,rgb,mask) if len(q) else np.empty((0,3),np.uint8));meta.append([offset,len(q)]);offset+=len(q)
        outlines=[]
        for mask in ms:
            cs=cv2.findContours(mask.astype('u1'),cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)[0]
            outlines.append([cv2.approxPolyDP(a,1.5,True).reshape(-1,2).tolist() for a in cs if cv2.contourArea(a)>50])
        center=np.median(obj,axis=0)
        bounds=np.percentile(obj,[1,99],axis=0)
        if i%4==0:print(i,len(obj),len(arms),center.round(3), (bounds[1]-bounds[0]).round(3))
        frames.append(dict(i=i,t=round(i/30,4),center=center.tolist(),bounds=bounds.tolist(),offsets=meta,outline=outlines))
    for w in videos:w.release()
    write('motion.bin',np.vstack(pts),np.vstack(cols))
    assert len(frames)==61
    xyz=np.array([f['center'] for f in frames])
    smooth=np.stack([np.median(xyz[max(0,i-2):i+3],axis=0) for i in range(len(xyz))])
    shift=np.linalg.norm(smooth-smooth[0],axis=1)
    begin=int(np.where(shift>.055)[0][0])
    stop=next(i for i in range(begin,len(frames)-5) if smooth[i,2]<-.065 and np.linalg.norm(smooth[i:i+6]-smooth[i],axis=1).max()<.045)
    for i,f in enumerate(frames):
        f.update(xyz=smooth[i].tolist(),delta=round(float(shift[i]),4),state='蓝色料盒内' if i<begin else '取出并转移' if i<stop else '中央作业区')
    report=dict(source='IMPACT v1.1 / ER07AD15_Disassembly_A_001 / CC BY-NC-SA 4.0',fps=15,
       method='四视角手工标定及 SAM 2 提示分割。轮廓交集估计外形，中心经五帧平滑。桌宽归一为 1，非米制。',frames=frames,events=[0,begin,stop],views=cams,static_points=len(fixed))
    print('events',begin,stop,'static',len(fixed))
    (out/'report.json').write_text(json.dumps(report,ensure_ascii=False),encoding='utf8')
if __name__=='__main__':generate()
