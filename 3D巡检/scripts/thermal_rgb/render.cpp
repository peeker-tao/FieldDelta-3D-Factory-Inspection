#include <algorithm>
#include <cmath>
using namespace std;
extern "C" __declspec(dllexport) void raster(float* p,int n,float* im,float* depth,int W,int H){
 for(int i=0;i<n;i++,p+=10){
 float x=p[0],y=p[1],a=p[3]-x,b=p[4]-y,c=p[6]-x,d=p[7]-y,det=a*d-b*c;
 if(abs(det)<.001||min({p[2],p[5],p[8]})<=0)continue;
 int x0=max(0,(int)floor(min({x,p[3],p[6]}))),x1=min(W-1,(int)ceil(max({x,p[3],p[6]})));
 int y0=max(0,(int)floor(min({y,p[4],p[7]}))),y1=min(H-1,(int)ceil(max({y,p[4],p[7]})));
 for(int j=y0;j<=y1;j++)for(int k=x0;k<=x1;k++){
 float u=((k-x)*d-(j-y)*c)/det,v=(a*(j-y)-b*(k-x))/det;
 if(u<-.00001||v<-.00001||u+v>1.00001)continue;
 float z=1/((1-u-v)/p[2]+u/p[5]+v/p[8]);int q=j*W+k;
 if(z<depth[q]){depth[q]=z;im[q]=p[9];}
 }
 }
}
