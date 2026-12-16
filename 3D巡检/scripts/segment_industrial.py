import torch,numpy as np
from sam2.build_sam import build_sam2_video_predictor
tracks={
'top':[(0,[370,284,442,400],[[385,310],[393,352],[430,390]]),(52,[375,331,446,415],[[390,360],[431,400]]),(60,[340,240,449,361],[[361,330],[379,276],[407,323]]),(80,[390,127,458,214],[[407,191],[441,183]]),(110,[387,135,500,227],[[410,205],[465,194]])],
'front':[(0,[366,350,433,421],[[383,406],[419,386]]),(60,[350,239,424,293],[[373,274],[401,253]]),(80,[389,258,435,292],[[407,276]]),(110,[379,276,452,311],[[395,291],[432,286]])],
'left':[(0,[134,134,199,200],[[153,151],[173,180]]),(60,[146,0,257,85],[[194,49]]),(80,[327,80,403,129],[[363,109]]),(110,[330,89,441,153],[[357,113],[402,130]])],
'right':[(0,[538,129,629,226],[[583,181]]),(60,[455,0,557,107],[[515,61]]),(80,[379,78,444,123],[[415,99]]),(110,[390,68,475,125],[[418,105],[449,84]])]}
with torch.inference_mode(),torch.autocast('cuda',dtype=torch.bfloat16):
 m=build_sam2_video_predictor('configs/sam2.1/sam2.1_hiera_t.yaml','sam2.1_hiera_tiny.pt',device='cuda',apply_postprocessing=False)
 result={}
 for name,pts in tracks.items():
    s=m.init_state(video_path='industrial/'+name,offload_video_to_cpu=True)
    for i,box,pos in pts:
        m.add_new_points_or_box(s,frame_idx=i,obj_id=1,box=np.float32(box),points=np.float32(pos),labels=np.ones(len(pos),np.int32))
    result[name]=np.stack([(logits[0,0]>0).cpu().numpy() for _,_,logits in m.propagate_in_video(s,start_frame_idx=0)])
    del s
 np.savez_compressed('industrial_masks.npz',**result)
