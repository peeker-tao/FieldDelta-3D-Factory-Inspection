import cv2,torch,numpy as np
from sam2.build_sam import build_sam2_video_predictor
tracks=[
[(940,[324,325,382,377],[[348,357],[362,343]],[[382,304]]),(975,[306,330,381,367],[[339,354]],[[369,320]]),(1000,[263,282,337,302],[[297,294]],[[387,273]]),(1024,[148,349,249,385],[[198,371],[220,369]],[]),(1056,[104,372,235,408],[[126,395],[182,395],[205,382]],[])],
[(940,[139,252,442,479],[[207,304],[245,402],[387,398]],[]),(1000,[144,146,393,479],[[235,176],[192,246],[261,373],[341,427]],[[186,338]])],
[(940,[247,410,418,479],[[318,449]],[]),(1000,[126,287,357,479],[[179,328],[228,412],[239,453]],[[279,354]])],
[(975,[4,78,134,389],[[78,184],[91,125],[53,277]],[])]]
with torch.inference_mode(),torch.autocast('cuda',dtype=torch.bfloat16):
 m=build_sam2_video_predictor("configs/sam2.1/sam2.1_hiera_t.yaml","sam2.1_hiera_tiny.pt",device="cuda",apply_postprocessing=False)
 s=m.init_state(video_path='tum_rgb_940',offload_video_to_cpu=True)
 masks=np.zeros((127,480,640),np.uint8)
 for label,pts in enumerate(tracks,1):
    m.reset_state(s)
    for i,box,pos,neg in pts:
        m.add_new_points_or_box(s,frame_idx=i-940,obj_id=1,box=np.float32(box),points=np.float32(pos+neg),labels=np.int32([1]*len(pos)+[0]*len(neg)))
    for rev in ([False,True] if label==4 else [False]):
        for j,_,logits in m.propagate_in_video(s,start_frame_idx=pts[0][0]-940,reverse=rev):
            mask=(logits[0,0]>0).cpu().numpy()
            masks[j,mask & (masks[j]==0)]=label
 np.savez_compressed('tum_masks_940.npz',masks=masks)

