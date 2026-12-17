"""Metrics against the synthetic-only reference; never used by the estimator."""
import numpy as np

def evaluate_background(estimate,truth,mask,coverage):
    e=np.asarray(estimate,dtype=float); t=np.asarray(truth,dtype=float); m=np.asarray(mask,dtype=bool)
    def metrics(sel):
        err=e[sel]-t[sel]; mae=float(np.mean(np.abs(err))) if err.size else None
        mse=float(np.mean(err**2)) if err.size else None
        psnr=float('inf') if mse==0 else (None if mse is None else float(10*np.log10(255**2/mse)))
        return {'mae':mae,'psnr_db':psnr,'pixels':int(np.count_nonzero(sel))}
    return {'all':metrics(np.ones(m.shape,bool)),'mark_region':metrics(m),'outside_mark':metrics(~m),'coverage_fraction_in_mark':float(np.mean(np.asarray(coverage)[m]>0)),'coverage_fraction_all':float(np.mean(np.asarray(coverage)>0))}
