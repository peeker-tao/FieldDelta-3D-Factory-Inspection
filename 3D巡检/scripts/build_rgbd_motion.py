from pathlib import Path
import cv2,numpy as np,json,sys
src=Path(sys.argv[1]) if len(sys.argv)>1 else Path("多视角")
out=Path(__file__).resolve().parents[1]/'data/motion/rgbd'
out.mkdir(parents=True,exist_ok=True)
d,r=[np.loadtxt(src/(s+'.txt'),usecols=0) for s in ('depth','rgb')]
g=np.loadtxt(src/'groundtruth.txt')
def pose(t):
    idx=np.searchsorted(g[:,0],t)
    a,b=g[idx-1].copy(),g[idx].copy()
    if a[4:]@b[4:]<0:b[4:]*=-1
    v=a+(b-a)*(t-a[0])/(b[0]-a[0])
    x,y,z,w=v[4:]/np.linalg.norm(v[4:])
    R=np.array([[1-2*y*y-2*z*z,2*x*y-2*z*w,2*x*z+2*y*w],[2*x*y+2*z*w,1-2*x*x-2*z*z,2*y*z-2*x*w],[2*x*z-2*y*w,2*y*z+2*x*w,1-2*x*x-2*y*y]])
    return R,v[1:4]
def decode(i):
    t=r[i];j=abs(d-t).argmin()
    rgb=cv2.imread(str(src/f'rgb/{t:.6f}.png'))[:,:,::-1]
    depth=cv2.imread(str(src/f'depth/{d[j]:.6f}.png'),-1).astype('f')/5000
    v,u=np.nonzero((depth>.4)&(depth<5))
    ray=np.stack([(u-320.1)/535.4,(v-247.6)/539.2,np.ones_like(v)],1)
    R,o=pose(d[j])
    p=(ray*depth[v,u,None])@R.T+o
    return rgb,depth,p,v,u

# Transform all TUM points to one right-handed, Y-up scene.
def world(p):
    x,y,z=p.T
    return np.stack([x+.82,z,-y-.62],axis=1)
def write(name,p,c):
    a=np.empty(len(p),dtype=[('xyz','<i2',3),('rgb','3u1')])
    a['xyz']=np.rint(p*1000);a['rgb']=c
    (out/name).write_bytes(a.tobytes())
def fuse():
    records=[];views=[]
    masks=np.load(out/'masks.npz')['masks']
    # Cross-view baseline from before the chosen motion segment.
    for i in (145,153,164,174,183,192,201,210,298,305,312,319,326,333,340,347,354,361,368,375,382,389,396,403,410,416,1014,1020,1026,1032,1038,1044,1050,1056):
        rgb,dep,p,v,u=decode(i)
        R,o=pose(r[i]);views.append(dict(index=i,eye=world(o[None])[0].round(4).tolist(),
             aim=world((o+R[:,2])[None])[0].round(4).tolist(),up=world((o-R[:,1])[None])[0].round(4).tolist()))
        cv2.imwrite(str(out/f'kf{i}.jpg'),rgb[:,:,::-1])
        p=world(p);x,y,z=p.T
        ok=(abs(x)<1.47)&(y>-.04)&(y<1.53)&(z>-.91)&(z<1.15)
        # Do not bake the movable left chair, or the old book pile, into the room.
        ok&=~((x<-.13)&(z>.22)&(y>.04))
        if i<940:
            ok&=~((abs(x-.14)<.16)&(y>.71)&(y<.92)&(z>-.25)&(z<.13))
        else:
            # Only use the newly exposed tabletop, not pixels of the book or people.
            blocked=cv2.dilate(masks[i-940],np.ones((11,11),np.uint8))
            ok&=(blocked[v,u]==0)&(abs(x-.14)<.19)&(y>.65)&(y<.92)&(z>-.26)&(z<.14)
        p=p[ok];c=rgb[v[ok],u[ok]]
        ids=np.rint(p/.012).astype(np.int32)@np.array([1024**2,1024,1],np.int32)
        k,j=np.unique(ids,return_index=True)
        records.append((k,p[j],c[j]))
    ids,p,c=map(np.concatenate,zip(*records))
    _,index,inverse,n=np.unique(ids,return_index=True,return_inverse=True,return_counts=True)
    def avg(a):
        return np.array([np.bincount(inverse,weights=k)/n for k in a.T]).T
    ok=n>=3
    write('room.bin',avg(p)[ok],avg(c)[ok])
    print('static',ok.sum())
    return views
def motion():
    masks=np.load(out/'masks.npz')['masks']
    frames=[];points=[];colors=[];offset=0
    fps=30
    writer=cv2.VideoWriter(str(out/'clip.webm'),cv2.VideoWriter_fourcc(*'VP80'),fps,(640,480))
    assert writer.isOpened()
    for frame in range(round((r[-1]-r[989])*fps)+1):
        i=int(np.argmin(abs(r-r[989]-frame/fps)))
        rgb,dep,p,v,u=decode(i)
        writer.write(np.ascontiguousarray(rgb[:,:,::-1]))
        q=masks[i-940]
        p=world(p);x,y,z=p.T
        label=q[v,u];offsets=[]
        for track in (1,2,3):
            valid=(label==track)&(y>-.05)&(y<1.8)&(abs(x)<1.42)&(z<1.25)
            if track==1:
                valid&=(z>.02)&(y>.51)&(y<.93)
                if valid.any():
                    surface=np.quantile(z[valid],.78)
                    valid&=abs(z-surface)<.085
            else:
                valid&=(z>.145)&(x<.21)
            j=np.flatnonzero(valid)
            if track==1:
                assert len(j)>=60,(i,len(j))
                book=p[j]
                center=np.median(book,0)
                bounds=np.percentile(book,[2,98],axis=0)
                yy,xx=np.where(q==1)
                box=list(map(int,[xx.min(),yy.min(),xx.max(),yy.max()]))
            if len(j)>4800:j=j[np.linspace(0,len(j)-1,4800,dtype=int)]
            points.append(p[j]);colors.append(rgb[v[j],u[j]])
            offsets.append([offset,len(j)])
            offset+=len(j)
        contours=cv2.findContours(np.uint8(q==1),cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)[0]
        outline=[cv2.approxPolyDP(a,1,True).reshape(-1,2).tolist() for a in contours if cv2.contourArea(a)>20]
        frames.append(dict(i=i,outline=outline,t=round(frame/fps,4),capture_s=round(r[i]-r[989],4),
            dt_ms=round(1000*abs(d-r[i]).min(),2),center=center.round(4).tolist(),
            bounds=bounds.round(4).tolist(),box=box,offsets=offsets))
    writer.release()
    write('motion.bin',np.concatenate(points),np.concatenate(colors))
    positions=np.array([f['center'] for f in frames])
    smooth=np.array([np.median(positions[max(0,i-3):i+4],0) for i in range(len(frames))])
    # State from the displacement in the stationary room, not the image coordinates.
    ref=smooth[0]
    shift=np.linalg.norm(smooth-ref,axis=1)
    begin=np.flatnonzero(shift>.075)[0]
    stop=next(i for i in range(begin+1,len(frames)-10) if shift[i]>.25 and np.max(np.linalg.norm(smooth[i:i+11]-smooth[i],axis=1))<.042)
    for t,f in enumerate(frames):
        f.update(delta=round(float(shift[t]),3),xyz=smooth[t].round(4).tolist(),
                 state='桌沿附近' if t<begin else '向身前移动' if t<stop else '位置趋稳')
    print(len(frames),begin,stop,ref,smooth[-1],np.max(shift))
    print([(f['i'],f['delta'],f['offsets'][0][1]) for f in frames[::5]])
    return dict(fps=fps,frames=frames,events=[0,int(begin),int(stop)],source='TUM RGB-D / freiburg3_walking_halfsphere',
        object='左侧人员手中的蓝色书本',method='SAM 2 人工提示跟踪，RGB-D 深度反投影与数据集相机轨迹配准。中心为可见表面中位数，经七帧窗口平滑，位移相对起始平滑位置。阈值为本段复核规则。',units='m')
if __name__=='__main__':
    views=fuse()
    report=motion()
    report.update(views=views,static_points=(out/'room.bin').stat().st_size//9)
    (out/'report.json').write_text(json.dumps(report,ensure_ascii=False),encoding='utf8')

