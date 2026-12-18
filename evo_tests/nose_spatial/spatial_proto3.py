import sys, json, math, os, numpy as np
sys.path.insert(0, '.')
import repo_paths; repo_paths.add()
import layout_genes as LG
import freeform as fr
import nose_split as NS
from scipy import ndimage
from skimage.graph import MCP_Geometric

H = 0.25
FIXTURES = os.environ.get('NOSE_FIXTURES', '/tmp')
OUTPUT = os.environ.get('NOSE_OUTPUT', '/tmp')
SHORT = np.array([0.0,0.0,0.5,0.1304,0.5,1.0,0.6562,0.5172,0.0,0.0,0.175,0.0])

def opening(S, radius_mm=1.5):
    r = radius_mm / H
    core = ndimage.distance_transform_edt(np.pad(S, 1)) > r
    opened = ndimage.distance_transform_edt(~core) <= r
    return S & opened[1:-1,1:-1,1:-1]

def components(S):
    lab, n = ndimage.label(S, structure=np.ones((3,3,3)))
    return lab, n

def longest_root_run(F, xs, ref):
    areas = F.sum(axis=(1,2)) * H * H
    good = areas >= math.pi * 1.5**2
    kref = int(np.searchsorted(xs, ref)) - 1
    k = kref
    while k >= 0 and good[k]:
        k -= 1
    return k + 1, kref, areas

def run(radius_mm=1.5, core_mm=1.5):
    d = LG.decode(SHORT)
    ff = fr.Freeform.from_dict(d['freeform'])
    ref = d['x_front'] - 16.0
    block = d['x_front'] + d['W'] + d['rear'] - 223.0
    x0 = max(ff.x_tip_mm, ref - 40.0) - 1.0
    xs, ys, zs = NS._grid(x0, ref + 1.0, H)
    X,Y,Z = np.meshgrid(xs,ys,zs,indexing='ij')
    S = NS.drawn_phi(ff,ref,X,Y,Z,d['skin_mm']) < 0
    block_ok = (X >= block + 1.0) & (NS._foam_ok(Y,Z) < 0)
    opened = opening(S)
    del X,Y,Z
    ahead = (xs < ref)[:,None,None]
    root = ((xs >= ref-H) & (xs <= ref+H))[:,None,None]
    kref = int(np.searchsorted(xs,ref))-1
    # Contact seeds on the +y half, then mirror through the full-grid distance transform.
    C = np.load(os.path.join(FIXTURES, 'short_contacts.npz'))
    pts = np.vstack([C[k] for k in C.files])
    seed = np.zeros(S.shape, bool)
    ijk = np.rint((pts - np.array([xs[0],ys[0],zs[0]]))/H).astype(int)
    ok = np.all((ijk>=0)&(ijk<np.array(S.shape)),axis=1)
    ijk = ijk[ok]
    seed[tuple(ijk.T)] = True
    # Contacts are supplied on +y; make seeds and all derived requirements symmetric.
    if not np.allclose(ys, -ys[::-1]):
        raise ValueError('nose grid is not symmetric about y=0')
    seed |= seed[:, ::-1, :]
    att = ndimage.distance_transform_edt(~seed)*H <= NS.COLLAR_MM + 2*H
    near = ndimage.distance_transform_edt(~S)*H <= NS.COLLAR_MM + 2*H
    att &= near
    thin = S & ~opened
    thin_area = thin.sum(axis=(1,2)) * H * H
    significant_thin = thin & (thin_area > NS.THIN_TOL_MM2)[:,None,None]
    nonmill = (S & ~block_ok) | significant_thin
    required = S & ahead & (nonmill | att)
    rl,rn = components(required)
    sizes = ndimage.sum(required,rl,index=np.arange(1,rn+1))*H**3
    keep_ids = np.flatnonzero(sizes >= NS.THIN_TOL_MM2*H)+1
    required &= np.isin(rl,keep_ids)
    candidate = S & block_ok & opened & ~required
    core0 = ndimage.distance_transform_edt(candidate) * H > core_mm
    lab,n = components(core0 & (ahead|root))
    ids = np.unique(lab[root & (lab>0)])
    core = np.isin(lab, ids[ids>0]) if len(ids) else np.zeros(S.shape,bool)
    core &= ~required
    print('grid',S.shape,'S',S.sum()*H**3,'required',required.sum()*H**3,'core',core.sum()*H**3,'root ids',ids)
    # Work on +y half for path finding.
    j0 = int(np.argmin(abs(ys)))
    sl = (slice(None),slice(j0,None),slice(None))
    Sh = S[sl]; coreh = core[sl]; reqh = required[sl]
    ah = ahead & np.ones(S.shape,bool); ah = ah[sl]
    rooth = root & np.ones(S.shape,bool); rooth = rooth[sl]
    ysh = ys[j0:]
    allowed = Sh & ~coreh
    root_targets = np.zeros(Sh.shape,bool); root_targets[kref] = allowed[kref]
    ABS = reqh.copy()
    # A geometric connection is not enough: reinforce every attachment component with a sized load path to Ref A.
    att_h = (S & att & ahead)[sl]
    alab,an = components(att_h)
    for ai in range(1,an+1):
        q = alab==ai
        if q.sum()*H**3 < NS.THIN_TOL_MM2*H:
            continue
        starts = np.argwhere(q & allowed)
        ends = np.argwhere(root_targets)
        if not len(starts) or not len(ends):
            continue
        cost = np.full(Sh.shape,np.inf,dtype=np.float32)
        cost[allowed] = 1.0
        cost[ABS & allowed] = 0.03
        mcp = MCP_Geometric(cost,fully_connected=True)
        cum,trace = mcp.find_costs(starts,ends,find_all_ends=False)
        finite = np.isfinite(cum[tuple(ends.T)])
        if not finite.any():
            print('NO STRUCTURAL PATH',ai); continue
        end = ends[np.flatnonzero(finite)[0]]
        path = mcp.traceback(end)
        pseed=np.zeros(Sh.shape,bool); pseed[tuple(np.asarray(path).T)]=True
        add = ndimage.distance_transform_edt(~pseed)*H <= radius_mm
        add &= allowed
        ABS |= add
        print('structural path',ai,'cells',len(path),'add_mm3',add.sum()*H**3)
    def root_label(A):
        lab,n = components(A & (ah|rooth))
        ids = np.unique(lab[kref][A[kref] & (lab[kref]>0)])
        ids = ids[ids>0]
        return lab,n,ids
    lab,n,ids = root_label(ABS)
    print('initial ABS components',n,'root',ids,'root targets',root_targets.sum())
    for iteration in range(100):
        lab,n,ids = root_label(ABS)
        connected = np.isin(lab,ids) if len(ids) else np.zeros(ABS.shape,bool)
        todo = (ABS & ~connected & ah)
        if not todo.any():
            break
        lab2,n2 = components(todo)
        comps=[]
        for i in range(1,n2+1):
            q=lab2==i
            if q.sum()*H**3 < 0.25: continue
            xx=np.where(q.any(axis=(1,2)))[0]
            comps.append((int(xx.max()),int(q.sum()),i,q))
        if not comps:
            print('UNCONNECTED SPECKS', int(todo.sum()), 'cells; leaving for final cleanup')
            break
        comps.sort(key=lambda q:(q[0],q[1]),reverse=True)
        _,_,_,q = comps[0]
        starts = np.argwhere(q)
        targets = root_targets | connected
        ends = np.argwhere(targets)
        if not len(ends):
            print('NO ENDS'); break
        cost = np.full(Sh.shape,np.inf,dtype=np.float32)
        cost[allowed] = 1.0
        cost[ABS & allowed] = 0.03
        cost[q & allowed] = 0.03
        mcp = MCP_Geometric(cost,fully_connected=True)
        cum,trace = mcp.find_costs(starts,ends,find_all_ends=False)
        finite = np.isfinite(cum[tuple(ends.T)])
        if not finite.any():
            print('NO PATH iteration',iteration,'component',q.sum()*H**3,'starts',len(starts),'ends',len(ends)); break
        end = ends[np.flatnonzero(finite)[0]]
        path = mcp.traceback(end)
        pseed=np.zeros(Sh.shape,bool)
        pseed[tuple(np.asarray(path).T)]=True
        add = ndimage.distance_transform_edt(~pseed)*H <= radius_mm
        add &= allowed
        ABS |= add
        print('path',iteration,'cells',len(path),'add_mm3',add.sum()*H**3,'end',end.tolist())
    else:
        print('ITERATION LIMIT')
    # Mirror the half assignment, open the cuts by two cells, and clean the remaining foam.
    half = ABS
    full = np.concatenate([half[:,:0:-1],half],axis=1)
    mask = full
    for clean in range(20):
        foam = S & block_ok & ~mask & (ahead|root)
        fo = opening(foam)
        thin = foam & ~fo
        lab,n = components(fo)
        ids = np.unique(lab[root & (lab>0)]); ids=ids[ids>0]
        keep = np.isin(lab,ids) if len(ids) else np.zeros(S.shape,bool)
        thin_now = foam & ~fo
        thin_now_area = thin_now.sum(axis=(1,2))*H*H
        significant_now = thin_now & (thin_now_area > NS.THIN_TOL_MM2)[:,None,None]
        extra = (foam & ~keep) | significant_now
        print('clean',clean,'foam',foam.sum()*H**3,'opened',fo.sum()*H**3,'root',keep.sum()*H**3,'extra ABS',extra.sum()*H**3,'components',n,'ids',ids)
        if not extra.any():
            foam=fo; break
        mask |= extra
    else:
        raise RuntimeError('foam cleanup did not converge after 20 iterations')
    ABSS = S & mask & ahead
    # Cleanup can leave tiny ABS islands where opening removed thin foam.
    # Adopt only unprotected, sub-0.25 mm3 islands that touch root-connected
    # foam.  This preserves the drawn-solid partition without hiding any
    # significant disconnected ABS or contact/attachment requirement.
    protected = required | seed | att
    for repair_iteration in range(20):
        labA, nA = components(ABSS)
        idsA = np.unique(labA[root & (labA > 0)])
        idsA = idsA[idsA > 0]
        connectedA = np.isin(labA, idsA) if len(idsA) else np.zeros(ABSS.shape, bool)
        disconnected = ABSS & ~connectedA
        labD, nD = components(disconnected)
        labF, nF = components(keep)
        idsF = np.unique(labF[root & (labF > 0)])
        idsF = idsF[idsF > 0]
        connectedF = np.isin(labF, idsF) if len(idsF) else np.zeros(keep.shape, bool)
        changed = False
        for di in range(1, nD + 1):
            q = labD == di
            if q.sum() * H ** 3 >= 0.25 or np.any(q & protected):
                continue
            touches_foam = np.any(ndimage.binary_dilation(q, structure=np.ones((3, 3, 3), bool)) & connectedF)
            if not touches_foam:
                continue
            ABSS &= ~q
            keep |= q
            mask &= ~q
            changed = True
            print('adopt ABS speck to foam', di, 'mm3', q.sum() * H ** 3)
        if not changed:
            break
    else:
        raise RuntimeError('ABS speck repair did not converge after 20 iterations')
    labA,nA=components(ABSS)
    idsA=np.unique(labA[kref][ABSS[kref]&(labA[kref]>0)]); idsA=idsA[idsA>0]
    print('FINAL ABS mm3',ABSS.sum()*H**3,'components',nA,'root ids',idsA,'sizes',ndimage.sum(ABSS,labA,index=np.arange(1,nA+1))*H**3)
    start,kref2,areas=longest_root_run(keep,xs,ref)
    print('FOAM root mm3',keep.sum()*H**3,'run',xs[start],xs[kref2], 'len',xs[kref2]-xs[start]+H,'minmax area',areas[start:kref2+1].min(),areas[start:kref2+1].max())
    info=json.load(open(os.path.join(FIXTURES, 'short_contact.json')))['info']
    load=[info['x_le_root_mm']+0.5*d['fwing']['chord_mm'],info['z_mm']]
    secs=NS._sections(ABSS,ys,zs,H)
    utils=[]
    for k,sec in enumerate(secs):
        if sec and load[0] <= xs[k] < ref and sec['A']>NS.THIN_TOL_MM2:
            b=NS.joint_stress(sec,float(xs[k]),load)
            utils.append((b['util_mpa'],float(xs[k]),b['area_mm2']))
    print('ABS stress max',max(utils) if utils else None,'load',load)
    secF=NS._sections(keep,ys,zs,H)[kref]
    print('FOAM root stress',NS.joint_stress(secF,float(xs[kref]),load) if secF else None)
    np.savez_compressed(os.path.join(OUTPUT, 'spatial_proto_mask.npz'),mask=mask,foam=keep,abs=ABSS,xs=xs,ys=ys,zs=zs,core=core,S=S,seed=seed,required=required,att=att,block_ok=block_ok)
    return mask,keep,ABSS,(xs,ys,zs)

if __name__=='__main__':
    run(float(sys.argv[1]) if len(sys.argv)>1 else 1.5,float(sys.argv[2]) if len(sys.argv)>2 else 1.5)
