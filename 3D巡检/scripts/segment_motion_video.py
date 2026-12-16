"""Run SAM2 on the three named public clips. Prompts are in original image pixels."""
from pathlib import Path
import cv2, numpy as np, torch, hashlib, tempfile
from sam2.build_sam import build_sam2_video_predictor

PROMPTS = {
    "object-lathe-2244": [(0.2,[0,0,481,123],[(269,44),(100,20),(322,93),(410,41)],[(406,120),(347,200)])],
    "object-placer-46965": [(0,[249,29,393,187],[(320,83),(308,157)],[])],
    "object-conveyor-20770": [(1.2,[275,85,496,290],[],[]),(2.8,[285,84,487,270],[],[]),(4.4,[295,80,496,254],[],[])],
}
@torch.inference_mode()
@torch.autocast("cuda",dtype=torch.bfloat16)
def run():
    predictor=build_sam2_video_predictor("configs/sam2.1/sam2.1_hiera_t.yaml","sam2.1_hiera_tiny.pt",device="cuda",apply_postprocessing=False)
    for name,seeds in PROMPTS.items():
        path=Path(name+".mp4")
        cap=cv2.VideoCapture(str(path))
        fps=cap.get(cv2.CAP_PROP_FPS)
        with tempfile.TemporaryDirectory(dir=".") as folder:
            n=0
            while True:
                ok,img=cap.read()
                if not ok:break
                cv2.imwrite(f"{folder}/{n:06}.jpg",img)
                n+=1
            cap.release()
            state=predictor.init_state(video_path=folder, offload_video_to_cpu=True)
            masks=np.zeros((n,360,640),np.uint8)
            for label,(t,box,pos,neg) in enumerate(seeds,1):
                seed=round(t*fps)
                predictor.reset_state(state)
                kwargs=dict(points=np.float32(pos+neg),labels=np.int32([1]*len(pos)+[0]*len(neg))) if pos else {}
                predictor.add_new_points_or_box(state,frame_idx=seed,obj_id=1,box=np.float32(box),**kwargs)
                for reverse in [False,True]:
                    if reverse and not seed:continue
                    for i,ids,logits in predictor.propagate_in_video(state,start_frame_idx=seed,reverse=reverse):
                        mask=(logits[0,0]>0).cpu().numpy()
                        masks[i,mask & (masks[i]==0)]=label
            np.savez_compressed(name+".npz",masks=masks,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
            print(name,n,flush=True)
            del state
if __name__=="__main__":run()

