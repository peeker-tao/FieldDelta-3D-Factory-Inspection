"""Check real footage exports against the frame buffers and a frozen-frame control."""
import sys,io,json,tempfile,zipfile
from pathlib import Path
import numpy as np
import cv2

root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root),str(root/'scripts')]
from backend.app import motion_demo as md
import prepare_motion_demo_data as prep

out=root/'data'/'verification'/'cloud_exports'
out.mkdir(parents=True,exist_ok=True)
stats=[]
for folder in sorted(md.CASES_DIR.glob('object-*')):
    case=md.load_case(folder.name)
    samples=case['analysis']['samples']
    pts=np.fromfile(folder/'dynamic.bin','<f4').reshape(-1,3)
    rgb=np.fromfile(folder/'dynamic_rgb.bin','u1').reshape(-1,3)
    dyn=case['reconstruction']['dynamic']
    assert len(samples)==len(dyn['samples'])
    cursor=0
    for sample,meta in zip(samples,dyn['samples']):
        assert meta['offset']==cursor and meta['t']==sample['t']
        for obj in sample['objects']:
            assert obj['cloud_offset']==cursor
            cursor+=obj['cloud_count']
        assert cursor==meta['offset']+meta['count']
    assert cursor==len(pts)==len(rgb)
    buf=md.evidence_bundle(folder.name)
    archive=zipfile.ZipFile(io.BytesIO(buf))
    report=json.loads(archive.read('report.json'))
    (out/(folder.name+'.html')).write_bytes(archive.read('review.html'))
    events=report['events']
    assert events and 'scene.ply' in archive.namelist()
    sizes=[]
    for ev in events:
        if not ev.get('point_cloud'):
            assert not ev['depth_frames'] and ev['displacement_vggt_units'] is None
            continue
        header,body=archive.read(ev['point_cloud']).split(b'end_header\n',1)
        cloud=np.frombuffer(body,[('p','<f4',3),('rgb','u1',3),('t','<f4')])
        assert len(cloud)==ev['point_count']
        sizes.append(len(cloud))
        j=0
        for f in ev['frames']:
            i,n=f['cloud_offset'],f['cloud_count']
            assert np.array_equal(cloud['p'][j:j+n],pts[i:i+n])
            assert np.array_equal(cloud['rgb'][j:j+n],rgb[i:i+n])
            assert np.allclose(cloud['t'][j:j+n],f['t'])
            j+=n
        assert j==len(cloud)
    assert sizes
    (out/(folder.name+'.zip')).write_bytes(buf)
    scene=case['reconstruction']['scene_cloud']
    stats.append(dict(case=folder.name,points=scene['points'],quality=scene['quality'],events=len(events),events_with_points=len(sizes),event_points=sum(sizes)))
    assert len(md.case_report(folder.name,{'min_duration_s':8})['events'])<=len(events)
folder=md.CASES_DIR/'object-conveyor-20770'
with tempfile.TemporaryDirectory(dir=out) as tmp:
    tmp=Path(tmp)
    kfs=json.loads((folder/'keyframes.json').read_text(encoding='utf8'))
    frame=cv2.imread(str(folder/kfs[0]['image']))
    for k in kfs:k['image']=str((folder/k['image']).resolve())
    writer=cv2.VideoWriter(str(tmp/'still.avi'),cv2.VideoWriter_fourcc(*'MJPG'),25,(640,360))
    for i in range(75):writer.write(frame)
    writer.release()
    control=prep.analyze_objects(tmp/'still.avi',next(c for c in prep.CASES if c['id']==folder.name),kfs,prep.load_vggt_cache(folder),tmp)
    assert len(control['samples'])>=10 and not control['events'] and not control['dynamic']['available']
result={'mixkit':stats,'frozen_frame_control':control['summary']}
(out/'verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
print(stats,control['summary']['event_count'])
