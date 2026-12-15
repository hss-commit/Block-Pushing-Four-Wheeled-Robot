"""Phone-photo prototype: OpenCV calibration, HSV segmentation and coordinates."""

import argparse
import json
import math
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from control.windows_display import enable_system_dpi_awareness
from strategy.scene_priority import rank_scene, priority_markdown
from vision.latest_camera import LatestCamera
from vision.robot_vision import detect_robot, draw_robot, exclude_robot_regions

FIELD_MM = 1200
SIZE = 1200
PREVIEW = 700
OUTPUT = Path(__file__).resolve().parent / "results"
FIELD_GUIDE_PATH = Path(__file__).with_name("field_guide.local.json")


def choose_photo():
    # Native Windows dialog avoids depending on the bundled Python's Tcl/Tk.
    command = """
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new()
Add-Type -AssemblyName System.Windows.Forms
$dialog = New-Object System.Windows.Forms.OpenFileDialog
$dialog.Title = 'Select a phone photo'
$dialog.Filter = 'Photos (*.jpg;*.jpeg;*.png;*.bmp)|*.jpg;*.jpeg;*.png;*.bmp|All files (*.*)|*.*'
try {
    if ($dialog.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) {
        [Console]::Write($dialog.FileName)
    }
} finally { $dialog.Dispose() }
"""
    result = subprocess.run(["powershell.exe", "-NoProfile", "-STA", "-Command", command],
                            capture_output=True, text=True, encoding="utf-8", check=True,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    return result.stdout.strip()


def read_photo(path):
    # np.fromfile supports Chinese Windows paths, including this project folder.
    image = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("无法读取照片，请使用 JPG 或 PNG；HEIC 请先转换成 JPG。")
    return image


def write_png(path, image):
    ok, encoded = cv2.imencode(".png", image)
    if not ok:
        raise ValueError("无法保存 PNG 图片。")
    encoded.tofile(path)


def field_points(corners, frame_size):
    points = np.asarray(corners, dtype=np.float32)
    if points.shape != (4, 2) or not np.isfinite(points).all():
        raise ValueError("请选择四个有效的场地内角。")
    height, width = frame_size
    if (points < 0).any() or (points[:, 0] >= width).any() or (points[:, 1] >= height).any():
        raise ValueError("四角必须位于照片内。")
    # In image coordinates, TL -> TR -> BR -> BL has positive signed area.
    if (not cv2.isContourConvex(points) or
            cv2.contourArea(points, oriented=True) < width * height * 0.01):
        raise ValueError("四角顺序或面积不正确，请按左上、右上、右下、左下重选。")
    return points


def field_transform(corners, frame_size, *, turns=0):
    points = field_points(corners, frame_size)
    target = np.float32([[0, 0], [SIZE - 1, 0], [SIZE - 1, SIZE - 1], [0, SIZE - 1]])
    if turns:
        target = np.roll(target, turns, axis=0)
    return cv2.getPerspectiveTransform(points, target)


def rectify(image, corners, *, turns=0):
    return cv2.warpPerspective(image, field_transform(corners, image.shape[:2], turns=turns), (SIZE, SIZE))


class FieldGuide:
    """One fixed set of raw camera pixels for physically lining up the phone."""

    def __init__(self):
        self.key = None
        self.corners = None

    def for_frame(self, index, frame_size):
        key = (index, frame_size)
        if key != self.key:
            self.key = key
            self.corners = None
            try:
                data = json.loads(FIELD_GUIDE_PATH.read_text(encoding="utf-8"))
                if data["camera"] == index and data["frame_size_hw"] == list(frame_size):
                    self.corners = field_points(data["corners"], frame_size).tolist()
            except (OSError, ValueError, KeyError, TypeError, OverflowError):
                pass
        return self.corners

    def save(self, index, frame_size, corners):
        self.key = (index, frame_size)
        self.corners = corners
        data = {"camera": index, "frame_size_hw": list(frame_size), "corners": corners}
        temporary = None
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=FIELD_GUIDE_PATH.parent,
                                    prefix=FIELD_GUIDE_PATH.name, delete=False) as stream:
                temporary = Path(stream.name)
                json.dump(data, stream, indent=2)
            temporary.replace(FIELD_GUIDE_PATH)
        except OSError as error:
            print("本次可使用四角，但无法保存固定对位框：", error)
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
        else:
            print("固定对位框已保存。下次对齐实物四个内角后按 Enter。")


def draw_field_guide(preview, corners, frame_size):
    height, width = frame_size
    scale = [preview.shape[1] / width, preview.shape[0] / height]
    points = np.rint(np.asarray(corners) * scale).astype(np.int32)
    cv2.polylines(preview, [points], True, (65, 65, 65), 2, cv2.LINE_AA)
    cv2.polylines(preview, [points], True, (171, 171, 171), 1, cv2.LINE_AA)
    for index, point in enumerate(points):
        for neighbour in (points[index - 1], points[(index + 1) % 4]):
            edge = neighbour - point
            length = np.linalg.norm(edge)
            if length < 1:
                continue
            end = point + np.rint(edge * min(18 / length, 0.35)).astype(np.int32)
            cv2.line(preview, tuple(point), tuple(end), (29, 29, 29), 5, cv2.LINE_AA)
            cv2.line(preview, tuple(point), tuple(end), (111, 196, 242), 2, cv2.LINE_AA)


def draw_field_guide_hint(preview):
    label = "Align inner corners    Enter  Use guide    R  Reselect"
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = min(0.48, preview.shape[1] / 490)
    (width, height), baseline = cv2.getTextSize(label, font, scale, 1)
    x, y = 9, preview.shape[0] - 12
    cv2.rectangle(preview, (x - 3, y - height - 5), (x + width + 7, y + baseline + 3), (30, 30, 30), -1)
    cv2.putText(preview, label, (x + 2, y), font, scale, (244, 244, 241), 1, cv2.LINE_AA)


def sample_colour(image, x, y):
    """Median of a small untouched patch, with circular hue handling."""
    height, width = image.shape[:2]
    x, y = min(width - 1, max(0, x)), min(height - 1, max(0, y))
    patch = image[max(0, y-3):min(height, y+4), max(0, x-3):min(width, x+4)]
    pixels = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV).reshape(-1, 3).astype(np.int16)
    anchor = cv2.cvtColor(image[y:y+1, x:x+1], cv2.COLOR_BGR2HSV)[0, 0, 0]
    hues = (pixels[:, 0] - int(anchor) + 90) % 180 - 90
    return [int((int(anchor) + np.median(hues)) % 180),
            int(np.median(pixels[:, 1])), int(np.median(pixels[:, 2]))]


class ClickedBlock:
    """Associate a click with one block and keep its identity across missed frames."""

    def __init__(self, point):
        self.point = point
        self.last_region = None
        self.last_seen = None
        self.missed = False

    def update(self, regions, captured_at, *, expected_point=None):
        sx, sy = expected_point if expected_point is not None and self.last_region is not None else self.point
        matches = []
        for region in regions:
            x, y, width, height = region['bbox_px']
            if self.last_region is None:
                nearby = x-5 <= sx <= x+width+5 and y-5 <= sy <= y+height+5
            else:
                # After a miss, require the candidate to overlap the last
                # known position before resuming the same track.
                radius = min(30, max(self.last_region['bbox_px'][2:])/2) if self.missed and expected_point is None else 30
                nearby = (x+width/2-sx)**2 + (y+height/2-sy)**2 <= radius**2
            if nearby:
                matches.append(region)
        if len(matches) != 1:
            self.missed = True
            return []
        self.missed = False
        self.last_region = matches[0]
        self.last_seen = captured_at
        x, y, width, height = self.last_region['bbox_px']
        self.point = (x+width/2, y+height/2)
        return matches

    def recently_seen(self, captured_at):
        return self.last_seen is not None and captured_at-self.last_seen <= .35


def _hsv_mask(hsv, hue, tolerance, saturation, value):
    saturation, value = math.ceil(saturation), math.ceil(value)
    if tolerance < 0 or saturation > 255 or value > 255:
        return np.zeros(hsv.shape[:2], np.uint8)
    if tolerance >= 90:
        return cv2.inRange(hsv, (0, saturation, value), (179, 255, 255))
    tolerance = math.floor(tolerance)
    low, high = hue - tolerance, hue + tolerance
    mask = cv2.inRange(hsv, (max(0, low), saturation, value), (min(179, high), 255, 255))
    # Red spans both ends of OpenCV's hue range.
    if low < 0:
        mask |= cv2.inRange(hsv, (low + 180, saturation, value), (179, 255, 255))
    elif high >= 180:
        mask |= cv2.inRange(hsv, (0, saturation, value), (high - 180, 255, 255))
    return mask


def _red_pair(component, rect, side_px, min_area, origin):
    short, long = sorted(rect[1])
    if not (.52 * side_px <= short <= 2.5 * side_px and 1.55 * side_px <= long <= 3.05 * side_px):
        return []
    center = rect[0]
    if short <= 1.6 * side_px and 1.65 * short <= long <= 2.8 * short:
        box = cv2.boxPoints(rect)
        edges = np.roll(box, -1, axis=0) - box
        direction = max(edges, key=lambda edge: edge @ edge) / long
    else:
        # Offset or corner-touching blocks can have an almost square combined box.
        depth = cv2.distanceTransform(np.pad(component, 1), cv2.DIST_L2, 5)[1:-1, 1:-1]
        cores = np.uint8(depth >= max(.26 * side_px, .62 * depth.max()))
        _, _, stats, centers = cv2.connectedComponentsWithStats(cores)
        peaks = centers[1:][stats[1:, cv2.CC_STAT_AREA] >= .05 * side_px ** 2]
        if len(peaks) != 2:
            return []
        direction = peaks[1] - peaks[0]
        separation = np.linalg.norm(direction)
        if not .7 * side_px <= separation <= 2.05 * side_px:
            return []
        direction /= separation
        center = peaks.mean(axis=0)
    y, x = np.nonzero(component)
    points = np.column_stack((x, y))
    depths = (points - center) @ direction
    halves = (points[depths < 0], points[depths >= 0])
    if min(map(len, halves)) < max(min_area, .30 * side_px ** 2):
        return []
    regions = []
    for half in halves:
        left, top, width, height = cv2.boundingRect(half.astype(np.int32))
        part = np.zeros((height, width), np.uint8)
        part[half[:, 1] - top, half[:, 0] - left] = 255
        contours, _ = cv2.findContours(part, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if len(contours) != 1:
            return []
        contour = contours[0]
        narrow, wide = sorted(cv2.minAreaRect(contour)[1])
        if narrow < .45 * side_px or wide > 1.75 * narrow or cv2.contourArea(contour) < .55 * narrow * wide:
            return []
        x, y = (half.mean(axis=0) + origin) * FIELD_MM / (SIZE - 1)
        x0, y0 = left + origin[0], top + origin[1]
        regions.append({
            'x_mm': round(float(x), 1), 'y_mm': round(float(FIELD_MM - y), 1),
            'area_px': len(half), 'bbox_px': [x0, y0, width, height],
            'contour_px': (contour.reshape(-1, 2) + [x0, y0]).tolist(),
        })
    return regions


def competition_red_mask(image, hsv=None):
    if hsv is None:
        hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (0, 95, 48), (14, 255, 255))
    mask |= cv2.inRange(hsv, (150, 80, 48), (179, 255, 255))
    return mask & cv2.compare(cv2.subtract(image[:, :, 2], image[:, :, 1]), 28, cv2.CMP_GE)


def segment(image, sample, h_tol=10, s_tol=70, v_tol=90, min_area=150, field=None,
            *, square_side_mm=None, allow_blurred_square=False, include_mask=True,
            competition_red=False):
    """Grow saturated colour seeds into connected paler/shadowed faces."""
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    hue, saturation, value = map(int, sample)
    min_value = max(25, value - v_tol)
    # Reflection reduces saturation; exposure changes brightness. Retain a
    # relaxed component only when it contains multiple confident seed pixels.
    if competition_red:
        # Let red on the blue and yellow halves have different brightness
        # and hue, while rejecting orange floor highlights.
        mask = competition_red_mask(image, hsv)
    else:
        mask = _hsv_mask(hsv, hue, h_tol + 3, max(50, saturation - 2 * s_tol), min_value)
    if field and field.get("valid") and field.get("polygon_px"):
        roi = np.zeros(image.shape[:2], np.uint8)
        cv2.fillConvexPoly(roi, np.rint(field["polygon_px"]).astype(np.int32), 255)
        mask = cv2.bitwise_and(mask, roi)
    kernel = np.ones((3, 3), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    left, top, width, height = cv2.boundingRect(mask)
    if width == 0:
        return (mask if include_mask else None), []
    bounds = np.s_[top:top+height, left:left+width]
    count, labels, stats, centers = cv2.connectedComponentsWithStats(mask[bounds], connectivity=8)
    keep = np.zeros(count, np.uint8)
    regions = []
    for index in range(1, count):
        x, y, width, height, area = map(int, stats[index])
        if area < min_area:
            continue
        component = (labels[y:y + height, x:x + width] == index).astype(np.uint8)
        contours, _ = cv2.findContours(component, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        contour = max(contours, key=cv2.contourArea)
        if square_side_mm is not None:
            rect = cv2.minAreaRect(contour)
            short, long = sorted(rect[1])
            mm_per_pixel = FIELD_MM / (SIZE - 1)
            if competition_red:
                pieces = _red_pair(component, rect, square_side_mm / mm_per_pixel,
                                   min_area, (left + x, top + y))
                if pieces:
                    regions.extend(pieces)
                    keep[index] = 255
                    continue
            max_side = 2 if competition_red else 1.8 if allow_blurred_square else 1.65
            max_aspect = 2 if competition_red else 1.55 if allow_blurred_square else 1.4
            min_side = .43 if competition_red else .6
            if (short * mm_per_pixel < min_side * square_side_mm or
                    long * mm_per_pixel > max_side * square_side_mm or long > max_aspect * short):
                continue
            outline = cv2.convexHull(contour) if allow_blurred_square else contour
            corners = cv2.approxPolyDP(outline, .035 * cv2.arcLength(outline, True), True)
            if not cv2.isContourConvex(corners):
                continue
            if competition_red:
                if cv2.contourArea(contour) < .60 * short * long:
                    continue
            elif allow_blurred_square:
                # Compression can notch a cube's silhouette. Use the hull
                # for corners and the original pixels for the fill check.
                fill = cv2.contourArea(contour) / (short * long)
                if not 4 <= len(corners) <= 7 or fill < (.76 if len(corners) == 7 else .70):
                    continue
            elif len(corners) != 4:
                continue
        x += left
        y += top
        if not competition_red:
            seeds = _hsv_mask(hsv[y:y+height, x:x+width], hue, h_tol,
                              max(50, saturation - s_tol), min_value)
            if cv2.countNonZero(cv2.bitwise_and(seeds, component)) < 3:
                continue
        keep[index] = 255
        cx, cy = map(float, centers[index])
        regions.append({
            "x_mm": round((cx + left) * FIELD_MM / (SIZE - 1), 1),
            "y_mm": round((SIZE - 1 - (cy + top)) * FIELD_MM / (SIZE - 1), 1),
            "area_px": area, "bbox_px": [x, y, width, height],
            "contour_px": (contour.reshape(-1,2)+[x,y]).tolist(),
        })
    if include_mask:
        mask.fill(0)
        mask[bounds] = keep[labels]
    return (mask if include_mask else None), sorted(regions, key=lambda region: (region["x_mm"], region["y_mm"]))


def detect_midline(image, *, max_dimension=900):
    """Fit the observed blue/yellow interface, not the image centre.

    Returns pixel geometry, with the unit normal pointing into yellow.
    A missing or inconsistent boundary is explicitly invalid.
    """
    height, width = image.shape[:2]
    scale = min(max_dimension / max(height, width), 1)
    small = cv2.resize(image, None, fx=scale, fy=scale)
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    # The yellow floor can appear orange under DroidCam's colour balance.
    masks = [cv2.inRange(hsv, np.array(lo), np.array(hi)) for lo, hi in (
        ((90, 80, 45), (135, 255, 255)), ((12, 80, 45), (40, 255, 255)))]
    labels = np.zeros(small.shape[:2], np.uint8)
    for value, mask in enumerate(masks, 1):
        count, components, stats, _ = cv2.connectedComponentsWithStats(mask)
        if count < 2:
            return {"valid": False, "reason": "Blue or yellow field missing"}
        largest = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        if stats[largest, cv2.CC_STAT_AREA] < labels.size * 0.05:
            return {"valid": False, "reason": "Insufficient field colour coverage"}
        labels[components == largest] = value
    points = []
    max_gap = max(3, int(min(labels.shape) * 0.035))
    for transposed in (False, True):
        rows = labels.T if transposed else labels
        for row_number, row in enumerate(rows):
            indices = np.flatnonzero(row)
            if len(indices) < 2:
                continue
            changes = np.flatnonzero((row[indices[:-1]] != row[indices[1:]]) &
                                     (np.diff(indices) <= max_gap))
            for index in changes:
                position = float(indices[index] + indices[index + 1]) / 2
                points.append((row_number, position) if transposed else (position, row_number))
    if len(points) < 30:
        return {"valid": False, "reason": "Not enough visible blue/yellow interface"}
    points = np.asarray(points, np.float32)
    vx, vy, px, py = cv2.fitLine(points, cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
    tangent = np.array([vx, vy], dtype=float)
    normal = np.array([-vy, vx], dtype=float)
    origin = np.array([px, py], dtype=float)
    residuals = np.abs((points - origin) @ normal)
    span = (points - origin) @ tangent
    if (np.quantile(residuals, 0.95) > min(labels.shape) * 0.015 or
            np.ptp(span) < min(labels.shape) * 0.25):
        return {"valid": False, "reason": "Boundary is short or inconsistent"}
    yellow_y, yellow_x = np.nonzero(labels == 2)
    blue_y, blue_x = np.nonzero(labels == 1)
    yellow_dist = (np.column_stack((yellow_x, yellow_y)) - origin) @ normal
    if np.median(yellow_dist) < 0:
        normal = -normal
        yellow_dist = -yellow_dist
    blue_dist = (np.column_stack((blue_x, blue_y)) - origin) @ normal
    if np.mean(yellow_dist > 0) < 0.9 or np.mean(blue_dist < 0) < 0.9:
        return {"valid": False, "reason": "Colours do not form two reliable halves"}
    ends = [(origin + tangent * position) / scale for position in (span.min(), span.max())]
    contours, _ = cv2.findContours((labels > 0).astype(np.uint8), cv2.RETR_EXTERNAL,
                                  cv2.CHAIN_APPROX_SIMPLE)
    polygon = cv2.convexHull(np.vstack(contours)).reshape(-1, 2).astype(float) / scale
    return {"valid": True, "reason": "Observed blue/yellow interface",
            "polygon_px": polygon.tolist(),
            "point_px": (origin / scale).tolist(), "yellow_normal": normal.tolist(),
            "endpoints_px": [end.tolist() for end in ends],
            "fit_error_p95_px": float(np.quantile(residuals, 0.95) / scale),
            "line_band_px": max(3.0, min(height, width) * 0.005),
            "target_colour": "yellow"}


def classify_regions(regions, field, *, arrows=True):
    """Conservative bbox-side classification; no motion command is produced."""
    for region in regions:
        region["half"] = "unknown"
        region["suggestion"] = "NO DIRECTION"
        region.pop("direction_arrow_px", None)
        if not field["valid"]:
            continue
        x, y, w, h = region["bbox_px"]
        origin = np.asarray(field["point_px"])
        normal = np.asarray(field["yellow_normal"])
        corners = np.array([[x, y], [x+w-1, y], [x+w-1, y+h-1], [x, y+h-1]])
        distances = (corners - origin) @ normal
        band = field["line_band_px"]
        half = "yellow" if distances.min() > band else "blue" if distances.max() < -band else "on_line"
        region["half"] = half
        region["suggestion"] = "HOLD" if half == "yellow" else "TOWARD YELLOW"
        if arrows and half != "yellow":
            centre = np.array([x + (w-1)/2, y + (h-1)/2])
            distance = float((centre - origin) @ normal)
            depth = max(w, h) * 2 + band
            region["direction_arrow_px"] = [centre.tolist(), (centre + normal * (depth - distance)).tolist()]
    return regions


def annotated(image, regions, field=None, calibrated=True, details=False, priority=None, *, summary=True):
    result = image.copy()
    if field is not None:
        if field["valid"]:
            start, end = [tuple(np.rint(p).astype(int)) for p in field["endpoints_px"]]
            cv2.line(result, start, end, (255, 255, 255), 4, cv2.LINE_AA)
            cv2.line(result, start, end, (255, 0, 255), 2, cv2.LINE_AA)
    if field is not None and summary:
        status = "MIDLINE DETECTED | TARGET: YELLOW" if field["valid"] else "MIDLINE UNKNOWN | NO DIRECTION"
        cv2.putText(result, status, (15, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.65,
                    (255, 0, 255), 2, cv2.LINE_AA)
        counts = {half: sum(r.get("half") == half for r in regions)
                  for half in ("yellow", "blue", "on_line", "unknown")}
        summary = f"TOTAL: {len(regions)} | Y: {counts['yellow']} B: {counts['blue']} LINE: {counts['on_line']} ?: {counts['unknown']}"
        cv2.putText(result, summary, (15, 58), cv2.FONT_HERSHEY_SIMPLEX,
                    0.65, (0, 255, 0), 2, cv2.LINE_AA)
    label_boxes = []
    if priority is not None:
        status = "SCENE PRIORITY | NO ROBOT POSE | " + ("CALIBRATED" if calibrated else "UNCALIBRATED")
        cv2.putText(result, status, (15, 84), cv2.FONT_HERSHEY_SIMPLEX,
                    0.6, (255, 180, 0), 2, cv2.LINE_AA)
    for index, region in enumerate(regions, 1):
        x, y, width, height = region["bbox_px"]
        colour = (255, 100, 255) if region.get("priority") == 1 else (0, 255, 0)
        cv2.rectangle(result, (x, y), (x + width - 1, y + height - 1), colour, 2)
        label = f'{index}: ({region["x_mm"]:.0f}, {region["y_mm"]:.0f}) mm' if calibrated and details else str(index)
        if "half" in region:
            label += ' ' + {"yellow": "Y", "blue": "B", "on_line": "LINE", "unknown": "?"}[region["half"]]
        if "priority" in region:
            label = f"P{region['priority']}/" + label
        if region.get("count_uncertain"):
            label += " GROUP?"
        if region.get("priority_deferred"):
            label += " REVIEW"
        if "direction_arrow_px" in region:
            origin, destination = np.asarray(region["direction_arrow_px"])
            delta = destination - origin
            end = origin + delta * min(1, 36 / max(float(np.linalg.norm(delta)), 1))
            start, end = [tuple(np.rint(p).astype(int)) for p in (origin, end)]
            cv2.arrowedLine(result, start, end, (0, 255, 255), 2, cv2.LINE_AA, tipLength=0.3)
        text_width = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 1)[0][0]
        label_x = max(0, min(x, image.shape[1] - text_width - 5))
        label_y = max(110 if priority is not None else 82, y - 8)
        for offset in (0, 22, -22, 44, -44, 66, -66):
            candidate_y = min(image.shape[0] - 5, max(110 if priority is not None else 82, label_y + offset))
            box = (label_x, candidate_y - 18, label_x + text_width, candidate_y + 4)
            if not any(box[0] < b[2] and box[2] > b[0] and box[1] < b[3] and box[3] > b[1]
                       for b in label_boxes):
                label_y = candidate_y
                break
        label_boxes.append((label_x, label_y - 18, label_x + text_width, label_y + 4))
        cv2.putText(result, label, (label_x, label_y),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 80, 0), 3, cv2.LINE_AA)
        cv2.putText(result, label, (label_x, label_y),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 1, cv2.LINE_AA)
    return result


def demo_image():
    """Artificial input for learning the controls; not a real camera sample."""
    image = np.full((900, 1000, 3), 225, np.uint8)
    cv2.rectangle(image, (100, 50), (900, 450), (185, 105, 45), -1)
    cv2.rectangle(image, (100, 450), (900, 850), (45, 205, 230), -1)
    for x, y in [(250, 440), (420, 460), (600, 430), (770, 470)]:
        cv2.rectangle(image, (x - 7, y - 7), (x + 6, y + 6), (35, 45, 225), -1)
    return image


def select_corners(image):
    name = "1 - Corners: TL TR BR BL | Enter: confirm | R: reset | Esc: quit"
    scale = min(1100 / image.shape[1], 720 / image.shape[0], 1)
    preview = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    points = []
    message = "Click TL, TR, BR, BL. Target colour: yellow."

    def mouse(event, x, y, flags, param):
        if event == cv2.EVENT_LBUTTONDOWN and len(points) < 4:
            points.append((x, y))
        elif event == cv2.EVENT_RBUTTONDOWN and points:
            points.pop()

    cv2.namedWindow(name, cv2.WINDOW_AUTOSIZE)
    cv2.setMouseCallback(name, mouse)
    try:
        while True:
            frame = preview.copy()
            for number, point in enumerate(points, 1):
                cv2.circle(frame, point, 5, (0, 0, 255), -1)
                cv2.putText(frame, str(number), (point[0] + 8, point[1]),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
            cv2.putText(frame, message, (10, 26), cv2.FONT_HERSHEY_SIMPLEX,
                        0.6, (20, 20, 20), 2, cv2.LINE_AA)
            cv2.imshow(name, frame)
            key = cv2.waitKey(30) & 0xFF
            if key == 27 or cv2.getWindowProperty(name, cv2.WND_PROP_VISIBLE) < 1:
                return None
            if key in (ord("r"), ord("R")):
                points.clear()
            if key in (10, 13) and len(points) == 4:
                corners = np.asarray(points, np.float32)
                corners[:, 0] *= image.shape[1] / preview.shape[1]
                corners[:, 1] *= image.shape[0] / preview.shape[0]
                try:
                    return rectify(image, corners), corners.tolist()
                except ValueError as error:
                    print(error)
                    message = "Invalid corners. Press R and select TL, TR, BR, BL."
    finally:
        cv2.destroyAllWindows()


def inspect_photo(image, corners, source, capture=None):
    live = capture is not None
    name = "2 - Click block | W: marker | D: coordinates | S: save | R: recalibrate | Esc: quit"
    controls = "Mask and HSV controls"
    sample = None
    details = False
    marker_enabled = True
    field = detect_midline(image)
    print("中线检测:", field["reason"], "；本次目标区：黄色")

    def mouse(event, x, y, flags, param):
        nonlocal sample
        if event == cv2.EVENT_LBUTTONDOWN:
            sx, sy = min(SIZE - 1, int(x * SIZE / PREVIEW)), min(SIZE - 1, int(y * SIZE / PREVIEW))
            # Sample the untouched image, never the rendered labels or boxes.
            sample = sample_colour(image, sx, sy)
            print("取色 HSV:", sample)

    cv2.namedWindow(name, cv2.WINDOW_AUTOSIZE)
    cv2.namedWindow(controls, cv2.WINDOW_AUTOSIZE)
    cv2.setMouseCallback(name, mouse)
    sliders = {"H tolerance": (10, 90), "S tolerance": (70, 255),
               "V tolerance": (90, 255), "Min area": (150, 2000)}
    for label, (value, maximum) in sliders.items():
        cv2.createTrackbar(label, controls, value, maximum, lambda value: None)
    previous = None
    priority = rank_scene([], field, calibrated=True)
    mask, regions, result = np.zeros((SIZE, SIZE), np.uint8), [], annotated(image, [], field)
    try:
        while True:
            if live:
                ok, frame = capture.read()
                if not ok or frame is None:
                    raise ValueError("摄像头画面已断开，请检查 DroidCam 后重新启动。")
                if frame.shape[:2] != source["frame_size_hw"]:
                    raise ValueError("摄像头分辨率已改变，请重新启动并校正四角。")
                image = rectify(frame, corners)
                field = detect_midline(image)
            values = [cv2.getTrackbarPos(label, controls) for label in sliders]
            state = (tuple(sample or []), *values, details, marker_enabled)
            if live or state != previous:
                robot = detect_robot(image) if marker_enabled else {
                    "detected": False, "heading_valid": False, "reason": "MARKER OFF (W)"}
                if sample is not None:
                    mask, regions = segment(image, sample, *values, field=field)
                    regions = exclude_robot_regions(regions, robot)
                    classify_regions(regions, field)
                    priority = rank_scene(regions, field, calibrated=True)
                    result = annotated(image, regions, field, details=details, priority=priority)
                    if not live:
                        print(f"识别到 {len(regions)} 个同色区域（相连方块可能合并）。")
                else:
                    result = annotated(image, [], field)
                draw_robot(result, robot, calibrated=True, field_mm=FIELD_MM)
                cv2.imshow(name, cv2.resize(result, (PREVIEW, PREVIEW), interpolation=cv2.INTER_AREA))
                cv2.imshow(controls, cv2.resize(mask, (420, 420), interpolation=cv2.INTER_NEAREST))
                previous = state
            key = cv2.waitKey(1 if live else 30) & 0xFF
            if key == 27 or any(cv2.getWindowProperty(w, cv2.WND_PROP_VISIBLE) < 1 for w in (name, controls)):
                break
            if live and key in (ord("r"), ord("R")):
                return True
            if key in (ord("d"), ord("D")):
                details = not details
            if key in (ord("w"), ord("W")):
                marker_enabled = not marker_enabled
            if key in (ord("s"), ord("S")):
                folder = OUTPUT / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
                folder.mkdir(parents=True)
                write_png(folder / "detected.png", result)
                write_png(folder / "mask.png", mask)
                if live:
                    write_png(folder / "source.png", frame)
                report = {"source": source, "field_mm": FIELD_MM,
                          "coordinate_system": "origin: lower-left; x: right; y: up",
                          "corners_in_photo_px": corners, "sample_hsv": sample,
                          "thresholds": dict(zip(sliders, values)), "regions": regions,
                          "field": field, "target_colour": "yellow",
                          "segmentation": "seeded-colour-v2",
                          "priority": priority,
                          "robot": robot,
                          "robot_coordinates_note": "Ground-plane estimate; marker height/perspective not compensated. No motor output.",
                          "direction_is_not_a_path_or_motor_command": True}
                if live:
                    report["captured_at"] = datetime.now().isoformat(timespec="milliseconds")
                    report["corners_in_frame_px"] = report.pop("corners_in_photo_px")
                (folder / "result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
                (folder / "priority.md").write_text(priority_markdown(priority), encoding="utf-8")
                print("已保存到:", folder)
    finally:
        cv2.destroyAllWindows()


def inspect_camera(index, field_guide=False):
    """Preview a Windows webcam, then reuse the calibrated photo controls."""
    name = "Camera | N: next | P: previous | Enter: select corners | Esc: quit"
    capture = None
    marker_enabled = True
    guide = FieldGuide() if field_guide else None
    try:
        while True:
            if capture is None:
                print(f"打开摄像头 {index}；N 下一个，P 上一个，Enter 选四角，Esc 退出。")
                capture = LatestCamera(index)
            ok, frame = capture.read()
            fixed = None
            if ok and frame is not None:
                scale = min(1100 / frame.shape[1], 720 / frame.shape[0], 1)
                preview = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
                if marker_enabled:
                    draw_robot(preview, detect_robot(preview))
                if guide:
                    fixed = guide.for_frame(index, frame.shape[:2])
                    if fixed is not None:
                        draw_field_guide(preview, fixed, frame.shape[:2])
            else:
                preview = np.zeros((360, 800, 3), np.uint8)
                cv2.putText(preview, "No video. Check DroidCam, or press N / P.",
                            (15, 120), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
            cv2.putText(preview, f"Camera {index} | N/P: switch | W: marker | S: save",
                        (10, 25), cv2.FONT_HERSHEY_SIMPLEX, min(.65,preview.shape[1]/900), (0, 255, 0), 1,
                        cv2.LINE_AA)
            if fixed is not None:
                draw_field_guide_hint(preview)
            else:
                cv2.putText(preview, "Enter: calibrate field | Esc: quit",
                            (10, 48), cv2.FONT_HERSHEY_SIMPLEX, min(.6,preview.shape[1]/900), (0, 255, 0), 1,
                            cv2.LINE_AA)
            cv2.imshow(name, preview)
            key = cv2.waitKey(1) & 0xFF
            if key == 27 or cv2.getWindowProperty(name, cv2.WND_PROP_VISIBLE) < 1:
                return
            if key in (ord("w"), ord("W")):
                marker_enabled = not marker_enabled
            if key in (ord("s"), ord("S")) and ok and frame is not None:
                folder = OUTPUT / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
                folder.mkdir(parents=True)
                robot = detect_robot(frame) if marker_enabled else {
                    "detected": False, "heading_valid": False, "reason": "MARKER OFF (W)"}
                result = frame.copy()
                draw_robot(result, robot)
                write_png(folder / "source.png", frame)
                write_png(folder / "robot.png", result)
                (folder / "robot.json").write_text(json.dumps({"robot": robot, "calibrated": False,
                    "captured_at": datetime.now().isoformat(timespec="milliseconds")}, ensure_ascii=False, indent=2),encoding="utf-8")
                print("已保存小车定位:", folder)
            if key in (ord("n"), ord("N"), ord("p"), ord("P")):
                index = max(0, index + (1 if key in (ord("n"), ord("N")) else -1))
                capture.release()
                capture = None
            elif (key in (10, 13) or (guide and key in (ord("r"), ord("R")))) and ok and frame is not None:
                cv2.destroyAllWindows()
                reuse = fixed is not None and key in (10, 13)
                selected = (rectify(frame, fixed), fixed) if reuse else select_corners(frame)
                if selected is None:
                    if not guide:
                        return
                    continue
                image, corners = selected
                if guide and not reuse and detect_midline(image).get("valid"):
                    guide.save(index, frame.shape[:2], corners)
                source = {"type": "camera", "index": index, "frame_size_hw": frame.shape[:2]}
                print("点击方块中心取色；S 保存当前帧，R 重新校正，Esc 退出。请固定手机和场地。")
                if not inspect_photo(image, corners, source, capture):
                    return
    finally:
        if capture is not None:
            capture.release()
        cv2.destroyAllWindows()


def process_batch(paths, sample, output, h_tol=10, min_area=150):
    """Reproducible non-GUI photo check, using pixel coordinates only."""
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    reports, panels = [], []
    for index, path in enumerate(paths, 1):
        image = read_photo(path)
        scale = min(1824 / image.shape[1], 1)
        if scale < 1:
            image = cv2.resize(image, None, fx=scale, fy=scale)
        field = detect_midline(image)
        mask, regions = segment(image, sample, h_tol=h_tol, min_area=min_area, field=field)
        # segment's millimetres assume a rectified 1200-square image.
        for region in regions:
            region.pop("x_mm")
            region.pop("y_mm")
        classify_regions(regions, field)
        priority = rank_scene(regions, field, calibrated=False)
        result = annotated(image, regions, field, calibrated=False, priority=priority)
        folder = output / f"photo-{index}"
        folder.mkdir(exist_ok=True)
        write_png(folder / "detected.png", result)
        write_png(folder / "mask.png", mask)
        report = {"source": str(Path(path).resolve()), "processing_scale": scale,
                  "coordinate_unit": "processing image pixels", "calibrated": False,
                  "sample_hsv": sample, "thresholds": {"h_tol": h_tol, "s_tol": 70, "v_tol": 90, "min_area": min_area},
                  "field": field, "regions": regions,
                  "priority": priority,
                  "direction_is_not_a_path_or_motor_command": True}
        (folder / "result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        (folder / "priority.md").write_text(priority_markdown(priority), encoding="utf-8")
        reports.append(report)
        panel = np.full((760, 960, 3), 245, np.uint8)
        ratio = min(940 / result.shape[1], 680 / result.shape[0])
        thumb = cv2.resize(result, None, fx=ratio, fy=ratio)
        th, tw = thumb.shape[:2]
        panel[65:65+th, (960-tw)//2:(960-tw)//2+tw] = thumb
        cv2.putText(panel, f"Photo {index}: {len(regions)} regions | {len(priority['groups'])} priority groups",
                    (20, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (20, 20, 20), 2)
        panels.append(panel)
        counts = {half: sum(r["half"] == half for r in regions) for half in ("yellow", "blue", "on_line", "unknown")}
        print(f"Photo {index}: midline={field['valid']}, regions={len(regions)}, halves={counts}")
    rows = []
    for i in range(0, len(panels), 2):
        rows.append(np.hstack([panels[i], panels[i+1] if i+1 < len(panels) else np.full_like(panels[i], 245)]))
    write_png(output / "overview.png", np.vstack(rows))
    (output / "result.json").write_text(json.dumps(reports, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = ["# 图片推送候选优先级", "", "每张独立排序；未校正且缺少小车位姿，不能作为实际执行顺序。", ""]
    for index, report in enumerate(reports, 1):
        summary += [f"## 图片 {index}：{Path(report['source']).name}", "", priority_markdown(report["priority"])]
    (output / "priority-summary.md").write_text("\n".join(summary), encoding="utf-8")
    print("Results:", output.resolve())


def process_video(path, sample, output, h_tol=10, min_area=150):
    """Offline per-frame detection/priority preview, without tracking or sound."""
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    capture = cv2.VideoCapture(str(path))
    writer = None
    reports, samples = [], []
    try:
        if not capture.isOpened():
            raise ValueError("无法打开视频文件。")
        fps = capture.get(cv2.CAP_PROP_FPS)
        if not np.isfinite(fps) or fps <= 0:
            raise ValueError("视频帧率无效，无法保持原播放速度。")
        size = None
        while True:
            ok, frame = capture.read()
            if not ok or frame is None:
                break
            index = len(reports)
            if size is None:
                size = (frame.shape[1], frame.shape[0])
                writer = cv2.VideoWriter(str(output / "annotated.mp4"),
                                         cv2.VideoWriter_fourcc(*"mp4v"), fps, size)
                if not writer.isOpened():
                    raise ValueError("视频编码器不可用，无法保存识别视频。")
            if (frame.shape[1], frame.shape[0]) != size:
                raise ValueError("视频帧尺寸发生变化。")
            field = detect_midline(frame)
            mask, regions = segment(frame, sample, h_tol=h_tol, min_area=min_area, field=field)
            for region in regions:
                region.pop("x_mm")
                region.pop("y_mm")
            classify_regions(regions, field)
            priority = rank_scene(regions, field, calibrated=False)
            result = annotated(frame, regions, field, calibrated=False, priority=priority)
            cv2.putText(result, f"Frame {index} | {index/fps:.2f}s | REGIONS: {len(regions)}",
                        (15,112), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (255,255,255), 2, cv2.LINE_AA)
            writer.write(result)
            counts = {half: sum(r["half"] == half for r in regions)
                      for half in ("yellow", "blue", "on_line", "unknown")}
            reports.append({"frame": index, "time_s": index/fps, "counts": counts,
                            "regions": regions, "field": field, "priority": priority})
            if index % max(1, round(fps)) == 0:
                write_png(output / f"frame-{index:05d}.png", result)
                write_png(output / f"mask-{index:05d}.png", mask)
                ratio = min(420/result.shape[1],700/result.shape[0])
                samples.append(cv2.resize(result,None,fx=ratio,fy=ratio))
        if not reports:
            raise ValueError("视频没有可读取的帧。")
    finally:
        capture.release()
        if writer is not None:
            writer.release()
    totals = [sum(r["counts"].values()) for r in reports]
    report = {"source": str(Path(path).resolve()), "fps": fps, "frame_size_wh": size,
              "decoded_frames": len(reports), "duration_s": len(reports)/fps,
              "coordinate_unit": "image pixels", "calibrated": False,
              "sample_hsv": sample, "thresholds": {"h_tol": h_tol, "s_tol": 70, "v_tol": 90, "min_area": min_area},
              "audio_preserved": False, "tracking": False, "executable": False,
              "region_count_min": min(totals), "region_count_max": max(totals),
              "frames": reports}
    (output / "result.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    if samples:
        write_png(output / "overview.png", np.hstack(samples[:8]))
    print(f"视频完成：{len(reports)} 帧，区域数量 {min(totals)}~{max(totals)}，输出：{output.resolve()}")


def rank_saved_results(source, output):
    """Rank recorded detections without re-segmenting annotated images."""
    source, output = Path(source).resolve(), Path(output).resolve()
    if source == output or source in output.parents:
        raise ValueError("排序输出目录必须独立于输入结果目录。")
    reports = json.loads((source / "result.json").read_text(encoding="utf-8"))
    if not isinstance(reports, list):
        raise ValueError("--rank-results 需要批量识别结果目录。")
    output.mkdir(parents=True, exist_ok=True)
    panels, summary = [], ["# 已保存图片的候选推送排序", "", "根据原检测坐标排序；未重新分割图片。", ""]
    for index, report in enumerate(reports, 1):
        priority = rank_scene(report["regions"], report["field"], calibrated=report.get("calibrated", False))
        report["priority"] = priority
        report["ranking_basis"] = "saved_detection_regions_without_resegmentation"
        image = read_photo(source / f"photo-{index}" / "detected.png")
        scale = min(1000 / image.shape[1], 850 / image.shape[0], 1)
        image = cv2.resize(image, None, fx=scale, fy=scale)
        canvas = np.full((max(image.shape[0], 650), image.shape[1]+370, 3), 245, np.uint8)
        canvas[:image.shape[0], :image.shape[1]] = image
        cv2.rectangle(canvas, (0, 0), (image.shape[1], 65), (35, 35, 35), -1)
        cv2.putText(canvas, f"Photo {index}: SCENE PRIORITY / NO ROBOT POSE", (10, 25),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
        cv2.putText(canvas, "Projected image geometry; calibration required", (10, 48),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 220, 255), 1, cv2.LINE_AA)
        for region in report["regions"]:
            if "priority" not in region and not region.get("priority_deferred"):
                continue
            x, y, w, h = [round(v*scale) for v in region["bbox_px"]]
            colour = (0, 150, 255) if region.get("priority_deferred") else (255, 80, 255) if region["priority"] == 1 else (255, 220, 0)
            cv2.rectangle(canvas, (x-3,y-3), (x+w+3,y+h+3), colour, 2)
            label = "REVIEW" if region.get("priority_deferred") else f"P{region['priority']}" + (" ?" if region["count_uncertain"] else "")
            cv2.putText(canvas, label,
                        (x, min(image.shape[0]-5,y+h+16)), cv2.FONT_HERSHEY_SIMPLEX, 0.55, colour, 2)
        left = image.shape[1]+15
        cv2.putText(canvas, "TARGET: YELLOW", (left, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (20,20,20), 2)
        for row, group in enumerate(priority["groups"]):
            y = 70 + row*83
            ids = ",".join(map(str, group["region_ids"]))
            cv2.putText(canvas, f"P{group['rank']}: region {ids}", (left,y), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (60,20,90), 1)
            cv2.putText(canvas, f"score {group['score']:.2f} | {group['region_count']} region(s)",
                        (left,y+22), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (40,40,40), 1)
            note = "CHECK GEOMETRY" if group["geometry_risk"] else "GROUP COUNT UNKNOWN" if group["count_uncertain"] else "RECHECK AFTER PUSH"
            cv2.putText(canvas, note, (left,y+44), cv2.FONT_HERSHEY_SIMPLEX, 0.43, (0,70,180), 1)
        if not priority["groups"]:
            cv2.putText(canvas, "NO RANKABLE CANDIDATE", (left,75), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0,70,180), 1)
        if priority["deferred"]:
            y = min(canvas.shape[0]-60, 85+len(priority["groups"])*83)
            cv2.putText(canvas, "ORANGE: REVIEW / NO CLEAR LANE", (left,y), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0,90,190), 1)
        folder = output / f"photo-{index}"
        folder.mkdir(exist_ok=True)
        write_png(folder / "ranked.png", canvas)
        (folder / "result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        (folder / "priority.md").write_text(priority_markdown(priority), encoding="utf-8")
        summary += [f"## 图片 {index}：{Path(report['source']).name}", "", priority_markdown(priority)]
        panel = np.full((650, 1000, 3), 245, np.uint8)
        ratio = min(1000/canvas.shape[1],650/canvas.shape[0])
        thumb = cv2.resize(canvas,None,fx=ratio,fy=ratio)
        panel[:thumb.shape[0], :thumb.shape[1]] = thumb
        panels.append(panel)
        print(f"Photo {index}: " + str([(g['rank'],g['region_ids'],g['score'],g['geometry_risk']) for g in priority['groups']]))
    if panels:
        if len(panels)%2:
            panels.append(np.full_like(panels[0],245))
        write_png(output / "overview.png", np.vstack([np.hstack(panels[i:i+2]) for i in range(0,len(panels),2)]))
    (output / "result.json").write_text(json.dumps(reports, ensure_ascii=False, indent=2), encoding="utf-8")
    (output / "priority-summary.md").write_text("\n".join(summary), encoding="utf-8")
    print("Priority results:", output)


def main():
    parser = argparse.ArgumentParser(description="OpenCV 手机照片识别：标定四角，点击取色，S 保存。")
    parser.add_argument("image", nargs="?", help="JPG/PNG 文件路径；留空则弹出选择窗口")
    parser.add_argument("--demo", action="store_true", help="用合成演示图练习操作")
    parser.add_argument("--robot-photo", action="store_true", help="仅检查照片中的ArUco车顶标记，无窗口，配合照片路径和 --output")
    parser.add_argument("--camera", nargs="?", const=0, type=int, metavar="INDEX",
                        help="实时摄像头识别，默认编号 0；预览时 N/P 切换摄像头")
    parser.add_argument("--field-guide", action="store_true", help="预览中显示固定场地四角对位框")
    parser.add_argument("--batch", nargs="+", metavar="PHOTO", help="无窗口批量检查：检测中线、分区及朝黄色区的方向")
    parser.add_argument("--video", metavar="FILE", help="逐帧识别视频并导出标注视频和优先级 JSON，无音轨")
    parser.add_argument("--rank-results", metavar="FOLDER", help="对已保存的批量检测结果增加候选推送优先级")
    parser.add_argument("--sample-hsv", nargs=3, type=int, default=[3, 196, 148], help="批量模式的方块取色 H S V")
    parser.add_argument("--h-tol", type=int, default=10, help="照片批量/视频色相容差，0~90")
    parser.add_argument("--min-area", type=int, default=150, help="照片批量/视频最小区域像素面积")
    parser.add_argument("--output", help="批量结果目录")
    args = parser.parse_args()
    if args.robot_photo:
        if not args.image or args.demo or args.camera is not None or args.batch or args.video or args.rank_results:
            parser.error("--robot-photo 需提供照片路径，不能与其他输入模式同用")
        image = read_photo(args.image)
        robot = detect_robot(image)
        folder = Path(args.output) if args.output else OUTPUT / "robot-photo"
        folder.mkdir(parents=True, exist_ok=True)
        draw_robot(image, robot)
        write_png(folder / "robot.png", image)
        (folder / "robot.json").write_text(json.dumps({"source":str(Path(args.image).resolve()),
            "calibrated":False,"robot":robot},ensure_ascii=False,indent=2),encoding="utf-8")
        print("小车定位:", robot["reason"], "；结果:", folder.resolve())
        return
    if args.video or args.batch:
        if not (0 <= args.sample_hsv[0] <= 179 and all(0 <= v <= 255 for v in args.sample_hsv[1:])
                and 0 <= args.h_tol <= 90 and args.min_area >= 1):
            parser.error("HSV: H=0..179、S/V=0..255；色相容差=0..90；最小面积>=1")
    if args.video:
        if args.image or args.demo or args.batch or args.rank_results or args.camera is not None:
            parser.error("--video 不能与其他输入模式同用")
        process_video(args.video,args.sample_hsv,args.output or OUTPUT/"video",args.h_tol,args.min_area)
        return
    if args.rank_results:
        if args.image or args.demo or args.batch or args.camera is not None:
            parser.error("--rank-results 不能与其他输入模式同用")
        rank_saved_results(args.rank_results, args.output or OUTPUT / "scene-priority")
        return
    if args.camera is not None:
        if args.camera < 0 or args.image or args.demo or args.batch:
            parser.error("--camera 需要非负编号，不能与照片、--demo 或 --batch 同用")
        inspect_camera(args.camera, field_guide=args.field_guide)
        return
    if args.batch:
        if not (0 <= args.sample_hsv[0] <= 179 and all(0 <= v <= 255 for v in args.sample_hsv[1:])):
            parser.error("HSV must be H=0..179, S/V=0..255")
        process_batch(args.batch, args.sample_hsv, args.output or OUTPUT / "midline-batch", args.h_tol, args.min_area)
        return
    if args.demo:
        image, source = demo_image(), "synthetic-demo"
        print("演示图：场地在彩色区域，四角为左上、右上、右下、左下。")
    else:
        filename = args.image
        if not filename:
            filename = choose_photo()
        if not filename:
            return
        image, source = read_photo(filename), str(Path(filename).resolve())
    print("第一步：按左上→右上→右下→左下选四角，Enter 确认，R 重选。")
    selected = select_corners(image)
    if selected is not None:
        field, corners = selected
        print("第二步：点击方块中心取色，调节滑块，S 保存结果，Esc 退出。")
        inspect_photo(field, corners, source)


if __name__ == "__main__":
    enable_system_dpi_awareness()
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError, cv2.error) as error:
        print("运行失败:", error)
        raise SystemExit(1)
