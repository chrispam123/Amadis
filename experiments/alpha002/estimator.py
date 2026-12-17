"""Adjacent-frame integer translation search; uses marked frames and a known mark mask only."""
import numpy as np

def estimate_pair_shift(prev,curr,mask,max_shift=6):
    """Return (dy,dx) to roll curr into prev coordinates, and best mean absolute error."""
    h,w=prev.shape[:2]; best=(0,0); best_cost=float('inf')
    for dy in range(-max_shift,max_shift+1):
        for dx in range(-max_shift,max_shift+1):
            aligned=np.roll(np.roll(curr,dy,axis=0),dx,axis=1)
            valid=(~mask)&(~np.roll(np.roll(mask,dy,axis=0),dx,axis=1))
            # Exclude wrapped borders; they do not represent overlapping scene content.
            if dy>0: valid[:dy,:]=False
            elif dy<0: valid[dy:,:]=False
            if dx>0: valid[:,:dx]=False
            elif dx<0: valid[:,dx:]=False
            if valid.sum()<20: continue
            cost=float(np.mean(np.abs(prev[valid].astype(np.float32)-aligned[valid].astype(np.float32))))
            if cost<best_cost: best_cost=cost; best=(dy,dx)
    return best,best_cost

def estimate_motion(frames,mask,max_shift=6):
    estimates=[(0,0)]; costs=[0.0]
    for i in range(1,len(frames)):
        shift,cost=estimate_pair_shift(frames[i-1],frames[i],mask,max_shift)
        # shift maps current into prior coordinates; cumulative shift maps current to frame 0.
        py,px=estimates[-1]; estimates.append((py+shift[0],px+shift[1])); costs.append(cost)
    return np.asarray(estimates,dtype=int),np.asarray(costs)

def reconstruct_background(frames,mask,max_shift=6):
    frames=np.asarray(frames); mask=np.asarray(mask,dtype=bool)
    shifts,costs=estimate_motion(frames,mask,max_shift)
    h,w=mask.shape; buckets=[[[] for _ in range(w)] for __ in range(h)]
    for frame,(dy,dx) in zip(frames,shifts):
        aligned=np.roll(np.roll(frame,int(dy),axis=0),int(dx),axis=1)
        aligned_mark=np.roll(np.roll(mask,int(dy),axis=0),int(dx),axis=1)
        valid=~aligned_mark
        for y,x in zip(*np.nonzero(valid)): buckets[y][x].append(aligned[y,x])
    bg=np.zeros((h,w,3),dtype=np.uint8); coverage=np.zeros((h,w),dtype=np.uint16)
    for y in range(h):
        for x in range(w):
            vals=buckets[y][x]; coverage[y,x]=len(vals)
            if vals: bg[y,x]=np.median(np.asarray(vals),axis=0).astype(np.uint8)
    # Fill remaining holes only for a complete preview; coverage stays zero, so these are flagged.
    missing=coverage==0
    if missing.any():
        ys,xs=np.nonzero(~missing)
        if len(ys):
            for y,x in zip(*np.nonzero(missing)):
                j=np.argmin((ys-y)**2+(xs-x)**2); bg[y,x]=bg[ys[j],xs[j]]
    return {'background':bg,'coverage':coverage,'shifts':shifts,'registration_costs':costs,'confidence':np.minimum(coverage/len(frames),1.0).astype(np.float32)}
