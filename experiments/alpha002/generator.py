"""Synthetic translated textured scene with fixed-position translucent white overlay."""
import argparse,json
from pathlib import Path
import numpy as np

def make_mask(h,w):
    y0,x0=h//3,w//3; mh,mw=max(8,h//5),max(12,w//3)
    yy,xx=np.mgrid[:h,:w]; y=yy-y0; x=xx-x0
    return ((x>=0)&(x<mw)&(y>=0)&(y<mh)&((x<mw//5)|(x>mw*4//5)|(y<mh//6)|(y>mh*5//6)|((x>mw//3)&(x<mw//2)&(y>mh//3)&(y<mh*2//3))))

def generate_with_truth(frames=24,height=96,width=128,seed=12,step_x=3,step_y=2,alpha=.8):
    rng=np.random.default_rng(seed); base=rng.integers(35,190,(height,width,3),dtype=np.uint8).astype(np.float32)
    yy,xx=np.mgrid[:height,:width]; obs=[]; clean=[]; shifts=[]; mask=make_mask(height,width)
    for t in range(frames):
        dx=(t*step_x)%width; dy=(t*step_y)%height; shifts.append((dy,dx))
        tex=np.roll(np.roll(base,dy,0),dx,1); light=(9*np.sin((xx+t*1.1)/12)+6*np.cos((yy-t*.7)/13))[...,None]
        c=np.clip(tex+light,0,255).astype(np.uint8); y=c.astype(np.float32); y[mask]=(1-alpha)*y[mask]+alpha*255
        clean.append(c); obs.append(np.clip(np.rint(y),0,255).astype(np.uint8))
    return np.stack(obs),np.stack(clean),np.stack(shifts),mask

def save(out,**kwargs):
    out=Path(out); (out/'observed').mkdir(parents=True,exist_ok=True); (out/'evaluation_only').mkdir(parents=True,exist_ok=True)
    obs,clean,shifts,mask=generate_with_truth(**kwargs)
    np.save(out/'observed'/'marked.npy',obs)
    np.save(out/'evaluation_only'/'clean_reference.npy',clean); np.save(out/'evaluation_only'/'mask.npy',mask); np.save(out/'evaluation_only'/'synthetic_motion.npy',shifts)
    meta={**kwargs,'alpha':kwargs.get('alpha',.8),'note':'evaluation_only contains truth; the algorithm receives only observed frames and mask.'}
    (out/'metadata.json').write_text(json.dumps(meta,indent=2),encoding='utf-8')
    return obs,clean,shifts,mask
if __name__=='__main__':
    ap=argparse.ArgumentParser(); ap.add_argument('--out',default='outputs/demo/data'); ap.add_argument('--frames',type=int,default=24); ap.add_argument('--height',type=int,default=96); ap.add_argument('--width',type=int,default=128); ap.add_argument('--seed',type=int,default=12); ap.add_argument('--step-x',type=int,default=3); ap.add_argument('--step-y',type=int,default=2); ap.add_argument('--alpha',type=float,default=.8); a=ap.parse_args()
    save(a.out,frames=a.frames,height=a.height,width=a.width,seed=a.seed,step_x=a.step_x,step_y=a.step_y,alpha=a.alpha); print('Synthetic data created:',a.out)
