"""Check the existing vision coordinates, new movement cycle and real loopback UDP."""
import math
import socket
from threading import Event, Thread
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from control import launcher, mecanum_push
from control.mecanum_match import (MecanumDrive, MecanumLink, MecanumMatch, WHEELS, ZERO,
                                  navigation_path, path_clear, wheel_command)
from control.mecanum_push import match_observation
from vision.photo_vision import detect_midline, sample_colour, segment
from vision.robot_vision import detect_robot, exclude_robot_regions

MARKER = {
    'marker_id': 0, 'marker_size_mm': 50, 'body_length_mm': 150, 'body_width_mm': 170,
    'center_offset_right_mm': 0, 'center_offset_forward_mm': 0,
}


def scene():
    image = np.zeros((1200, 1200, 3), np.uint8)
    image[:600] = (220, 100, 15)
    image[600:] = (0, 225, 225)
    image[690:710, 590:610] = (12, 20, 220)
    marker = cv2.aruco.generateImageMarker(
        cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50), 0, 50)
    image[875:945, 575:645] = 255
    image[885:935, 585:635] = cv2.cvtColor(marker, cv2.COLOR_GRAY2BGR)
    return image


class MecanumChecks(unittest.TestCase):
    def test_relock_rejects_motion_repeated_frames_and_heading_changes(self):
        tracker = mecanum_push.PoseRelock()
        pose = (np.array([50., 70.]), 0.)
        for i in range(12):
            self.assertFalse(tracker.observe((pose[0] + [i*2., 0], 0.), i*.06))
        for i in range(10):
            self.assertFalse(tracker.observe(pose, 1.))
        for i in range(8):
            self.assertFalse(tracker.observe((pose[0], (i%2)*.5), 1.1+i*.06))
        for t in (2., 2.06, 2.12):
            self.assertFalse(tracker.observe(pose, t))
        self.assertTrue(tracker.observe(pose, 2.18))

    def test_replan_can_back_away_but_not_through_rear_block(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4)
        pose = np.array([60., 72.]), math.pi/2
        match = MecanumMatch(pose, (1, 'blue'), args)
        match.confirmed_rounds = 2
        match.replan(0.)
        with patch('control.mecanum_match.pick_block', return_value=None):
            front = np.array([60., 65.])
            self.assertEqual(match.competition_step(pose, [front, np.array([60., 80.])], .2), ZERO)
            self.assertTrue(all(v < 0 for v in match.competition_step(pose, [front], .6)))
            self.assertEqual(match.competition_step(pose, [front], 2.1), ZERO)
        self.assertEqual(match.confirmed_rounds, 2)

    def test_logged_turn_recovery_and_continuous_run_after_stall(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4)
        yaw = math.pi / 2
        pose = (np.array([60., 98.]), yaw)
        m = MecanumMatch(pose, (1, 'blue'), args)
        first, second = np.array([60., 70.]), np.array([90., 70.])
        with patch('control.mecanum_match.time') as clock:
            clock.monotonic.return_value = 0.
            m.step(pose, [first, second])
            stage = m.push.staging.copy()
            for t, error in zip((1., 1.34, 1.65, 2.01, 2.35), (50.5, 60.9, 60., 54.4, 52.8)):
                clock.monotonic.return_value = t
                m.step((stage, yaw - math.radians(error)), [first, second])
                self.assertEqual(m.phase, 'approach')
            clock.monotonic.return_value = 4.
            self.assertEqual(m.step((stage, yaw - math.radians(52.8)), [first, second]), ZERO)
            self.assertEqual(m.phase, 'select')
            clock.monotonic.return_value = 4.3
            m.step(pose, [first, second])
            np.testing.assert_array_equal(m.push.block, second)
            m.defer_target(5., 'test')
            clock.monotonic.return_value = 3600.
            self.assertNotEqual(m.step(pose, [first]), ZERO)
            np.testing.assert_array_equal(m.push.block, first)

    def test_diagonal_tag_retry_decodes_id_and_maps_back_to_field(self):
        dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
        for marker_id in (0, 1):
            image = np.full((180, 180), 220, np.uint8)
            image[80:96, 80:96] = cv2.aruco.generateImageMarker(dictionary, marker_id, 16)
            mat = cv2.getRotationMatrix2D((90, 90), 49, 1)
            image = cv2.warpAffine(image, mat, (180, 180))
            image = cv2.GaussianBlur(image, (0, 0), .2)
            robot = detect_robot(image, MARKER, retry_low_contrast=True, near_px=np.array([90, 90]))
            self.assertEqual(robot['detected'], marker_id == 0)
            if robot['detected']:
                np.testing.assert_allclose(robot['center_px'], mat @ [87.5, 87.5, 1], atol=1.)
                self.assertAlmostEqual(math.degrees(robot['heading_rad']), 139, delta=4)

    def test_long_stroke_stops_for_another_block_in_lane(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4)
        yaw = math.pi / 2
        start = (np.array([60., 96.]), yaw)
        target, old = np.array([60., 67.]), np.array([60., 55.])
        m = MecanumMatch(start, (1, 'blue'), args)
        m.step(start, [target, old])
        m.step((m.push.staging, yaw), [target, old])
        m.step((np.array([60., 73.]), yaw), [target, old])
        m.step((np.array([60., 64.]), yaw), [old])
        self.assertEqual(m.phase, 'retreat')
        self.assertFalse(m.stroke_complete)
        self.assertEqual(m.confirmed_rounds, 0)

    def test_110947_one_stroke_with_hidden_block_then_next_without_false_score(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4,
                               pusher_offset=1, pusher_width=20)
        for direction in (-1, 1):
            yaw = -direction * math.pi / 2
            def pt(x, y):
                return np.array([x, 65.5 - direction * (y - 65.5)])
            start = (pt(16, 95), yaw)
            target, other = pt(13.53, 72.78), pt(42.38, 71.45)
            m = MecanumMatch(start, (1, 'blue'), args, 65.5)
            m.competition_step(start, [target, other], 0)
            m.competition_step((m.push.staging.copy(), yaw), [target, other], .2)
            m.competition_step((pt(15, 79), yaw), [pt(13.03, 71.73), other], .6)
            for now, y in ((1.1, 72.89), (1.6, 68.), (1.9, 65.5)):
                self.assertGreater(min(m.competition_step((pt(14.48, y), yaw), [other], now)), 0)
                self.assertEqual(m.phase, 'push')
            m.competition_step((pt(15, 63.4), yaw), [other], 2.2)
            self.assertEqual(m.phase, 'retreat')
            home = m.retreat_goal.copy(), yaw
            m.competition_step(home, [other], 3.4)
            m.competition_step(home, [other], 4.1)
            m.competition_step(home, [other], 4.5)
            np.testing.assert_array_equal(m.push.block, other)
            self.assertEqual(m.confirmed_rounds, 0)

    def test_small_turn_progress_accumulates_but_jitter_still_stops(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4)
        yaw = math.pi / 2
        match = MecanumMatch((np.array([60., 90.]), yaw), (1, 'blue'), args)
        for i in range(7):
            heading = yaw - math.radians(40-i)
            self.assertIsNotNone(match.align_heading(heading, i*.30))
        with self.assertRaisesRegex(RuntimeError, '没有足够'):
            for i in range(7, 14):
                match.align_heading(heading - math.radians(i%2), i*.30)

    def test_near_line_short_displacement_can_finish_but_cannot_score(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4)
        yaw = math.pi / 2
        start = (np.array([18., 95.]), yaw)
        block = np.array([18., 72.45])
        m = MecanumMatch(start, (1, 'blue'), args, 67.7)
        m.competition_step(start, [block], 0.)
        m.competition_step((m.push.staging, yaw), [block], .2)
        m.competition_step((np.array([18., 78.]), yaw), [np.array([18., 71.37])], .5)
        self.assertFalse(m.contact_confirmed)
        speeds = m.competition_step((np.array([18., 72.56]), yaw), [], .9)
        self.assertEqual(speeds, (7, 7, 7, 7))
        self.assertGreater(min(m.competition_step((np.array([18., 69.6]), yaw), [], 1.3)), 0)
        m.competition_step((np.array([18., 65.6]), yaw), [], 1.9)
        self.assertEqual(m.phase, 'retreat')
        self.assertEqual(m.confirmed_rounds, 0)

    def test_unavailable_approach_is_deferred_but_kept_as_obstacle(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4)
        pose = np.array([60., 97.]), math.pi/2
        target, other = np.array([60., 66.]), np.array([90., 66.])
        m = MecanumMatch(pose, (1, 'blue'), args)
        m.competition_step(pose, [target, other], 0.)
        with patch('control.mecanum_match.next_waypoint', return_value=None):
            for stamp in (.1, 3.7):
                self.assertEqual(m.competition_step(pose, [target, other], stamp), ZERO)
        self.assertEqual(m.phase, 'select')
        with patch('control.mecanum_match.navigation_path', wraps=navigation_path) as planner:
            m.competition_step(pose, [target, other], 4.)
            self.assertIs(planner.call_args.args[2][0], target)
        np.testing.assert_array_equal(m.push.block, other)

    def test_push_prediction_uses_measured_motion_and_fixed_cutoff(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4)
        for direction in (-1, 1):
            yaw = -direction * math.pi / 2
            def point(distance):
                return np.array([60., 60. - direction * distance])
            pose = (point(36), yaw)
            block = point(12)
            m = MecanumMatch(pose, (1, 'blue'), args)
            m.step(pose, [block])
            clock = time.monotonic()
            for i in range(3):
                m.step((point(25-i*.5), yaw), [block], captured_at=clock-.1+i*.05)
            speeds, deadline, estimate = m.predicted_push(clock+.18)
            self.assertTrue(all(0 < v <= 7 for v in speeds))
            np.testing.assert_allclose(estimate, point(22.2), atol=.01)
            self.assertAlmostEqual(m.predicted_push(clock+.24)[1], deadline)
            self.assertIsNone(m.predicted_push(clock+.33))
            self.assertEqual(m.confirmed_rounds, 0)
            m.turn_started = clock
            self.assertIsNone(m.predicted_push(clock+.18))
            m.turn_started = None
            m.push_samples[-1] = (clock, point(27), yaw)
            self.assertIsNone(m.predicted_push(clock+.18))

    def test_rear_wheel_moves_with_marker_while_real_block_stays(self):
        tracker = mecanum_push.RearParts()
        robot = detect_robot(scene(), MARKER)
        corners = np.array(robot['marker_corners_px'])
        center = corners.mean(axis=0) * 120 / 1199
        def region(x, y):
            return dict(x_mm=x*10, y_mm=1200-y*10)
        stationary = region(*(center + [6, 7]))
        for i, shift in enumerate([0., 2., 4., 4.]):
            robot['marker_corners_px'] = corners - [0., shift*1199/120]
            wheel = region(*(center + [-1., 11.-shift]))
            kept = tracker.filter([wheel, stationary], robot, i*.08)
            self.assertEqual(kept, [wheel, stationary] if i < 2 else [stationary])

    def test_105816_forward_coast_is_not_retreat_and_unverified_is_not_scored(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4)
        yaw = math.pi / 2
        start = (np.array([18., 94.]), yaw)
        block = np.array([18.37, 72.44])
        other = np.array([44., 75.])
        m = MecanumMatch(start, (1, 'blue'), args, 67.7)
        m.competition_step(start, [block, other], 0.)
        m.competition_step((m.push.staging, yaw), [block, other], .5)
        blocked = [np.array([18., 81.]), other]
        for t, y in ((1.3, 72.56), (1.44, 69.76)):
            pose = np.array([18., y]), yaw
            self.assertEqual(m.competition_step(pose, blocked, t), ZERO)
            self.assertEqual(m.phase, 'retreat')
        m.competition_step(pose, [other], 1.6)
        backed = (m.retreat_goal, yaw)
        m.competition_step(backed, [other], 2.8)
        self.assertEqual(m.phase, 'verify_round')
        m.competition_step(backed, [other], 6.4)
        self.assertEqual(m.phase, 'select')
        m.competition_step(backed, [block, other], 6.7)
        np.testing.assert_array_equal(m.push.block, other)
        self.assertEqual(m.confirmed_rounds, 0)
        m.competition_step((m.push.staging, yaw), [block, other], 7.)
        m.competition_step((m.push.end, yaw), [block], 8.)
        home = (m.retreat_goal, yaw)
        for t in (9., 9.1, 9.2, 9.3):
            m.competition_step(home, [block, np.array([44., 60.])], t)
        self.assertEqual(m.confirmed_rounds, 1)
        m.competition_step(home, [block], 15.)
        np.testing.assert_array_equal(m.push.block, block)

    def test_blurred_marker_must_still_decode_the_correct_id(self):
        dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
        for marker_id in (0, 1):
            image = np.full((150, 150), 220, np.uint8)
            image[50:90, 50:90] = cv2.aruco.generateImageMarker(dictionary, marker_id, 40)
            image = cv2.GaussianBlur(image, (0, 0), 2)
            result = detect_robot(image, MARKER, retry_low_contrast=True)
            self.assertEqual(result['detected'], marker_id == 0)

    def test_log_105228_reverses_away_from_front_blocks_after_tag_gap(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4,
                               pusher_offset=1, pusher_width=20)
        heading = math.pi / 2
        start = (np.array([19.88, 97.36]), heading)
        target = np.array([21.04, 82.65])
        match = MecanumMatch(start, (1, 'blue'), args, 65.4)
        match.step(start, [target])
        match.step((match.push.staging.copy(), heading), [target])
        self.assertEqual(match.phase, 'push')
        pose = (np.array([18.24, 82.74]), heading)
        # Simulate an unavailable reverse route, then a clear path behind.
        behind = np.array([18., 90.])
        with patch('control.mecanum_match.next_waypoint', return_value=None):
            self.assertEqual(match.step(pose, [behind]), ZERO)
            self.assertEqual(match.phase, 'retreat')
            self.assertTrue(all(v < 0 for v in match.step(pose, [np.array([25., 80.])])))
        self.assertEqual(match.phase, 'retreat')
        self.assertEqual(match.confirmed_rounds, 0)

    def test_existing_vision_starts_new_movement(self):
        image = scene()
        robot = detect_robot(image, MARKER)
        field = detect_midline(image)
        sample = sample_colour(image, 600, 700)
        _, regions = segment(image, [176, *sample[1:]], h_tol=16, min_area=90, field=field)
        pose, line, blocks = match_observation(robot, field, exclude_robot_regions(regions, robot))
        self.assertEqual(len(blocks), 1)
        np.testing.assert_allclose(blocks[0], (60, 70), atol=.2)
        self.assertAlmostEqual(line, 60, delta=.3)
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4,
                               pusher_offset=1, pusher_width=20)
        match = MecanumMatch(pose, (1, 'blue'), args, line)
        self.assertEqual(match.home, 'yellow')
        self.assertTrue(all(speed > 0 for speed in match.step(pose, blocks)))
        self.assertEqual(match.phase, 'approach')

    def test_photo_footprint_excludes_the_right_wheels_and_keeps_the_block_behind(self):
        image = scene()
        robot = detect_robot(image, mecanum_push.competition_marker(MARKER))
        self.assertTrue(robot['geometry_valid'])
        tag_x, tag_y = np.mean(robot['marker_corners_px'], axis=0)
        wheels = [
            {'bbox_px': [int(tag_x + 168), int(tag_y - 53), 20, 20]},
            {'bbox_px': [int(tag_x + 155), int(tag_y + 16), 20, 20]},
        ]
        block = {'bbox_px': [int(tag_x + 72), int(tag_y + 105), 20, 20]}
        self.assertEqual(exclude_robot_regions([*wheels, block], robot, front_contact_px=20), [block])
        self.assertGreater(robot['center_px'][0] - tag_x, 65)

    def test_hidden_home_block_can_be_recovered_for_retry_but_not_scoring(self):
        robot = detect_robot(scene(), mecanum_push.competition_marker(MARKER))
        pose = mecanum_push.tag_pose(robot)
        center = pose[0] * 120 / 1199
        heading = pose[-1]
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4)
        start = (center + [0., 15.], heading)
        original = center + [0., -1.]
        match = MecanumMatch(start, (1, 'blue'), args)
        match.step(start, [original])
        match.retreat_origin = center
        x, y = center + [0., -7.]
        region = {'bbox_px': [int(x*10)-9, int(y*10)-9, 18, 18],
                  'x_mm': x*10, 'y_mm': 1200-y*10}
        self.assertEqual(exclude_robot_regions([region], robot), [])
        for phase in ('retreat', 'verify_round'):
            match.phase = phase
            self.assertEqual(mecanum_push.visible_blocks([region], robot, match), [region])
        match.midline = y + 3
        self.assertEqual(mecanum_push.visible_blocks([region], robot, match), [])

    def test_locked_block_inside_vehicle_mask_can_enter_push(self):
        robot = detect_robot(scene(), mecanum_push.competition_marker(MARKER))
        field = {'valid': True, 'yellow_normal': (0, 1), 'point_px': (600, 600)}
        pose, line, _ = match_observation(robot, field, [])
        target = pose[0] + [1., -12.4]
        wx, wy = pose[0] + [17., -4.]

        def region(x, y):
            return {'bbox_px': [int(10*x)-9, int(10*y)-9, 18, 18],
                    'x_mm': 10*x, 'y_mm': 1200-10*y}

        locked = region(*target)
        wheel = region(wx, wy)
        unrelated = region(*(pose[0] + [7., -8.]))
        detections = [locked, wheel, unrelated]
        self.assertEqual(exclude_robot_regions(detections, robot), [])
        self.assertEqual(mecanum_push.visible_blocks(detections, robot, None), [])
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4,
                               pusher_offset=1, pusher_width=20)
        approaching = (pose[0] + [0., 10.], pose[1])
        match = MecanumMatch(approaching, (1, 'blue'), args, line)
        match.step(approaching, [target])
        limited_view = scene()
        px, py = np.rint(target * 1199 / 120).astype(int)
        limited_view[py - 3:py + 3, px - 6:px + 6] = (12, 20, 220)
        recovered = mecanum_push.visible_blocks([wheel], robot, match, limited_view)
        self.assertEqual(len(recovered), 1)
        np.testing.assert_allclose(mecanum_push.block_position(recovered[0]), target, atol=.2)
        seen = mecanum_push.visible_blocks(detections, robot, match)
        self.assertEqual(seen, [locked])
        _, _, blocks = match_observation(robot, field, seen)
        self.assertNotEqual(match.step(pose, blocks), ZERO)
        self.assertEqual(match.phase, 'push')

        for advance in (5, 8, 11, 14, 17, 20, 23, 26, 29):
            shift = np.array([0., -advance])
            moved = {**robot}
            for key in ('marker_corners_px', 'body_polygon_px'):
                moved[key] = np.asarray(robot[key]) + shift * (1199 / 120)
            position = pose[0] + shift
            block = target - [0., max(0., advance - 6)]
            red = region(*block)
            detections = [red, region(wx, wy - advance)]
            self.assertEqual(exclude_robot_regions(detections, moved), [])
            seen = mecanum_push.visible_blocks(detections, moved, match)
            self.assertEqual(seen, [red])
            camera_pose, _, blocks = match_observation(moved, field, seen)
            np.testing.assert_allclose(camera_pose[0], position)
            match.step(camera_pose, blocks)
            if match.phase == 'retreat':
                break

        self.assertEqual(match.phase, 'retreat')
        self.assertLess(block[1], line - 2)
        retreat_pose = (match.retreat_goal, pose[1])
        match.step(retreat_pose, [block])
        for _ in range(3):
            match.step(retreat_pose, [block])
        self.assertEqual(match.confirmed_rounds, 1)

    def test_close_target_does_not_require_reversing_to_staging_or_verifying_first(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4,
                               pusher_offset=1, pusher_width=20)
        yaw = math.pi / 2
        block = np.array([16.33, 71.05])
        start = (np.array([16., 98.]), yaw)
        match = MecanumMatch(start, (1, 'blue'), args)
        match.step(start, [block])
        with patch('control.mecanum_match.next_waypoint', return_value=None):
            self.assertEqual(match.step(start, [block]), ZERO)
            self.assertEqual(match.phase, 'approach')
            speeds = match.step((np.array([16., 79.]), yaw), [block])
            self.assertGreater(min(speeds), 0)
            self.assertEqual(match.phase, 'push')

    def test_verification_retries_in_place_when_staging_is_blocked(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4)
        yaw = math.pi / 2
        start = (np.array([60., 96.]), yaw)
        block = np.array([60., 65.])
        pose = (np.array([60., 72.]), yaw)
        match = MecanumMatch(start, (1, 'blue'), args)
        match.step(start, [block])
        match.phase = 'verify_round'
        match.verify_started = time.monotonic()
        with patch('control.mecanum_match.navigation_path', return_value=[]):
            self.assertEqual(match.step(pose, [block]), ZERO)
            self.assertEqual(match.retries, 1)
            self.assertGreater(min(match.step(pose, [block])), 0)
            self.assertEqual(match.confirmed_rounds, 0)

    def test_confirmed_contact_near_line_finishes_short_push_under_occlusion(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4)
        for direction in (-1, 1):
            yaw = -direction * math.pi / 2
            def point(distance):
                return np.array([60., 60. + direction * distance])
            start = (point(-35), yaw)
            match = MecanumMatch(start, (1, 'blue'), args)
            match.step(start, [point(-11)])
            match.step((match.push.staging, yaw), [point(-11)])
            match.step((point(-11), yaw), [point(-5)])
            self.assertTrue(match.contact_confirmed)
            self.assertGreater(min(match.step((point(-4.5), yaw), [])), 0)
            self.assertGreater(min(match.step((point(-2), yaw), [])), 0)
            self.assertTrue(all(v < 0 for v in match.step((point(2), yaw), [])))
            self.assertEqual(match.confirmed_rounds, 0)

    def test_confirmed_contact_bridges_brief_occlusion_but_still_requires_verification(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4)
        yaw = math.pi / 2
        start = (np.array([60., 100.]), yaw)
        block = np.array([60., 78.])
        match = MecanumMatch(start, (1, 'blue'), args)
        match.step(start, [block])
        stage = match.push.staging.copy()
        match.step((stage, yaw), [block])
        contact = stage - [0., 8.]
        match.step((contact, yaw), [block - [0., 2.]])
        self.assertTrue(match.contact_confirmed)
        self.assertEqual(match.step((contact - [0., 4.], yaw), []), (7, 7, 7, 7))
        self.assertTrue(all(speed < 0 for speed in match.step((contact - [0., 7.], yaw), [])))
        self.assertEqual(match.phase, 'retreat')
        self.assertEqual(match.confirmed_rounds, 0)

    def test_slides_toward_the_block_and_then_pushes(self):
        args = SimpleNamespace(nose=9, clearance=17, order=WHEELS, signs=(1,) * 4)
        position, heading = np.array([30., 95.]), math.pi / 2
        target = np.array([82., 72.])
        match = MecanumMatch((position, heading), (1, 'blue'), args)
        slide = match.step((position, heading), [target])
        self.assertEqual(slide[0], slide[3])
        self.assertEqual(slide[1], slide[2])
        self.assertNotEqual(slide[0], slide[1])
        staging = match.push.staging
        self.assertEqual(match.step((staging, heading), [target]), (24, 24, 24, 24))
        self.assertEqual(match.phase, 'push')

    def test_uses_normal_route_to_leave_bottom_edge_with_a_block_beside_the_car(self):
        position = np.array([44.3, 110.6])
        nearby = np.array([33., 108.])
        target = np.array([53., 80.])
        heading = math.pi / 2
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4)
        self.assertFalse(path_clear(position, np.array([44.3, 102.]), [nearby], 13))
        match = MecanumMatch((position, heading), (1, 'blue'), args)
        speeds = match.step((position, heading), [nearby, target])
        self.assertGreater(sum(speeds), 0)
        self.assertEqual(match.phase, 'approach')
        np.testing.assert_array_equal(match.push.block, target)

    def test_start_with_a_tilted_heading_still_translates(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4)
        position = np.array([60., 64.])
        heading = math.pi / 2 - .5
        match = MecanumMatch((position, heading), (1, 'blue'), args)
        speeds = match.step((position, heading), [np.array([60., 76.])])
        self.assertNotEqual(speeds, ZERO)
        self.assertEqual(speeds[:2], (speeds[3], speeds[2]))

    def test_heading_drift_allows_approach_but_realigns_during_push(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4)
        position = np.array([60., 97.])
        heading = math.pi / 2
        block = np.array([60., 73.])
        match = MecanumMatch((position, heading), (1, 'blue'), args)
        match.step((position, heading), [block])
        speeds = match.step((position, heading - .25), [block])
        self.assertNotEqual(speeds, ZERO)
        self.assertEqual(speeds[:2], (speeds[3], speeds[2]))
        stage = match.push.staging
        match.step((stage, heading), [block])
        self.assertEqual(match.phase, 'push')
        speeds = match.step((stage, heading + .25), [block])
        self.assertEqual(speeds, (6, -6, 6, -6))
        self.assertEqual(match.competition_step((stage, heading), [block], match.turn_until + .01), ZERO)
        self.assertEqual(match.competition_step((stage, heading), [block], match.turn_check_at + .01),
                         (24, 24, 24, 24))

    def test_wide_pusher_can_push_at_an_angle_from_either_half(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4,
                               pusher_offset=1, pusher_width=20)
        for direction in (-1, 1):
            for tilt in (-18, 13.1):
                heading = -direction * math.pi / 2 + math.radians(tilt)
                pose = (np.array([60., 60. - direction * 36]), heading)
                block = np.array([60., 60. - direction * 5])
                match = MecanumMatch(pose, (1, 'blue'), args)
                match.step(pose, [block])
                stage = match.push.staging.copy()
                for advance in (0, 6):
                    speeds = match.step((stage + [0., direction * advance], heading), [block])
                    self.assertEqual(match.phase, 'push')
                    self.assertIsNone(match.turn_started)
                    self.assertGreater(min(speeds), 0)
                    self.assertEqual(speeds[:2], (speeds[3], speeds[2]))
                    self.assertNotEqual(speeds[0], speeds[1])
                match.step((stage + [0., direction * 6], heading + math.radians(50)), [block])
                self.assertIsNotNone(match.turn_started)

    def test_wall_prevents_oblique_push_outside_plate(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4,
                               pusher_offset=1, pusher_width=20)
        heading = math.pi / 2 - math.radians(18)
        pose = (np.array([15., 98.]), heading)
        block = np.array([8., 65.])
        match = MecanumMatch(pose, (1, 'blue'), args)
        match.step(pose, [block])
        match.step((match.push.staging, heading), [block])
        self.assertEqual(match.phase, 'approach')
        self.assertIsNotNone(match.turn_started)

    def test_close_neighbour_cannot_replace_a_hidden_target(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4)
        pose = (np.array([60., 98.]), math.pi / 2)
        target, neighbour = np.array([60., 65.]), np.array([62.4, 65.])
        match = MecanumMatch(pose, (1, 'blue'), args)
        match.step(pose, [target, neighbour])
        self.assertIsNone(match.target_ahead(pose[0], [neighbour]))
        match.phase = 'verify_round'
        match.verify_started = time.monotonic()
        match.step(pose, [neighbour])
        self.assertEqual(match.retries, 0)
        np.testing.assert_array_equal(match.push.block, target)

    def test_opposite_heading_turns_before_pushing(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4)
        pose = (np.array([60., 98.]), -math.pi / 2)
        target = np.array([60., 75.])
        match = MecanumMatch(pose, (1, 'blue'), args)
        self.assertNotEqual(match.step(pose, [target]), ZERO)
        stage = match.push.staging
        self.assertEqual(match.step((stage, pose[1]), [target]), (-9, 9, -9, 9))
        self.assertEqual(match.phase, 'approach')
        self.assertEqual(match.competition_step((stage, pose[1]), [target], match.turn_until + .01), ZERO)

    def test_alignment_confirms_reversed_pulses_before_flipping_or_stopping(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4)
        heading = math.pi / 2
        block = np.array([60., 75.])
        pose = (np.array([60., 98.]), heading)
        match = MecanumMatch(pose, (1, 'blue'), args)
        match.step(pose, [block])
        stage = match.push.staging
        speeds = match.step((stage, heading - .4), [block])
        self.assertLess(speeds[0], 0)
        self.assertEqual(match.competition_step((stage, heading - .52), [block], match.turn_until + .01), ZERO)
        same = match.competition_step((stage, heading - .52), [block], match.turn_check_at + .01)
        self.assertLess(same[0], 0)
        reverse = match.competition_step((stage, heading - .64), [block], match.turn_check_at + .01)
        self.assertGreater(reverse[0], 0)
        same = match.competition_step((stage, heading - .76), [block], match.turn_check_at + .01)
        self.assertGreater(same[0], 0)
        with self.assertRaisesRegex(RuntimeError, '连续反向'):
            match.competition_step((stage, heading - .88), [block], match.turn_check_at + .01)

    def test_alignment_continues_after_a_single_reverse_observation(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4)
        match = MecanumMatch((np.array([60., 98.]), 0.), (1, 'blue'), args)
        heading = math.pi / 2
        initial = match.align_heading(heading - .40, 0.)
        match.align_heading(heading - .24, match.turn_check_at + .01)
        after_reverse = match.align_heading(heading - .33, match.turn_check_at + .01)
        self.assertEqual(initial, after_reverse)
        self.assertIsNone(match.align_heading(heading - .10, match.turn_check_at + .01))
        self.assertFalse(match.turn_reversed)

    def test_recentered_target_is_aligned_sideways_before_forward_push(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4)
        heading = math.pi / 2
        pose = (np.array([60., 98.]), heading)
        block = np.array([60., 75.])
        match = MecanumMatch(pose, (1, 'blue'), args)
        match.step(pose, [block])
        before = match.push.staging.copy()
        moved = block + [2., 0.]
        speeds = match.step((before, heading), [moved])
        self.assertEqual(sum(speeds), 0)
        self.assertNotEqual(speeds, ZERO)
        self.assertEqual(match.phase, 'approach')
        self.assertEqual(match.step((match.push.staging, heading), [moved]), (24, 24, 24, 24))

    def test_target_hidden_before_contact_is_reacquired_before_selecting_a_neighbour(self):
        args = SimpleNamespace(nose=9, clearance=17, order=WHEELS, signs=(1,) * 4)
        heading = math.pi / 2
        position = np.array([60., 98.])
        target = np.array([60., 75.])
        next_block = np.array([84., 82.])
        match = MecanumMatch((position, heading), (1, 'blue'), args)
        match.step((position, heading), [target, next_block])
        staging = match.push.staging.copy()
        self.assertEqual(match.step((staging, heading), [next_block]), (7, 7, 7, 7))
        advanced = staging - [0, 4]
        self.assertEqual(match.step((advanced, heading), [next_block]), (7, 7, 7, 7))
        advanced = staging - [0, 10]
        self.assertTrue(all(speed < 0 for speed in match.step((advanced, heading), [next_block])))
        self.assertEqual(match.phase, 'retreat')
        retreat_pose = (match.retreat_goal, heading)
        match.step(retreat_pose, [target, next_block])
        self.assertEqual(match.phase, 'verify_round')
        moved_target = target - [0., 4.]
        match.step(retreat_pose, [moved_target, next_block])
        self.assertEqual(match.phase, 'approach')
        self.assertEqual(match.retries, 1)
        np.testing.assert_array_equal(match.push.block, moved_target)
        self.assertEqual(match.confirmed_rounds, 0)

        match.phase = 'verify_round'
        match.retries = 2
        match.verify_started = time.monotonic() - 2
        match.step(retreat_pose, [moved_target, next_block])
        self.assertEqual(match.step(retreat_pose, [moved_target, next_block]), ZERO)
        np.testing.assert_array_equal(match.push.block, moved_target)
        self.assertEqual(match.confirmed_rounds, 0)

    def test_retry_can_reacquire_same_block_on_the_line(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4)
        pose = (np.array([60., 90.]), math.pi / 2)
        target = np.array([60., 64.])
        other = np.array([86., 75.])
        match = MecanumMatch(pose, (1, 'blue'), args)
        match.step(pose, [target, other])
        on_line = np.array([60., 59.])
        match.observed_target = on_line
        match.phase = 'verify_round'
        match.verify_started = time.monotonic()
        match.step(pose, [on_line, other])
        self.assertEqual(match.phase, 'approach')
        np.testing.assert_array_equal(match.push.block, on_line)

    def test_missing_target_stays_locked_and_can_return_after_timeout(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4)
        pose = (np.array([60., 98.]), math.pi / 2)
        target = np.array([60., 75.])
        neighbour = np.array([80., 75.])
        match = MecanumMatch(pose, (1, 'blue'), args)
        match.step(pose, [target, neighbour])
        match.phase = 'verify_round'
        match.verify_started = time.monotonic() - 3
        for _ in range(4):
            self.assertEqual(match.step(pose, [neighbour]), ZERO)
        np.testing.assert_array_equal(match.push.block, target)
        match.step(pose, [target, neighbour])
        self.assertEqual(match.phase, 'approach')
        np.testing.assert_array_equal(match.push.block, target)

    def test_opposite_block_cannot_score_while_target_is_still_home(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4)
        pose = (np.array([60., 90.]), math.pi / 2)
        target = np.array([60., 64.])
        match = MecanumMatch(pose, (1, 'blue'), args)
        match.step(pose, [target])
        match.phase = 'verify_round'
        match.verify_started = time.monotonic()
        match.delivery_limit = -50
        match.retries = 2
        for _ in range(3):
            match.step(pose, [target, np.array([60., 55.])])
        self.assertEqual(match.confirmed_rounds, 0)
        np.testing.assert_array_equal(match.push.block, target)

    def test_new_target_prefers_nearest_to_car_over_nearest_to_midline(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4)
        pose = (np.array([60., 105.]), math.pi / 2)
        nearby = np.array([60., 86.])
        near_line = np.array([82., 67.])
        match = MecanumMatch(pose, (1, 'blue'), args)
        self.assertNotEqual(match.step(pose, [near_line, nearby]), ZERO)
        np.testing.assert_array_equal(match.push.block, nearby)
        self.assertEqual(len(match.push.approach), 1)

    def test_nearest_block_is_skipped_if_the_pusher_cannot_reach_it(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4,
                               pusher_offset=1, pusher_width=20)
        pose = (np.array([22., 92.]), math.pi / 2)
        against_wall = np.array([5., 79.])
        reachable = np.array([54., 80.])
        match = MecanumMatch(pose, (1, 'blue'), args)
        self.assertNotEqual(match.step(pose, [against_wall, reachable]), ZERO)
        np.testing.assert_array_equal(match.push.block, reachable)

    def test_push_reverse_confirm_and_reselect_in_both_directions(self):
        args = SimpleNamespace(nose=6, clearance=12, order=WHEELS, signs=(1,) * 4)
        for direction in (-1, 1):
            yaw = -direction * math.pi / 2
            pose = np.array([35., 62 - direction * 40]), yaw
            target = np.array([35., 62 - direction * 8])
            following = np.array([55., 62 - direction * 9])
            old = np.array([34., 62 + direction * 6])
            delivered = np.array([37., 62 + direction * 12])
            match = MecanumMatch(pose, (1, 'blue'), args, 62)
            match.step(pose, [target, following, old])
            match.step((match.push.staging, yaw), [target, following, old])
            self.assertEqual(match.phase, 'push')
            end_pose = match.push.end, yaw
            match.step(end_pose, [following, old])
            self.assertTrue(all(speed < 0 for speed in match.step(end_pose, [following, old])))
            retreat_pose = match.retreat_goal, yaw
            for _ in range(4):
                match.step(retreat_pose, [following, old])
            self.assertEqual(match.confirmed_rounds, 0)
            for _ in range(3):
                match.step(retreat_pose, [following, old, delivered])
            self.assertEqual(match.confirmed_rounds, 1)
            match.step(retreat_pose, [following, old, delivered])
            np.testing.assert_equal(match.push.block, following)

    def test_reselects_while_departing_from_a_nearby_delivered_block(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4)
        match = MecanumMatch((np.array([60., 96.]), math.pi / 2), (1, 'blue'), args)
        pose = (np.array([60., 62.]), math.pi / 2)
        delivered = np.array([60., 53.])
        next_block = np.array([43., 79.])
        self.assertFalse(path_clear(pose[0], np.array([43., 92.]), [delivered], 13))
        self.assertNotEqual(match.step(pose, [delivered, next_block]), ZERO)
        self.assertEqual(match.phase, 'approach')
        np.testing.assert_equal(match.push.block, next_block)

    def test_routes_around_a_block_instead_of_crossing_it(self):
        start, goal, obstacle = map(np.asarray, [(35., 90.), (85., 90.), (60., 90.)])
        self.assertFalse(path_clear(start, goal, [obstacle], 13))
        path = navigation_path(start, goal, [obstacle], 15)
        self.assertGreater(len(path), 1)
        np.testing.assert_equal(path[-1], goal)
        self.assertTrue(all(path_clear(a, b, [obstacle], 13)
                            for a, b in zip([start, *path], path)))

    def test_blocked_retreat_checks_delivery_without_abandoning_the_match(self):
        args = SimpleNamespace(nose=6, clearance=15, order=WHEELS, signs=(1,) * 4)
        yaw = math.pi / 2
        initial = (np.array([60., 97.]), yaw)
        match = MecanumMatch(initial, (1, 'blue'), args)
        block = np.array([60., 65.])
        match.step(initial, [block])
        match.step((match.push.staging, yaw), [block])
        end_pose = (match.push.end, yaw)
        delivered = np.array([60., 47.])
        obstacle = match.push.staging.copy()
        match.step(end_pose, [delivered, obstacle])
        self.assertEqual(match.step(end_pose, [delivered, obstacle]), ZERO)
        self.assertEqual(match.phase, 'verify_round')
        for _ in range(3):
            if match.phase != 'verify_round':
                break
            match.step(end_pose, [delivered, obstacle])
        self.assertEqual(match.confirmed_rounds, 1)
        self.assertEqual(match.phase, 'select')

    def test_red_blocks_survive_blue_floor_shadows_and_foreshortening(self):
        image = scene()
        dark = cv2.cvtColor(np.uint8([[[164, 160, 95]]]), cv2.COLOR_HSV2BGR)[0, 0]
        bright = cv2.cvtColor(np.uint8([[[5, 210, 205]]]), cv2.COLOR_HSV2BGR)[0, 0]
        image[180:198, 240:250] = dark
        image[485:501, 750:768] = dark
        image[990:1020, 820:853] = bright
        image[180:187, 600:607] = bright  # Speck smaller than a block.
        field = detect_midline(image)
        _, regions = segment(image, (5, 210, 235), min_area=90, field=field,
                             square_side_mm=20, allow_blurred_square=True, include_mask=False,
                             competition_red=True)
        centers = [(r['x_mm'], r['y_mm']) for r in regions]
        self.assertEqual(len(centers), 4)
        for point in [(245, 1011), (759, 707), (836, 195), (600, 500)]:
            self.assertLess(min(math.dist(point, center) for center in centers), 2)

    def test_touching_red_blocks_split_while_isolated_block_stays_single(self):
        image = scene()
        red = (12, 20, 220)
        image[370:390, 100:140] = red
        image[190:210, 550:570] = red
        image[206:226, 566:586] = red
        vertices = np.rint(cv2.boxPoints(((450, 500), (42, 20), 33))).astype(np.int32)
        cv2.fillConvexPoly(image, vertices, red)
        field = detect_midline(image)
        mask, regions = segment(image, (5, 210, 235), min_area=90, field=field,
                                square_side_mm=20, allow_blurred_square=True, competition_red=True)
        self.assertEqual(len(regions), 7)
        first_pair = [r for r in regions if 97 < r['x_mm'] < 145]
        self.assertEqual(len(first_pair), 2)
        self.assertAlmostEqual(first_pair[1]['x_mm'] - first_pair[0]['x_mm'], 20, delta=2)
        self.assertGreater(np.count_nonzero(mask[370:390, 100:140]), 760)

    def test_lateral_mix_and_udp_launch_contract(self):
        self.assertEqual(wheel_command(np.zeros(2), math.pi / 2, np.array([20., 0.]),
                                       WHEELS, (1,) * 4),
                         (-16, 16, 16, -16))
        settings = {'ip': '127.0.0.1', 'camera': 2}
        self.assertEqual(launcher.command(settings, '9')[-4:], ['--camera', '2', '--host', '127.0.0.1'])
        self.assertEqual(launcher.command(settings, '8')[-1], 'http://127.0.0.1')
        replies = {
            'ping': 'OK ESP32 robot UART',
            'arm': 'OK armed; configuration sent',
            'drive -16 16 16 -16': 'OK speed sent',
            'stop': 'OK zero sent; disarmed',
        }
        received = []
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as server:
            server.bind(('127.0.0.1', 0))
            server.settimeout(1)

            def serve():
                try:
                    for _ in replies:
                        data, address = server.recvfrom(128)
                        command = data.decode('ascii')
                        received.append(command)
                        server.sendto(replies.get(command, 'ERR unexpected').encode('ascii'), address)
                except TimeoutError:
                    pass

            thread = Thread(target=serve)
            thread.start()
            with patch('control.mecanum_match.CONTROL_PORT', server.getsockname()[1]):
                link = MecanumLink('127.0.0.1')
            try:
                link.check()
                link.command('arm')
                link.drive((-16, 16, 16, -16))
                link.stop()
            finally:
                link.close()
                thread.join()
        self.assertEqual(received, list(replies))

    def test_near_goal_gain_preserves_the_wheel_speed_limit(self):
        for distance, speed in [(4., 12), (20., 18)]:
            self.assertEqual(wheel_command(np.zeros(2), 0., np.array([distance, 0.]),
                                           WHEELS, (1,) * 4, speed_limit=18),
                             (speed,) * 4)

    def test_drive_uses_the_wheel_limit_reported_in_the_arm_reply(self):
        for suffix, expected in [('', b'drive 20 10 -10 -20'),
                                 ('; wheel limit=27', b'drive 27 14 -14 -27')]:
            with self.subTest(reply=suffix):
                wire = Mock()
                wire.recv.side_effect = [('OK armed; configuration sent' + suffix).encode(), BlockingIOError()]
                with patch('control.mecanum_match.socket.socket', return_value=wire):
                    link = MecanumLink('127.0.0.1')
                link.arm()
                link.drive((27, 14, -14, -27))
                self.assertEqual(wire.send.call_args.args[0], expected)

    def test_delayed_arm_replies_do_not_count_as_speed_or_stop_the_stream(self):
        wire = Mock()
        wire.recv.side_effect = [b'OK armed; configuration sent; wheel limit=27',
                                 b'ERR use arm, arm 0, or arm 1, while stopped',
                                 BlockingIOError(), BlockingIOError()]
        with patch('control.mecanum_match.socket.socket', return_value=wire):
            link = MecanumLink('127.0.0.1')
        link.last_drive_reply = time.monotonic() - .1
        before = link.last_drive_reply
        link.drive(ZERO)
        self.assertEqual(link.last_drive_reply, before)
        link.last_drive_reply -= 1
        with self.assertRaises(TimeoutError):
            link.drive(ZERO)

    def test_retry_isolates_late_packets_from_old_udp_port(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as server:
            server.bind(('127.0.0.1', 0))
            server.settimeout(2)
            peers = []

            def reply():
                for _ in range(2):
                    data, addr = server.recvfrom(128)
                    peers.append(addr)
                    if len(peers) == 2:
                        server.sendto(b'ERR use arm, arm 0, or arm 1, while stopped', peers[0])
                    if data == b'arm':
                        server.sendto(b'OK armed; configuration sent', addr)

            worker = Thread(target=reply)
            worker.start()
            with patch('control.mecanum_match.CONTROL_PORT', server.getsockname()[1]):
                link = MecanumLink('127.0.0.1')
            try:
                link.arm()
                link.arm()
                self.assertNotEqual(peers[0], peers[1])
            finally:
                link.close()
                worker.join()

    def test_turn_and_stop_wake_sender_between_ticks(self):
        stopped, moving = Event(), Event()
        link = Mock()
        link.drive.side_effect = lambda speeds: (stopped if speeds == ZERO else moving).set()
        with patch('control.mecanum_match.DRIVE_INTERVAL', 2):
            drive = MecanumDrive(link)
            try:
                self.assertTrue(stopped.wait(.5))
                stopped.clear()
                drive.update((-6, 6, -6, 6), time.monotonic() + 2)
                self.assertTrue(moving.wait(.5))
                drive.update(ZERO, 0.)
                self.assertTrue(stopped.wait(.5))
            finally:
                drive.close()

    def test_speed_stream_bridges_a_stalled_vision_loop(self):
        moving = Event()
        stopped = Event()
        sent_at = []
        speeds = (6, 6, 6, 6)

        def send(command):
            sent_at.append(time.monotonic())
            if command == speeds:
                moving.set()
            elif moving.is_set():
                stopped.set()

        link = Mock(drive=send)
        drive = MecanumDrive(link)
        try:
            drive.update(speeds, time.monotonic() + .20)
            self.assertTrue(moving.wait(.18))
            self.assertTrue(stopped.wait(.4))
            time.sleep(.30)
        finally:
            drive.close()
        self.assertIsNone(drive.error)
        self.assertGreater(sent_at[-1] - sent_at[0], .35)
        self.assertLess(max(b - a for a, b in zip(sent_at, sent_at[1:])), .25)

    def run_with_interruption(self, lose_connection, replay=False, recover=False, missing=False, predict=False, jump=False):
        image = scene()
        capture = Mock()
        after_click = image.copy()
        after_click[0, 0] = 0
        after_start = image.copy()
        after_start[0, 0] = 1

        clock = time.monotonic()
        if recover:
            steps = iter([.03, .03, .03, .03, 4.25, .03, .03, .03])
        elif lose_connection:
            steps = iter([.03, .03, .03, .03, .03, .25, .26, .03, .03, .03])
        else:
            steps = iter([.03, .03, .03, .24, .24, .03] if replay else [.03] * 5)

        def read():
            nonlocal clock
            clock += next(steps)
            capture.captured_at = clock
            frame = next(frames)
            return frame is not None, frame

        fourth = image.copy() if lose_connection else None
        frames = iter([image, image, after_start, after_start, after_start, np.zeros_like(image)]
                      if replay else [image, after_click, after_start, fourth, after_click])
        if recover:
            frames = iter([image, after_click, after_start, None, None, image, after_click, after_start])
        elif lose_connection:
            frames = iter([image, after_click, after_start, None, image, after_click, after_start,
                           image, after_click, after_start])
        if missing:
            blank = image.copy()
            blank[885:935, 585:635] = 255
            steps = iter([.03, .03, .03, .04, .04, .04, .13, .03])
            frames = iter([image, after_click, after_start, blank, image, blank, blank, after_click])
        if predict:
            def at(y):
                f = image.copy()
                f[875:945, 575:645] = image[800:870, 575:645]
                if y is not None:
                    f[y-35:y+35, 555:625] = image[875:945, 575:645]
                return f
            blank = at(None)
            changed = blank.copy()
            changed[0, 0] = 0
            steps = iter([.03, .03, .03, .05, .05, .05, .06, .12, .04, .04])
            frames = iter([image, after_click, at(840), at(825), at(820), at(815),
                           blank, changed, at(805), at(800)])
        if jump:
            blank = image.copy()
            blank[875:945, 575:645] = image[800:870, 575:645]
            def shifted(value):
                frame = blank.copy()
                frame[975:1045, 575:645] = image[875:945, 575:645]
                frame[0, 0] = value
                return frame
            frames = iter([image, after_click, after_start, blank] + [shifted(i) for i in range(8)])
            steps = iter([.03, .03, .03, .18] + [.07] * 8)
        capture.read.side_effect = read
        link = Mock()
        stream = Mock(error=None)
        replacement = Mock(error=None)
        if lose_connection:
            link.arm.side_effect = [None, TimeoutError('No reply to arm'), None]

            def disconnect(*_):
                stream.error = RuntimeError('ERR arm from this controller and wait for any wheel test to finish')
            stream.update.side_effect = disconnect
        corners = np.float32([(0, 0), (1199, 0), (1199, 1199), (0, 1199)])
        keys = iter([255, 32, 255, 255, 255, ord('x')] if replay else [255, 32, 255, 255, ord('x')])
        if jump:
            keys = iter([255, 32] + [255] * 9 + [ord('x')])
        elif recover or missing:
            keys = iter([255, 32, 255, 255, 255, 255, 255, ord('x')])
        elif predict:
            keys = iter([255, 32] + [255] * 7 + [ord('x')])
        elif lose_connection:
            keys = iter([255, 32] + [255] * 7 + [ord('x')])
        args = SimpleNamespace(camera=0, camera_url='', host='127.0.0.1', dry_run=False, nose=6, clearance=15,
                               order=WHEELS, signs=(1,) * 4, pusher_offset=1, pusher_width=20)
        callback = Mock()

        def key(_):
            event = next(keys)
            if callback.call_count == 1 and event == 255 and not link.arm.called:
                callback.call_args.args[1](cv2.EVENT_LBUTTONDOWN, 350, 408, 0, None)
            return event

        with (
            patch('control.mecanum_match.time', SimpleNamespace(monotonic=lambda: clock)),
            patch.object(mecanum_push, 'calibration', return_value=(capture, corners, 0, image.shape[:2])),
            patch.object(mecanum_push, 'load_config', return_value=MARKER),
            patch.object(mecanum_push, 'MecanumLink', return_value=link),
            patch.object(mecanum_push, 'MecanumDrive', side_effect=[stream, replacement]),
            patch.object(mecanum_push, 'time', SimpleNamespace(monotonic=lambda: clock)),
            patch.object(mecanum_push, 'detect_midline', wraps=mecanum_push.detect_midline) as midline,
            patch.object(mecanum_push, 'segment', wraps=mecanum_push.segment) as segmentation,
            patch.object(cv2, 'setMouseCallback', callback),
            patch.object(cv2, 'namedWindow'),
            patch.object(cv2, 'imshow'),
            patch.object(cv2, 'waitKey', side_effect=key),
            patch.object(cv2, 'getWindowProperty', return_value=1),
            patch.object(cv2, 'putText', wraps=cv2.putText) as draw_text,
        ):
            mecanum_push.run(args)
        self.assertEqual(link.arm.call_count, 3 if lose_connection else 1)
        sent = [call.args[0] for call in stream.update.call_args_list]
        self.assertNotEqual(sent[0], ZERO)
        if lose_connection:
            self.assertEqual(len(sent), 1)
            self.assertEqual([call.args[0] for call in replacement.update.call_args_list],
                             [ZERO, ZERO, ZERO, sent[0]])
            replacement.close.assert_called_once()
            self.assertIn('Reconnecting to car | Paused', [call.args[1] for call in draw_text.call_args_list])
        elif jump:
            self.assertEqual(sent[1:5], [ZERO]*4)
            self.assertNotEqual(sent[-1], ZERO)
        elif predict:
            self.assertTrue(all(min(cmd) > 0 for cmd in sent[1:]), sent)
            self.assertLessEqual(max(sent[5]), 7)
            self.assertGreater(max(sent[-1]), 7)
            self.assertTrue(any('Estimated pose' in call.args[1] for call in draw_text.call_args_list))
        elif missing:
            self.assertEqual(sent, [sent[0]] * 4 + [ZERO, ZERO])
            deadlines = [call.args[1] for call in stream.update.call_args_list]
            self.assertLessEqual(deadlines[1], deadlines[0])
            self.assertLessEqual(deadlines[3], deadlines[2])
        elif recover:
            self.assertEqual(sent[1:-1], [ZERO] * 4)
            self.assertEqual(sent[-1], sent[0])
            midline.assert_called_once()
        elif replay:
            self.assertEqual(sent[1:], [sent[0], ZERO, ZERO])
            self.assertEqual(segmentation.call_count, 2)
            self.assertGreater(stream.update.call_args_list[1].args[1],
                               stream.update.call_args_list[0].args[1])
        else:
            self.assertEqual(sent[1:], [ZERO, ZERO])
        stream.close.assert_called_once()
        link.stop.assert_called_once()
        capture.release.assert_called_once()

    def test_runner_relocks_after_tag_loss_and_ten_cm_shift(self):
        self.run_with_interruption(False, jump=True)

    def test_runner_predicts_across_180ms_and_resumes_real_tracking(self):
        self.run_with_interruption(False, predict=True)

    def test_runner_bridges_tag_dropout_without_renewing_motion(self):
        self.run_with_interruption(False, missing=True)

    def test_runner_stops_on_vision_loss_and_keeps_preview(self):
        self.run_with_interruption(lose_connection=False)

    def test_runner_reconnects_and_resumes_after_three_fresh_frames(self):
        self.run_with_interruption(lose_connection=True)

    def test_runner_reuses_short_replay_then_stops_on_freeze_and_black(self):
        self.run_with_interruption(lose_connection=False, replay=True)

    def test_runner_resumes_same_round_after_camera_gap(self):
        self.run_with_interruption(lose_connection=False, recover=True)


if __name__ == '__main__':
    unittest.main()
