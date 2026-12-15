"""Movement and UDP transport ported from the tested esp32-robot competition mode.

The controller consumes centimetres in a rectified top-down image (y down).
Heading is counterclockwise from image right in Cartesian coordinates.
"""
from dataclasses import dataclass
import logging
import math
import socket
from threading import Event, Thread
import time

import numpy as np

from control.multi_push_control import route
from strategy.planner import Block

FIELD = 120
MID = FIELD / 2
DRIVE_TIMEOUT = 0.15
DRIVE_INTERVAL = 0.030
CONTROL_PORT = 4210
WHEELS = ("FL", "FR", "RL", "RR")
ZERO = (0, 0, 0, 0)
POSITION_GAIN = 3.0
APPROACH_SPEED = 27
PUSH_SPEED = 24
STROKE_DEPTH = 8.0  # desired pusher reach into the opposite half, cm
RETREAT_SPEED = 21
LEGACY_WHEEL_LIMIT = 20
ARM_READY = 'OK armed; configuration sent'
DRIVE_NOT_ARMED = 'ERR arm from this controller and wait for any wheel test to finish'
ARM_WHILE_MOVING = 'ERR use arm, arm 0, or arm 1, while stopped'
PUSH_HEADING_TOLERANCE = math.radians(7)
MAX_OBLIQUE_ANGLE = math.radians(20)
PUSH_LATERAL_TOLERANCE = 1.2
TURN_SETTLE_S = .15
LOGGER = logging.getLogger('mecanum_push')


class MecanumLink:
    def __init__(self, address):
        self.endpoint = (address, CONTROL_PORT)
        self.arm_attempted = False
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.settimeout(DRIVE_TIMEOUT)
        self.socket.connect(self.endpoint)
        self.last_drive_reply = None
        self.wheel_limit = LEGACY_WHEEL_LIMIT

    def command(self, message, timeout=DRIVE_TIMEOUT):
        deadline = time.monotonic() + timeout
        self.socket.settimeout(timeout)
        self.socket.send(message.encode("ascii"))
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"No reply to {message}")
            self.socket.settimeout(remaining)
            reply = self.socket.recv(128).decode("ascii")
            if message == "stop" and not reply.startswith("OK zero sent"):
                continue
            if message == "arm" and reply in ("OK speed sent", DRIVE_NOT_ARMED):
                continue
            if not reply.startswith("OK "):
                raise RuntimeError(reply)
            return reply

    def check(self):
        if self.command("ping", timeout=0.6) != "OK ESP32 robot UART":
            raise ValueError("小车固件与四麦轮模式不匹配")

    def arm(self):
        # The firmware binds ownership to the UDP source port. Keep the old
        # port occupied until the new socket has its own port, isolating retries.
        if self.arm_attempted:
            fresh = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                fresh.connect(self.endpoint)
            except OSError:
                fresh.close()
                raise
            self.socket.close()
            self.socket = fresh
        self.arm_attempted = True
        # Motor configuration alone takes 300 ms on the ESP32.
        reply = self.command("arm", timeout=1.0)
        if reply == ARM_READY:
            self.wheel_limit = LEGACY_WHEEL_LIMIT
        elif reply == f'{ARM_READY}; wheel limit={APPROACH_SPEED}':
            self.wheel_limit = APPROACH_SPEED
        else:
            raise ValueError('小车未确认驱动已就绪。')
        self.last_drive_reply = None

    def drive(self, speeds):
        now = time.monotonic()
        if self.last_drive_reply is None:
            self.last_drive_reply = now
        self.socket.setblocking(False)
        while True:
            try:
                reply = self.socket.recv(128).decode("ascii")
            except BlockingIOError:
                break
            if reply in (ARM_READY, f'{ARM_READY}; wheel limit={APPROACH_SPEED}', ARM_WHILE_MOVING):
                LOGGER.info('忽略迟到的授权回执（%s）。', reply)
                continue
            if reply != "OK speed sent":
                raise RuntimeError(reply)
            self.last_drive_reply = now
        if now - self.last_drive_reply > 0.5:
            raise TimeoutError("No recent speed acknowledgment from the ESP32")
        peak = max(map(abs, speeds))
        if peak > self.wheel_limit:
            speeds = tuple(round(speed * self.wheel_limit / peak) for speed in speeds)
        self.socket.send(("drive " + " ".join(map(str, speeds))).encode("ascii"))

    def stop(self):
        self.command("stop", timeout=0.6)

    def close(self):
        self.socket.close()


class MecanumDrive:
    """Keep the firmware lease alive even while the vision loop is blocked."""

    def __init__(self, link):
        self._link = link
        self._command = ZERO, -math.inf
        self._closed = Event()
        self._changed = Event()
        self.error = None
        self._thread = Thread(target=self._send, daemon=True)
        self._thread.start()

    def update(self, speeds, valid_until):
        previous = self._command[0]
        self._command = speeds, valid_until
        # Do not spend up to 30 ms of an 80 ms turn waiting for the next tick.
        if speeds != previous and (speeds == ZERO or previous == ZERO):
            self._changed.set()

    def _send(self):
        try:
            while not self._closed.is_set():
                self._changed.clear()
                speeds, valid_until = self._command
                remaining = valid_until - time.monotonic()
                if remaining <= 0:
                    speeds = ZERO
                self._link.drive(speeds)
                delay = DRIVE_INTERVAL if speeds == ZERO else min(DRIVE_INTERVAL, remaining)
                self._changed.wait(delay)
        except (OSError, RuntimeError, ValueError) as error:
            self.error = error

    def close(self):
        self._closed.set()
        self._changed.set()
        # Join before sending stop so no velocity packet can follow it.
        self._thread.join()


def wheel_command(position, heading, goal, order, signs, speed_limit=16):
    dx, dy = goal - position
    dy = -dy  # Image y increases downwards; the heading angle is Cartesian.
    forward = POSITION_GAIN * (math.cos(heading) * dx + math.sin(heading) * dy)
    left = POSITION_GAIN * (-math.sin(heading) * dx + math.cos(heading) * dy)
    # Positive lateral velocity follows the wheel roller orientation measured on this car.
    speeds = (forward + left, forward - left, forward - left, forward + left)
    scale = max(1.0, max(map(abs, speeds)) / speed_limit)
    return map_wheels(tuple(speed / scale for speed in speeds), order, signs)


def map_wheels(speeds, order, signs):
    return tuple(int(round(sign * speeds[WHEELS.index(wheel)]))
                 for wheel, sign in zip(order, signs))


def angle_error(target, heading):
    return math.atan2(math.sin(target - heading), math.cos(target - heading))


@dataclass
class Push:
    block: np.ndarray
    staging: np.ndarray
    end: np.ndarray
    approach: list[np.ndarray]


def path_clear(start, end, obstacles, clearance, *, allow_exit=False):
    segment = end - start
    squared = float(segment @ segment)
    for block in obstacles:
        offset = block - start
        if allow_exit and offset @ segment <= 0 and np.linalg.norm(end - block) >= clearance:
            # A delivered block just beyond the pusher can begin inside the
            # circular margin. Moving away only increases its clearance.
            continue
        nearest = start if squared == 0 else start + np.clip((offset @ segment) / squared, 0, 1) * segment
        if np.linalg.norm(block - nearest) < clearance:
            return False
    return True


def navigation_path(start, goal, obstacles, clearance):
    if path_clear(start, goal, obstacles, clearance - 2, allow_exit=True):
        return [goal]
    entry = np.clip(start, clearance, FIELD - clearance)
    if not path_clear(start, entry, obstacles, clearance - 2, allow_exit=True):
        return []
    blocks_mm = [Block(str(i), *(point * 10)) for i, point in enumerate(obstacles)]
    path = route(entry * 10, goal * 10, blocks_mm, (clearance - 2) * 10,
                 FIELD * 10, edge_margin=20, block_margin=0)
    waypoints = [np.asarray(point) / 10 for point in path]
    if waypoints and not np.array_equal(entry, start):
        waypoints.insert(0, entry)
    return waypoints


def next_waypoint(position, goal, waypoints, obstacles, clearance):
    if len(waypoints) > 1 and np.linalg.norm(waypoints[0] - position) < 2:
        waypoints.pop(0)
    if not waypoints or not path_clear(position, waypoints[0], obstacles, clearance - 2, allow_exit=True):
        waypoints[:] = navigation_path(position, goal, obstacles, clearance)
    return waypoints[0] if waypoints else None


def pick_block(blocks, position, axis, direction, nose, clearance, *, midline=MID,
               lateral_offset=0, side_reach=2, locked=None, deferred=()):
    candidates = []
    lateral = 1 - axis
    for block in blocks if locked is None else (locked,):
        if any(np.linalg.norm(block - old) < 2 for old, _ in deferred):
            continue
        if (block[axis] - midline) * direction >= (-1.0 if locked is None else 2.0):
            continue
        staging = block.copy()
        staging[axis] -= direction * (nose + 7)
        aligned = block[lateral] - lateral_offset
        staging[lateral] = np.clip(aligned, clearance, FIELD - clearance)
        if abs(staging[lateral] - aligned) > side_reach:
            continue
        end = block.copy()
        end[axis] = midline + direction * (10 - nose)
        end[lateral] = staging[lateral]
        if not (np.all(staging >= clearance) and np.all(staging <= FIELD - clearance)
                and np.all(end >= clearance) and np.all(end <= FIELD - clearance)):
            continue
        distance = np.linalg.norm(block - position)
        candidates.append((distance, block, staging, end))
    for _, block, staging, end in sorted(candidates, key=lambda item: item[0]):
        others = [item for item in blocks if item is not block]
        approach = navigation_path(position, staging, others, clearance)
        if approach:
            return Push(block, staging, end, approach)
    return None


def delivery_visible(blocks, position, push, axis, direction, nose, *, midline=MID,
                     previous=(), furthest=math.inf):
    lateral = 1 - axis
    return any((block[axis] - midline) * direction >= 2 and
               block[axis] * direction <= furthest and
               (block[axis] - position[axis]) * direction >= nose - 0.3 and
               abs(block[lateral] - push.block[lateral]) <= 5 and
               not any(np.linalg.norm(block - old) < 2 for old in previous) for block in blocks)


class TargetBlocked(RuntimeError):
    """This attempt failed, but localisation and drive are still usable."""


class MecanumMatch:
    def __init__(self, pose, layout, args, midline=MID):
        position, _ = pose
        self.axis, lower = layout
        self.midline = midline
        if abs(position[self.axis] - midline) < 1:
            raise ValueError("车码压在中线上，请移到己方一侧再启动。")
        self.direction = 1 if position[self.axis] < midline else -1
        self.push_heading = 0 if self.direction > 0 else math.pi
        if self.axis == 1:
            self.push_heading = -self.direction * math.pi / 2
        self.home = lower if self.direction == 1 else ("blue" if lower == "yellow" else "yellow")
        self.args = args
        right_on_field = self.direction if self.axis == 0 else -self.direction
        self.lateral_offset = getattr(args, "pusher_offset", 0) * right_on_field
        self.side_reach = max(0, getattr(args, "pusher_width", 6) / 2 - 1)
        self.push = None
        self.phase = "select"
        self.lock_wait_logged = False
        self.approach_wait = None
        self.attempt_started = 0.0
        self.retreat_goal = None
        self.retreat_blocked = False
        self.retreat_origin = None
        self.retreat_path = []
        self.verify_started = 0.0
        self.verify_frames = 0
        self.confirmed_rounds = 0
        self.round_baseline = []
        self.delivery_limit = -math.inf
        self.select_after = -math.inf
        self.observed_target = None
        self.observed_position = None
        self.target_seen_at = -math.inf
        self.push_start_target = None
        self.push_start_position = None
        self.contact_confirmed = False
        self.stroke_complete = False
        self.retries = 0
        self.turn_started = None
        self.turn_direction = 0
        self.turn_reference = 0.0
        self.turn_progress_at = 0.0
        self.turn_best_error = math.inf
        self.turn_setback = False
        self.turn_until = -math.inf
        self.turn_check_at = None
        self.turn_command = ZERO
        self.turn_polarity = 1
        self.turn_verified = False
        self.turn_reversed = False
        self.reverse_observations = 0
        self.push_samples = []
        self.straight_push = False
        self.deferred = []
        self.recovery_goal = None
        self.recovery_until = -math.inf
        self.wait_started = None

    def align_heading(self, heading, now):
        error = angle_error(self.push_heading, heading)
        if self.turn_started is not None and self.turn_check_at is not None:
            if now < self.turn_until:
                return self.turn_command
            if now < self.turn_check_at:
                return ZERO
            self.turn_check_at = None
            change = angle_error(heading, self.turn_reference)
            progress = self.turn_direction * change
            LOGGER.info('对准转向观测。指令方向 %+d，实际角度变化 %+.1f°，剩余误差 %+.1f°。',
                        self.turn_direction, math.degrees(change), math.degrees(error))
            if abs(change) > math.radians(35):
                raise RuntimeError("对准时车码角度突然跳变，已停止转动。")
            if progress <= -math.radians(3):
                if not self.turn_setback:
                    # Allow one recovery from initial drift. Further oscillation
                    # cannot keep extending the no-progress timer.
                    self.turn_best_error = abs(error)
                    self.turn_setback = True
                self.reverse_observations += 1
                if self.reverse_observations >= 2:
                    if self.turn_verified or self.turn_reversed:
                        raise RuntimeError("对准时实车连续反向转动，已停止转动。")
                    self.turn_polarity *= -1
                    self.turn_reversed = True
                    self.reverse_observations = 0
                    self.turn_progress_at = now
                    LOGGER.info('连续两次测得反向，本轮反转转向指令方向一次。')
            else:
                self.reverse_observations = 0
                # Several small pulses can together give real progress.
                # Compare with the best settled error so jitter cannot renew it.
                if self.turn_best_error - abs(error) >= math.radians(2):
                    self.turn_verified = True
                    self.turn_best_error = abs(error)
                    self.turn_progress_at = now
        # A wide plate can still cover the target while translating along
        # the field axis. Reserve room for tracking error on either side.
        offset, reach = self.plate_projection(heading)
        covered = abs(offset - self.lateral_offset) + PUSH_LATERAL_TOLERANCE <= reach
        reachable = True
        if self.observed_target is not None:
            center = self.observed_target[1 - self.axis] - offset
            limit = self.args.clearance
            reachable = abs(center - np.clip(center, limit, FIELD - limit)) <= reach
        if not reachable and abs(error) < math.radians(1):
            raise TargetBlocked('目标超出推板可达范围')
        if reachable and (abs(error) <= PUSH_HEADING_TOLERANCE or (abs(error) <= MAX_OBLIQUE_ANGLE and covered)):
            if self.turn_started is not None:
                self.attempt_started += now - self.turn_started
                self.turn_started = None
            return None
        if self.turn_started is None:
            self.turn_started = self.turn_progress_at = now
            self.turn_best_error = abs(error)
            self.turn_setback = False
            self.turn_check_at = None
            self.reverse_observations = 0
        if now - self.turn_progress_at >= 1.2 or now - self.turn_started >= 10:
            raise TargetBlocked("推板对准时没有足够的转向进展")
        direction = 1 if error > 0 else -1
        if direction != self.turn_direction:
            self.reverse_observations = 0
        self.turn_direction = direction
        self.turn_reference = heading
        self.turn_until = now + (.08 if abs(error) < math.radians(18) else .14)
        self.turn_check_at = self.turn_until + TURN_SETTLE_S
        turn = self.turn_direction * self.turn_polarity * min(9, max(6, abs(error) * 14))
        self.turn_command = map_wheels((-turn, turn, -turn, turn), self.args.order, self.args.signs)
        return self.turn_command

    def step(self, pose, blocks, captured_at=None):
        position, _ = pose
        now = time.monotonic()
        if np.any(position < 0) or np.any(position > FIELD):
            raise RuntimeError("定位码已越出标定场地。")
        self.straight_push = False
        try:
            result = self.competition_step(pose, blocks, now)
        except TargetBlocked as error:
            self.turn_check_at = None
            self.turn_command = ZERO
            self.reverse_observations = 0
            result = self.defer_target(now, str(error))
            self.select_after = now + TURN_SETTLE_S
        stamp = now if captured_at is None else captured_at
        if not self.straight_push:
            self.push_samples.clear()
        else:
            self.push_samples = [s for s in self.push_samples if 0 < stamp - s[0] <= .22]
            self.push_samples.append((stamp, position.copy(), pose[1]))
        return result

    def predicted_push(self, now):
        """Only continue an observed forward translation. Never update match state."""
        if self.phase != 'push' or self.turn_started is not None or len(self.push_samples) < 3:
            return None
        start, first, angle = self.push_samples[0]
        stamp, last, heading = self.push_samples[-1]
        dt = stamp - start
        if dt < .055 or abs(angle_error(angle, heading)) > math.radians(6):
            return None
        axis, direction = self.axis, self.direction
        velocity = (last - first) / dt
        forward = velocity[axis] * direction
        if not 3 <= forward <= 35 or abs(velocity[1-axis]) > .4 * forward:
            return None
        if any((b[1][axis] - a[1][axis]) * direction < -.3
               for a, b in zip(self.push_samples, self.push_samples[1:])):
            return None
        # Cap extrapolation by measured motion, time and remaining push distance.
        remaining = (self.midline - last[axis]) * direction + 4 - self.args.nose
        until = min(stamp + .32, stamp + min(4., remaining) / max(7., forward),
                    self.target_seen_at + .35, self.attempt_started + 10)
        if now >= until:
            return None
        predicted = last + velocity * (now - stamp)
        end = last + velocity * (until - stamp)
        if (np.any(end < self.args.clearance) or np.any(end > FIELD - self.args.clearance)
                or abs(end[1-axis] - self.push.end[1-axis]) > 3):
            return None
        goal = predicted.copy()
        goal[axis] += direction * 4
        speeds = wheel_command(predicted, heading, goal, self.args.order, self.args.signs, 7)
        return speeds, until, predicted

    def target_ahead(self, position, blocks):
        axis, direction = self.axis, self.direction
        lateral = 1 - axis
        nearby = [block for block in blocks if abs(block[lateral] - self.push.block[lateral]) <= 3
                  and not any(np.linalg.norm(block - old) < 1.5 for old in self.round_baseline)
                  and -2 <= (block[axis] - self.push.block[axis]) * direction <= 10
                  and (block[axis] - position[axis]) * direction >= self.args.nose - 1]
        return min(nearby, key=lambda block: np.linalg.norm(block - self.push.block), default=None)

    def plate_projection(self, heading):
        error = angle_error(self.push_heading, heading)
        right = self.direction if self.axis == 0 else -self.direction
        offset = self.lateral_offset * math.cos(error) + right * self.args.nose * math.sin(error)
        return offset, self.side_reach * math.cos(error)

    def align_push(self, target, heading):
        lateral = 1 - self.axis
        offset, reach = self.plate_projection(heading)
        center = target[lateral] - offset
        self.push.end[lateral] = np.clip(center, self.args.clearance, FIELD - self.args.clearance)
        tolerance = min(3., max(PUSH_LATERAL_TOLERANCE, reach - 1.))
        return min(tolerance, max(0., reach - abs(center - self.push.end[lateral])))

    def expected_target(self, position):
        if self.phase != "push":
            return self.push.block
        expected = self.observed_target.copy()
        axis, direction = self.axis, self.direction
        expected[axis] = direction * max(expected[axis] * direction,
                                         position[axis] * direction + self.args.nose)
        return expected

    def observe_push_target(self, position, blocks, now):
        axis, direction = self.axis, self.direction
        lateral = 1 - axis
        travel = max(0., (position[axis] - self.observed_position[axis]) * direction)
        nearby = [block for block in blocks
                  if abs(block[lateral] - self.push.block[lateral]) <= 4
                  and self.args.nose - 2 <= (block[axis] - position[axis]) * direction <= self.args.nose + 9
                  and -1.5 <= (block[axis] - self.observed_target[axis]) * direction <= travel + 3
                  and not any(np.linalg.norm(block - old) < 2 for old in self.round_baseline)]
        if nearby:
            expected = self.expected_target(position)
            self.observed_target = min(nearby, key=lambda block: np.linalg.norm(block - expected))
            self.observed_position = position
            self.target_seen_at = now
            displacement = (self.observed_target[axis] - self.push_start_target[axis]) * direction
            advance = (position[axis] - self.push_start_position[axis]) * direction
            ahead = (self.observed_target[axis] - position[axis]) * direction
            if displacement >= 1.5 and advance >= 2 and ahead <= self.args.nose + 3:
                self.contact_confirmed = True
            return True
        return False

    def remaining_targets(self, blocks):
        axis, direction = self.axis, self.direction
        last = self.observed_target
        return sorted(
            (block for block in blocks
             if abs(block[1 - axis] - last[1 - axis]) <= 2.5
             and not any(np.linalg.norm(block - old) < 1.5 for old in self.round_baseline)
             and -2.5 <= (block[axis] - last[axis]) * direction <= 8
             and (block[axis] - self.midline) * direction < 2),
            key=lambda block: np.linalg.norm(block - last),
        )

    def ready_to_push(self, position, heading, target, blocks):
        if target is None or abs(angle_error(self.push_heading, heading)) > MAX_OBLIQUE_ANGLE:
            return False
        axis, direction = self.axis, self.direction
        lateral = 1 - axis
        gap = (target[axis] - position[axis]) * direction
        offset, reach = self.plate_projection(heading)
        lateral_error = abs(target[lateral] - position[lateral] - offset)
        clearance = self.args.clearance
        return (self.args.nose - 1 <= gap <= self.args.nose + 7
                and lateral_error <= min(3., reach)
                and np.all(position >= clearance) and np.all(position <= FIELD - clearance)
                and not any(0 < (b[axis] - position[axis]) * direction < gap - 1
                            and abs(b[lateral] - target[lateral]) < 3 for b in blocks))

    def retry_push(self, position, heading, nearby, blocks, now):
        last = self.observed_target
        if self.retries >= 2 or not nearby or (len(nearby) > 1 and
                          np.linalg.norm(nearby[1] - last) - np.linalg.norm(nearby[0] - last) < .6):
            return False
        retry = pick_block(blocks, position, self.axis, self.direction, self.args.nose,
                           self.args.clearance, midline=self.midline,
                           lateral_offset=self.lateral_offset, side_reach=self.side_reach,
                           locked=nearby[0])
        if retry is None:
            if not self.ready_to_push(position, heading, nearby[0], blocks):
                return False
            # Keep the original retreat point when the route back to staging
            # is blocked but the same block is already against the plate.
            retry = Push(nearby[0], self.push.staging, self.push.end, [self.push.staging])
        self.push = retry
        self.observed_target = retry.block
        self.target_seen_at = now
        self.attempt_started = now
        self.delivery_limit = -math.inf
        self.phase = "approach"
        self.retries += 1
        self.lock_wait_logged = False
        LOGGER.info('尚未确认过线，重新对准同一块 %s（第 %d 次重试）。', retry.block, self.retries)
        return True

    def replan(self, now):
        """Forget the previous motion, retaining the home half and verified score."""
        self.push = None
        self.phase = 'select'
        self.approach_wait = self.wait_started = self.turn_started = self.turn_check_at = None
        self.lock_wait_logged = self.retreat_blocked = self.straight_push = False
        self.contact_confirmed = self.stroke_complete = False
        self.push_samples.clear()
        self.verify_frames = 0
        self.select_after = now
        self.recovery_goal = None
        self.recovery_until = now + 2

    def defer_target(self, now, reason):
        # Retain these points as obstacles. Only exclude them from selection.
        for point in (self.push.block, self.observed_target):
            self.deferred.append((point.copy(), now + 8))
        message = f'{reason}，暂缓目标 {self.observed_target} 8 秒，不计分，寻找下一块。'
        LOGGER.info(message)
        print(message)
        self.replan(now)
        self.select_after = now + .15
        return ZERO

    def wait_for_approach(self, reason, position, now):
        if self.wait_started is None:
            self.wait_started = now
        if now - self.wait_started >= 3.5:
            return self.defer_target(now, reason)
        if self.approach_wait != reason:
            LOGGER.info('尚未推送，%s。车位 %s，目标 %s，继续寻找接近路线。', reason, position, self.observed_target)
        self.approach_wait = reason
        return ZERO

    def competition_step(self, pose, blocks, now):
        position, heading = pose
        axis, direction = self.axis, self.direction
        clearance = self.args.clearance
        zero = (0, 0, 0, 0)

        if self.push is None:
            if now < self.select_after:
                return zero
            self.deferred = [(point, until) for point, until in self.deferred if now < until]
            self.push = pick_block(blocks, position, axis, direction, self.args.nose, clearance,
                                   midline=self.midline,
                                   lateral_offset=self.lateral_offset, side_reach=self.side_reach,
                                   deferred=self.deferred)
            if self.push is None:
                self.phase = "waiting"
                # If a nearby row prevents every lateral route, make room
                # on our half before replanning. Never advance into a block.
                if (now < self.recovery_until
                        and any((b[axis] - self.midline) * direction < -1 for b in blocks)):
                    if self.recovery_goal is None:
                        self.recovery_goal = position.copy()
                        self.recovery_goal[axis] -= direction * 6
                    goal = self.recovery_goal
                    rear = [b for b in blocks if (b[axis] - position[axis]) * direction < 0]
                    if ((position[axis] - goal[axis]) * direction > 1
                            and np.all(goal >= clearance) and np.all(goal <= FIELD - clearance)
                            and path_clear(position, goal, rear, clearance - 2)):
                        straight = position.copy()
                        straight[axis] = goal[axis]
                        if path_clear(position, straight, rear, clearance - 2):
                            self.phase = 'recover_space'
                            return wheel_command(position, heading, straight, self.args.order, self.args.signs, 7)
                self.select_after = now + .25
                return zero
            self.phase = "approach"
            self.wait_started = None
            self.retreat_origin = None
            self.lock_wait_logged = False
            LOGGER.info('锁定目标 %s cm。', self.push.block)
            self.retries = 0
            self.delivery_limit = -math.inf
            self.attempt_started = now
            self.observed_target = self.push.block
            self.target_seen_at = now
            # A neighbouring block must not become the target during occlusion.
            self.round_baseline = [block.copy() for block in blocks if block is not self.push.block]

        if self.phase == "verify_round":
            self.turn_started = None
            remaining = self.remaining_targets(blocks)
            seen = not remaining and delivery_visible(blocks, position, self.push, axis, direction,
                                    self.args.nose, midline=self.midline, previous=self.round_baseline,
                                    furthest=self.delivery_limit)
            self.verify_frames = self.verify_frames + 1 if seen else 0
            if self.verify_frames >= 3:
                self.confirmed_rounds += 1
                LOGGER.info('目标 %s 连续三帧确认过线，累计 %d 块。', self.push.block, self.confirmed_rounds)
                self.push = None
                self.phase = "select"
            elif remaining and self.retry_push(position, heading, remaining, blocks, now):
                return zero
            elif self.stroke_complete and not seen and not remaining and now - self.verify_started >= .55:
                return self.defer_target(now, '推板已到位，未看到原块留在己方，过线未核实')
            elif now - self.verify_started >= 3.5 and (not seen or now - self.verify_started >= 4):
                return self.defer_target(now, '退车后仍未确认过线')
            elif not seen and now - self.verify_started >= 1.2 and not self.lock_wait_logged:
                self.lock_wait_logged = True
                message = f'目标 {self.observed_target} 未确认过线，已重试 {self.retries} 次，正在重新寻找。'
                LOGGER.info(message)
                print(message)
            return zero

        if self.phase == "approach":
            if self.turn_started is not None:
                turn = self.align_heading(heading, now)
                if turn is not None:
                    return turn
            observed = self.target_ahead(position, blocks)
            if observed is not None:
                self.observed_target = observed
                self.target_seen_at = now
            others = [block for block in blocks if np.linalg.norm(block - self.push.block) > 4]
            # If already inside the staging gap, don't back away just to
            # visit a waypoint. Require the identified block in the plate lane.
            direct = self.ready_to_push(position, heading, observed, blocks)
            if not direct:
                goal = next_waypoint(position, self.push.staging, self.push.approach, others, clearance)
                if goal is None:
                    return self.wait_for_approach('接近路线受阻', position, now)
                if len(self.push.approach) != 1 or np.linalg.norm(goal - position) >= 2:
                    if now - self.attempt_started >= 14:
                        return self.defer_target(now, '接近超时')
                    self.approach_wait = self.wait_started = None
                    return wheel_command(position, heading, goal, self.args.order, self.args.signs, APPROACH_SPEED)
            if observed is None:
                gap = (self.observed_target[axis] - position[axis]) * direction
                if now - self.target_seen_at > .8 or not self.args.nose - 2 <= gap <= self.args.nose + 9:
                    return self.wait_for_approach('未在推板前找到原目标', position, now)
                observed = self.observed_target
            turn = self.align_heading(heading, now)
            if turn is not None:
                return turn
            tolerance = self.align_push(observed, heading)
            lateral = 1 - axis
            self.push.staging[lateral] = self.push.end[lateral]
            self.push.approach[:] = [self.push.staging]
            if abs(self.push.end[lateral] - position[lateral]) > tolerance:
                side_goal = position.copy()
                side_goal[lateral] = self.push.end[lateral]
                if path_clear(position, side_goal, others, clearance - 2, allow_exit=True):
                    self.approach_wait = self.wait_started = None
                    return wheel_command(position, heading, side_goal, self.args.order, self.args.signs, 8)
                return self.wait_for_approach('横移路线受阻', position, now)
            self.approach_wait = self.wait_started = None
            self.observed_target = observed
            self.observed_position = position
            self.target_seen_at = now
            self.push_start_target = observed
            self.push_start_position = position
            self.contact_confirmed = False
            self.stroke_complete = False
            self.phase = "push"
            LOGGER.info('开始推送，车位 %s，目标 %s，中线 %.1f cm。', position, observed, self.midline)
            self.attempt_started = now

        if self.phase == "push":
            goal = self.push.end
            tracked = self.observe_push_target(position, blocks, now)
            # A block can vanish into the mask before the pusher actually
            # reaches it. Allow the known gap to close, then only a short probe.
            last_gap = (self.observed_target[axis] - self.observed_position[axis]) * direction
            missing_distance = 6 if self.contact_confirmed else min(10, max(3, last_gap - self.args.nose + 2))
            # Once the plate has closed in, use the live tag and midline for
            # the rest of the stroke, even if the target slips under the mask.
            to_line = (self.midline - self.observed_target[axis]) * direction
            advance = (self.observed_position[axis] - self.push_start_position[axis]) * direction
            offset, reach = self.plate_projection(heading)
            aligned = abs(self.observed_target[1-axis] - position[1-axis] - offset) <= min(4., reach)
            plate_depth = (position[axis] - self.midline) * direction + self.args.nose
            moved = (self.observed_target[axis] - self.push_start_target[axis]) * direction
            committed = (self.contact_confirmed or
                         (advance >= 1.5 and (last_gap <= self.args.nose + 5 or moved >= .5)))
            finish = (committed and not tracked and -4 < to_line <= 10 and aligned
                      and abs(angle_error(self.push_heading, heading)) <= MAX_OBLIQUE_ANGLE)
            if finish:
                missing_distance = min(24., last_gap + to_line + STROKE_DEPTH - self.args.nose + 1.)
                if any(0 < (b[axis] - position[axis]) * direction <= self.args.nose + 3
                       and abs(b[1-axis] - self.observed_target[1-axis]) < 3 for b in blocks):
                    missing_distance = 0
            missing_time = max(.35, missing_distance / 7)
            lost = not tracked and (now - self.target_seen_at >= missing_time or
                                    np.linalg.norm(position - self.observed_position) >= missing_distance)
            reached = tracked and (self.observed_target[axis] - self.midline) * direction >= 4
            if (tracked and self.contact_confirmed and not reached) or finish:
                goal = goal.copy()
                goal[axis] += direction * 4
            past_goal = (goal[axis] - position[axis]) * direction <= 0
            self.stroke_complete = plate_depth >= STROKE_DEPTH
            if reached or lost or self.stroke_complete or past_goal or np.linalg.norm(goal - position) < 2 or now - self.attempt_started >= 10:
                self.delivery_limit = max(self.observed_target[axis] * direction + 2,
                                          position[axis] * direction + self.args.nose + 6)
                LOGGER.info('结束推送，车位 %s，最后目标 %s，已接触 %s，可见 %s，达到过线距离 %s。',
                            position, self.observed_target, self.contact_confirmed, tracked, reached)
                LOGGER.info('估算推板越线 %.1f cm，按车位到位 %s，目标跟踪超限 %s。', plate_depth, self.stroke_complete, lost)
                self.retreat_goal = position.copy()
                self.retreat_origin = position.copy()
                self.retreat_blocked = False
                self.retreat_goal[axis] = self.push.staging[axis]
                if lost and (position[axis] - self.midline) * direction + self.args.nose < 2:
                    backing = position[axis] - direction * 6
                    farther = min(backing, self.retreat_goal[axis]) if direction > 0 else max(backing, self.retreat_goal[axis])
                    self.retreat_goal[axis] = np.clip(farther, clearance, FIELD - clearance)
                self.retreat_path = []
                self.turn_started = None
                self.phase = "retreat"
                self.attempt_started = now
            else:
                turn = self.align_heading(heading, now)
                if turn is not None:
                    return turn
                lateral = 1 - axis
                tolerance = self.align_push(self.observed_target, heading)
                if abs(self.push.end[lateral] - position[lateral]) > tolerance:
                    goal = position.copy()
                    goal[lateral] = self.push.end[lateral]
                    return wheel_command(position, heading, goal, self.args.order, self.args.signs, 8)
                goal = goal.copy()
                goal[lateral] = position[lateral]
                self.straight_push = True
                return wheel_command(position, heading, goal, self.args.order, self.args.signs,
                                     PUSH_SPEED if tracked else 7)

        if self.phase == "retreat":
            goal = next_waypoint(position, self.retreat_goal, self.retreat_path, blocks, clearance)
            arrived = np.linalg.norm(self.retreat_goal - position) < 2
            elapsed = now - self.attempt_started
            backed = (self.retreat_origin[axis] - position[axis]) * direction
            if (goal is None and not arrived and elapsed < 3 and backed < 6
                    and not delivery_visible(blocks, position, self.push, axis, direction,
                                             self.args.nose, midline=self.midline,
                                             previous=self.round_baseline, furthest=self.delivery_limit)):
                # A front block inside the route planner's circular margin
                # cannot obstruct a straight translation away from it.
                rear = [b for b in blocks if (b[axis] - position[axis]) * direction < 0]
                step = position.copy()
                step[axis] -= direction * min(4., abs(self.retreat_goal[axis] - position[axis]))
                if (np.all(step >= clearance) and np.all(step <= FIELD - clearance)
                        and path_clear(position, step, rear, clearance - 2)):
                    if self.retreat_blocked or backed < .1:
                        LOGGER.info('常规退路不可用，后方畅通，低速直退观察原块。')
                    self.retreat_blocked = False
                    return wheel_command(position, heading, step, self.args.order, self.args.signs, 7)
                if not self.retreat_blocked:
                    LOGGER.info('后方受阻，重新检查退路。车位 %s，退车目标 %s，后方候选 %s。', position, self.retreat_goal, rear)
                self.retreat_blocked = True
                return zero
            self.retreat_blocked = False
            if goal is None or elapsed >= 8 or arrived:
                LOGGER.info('退车结束，车位 %s，已退 %.1f cm，到位 %s，路线可用 %s，耗时 %.2f 秒。',
                            position, backed, arrived, goal is not None, elapsed)
                self.phase = "verify_round"
                self.verify_started = now
                self.verify_frames = 0
                return zero

        return wheel_command(position, heading, goal, self.args.order, self.args.signs, RETREAT_SPEED)
