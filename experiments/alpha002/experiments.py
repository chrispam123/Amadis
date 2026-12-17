"""Run ALPHA-002; save numerical results and optional human-readable MP4 previews."""
from pathlib import Path
import argparse,json
import numpy as np
from generator import save
from estimator import reconstruct_background
from evaluator import evaluate_background

# Keep historical data where the PROP-003 and PROP-004 evaluators read it.
DEFAULT_OUTPUT = Path(__file__).resolve().parents[2] / 'ALPHA-002' / 'outputs' / 'alpha002'

def save_mp4(path,frames,fps=8):
    try:
        import imageio.v3 as iio
        iio.imwrite(path,np.asarray(frames,dtype=np.uint8),fps=fps,codec='libx264',quality=8)
    except ImportError as exc: raise RuntimeError('MP4 export requires imageio[ffmpeg]. Install with: python -m pip install "imageio[ffmpeg]"') from exc

def preview_frames(observed,result,mask):
    """Side-by-side marked input and temporal estimate, plus masked-area overlay."""
    bg=np.broadcast_to(result['background'],observed.shape).copy()
    # Mark unobserved preview fills in yellow in every output frame.
    bg[:,result['coverage']==0]=[255,220,0]
    return np.concatenate([observed,bg],axis=2)

def run(out=DEFAULT_OUTPUT,frames=48,height=240,width=320,seed=12,step_x=3,step_y=2,alpha=.8,mp4=True):
    out=Path(out); data=out/'data'; obs,clean,_,mask=save(data,frames=frames,height=height,width=width,seed=seed,step_x=step_x,step_y=step_y,alpha=alpha)
    # Keep the estimator interface blind to clean reference and true motion.
    result=reconstruct_background(obs,mask,max_shift=max(abs(step_x),abs(step_y))+2)
    score=evaluate_background(result['background'],clean[0],mask,result['coverage'])
    np.save(out/'estimated_background.npy',result['background']); np.save(out/'coverage.npy',result['coverage']); np.save(out/'estimated_shifts.npy',result['shifts']); np.save(out/'confidence.npy',result['confidence'])
    report={'experiment':'ALPHA-002','method':'integer adjacent-frame registration + median aggregation of unmarked observations','estimator_inputs':['marked frames','synthetic mask'],'estimator_does_not_receive':['clean reference','true motion','alpha'],'evaluation_only':score,'estimated_motion_dy_dx':result['shifts'].tolist(),'registration_costs':result['registration_costs'].tolist(),'limitations':['Known mask is supplied in this first version.','Only integer translations are modeled.','Texture/light changes and occlusion can break matching.','Unobserved pixels are nearest-neighbor preview fills; coverage/confidence identifies them.','Alpha is not estimated; temporal recovery uses visible observations outside the mark.']}
    (out/'metrics.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    if mp4:
        # Keep a standalone marked clip as the future model input; clean truth stays evaluation-only.
        save_mp4(out/'marked_input.mp4',obs)
        save_mp4(out/'comparison.mp4',preview_frames(obs,result,mask))
        import imageio.v3 as iio
        iio.imwrite(out/'mark_mask.png',mask.astype(np.uint8)*255)
    return report
if __name__=='__main__':
    ap=argparse.ArgumentParser(); ap.add_argument('--out',default=DEFAULT_OUTPUT); ap.add_argument('--frames',type=int,default=48); ap.add_argument('--height',type=int,default=240); ap.add_argument('--width',type=int,default=320); ap.add_argument('--seed',type=int,default=12); ap.add_argument('--step-x',type=int,default=3); ap.add_argument('--step-y',type=int,default=2); ap.add_argument('--alpha',type=float,default=.8); ap.add_argument('--no-mp4',action='store_true'); a=ap.parse_args()
    print(json.dumps(run(a.out,a.frames,a.height,a.width,a.seed,a.step_x,a.step_y,a.alpha,not a.no_mp4),indent=2))
