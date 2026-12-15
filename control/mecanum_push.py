"""Run the four-wheel competition controller with the existing vision pipeline."""
import argparse
from datetime import datetime
import logging
import math
from pathlib import Path
import sys
import time

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from control.mecanum_match import (ARM_WHILE_MOVING, DRIVE_NOT_ARMED, FIELD, WHEELS, ZERO,
                                   MecanumDrive, MecanumLink, MecanumMatch)
from control.vision_approach_test import calibration
from control.windows_display import enable_system_dpi_awareness
from strategy.planner import Config
from vision.photo_vision import (OUTPUT, SIZE, annotated, competition_red_mask, detect_midline, field_transform,
                                sample_colour, segment)
from vision.robot_vision import detect_robot, draw_robot, exclude_robot_regions, load_config

FRAME_MAX_AGE = 0.20
TAG_GRACE = 0.12
FROZEN_FRAME_MAX_AGE = 0.45
RECONNECT_INTERVAL = 0.5
PREVIEW_INTERVAL = 0.05
USB_CAMERA_URL = 'http://127.0.0.1:4752/video/640x480'
LEGACY_FOOTPRINT = (150, 170, 0, 0)
LOGGER = logging.getLogger('mecanum_push')
LOGGER.addHandler(logging.NullHandler())


def report(message):
    print(message)
    LOGGER.info(message)


def competition_marker(config):
    keys = ('body_length_mm', 'body_width_mm', 'center_offset_right_mm', 'center_offset_forward_mm')
    if tuple(config[key] for key in keys) == LEGACY_FOOTPRINT:
        # Approximate silhouette relative to the tag in the current car photo.
        return {**config, **dict(zip(keys, (190, 270, 70, 30)))}
    return config


def tag_pose(robot):
    quad = np.asarray(robot['marker_corners_px'])
    front, rear = quad[:2].mean(axis=0), quad[2:].mean(axis=0)
    dx, dy = front - rear
    return quad.mean(axis=0), front, rear, math.atan2(-dy, dx)


def block_position(region):
    return np.array((region['x_mm'] / 10, FIELD - region['y_mm'] / 10))


class PoseRelock:
    """Require stationary measurements after stopping for a position jump."""

    def __init__(self):
        self.anchor = None
        self.count = 0

    def observe(self, pose, stamp):
        position, heading = pose
        if not np.all((position >= 0) & (position <= FIELD)):
            self.anchor = None
            return False
        if (self.anchor is None or stamp - self.last > FRAME_MAX_AGE
                or np.linalg.norm(position - self.anchor) > 1.5
                or math.cos(heading - self.heading) < math.cos(math.radians(8))):
            self.anchor = position.copy()
            self.heading = heading
            self.first = self.last = stamp
            self.count = 1
            return False
        if stamp <= self.last:
            return False
        self.last = stamp
        self.count += 1
        return self.count >= 4 and stamp - self.first >= .15


class RearParts:
    """Reject rear red patches only after they move rigidly with the tag."""

    def __init__(self):
        self.history = []
        self.confirmed = []

    def filter(self, regions, robot, stamp):
        center, _, _, heading = tag_pose(robot)
        position = center * (FIELD / (SIZE - 1))
        c, s = math.cos(heading), math.sin(heading)
        transform = np.array([[s, c], [-c, s]])  # local right, rear
        self.history = [item for item in self.history if stamp - item[0] <= .8]
        self.confirmed = [(t, p) for t, p in self.confirmed if stamp - t <= .35]
        samples, kept = [], []
        for region in regions:
            point = block_position(region)
            local = transform @ (point - position)
            if 6 <= local[1] <= 13 and -6 <= local[0] <= 17:
                samples.append((stamp, point, local))
                previous = [(t, p) for t, p, q in self.history if np.linalg.norm(q - local) < 1.1]
                known = next((q for _, q in self.confirmed if np.linalg.norm(q - local) < 1.1), None)
                if known is not None or (len({t for t, _ in previous}) >= 2 and
                             any(np.linalg.norm(p - point) >= 3.5 for _, p in previous)):
                    if known is None:
                        LOGGER.info('剔除随车移动的后部红色区域，车体坐标 %s cm。', local)
                        known = local
                    self.confirmed.append((stamp, known))
                    continue
            kept.append(region)
        self.history.extend(samples)
        return kept


def partial_red_block(image, expected):
    cx, cy = np.rint(expected * (SIZE - 1) / FIELD).astype(int)
    x, y = max(0, cx - 22), max(0, cy - 22)
    patch = image[y:cy + 23, x:cx + 23]
    if not patch.size:
        return None
    mask = competition_red_mask(patch)
    count, _, stats, centers = cv2.connectedComponentsWithStats(mask)
    candidates = [i for i in range(1, count)
                  if 28 <= stats[i, 4] <= 700 and min(stats[i, 2:4]) >= 4
                  and np.linalg.norm(centers[i] + (x - cx, y - cy)) <= 18]
    if len(candidates) != 1:
        return None
    i = candidates[0]
    px, py = (centers[i] + (x, y)) * FIELD * 10 / (SIZE - 1)
    left, top, width, height, area = map(int, stats[i])
    return {'bbox_px': [x + left, y + top, width, height],
            'x_mm': float(px), 'y_mm': float(FIELD * 10 - py), 'area_px': area}


def visible_blocks(regions, robot, match, red_image=None):
    outside = exclude_robot_regions(regions, robot)
    if not robot.get('geometry_valid') or match is None or match.push is None:
        return outside
    checking = match.phase in ('retreat', 'verify_round')
    if checking and match.retreat_origin is None:
        return outside
    center, _, _, heading = tag_pose(robot)
    position = center * (FIELD / (SIZE - 1))
    expected = match.expected_target(position)
    if checking:
        # Estimate only where to search. A masked detection is never proof of delivery.
        expected = match.observed_target.copy()
        axis, direction = match.axis, match.direction
        expected[axis] = direction * max(expected[axis] * direction,
                                         match.retreat_origin[axis] * direction + match.args.nose)
    forward = np.array((math.cos(heading), -math.sin(heading)))
    right = np.array((math.sin(heading), math.cos(heading)))
    candidates = []
    def distance_to_target(region):
        point = block_position(region)
        if checking and not match.remaining_targets([point]):
            return math.inf
        offset = point - position
        if not match.args.nose - 2 <= offset @ forward <= match.args.nose + 10:
            return math.inf
        if abs(offset @ right - getattr(match.args, 'pusher_offset', 0)) > match.side_reach + 1:
            return math.inf
        return np.linalg.norm(point - expected)

    for region in regions:
        distance = distance_to_target(region)
        if distance <= 3:
            candidates.append((distance, region))
    candidates.sort(key=lambda candidate: candidate[0])
    if candidates and (len(candidates) == 1 or candidates[1][0] - candidates[0][0] >= .6):
        target = candidates[0][1]
        if target not in outside:
            outside.append(target)
    elif not checking and not candidates and red_image is not None:
        target = partial_red_block(red_image, expected)
        if target is not None and distance_to_target(target) <= 3:
            outside.append(target)
    return outside


def match_observation(robot, field, regions):
    """Convert the current vision coordinates to those used by the new car."""
    if not (robot.get('geometry_valid') and robot.get('heading_valid') and field.get('valid')):
        return None
    nx, ny = field['yellow_normal']
    if ny <= abs(nx):
        return None
    scale = FIELD / (SIZE - 1)
    x, y = field['point_px']
    midline = (y - nx / ny * ((SIZE - 1) / 2 - x)) * scale
    center, _, _, heading = tag_pose(robot)
    pose = (center * scale, heading)
    blocks = [block_position(region) for region in regions]
    return pose, midline, blocks


def run(args):
    configured = load_config()
    marker = competition_marker(configured)
    if marker['body_length_mm'] is None or marker['body_width_mm'] is None:
        raise ValueError('请在启动器填写新车的车体尺寸和定位码偏移。')
    config = Config.load(Path(__file__).resolve().parents[1] / 'strategy' / 'config.json')
    name = 'Mecanum push | click block | SPACE start | X stop | Esc exit'
    selected = calibration(args.camera, camera_url=args.camera_url)
    if selected is None:
        return
    capture, corners, turns, frame_size = selected
    projection = field_transform(corners, frame_size, turns=turns)
    link = drive = match = sample = pending = None
    field = {}
    field_at = acquired = changed_at = -math.inf
    previous_frame = None
    last_observation = None
    tag_missing = False
    tag_deadline = -math.inf
    predicting = False
    rear_parts = RearParts()
    speeds = ZERO
    lost_at = None
    pause_reason = None
    last_good_position = None
    relock = PoseRelock()
    next_pause_log = 0.
    recovered = 0
    reconnect_at = -math.inf
    preview = None
    preview_at = -math.inf
    shown_label = None
    notice = None

    def click(event, x, y, flags, user_data):
        nonlocal pending
        if match is None and event == cv2.EVENT_LBUTTONDOWN:
            pending = (min(SIZE - 1, x * SIZE // 700), min(SIZE - 1, y * SIZE // 700))

    def stop_run():
        nonlocal drive, link, match, lost_at, recovered, speeds, last_good_position
        if drive is not None:
            drive.close()
            drive = None
        if link is not None:
            try:
                link.stop()
            except (OSError, RuntimeError):
                report('未收到停车回执。车端会在速度指令超时后停车。')
            finally:
                link.close()
                link = None
        match = lost_at = None
        last_good_position = None
        recovered = 0
        speeds = ZERO

    try:
        cv2.namedWindow(name, cv2.WINDOW_AUTOSIZE)
        cv2.setMouseCallback(name, click)
        print('点击方块中心取色。确认车身与方块识别正确后按空格。X 或 Esc 停车。')
        while True:
            ok, frame = capture.read()
            observed_at = capture.captured_at
            observation = None
            new_frame = False
            refresh_preview = False
            render_frame = False
            reason = ('摄像头没有交付画面', 'Camera not delivering frames')
            if ok and frame is not None:
                if frame.shape[:2] != frame_size:
                    raise ValueError('摄像头分辨率改变，请重新标定。')
                if observed_at > acquired:
                    acquired = observed_at
                    new_frame = previous_frame is None or cv2.norm(frame, previous_frame, cv2.NORM_INF) != 0
                    if new_frame:
                        changed_at = acquired
                        previous_frame = frame
                if frame[::32, ::32].max() <= 12:
                    reason = ('摄像头黑屏', 'Camera image is black')
                    last_observation = None
                    refresh_preview = preview is not None
                    preview = None
                elif new_frame or pending is not None:
                    render_frame = pending is not None or acquired - preview_at >= PREVIEW_INTERVAL
                    image = cv2.warpPerspective(frame, projection, (SIZE, SIZE))
                    if pending is not None:
                        color = sample_colour(image, *pending)
                        pending = None
                        if color[1] < 50 or color[2] < 25:
                            print('取色太暗或没有颜色，请点方块中央。')
                        else:
                            sample = color
                    near_px = None if last_good_position is None else last_good_position * (SIZE - 1) / FIELD
                    robot = detect_robot(image, marker, retry_low_contrast=True, raw=frame,
                                         projection=projection, near_px=near_px)
                    tag_missing = robot.get('reason', '').startswith('NEED ARUCO ')
                    if not field.get('valid') or (match is None and acquired - field_at >= 2):
                        field = detect_midline(image, max_dimension=450)
                        field_at = acquired
                    regions = []
                    if sample is not None:
                        red = sample[0] <= 18 or sample[0] >= 150
                        _, regions = segment(image, sample, min_area=90, field=field,
                                             square_side_mm=2 * config.block_half_mm,
                                             allow_blurred_square=True, include_mask=False,
                                             competition_red=red)
                        regions = visible_blocks(regions, robot, match, image if red else None)
                        if red and robot.get('geometry_valid') and new_frame:
                            regions = rear_parts.filter(regions, robot, acquired)
                        last_observation = match_observation(robot, field, regions)
                        if not robot.get('geometry_valid') or not robot.get('heading_valid'):
                            reason = (f"车码不可用（{robot.get('reason', '未知')}）", 'Robot tag not visible')
                        elif last_observation is None:
                            reason = (f"场地中线不可用（{field.get('reason', '未知')}）", 'Field boundary not visible')
                observation = last_observation
            now = time.monotonic()
            valid_until = min(acquired + FRAME_MAX_AGE, changed_at + FROZEN_FRAME_MAX_AGE)
            if now >= valid_until:
                if observation is not None and now - changed_at >= FROZEN_FRAME_MAX_AGE:
                    reason = ('摄像头反复返回相同画面', 'Camera image frozen')
                observation = None
            if drive is not None and drive.error is not None:
                error = drive.error
                if isinstance(error, OSError) or str(error) == DRIVE_NOT_ARMED:
                    drive.close()
                    drive = None
                    speeds = ZERO
                    reconnect_at = now
                    cause = '车端拒绝速度指令，需重新授权' if str(error) == DRIVE_NOT_ARMED else '小车通信中断'
                    report(f'{cause}（{error}）。正在重连，保留当前回合。')
                else:
                    report(f'小车通信异常（{error}），已停车。')
                    notice = 'Connection interrupted'
                    stop_run()
            if match is not None:
                if observation is None:
                    relock.anchor = None
                else:
                    position, _ = observation[0]
                    if last_good_position is not None and np.linalg.norm(position - last_good_position) > 8:
                        reason = ('定位码位置突然跳变', 'Robot tag position jumped')
                        if (lost_at is not None and new_frame and acquired > lost_at
                                and relock.observe(observation[0], acquired)):
                            report(f'已重新定位，车位从 {last_good_position} 更新为 {position} cm，重新规划。')
                            last_good_position = position.copy()
                            relock = PoseRelock()
                            rear_parts = RearParts()
                            match.replan(now)
                            recovered = 0
                        else:
                            observation = None
                    else:
                        relock.anchor = None
                if link is not None and drive is None:
                    reason = ('小车通信正在重连', 'Reconnecting to car')
                    reconnecting = True
                else:
                    reconnecting = False
                if observation is not None and new_frame:
                    tag_deadline = acquired + TAG_GRACE
                missing_only = (observation is None and tag_missing and lost_at is None
                          and not reconnecting and ok and frame is not None
                          and frame[::32, ::32].max() > 12 and field.get('valid')
                          and field['yellow_normal'][1] > abs(field['yellow_normal'][0])
                          and now < min(changed_at + TAG_GRACE, valid_until))
                prediction = match.predicted_push(now) if missing_only else None
                bridge = missing_only and (prediction is not None or (not predicting and now < tag_deadline))
                if prediction is not None:
                    speeds, tag_deadline, estimated = prediction
                    if not predicting:
                        LOGGER.info('车码短时丢失，低速沿原方向推送，估计位置 %s。', estimated)
                elif predicting:
                    LOGGER.info('结束短时推算，已恢复实测定位 %s。', observation is not None)
                predicting = prediction is not None
                if bridge:
                    valid_until = min(valid_until, tag_deadline, changed_at + TAG_GRACE)
                    match.verify_frames = 0
                elif observation is None or reconnecting:
                    recovered = 0
                    match.verify_frames = 0
                    if lost_at is None:
                        next_pause_log = now + 2
                        match.push_samples.clear()
                        lost_at = now
                        if match.turn_started is not None:
                            match.attempt_started += now - match.turn_started
                        match.turn_started = None
                        if not reconnecting:
                            report(f'暂停（{match.phase}）。{reason[0]}。')
                    elif now >= next_pause_log:
                        report(f'仍在自动恢复（{match.phase}），{reason[0]}，连续有效新帧 {recovered}，重新定位采样 {relock.count if relock.anchor is not None else 0}。')
                        next_pause_log = now + 5
                    pause_reason = reason
                    if reconnecting and observation is not None and now >= reconnect_at:
                        try:
                            link.arm()
                            drive = MecanumDrive(link)
                            pause_reason = ('小车已重连，正在确认画面', 'Car reconnected, checking view')
                        except OSError as error:
                            report(f'重新授权未收到回执（{error}），稍后重试。')
                            reconnect_at = time.monotonic() + RECONNECT_INTERVAL
                        except (RuntimeError, ValueError) as error:
                            if str(error) == ARM_WHILE_MOVING:
                                reconnect_at = time.monotonic() + RECONNECT_INTERVAL
                            else:
                                report(f'小车无法重新就绪（{error}），已停车。')
                                notice = 'Connection interrupted'
                                stop_run()
                elif lost_at is not None and new_frame:
                    recovered += 1
                    if recovered >= 3:
                        match.attempt_started += now - lost_at
                        match.verify_started += now - lost_at
                        lost_at = None
                        report('画面已稳定，继续本轮。')
                if lost_at is not None:
                    speeds = ZERO
                elif match is not None and new_frame and observation is not None:
                    pose, _, blocks = observation
                    last_good_position = pose[0]
                    try:
                        speeds = match.step(pose, blocks, captured_at=acquired)
                    except RuntimeError as error:
                        report(f'已停车。{error}调整车位后按空格重新开始。')
                        notice = 'Check car position'
                        stop_run()
                    if speeds is None:
                        break
                if drive is not None:
                    deadline = valid_until
                    if match.turn_started is not None:
                        deadline = min(deadline, match.turn_until)
                    drive.update(speeds, deadline)
            if render_frame:
                result = annotated(image, regions, field, summary=False)
                if robot['detected']:
                    center, front, rear, _ = tag_pose(robot)
                    robot = {**robot, 'center_px': center, 'front_px': front, 'rear_px': rear}
                draw_robot(result, robot, calibrated=True, show_body=marker is configured)
                if match and match.push:
                    target = match.observed_target
                    x, y = np.rint(target * (SIZE - 1) / FIELD).astype(int)
                    cv2.circle(result, (x, y), 25, (255, 255, 0), 3)
                    cv2.putText(result, 'TARGET', (x + 29, y), cv2.FONT_HERSHEY_SIMPLEX,
                                .7, (255, 255, 0), 2, cv2.LINE_AA)
                preview = cv2.resize(result, (700, 700), interpolation=cv2.INTER_AREA)
                preview_at = acquired
                refresh_preview = True
            if match is not None:
                phase = {'select': 'Choosing next block', 'waiting': 'Waiting for a clear route',
                         'recover_space': 'Making room for next block',
                         'approach': 'Approaching block', 'push': 'Pushing',
                         'retreat': 'Backing away', 'verify_round': 'Checking delivery'}[match.phase]
                if predicting:
                    phase = 'Pushing slowly | Estimated pose'
                elif match.turn_started is not None:
                    phase = 'Aligning pusher'
                elif match.retreat_blocked:
                    phase = 'Rear blocked | Checking route'
                elif match.approach_wait:
                    phase = 'Waiting for approach | Target locked'
                elif match.lock_wait_logged:
                    phase = 'Holding target | Crossing unconfirmed'
                label = (f'{pause_reason[1]} | Paused' if lost_at is not None else
                         f'{phase} | Delivered {match.confirmed_rounds} | X stop')
            elif observation is not None:
                label = f'{notice} | SPACE to restart' if notice else 'Ready | SPACE to start'
            elif notice is not None:
                label = f'{notice} | Waiting for a valid view'
            else:
                label = 'Click a block to sample its colour' if sample is None else 'Check camera and robot tag'
            if refresh_preview or label != shown_label:
                display = np.zeros((700, 700, 3), np.uint8) if preview is None else preview.copy()
                cv2.rectangle(display, (0, 0), (700, 30), (20, 20, 20), -1)
                cv2.putText(display, label, (8, 21), cv2.FONT_HERSHEY_SIMPLEX, .55, (255, 255, 255), 1)
                cv2.imshow(name, display)
                shown_label = label
            key = cv2.waitKey(1) & 255
            if key in (27, ord('x'), ord('X')) or cv2.getWindowProperty(name, cv2.WND_PROP_VISIBLE) < 1:
                break
            if key == 32 and match is None:
                if observation is None or time.monotonic() >= valid_until:
                    print('还未取色，请点击红块中心。' if sample is None else
                          '当前画面未识别到有效的车码和场地，或画面已停滞。')
                    continue
                pose, midline, _ = observation
                try:
                    prepared = MecanumMatch(pose, (1, 'blue'), args, midline)
                except ValueError as error:
                    report(str(error))
                    notice = 'Move car away from centre line'
                    continue
                if not args.dry_run:
                    try:
                        link = MecanumLink(args.host)
                        link.arm()
                    except (OSError, RuntimeError, ValueError) as error:
                        if link is not None:
                            link.close()
                            link = None
                        report(f'小车未就绪（{error}），请检查连接后再按空格。')
                        notice = 'Car not ready'
                        continue
                    drive = MecanumDrive(link)
                match = prepared
                notice = None
                report(f'连续推送开始，出发半场 {match.home}，不限时，按 X 或 Esc 停车。')
    finally:
        stop_run()
        capture.release()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--camera', type=int, default=0)
    parser.add_argument('--camera-url', default=USB_CAMERA_URL, help='DroidCam MJPEG URL; empty uses the numbered camera')
    parser.add_argument('--host', default='192.168.4.1')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--nose', type=float, default=6, metavar='CM')
    parser.add_argument('--clearance', type=float, default=15, metavar='CM')
    parser.add_argument('--pusher-offset', type=float, default=1, metavar='CM')
    parser.add_argument('--pusher-width', type=float, default=20, metavar='CM')
    parser.add_argument('--order', default=','.join(WHEELS))
    parser.add_argument('--signs', default='1,1,1,1')
    args = parser.parse_args()
    args.order = args.order.upper().split(',')
    signs = args.signs.split(',')
    if len(args.order) != 4 or set(args.order) != set(WHEELS):
        parser.error('--order needs each of FL, FR, RL, RR exactly once')
    if len(signs) != 4 or any(sign not in ('1', '-1') for sign in signs):
        parser.error('--signs needs four values, each 1 or -1')
    args.signs = tuple(map(int, signs))
    if (args.camera < 0 or not 1 <= args.nose <= 25 or not 5 <= args.clearance <= 30
            or not -15 <= args.pusher_offset <= 15 or not 2 <= args.pusher_width <= 30):
        parser.error('Camera index or pusher dimensions are out of range')
    OUTPUT.mkdir(parents=True, exist_ok=True)
    log_path = OUTPUT / f"mecanum-{datetime.now():%Y%m%d-%H%M%S-%f}.log"
    handler = logging.FileHandler(log_path, encoding='utf-8')
    handler.setFormatter(logging.Formatter('%(asctime)s %(message)s'))
    LOGGER.setLevel(logging.INFO)
    LOGGER.addHandler(handler)
    try:
        report(f'第 9 项运行日志 {log_path}')
        run(args)
    except (OSError, RuntimeError, ValueError, cv2.error) as error:
        report(f'四麦轮推块停止。{error}')
        return 1
    finally:
        LOGGER.removeHandler(handler)
        handler.close()
        cv2.destroyAllWindows()
    return 0


if __name__ == '__main__':
    enable_system_dpi_awareness()
    raise SystemExit(main())
