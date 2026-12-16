import unittest
import numpy as np
from scripts.prepare_motion_demo_data import depth_support, extend_depth, track_components


class MotionLayerTests(unittest.TestCase):
    def test_occluded_background_receives_no_vote(self):
        tr = dict(original_width=4, original_height=4, pad_left=0, pad_top=0,
                  scale_x=1, scale_y=1)
        views = [dict(index=i, extrinsics_camera_from_world=np.eye(4)[:3],
                      intrinsics=np.eye(3), transform=tr) for i in range(3)]
        cache = dict(depth=np.ones((3,4,4)), conf=np.full((3,4,4), 2.0))
        masks = np.zeros((3,4,4), bool)
        masks[1:,1,1] = True
        points = np.array([[1.,1.,1.], [2.,1.,1.]])
        votes = depth_support(points, views, views[0], cache, masks)
        self.assertEqual(votes.tolist(), [0,2])

    def test_gap_fill_stays_in_component(self):
        region = np.ones((4,7),bool)
        region[:,4] = False
        y,x = np.where(region)
        good = x < 3
        z = good.astype(float)
        self.assertEqual(extend_depth(region,x,y,z,good),4)
        self.assertFalse(good[x>4].any())

    def test_rail_splits_one_target_without_merging_adjacent_target(self):
        labels = np.array([[1,0,1,2],[1,0,1,2]],np.uint8)
        components = track_components(labels,1)
        self.assertEqual([o["area_px"] for o in components], [4,2])
