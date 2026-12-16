from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation
import numpy as np,json
# Points printed on the mat, plus table corners. All in 800 x 450 pixels.
marks=[
[(114,126),(188,269),(253,50),(0,0)],
[(696,115),(590,271),(737,272),(509,59)],
[(193,127),(244,270),(285,65),(120,193)],
[(609,121),(535,272),(610,213),(472,71)],
[(196,378),(176,449),(65,140),(0,0)],
[(219,172),(256,292),(268,82),(187,210)],
[(266,169),(291,292),(293,96),(242,188)],
[(304,172),(316,294),(304,109),(289,170)],
[(302,207),(314,313),(286,125),(314,191)],
[(305,237),(316,329),(266,139),(342,209)],
[(219,249),(214,343),(215,0),(211,303)],
[(371,250),(369,344),(314,0),(417,188)],
[(375,153),(370,286),(384,105),(349,136)],
[(426,153),(409,286),(404,116),(387,120)],
[(403,268),(392,355),(289,174),(452,182)],
[(545,142),(494,282),(568,195),(457,89)],
[(611,180),(550,301),(578,251),(540,100)],
[(248,355),(235,428),(108,147),(395,386)],
[(292,137),(321,276),(342,92),(269,150)],
[(192,249),(214,343),(0,0),(210,303)],
]
marks=np.array(marks,float)
marks[10]=0;marks[11,2]=0
# Approximate rectification using table edge and top-view scale.
def rect(uv):
 x,z=(uv.T-np.array([[406],[284]]))/585
 return np.column_stack([x-.016*z,np.zeros(len(x)),z+.016*x])
P=rect(marks[:,0])
def fit(k,eye):
 ok=np.all(marks[:,k]>0,axis=1)&(marks[:,0,0]>0)
 d=marks[ok,k];p=P[ok]
 f=-np.array(eye);f/=np.linalg.norm(f)
 r=np.cross(f,[0,1,0]);r/=np.linalg.norm(r)
 R=np.stack([r,np.cross(f,r),f])
 def proj(v,q):
    r=Rotation.from_rotvec(v[:3]).as_matrix()
    u=(q-v[3:6])@r.T
    return u[:,:2]/u[:,2:]*v[6]+[400,225]
 def err(v):return np.r_[(proj(v,p)-d).ravel(),(v[6]-600)/120]
 v=least_squares(err,np.r_[Rotation.from_matrix(R).as_rotvec(),eye,600.],loss='soft_l1',f_scale=2,bounds=([-np.inf]*6+[380],[np.inf]*6+[950])).x
 print(k,v.round(3))
 print(np.column_stack([np.where(ok)[0],d,proj(v,p)-d]).round(1))
 return v
cams=[fit(k,eye) for k,eye in enumerate([[0.,.82,1.], [.89,.65,.65],[-.89,.65,.65]],1)]
def pack(v):
 return dict(R=Rotation.from_rotvec(v[:3]).as_matrix().tolist(),eye=v[3:6].tolist(),f=v[6])
res=[pack(v) for v in cams]
res.insert(0,dict(R=[[.99987,0,.016],[-.016,0,.99987],[0,-1,0]],eye=[-.0086,1.06,-.101],f=620))
open("data/impact/cameras.json","w").write(json.dumps(res))
