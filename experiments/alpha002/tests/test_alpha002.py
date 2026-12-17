import sys,unittest
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from generator import generate_with_truth
from estimator import estimate_pair_shift,reconstruct_background
from evaluator import evaluate_background
class Alpha002Tests(unittest.TestCase):
 def test_pair_motion_recovered_from_marked_frames(self):
  obs,clean,shifts,mask=generate_with_truth(4,64,80,seed=2,step_x=2,step_y=1,alpha=.8)
  shift,cost=estimate_pair_shift(obs[0],obs[1],mask,max_shift=4)
  self.assertEqual(shift,(-1,-2)); self.assertLess(cost,20)
 def test_temporal_reconstruction_and_metrics(self):
  obs,clean,_,mask=generate_with_truth(12,64,80,seed=2,step_x=3,step_y=2,alpha=.8)
  result=reconstruct_background(obs,mask,max_shift=5)
  self.assertEqual(result['background'].shape,clean[0].shape)
  score=evaluate_background(result['background'],clean[0],mask,result['coverage'])
  self.assertGreater(score['coverage_fraction_in_mark'],.9)
  self.assertLess(score['mark_region']['mae'],25)
 def test_zero_motion_reports_unobserved_area(self):
  obs,clean,_,mask=generate_with_truth(4,64,80,seed=2,step_x=0,step_y=0,alpha=.8)
  result=reconstruct_background(obs,mask,max_shift=3)
  self.assertLess(result['coverage_fraction'] if 'coverage_fraction' in result else float(np.mean(result['coverage'][mask]>0)),.01)
if __name__=='__main__': unittest.main()
