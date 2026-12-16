"""Offline point cloud review for a single inspection, without CDN dependencies."""
import base64
from copy import deepcopy
import cv2
import json
import numpy as np


def review_page(report, scene_path, xyz, rgb, video_path):
    # The scene is our own fixed six-column ASCII PLY. Keep originals in the ZIP.
    scene = np.empty((0, 6))
    if (report['reconstruction']['scene_cloud'] or {}).get('available'):
        with scene_path.open('rb') as source:
            for line in source:
                if line.strip() == b'end_header':
                    break
            scene = np.loadtxt(source, ndmin=2)
    center = np.zeros(3)
    span = 1.
    if len(scene):
        lo, hi = np.percentile(scene[:, :3], [1, 99], axis=0)
        center = (lo + hi) / 2
        span = max(1e-6, np.max(hi - lo))
    def pack(points, colors):
        data = np.empty(len(points), dtype=[('pos','<f4',3),('rgb','u1',3)])
        data['pos'] = (points - center) / span
        data['rgb'] = colors
        return base64.b64encode(data.tobytes()).decode('ascii')

    # The portable page contains only point slices selected by the current rules.
    events = deepcopy(report["events"])
    indices = []
    stamps = set()
    for event in events:
        for f in event["frames"]:
            start, count = f["cloud_offset"], f["cloud_count"]
            f["cloud_offset"] = len(indices)
            if count:
                indices.extend(range(start, start + count))
            stamps.add(f["t"])
    xyz, rgb = xyz[indices], rgb[indices]
    thumbs = {}
    video = cv2.VideoCapture(str(video_path))
    try:
        fps = video.get(cv2.CAP_PROP_FPS)
        for t in sorted(stamps):
            video.set(cv2.CAP_PROP_POS_FRAMES, round(t * fps))
            ok, image = video.read()
            if not ok:
                continue
            h, w = image.shape[:2]
            small = cv2.resize(image, (384, round(h * 384 / w)), interpolation=cv2.INTER_AREA)
            ok, jpg = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 78])
            if ok:
                thumbs[str(round(t * 1000))] = base64.b64encode(jpg).decode("ascii")
    finally:
        video.release()
    meta = dict(title=report['title'], generated=report['generated_at'],
                note=report['interpretation'], events=events, thumbs=thumbs, videoSize=[w, h] if thumbs else [],
                params=report['params'], scene=report['reconstruction']['scene_cloud'])
    return (PAGE.replace('@STATIC@', pack(scene[:, :3], scene[:, 3:]))
            .replace('@DYNAMIC@', pack(xyz, rgb))
            .replace('@META@', json.dumps(meta, ensure_ascii=True, allow_nan=False).replace('<', r'\u003c')))


PAGE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>三维巡检复核单</title>
<style>
body{max-width:1150px;margin:auto;padding:3%;font:16px/1.65 system-ui;color:#173348;background:#f4f7f8}
header{color:#08766d;font-weight:bold;letter-spacing:2px}h1{font-size:25px;margin:10px 0}
main{display:grid;grid-template-columns:2fr 1fr;gap:16px}section,aside{background:white;border-radius:12px;padding:16px;min-width:0}
canvas{width:100%;touch-action:none;cursor:grab;border-radius:8px;background:#0b1b26}
button{padding:8px 12px;border:1px solid #c2d1d4;border-radius:7px;background:white;color:inherit;cursor:pointer}
aside button{width:100%;text-align:left;margin-bottom:6px}button.active{background:#10675f;color:white}
aside{max-height:560px;overflow:auto}input[type=range]{width:100%;accent-color:#10675f}
small,p{font-size:14px}#quality{color:#92400e}pre{white-space:pre-wrap;overflow-wrap:anywhere}
@media(max-width:740px){main{display:block}}@media print{aside{max-height:none}}
</style>
<header>FIELDDELTA　/　三维巡检复核单</header>
<h1 id="title"></h1><p id="quality"></p>
<main><section>
<canvas width="1050" height="650"></canvas>
<div><button id="reset">复位</button> <label><input id="bg" type="checkbox" checked>场景</label>
<label><input id="mark" type="checkbox" checked>橙色标记变化点</label>　<small>拖动旋转 · 滚轮缩放</small></div>
<input id="frame" type="range" min="0" value="0" aria-label="事件采样帧"><div id="status"></div>
</section><aside><div id="source" style="position:relative;margin-bottom:12px">
<img id="photo" style="display:block;width:100%" alt="视频原帧">
<div id="roi" style="position:absolute;box-shadow:inset 0 0 0 2px #ff7023"></div>
</div><b id="count"></b><p>按事件选择，拖动滑块查看各时刻。轨迹编号可能对应同一物体的不同局部。</p><div id="list"></div></aside></main>
<p id="note"></p><details><summary>复核参数与生成时间</summary><pre id="params"></pre></details>
<script>
const r=@META@, $=id=>document.getElementById(id), canvas=document.querySelector('canvas'), ctx=canvas.getContext('2d');
const decode=s=>new DataView(Uint8Array.from(atob(s), c=>c.charCodeAt(0)).buffer);
const scene=decode('@STATIC@'), dyn=decode('@DYNAMIC@'), q=r.scene?.quality;
$('title').textContent=r.title;
$('quality').textContent=q?'场景点数 '+r.scene.points.toLocaleString()+'　跨帧深度一致率 '+(q.support_ratio*100).toFixed(1)+'%　'+(q.review?'支持不足，建议补拍':'待人工复核')+'　·　相对尺度，未验证现场精度':'无稳定场景点云，建议补拍';
$('note').textContent=r.note;
$('params').textContent=r.generated+'　'+JSON.stringify(r.params,null,2);
$('count').textContent='运动候选事件　'+r.events.length;
let eventIndex=0,yaw=0,pitch=0,scale=1;
const W=canvas.width,H=canvas.height, pixels=ctx.createImageData(W,H), depth=new Float32Array(W*H);
function draw(){
 const ev=r.events[eventIndex], f=ev?.frames[+$('frame').value], c=Math.cos(yaw),s=Math.sin(yaw),a=Math.cos(pitch),b=Math.sin(pitch);
 depth.fill(Infinity);pixels.data.fill(0);
 function plot(data,start,n,fg){
  for(let i=start*15;i<(start+n)*15;i+=15){
   const x=data.getFloat32(i,true), y=data.getFloat32(i+4,true), z=data.getFloat32(i+8,true), d=z*c-x*s;
   const u=Math.round(W/2+scale*610*(x*c+z*s)),v=Math.round(H/2+scale*610*(y*a-d*b)),w=d*a+y*b;
   const rad=fg?2:1, hi=fg&&$('mark').checked;
   if(u<rad||u>=W-rad||v<rad||v>=H-rad)continue;
   for(let j=-rad;j<=rad;j++)for(let k=-rad;k<=rad;k++){
    const p=(v+j)*W+u+k;
    if(!hi && depth[p]<=w)continue;
    depth[p]=w;
    const m=p*4;
    pixels.data[m]=hi?255:data.getUint8(i+12);pixels.data[m+1]=hi?112:data.getUint8(i+13);
    pixels.data[m+2]=hi?35:data.getUint8(i+14);pixels.data[m+3]=255;
   }
  }
 }
 if($('bg').checked)plot(scene,0,scene.byteLength/15,false);
 if(f?.cloud_count)plot(dyn,f.cloud_offset,f.cloud_count,true);
 ctx.putImageData(pixels,0,0);
 const thumb=f && r.thumbs[Math.round(f.t*1000)];
 $('source').hidden=!thumb;
 if(thumb){
  const [x,y,right,bottom]=f.bbox_px;
  const [width,height]=r.videoSize;
  $('photo').src='data:image/jpeg;base64,'+thumb;
  Object.assign($('roi').style,{left:x/width*100+'%',top:y/height*100+'%',width:(right-x)/width*100+'%',height:(bottom-y)/height*100+'%'});
 }
 $('status').textContent=f?'视频 '+f.t.toFixed(3)+' 秒　'+(f.cloud_count?f.cloud_count+' 个变化点　'+($('mark').checked?'橙色透视叠加，可穿过背景':'真彩色，按深度遮挡'):'仅二维证据，无可靠变化点')+'　目标框（像素） '+f.bbox_px.join(', '):'当前规则未检出运动候选';
}
function select(i){
 eventIndex=i;const e=r.events[i];
 $('frame').max=e.frames.length-1;
 $('frame').value=e.frames.reduce((best,f,j)=>f.cloud_count>e.frames[best].cloud_count?j:best,0);
 [...$('list').children].forEach((el,j)=>el.classList.toggle('active',i===j));draw();
}
r.events.forEach((e,i)=>{
 const btn=document.createElement('button');
 btn.textContent=(i+1)+'　'+e.start_s+'–'+e.end_s+' 秒 · T'+e.track_id+'　'+e.type+'　'+e.depth_frames+'/'+e.sample_count+' 帧有深度'+(e.displacement_vggt_units==null?'　位移证据不足':'　估计位移 '+e.displacement_vggt_units+'（相对） '+(e.displacement_interval_s||[]).join('–')+' 秒');
 btn.onclick=()=>select(i);$('list').append(btn);
});
$('reset').onclick=()=>{yaw=pitch=0;scale=1;draw()};
$('frame').oninput=$('bg').onchange=$('mark').onchange=draw;
canvas.onpointerdown=e=>canvas.setPointerCapture(e.pointerId);
canvas.onpointermove=e=>{if(canvas.hasPointerCapture(e.pointerId)){yaw+=e.movementX*.009;pitch-=e.movementY*.009;draw()}};
canvas.onwheel=e=>{e.preventDefault();scale=Math.max(.3,Math.min(8,scale*Math.exp(-e.deltaY*.001)));draw()};
if(r.events.length)select(0);else draw();
</script></html>"""
