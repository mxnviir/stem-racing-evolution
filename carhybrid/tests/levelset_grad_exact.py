"""genome_grad.py speeds, exact test without CFD: with dD/dX replaced by area vectors the chain gives d(volume)/dc_j,
which a finite difference of the body's volume (inside each coefficient's support box) gives directly.
    python carhybrid/tests/levelset_grad_exact.py <level-set genome json>
Result 2026-11-28 (projected streamline seed): ratios 0.978, 1.009, 1.011, 1.011, 1.007, 1.004 on six coefficients."""
import sys, numpy as np
sys.path.insert(0,'carhybrid')
import genome as G
G.builder()
import levelset_body as lsb, genome_grad as GG
from skimage import measure
L=lsb.LevelSetBody.from_dict(G.load(sys.argv[1])['body'])
nohold=lambda P: np.zeros(len(P),bool)
f_xs=np.arange(L.x_tip_mm-1,L.x_rear_mm+1,0.75); f_ys=np.arange(0.375,42,0.75); f_zs=np.arange(-2,60,0.75)
X,Y,Z=np.meshgrid(f_xs,f_ys,f_zs,indexing='ij'); f=L.phi(X,Y,Z)
vt,fc,_,_=measure.marching_cubes(f,0.0,spacing=(0.75,)*3); vt+=np.array([f_xs[0],f_ys[0],f_zs[0]])
tri=vt[fc]; cen=tri.mean(1); A=0.5*np.linalg.norm(np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]),axis=1)
V,nrm,ok=GG.speeds(L,cen,nohold); pred=V.T@A[ok]          # d(half volume)/dc_j, by the adjoint map
c=L.c().ravel(); order=np.argsort(-np.abs(pred))
def local_vol(Lc, j, h=0.2):
    i,jj,k=np.unravel_index(j, L.shape); o=np.array(L.origin); ctr=o+L.h*np.array([i,jj,k])
    xs=np.arange(ctr[0]-2*L.h,ctr[0]+2*L.h,h); ys=np.arange(max(ctr[1]-2*L.h,h/2),ctr[1]+2*L.h,h); zs=np.arange(ctr[2]-2*L.h,ctr[2]+2*L.h,h)
    XX,YY,ZZ=np.meshgrid(xs,ys,zs,indexing='ij'); return float((Lc.phi(XX,YY,ZZ)<0).sum()*h**3)
for j in order[[0,3,10,30,80,200]]:
    e=0.5; c2=c.copy(); c2[j]+=e; c3=c.copy(); c3[j]-=e
    fd=(local_vol(L.with_coef(c2.reshape(L.shape)),j)-local_vol(L.with_coef(c3.reshape(L.shape)),j))/(2*e)
    print(j, 'pred %.2f  fd %.2f  ratio %.3f'%(pred[j], fd, pred[j]/fd), flush=True)
