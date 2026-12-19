"""Background motion estimates and temporal metadata, in original image pixels."""

import cv2
import numpy as np

HORIZONTAL = "horizontal_shift_px"
VERTICAL = "vertical_shift_px"
ROI = (.18, .18, .82, .70)
EXCLUDE = (.42, .43, .58, 1.0)


def pair_contexts(frames):
    timestamps = []
    for frame in frames:
        try:
            timestamps.append((int(frame["grab_start_ns"]) + int(frame["grab_end_ns"])) / 2)
        except (KeyError, ValueError, TypeError):
            timestamps.append(None)
    intervals = [(timestamps[i] - timestamps[i - 1]) / 1e6 for i in range(1, len(frames))
                 if timestamps[i] is not None and timestamps[i - 1] is not None
                 and int(frames[i]["frame_index"]) == int(frames[i - 1]["frame_index"]) + 1
                 and timestamps[i] > timestamps[i - 1]]
    gap_limit = 3 * float(np.median(intervals)) if intervals else float("inf")
    segment = None
    result = []
    for i, frame in enumerate(frames):
        dt = (timestamps[i] - timestamps[i - 1]) / 1e6 if i and timestamps[i] is not None and timestamps[i - 1] is not None else None
        boundary = (i == 0 or int(frame["frame_index"]) != int(frames[i - 1]["frame_index"]) + 1
                    or (dt is not None and (dt <= 0 or dt > gap_limit)))
        if boundary:
            segment = f"segment_{int(frame['frame_index']):06d}"
        result.append({"segment_id": segment, "dt_ms": round(dt, 6) if dt is not None else None,
                       "continuous": not boundary, "boundary_reason": "segment_start" if boundary else ""})
    return result


def invalid(reason, **extra):
    return {HORIZONTAL: None, VERTICAL: None, "valid": False, "reviewed": False,
            "source": "auto", "reason": reason, "confidence": 0.0, "points": [], **extra}


def background_mask(shape):
    h, w = shape[:2]
    mask = np.zeros((h, w), np.uint8)
    x1, y1, x2, y2 = ROI
    mask[round(y1 * h):round(y2 * h), round(x1 * w):round(x2 * w)] = 255
    x1, y1, x2, y2 = EXCLUDE
    mask[round(y1 * h):round(y2 * h), round(x1 * w):round(x2 * w)] = 0
    return mask


def fit_motion(previous, current, shape, minimum=18, method="manual_points"):
    previous = np.asarray(previous, np.float32).reshape(-1, 2)
    current = np.asarray(current, np.float32).reshape(-1, 2)
    if len(previous) < max(3, minimum) or len(previous) != len(current):
        return invalid("insufficient_points", method=method, tracked_points=len(previous))
    matrix, inliers = cv2.estimateAffinePartial2D(previous, current, method=cv2.RANSAC,
                                               ransacReprojThreshold=4.0, maxIters=2000, confidence=.99)
    if matrix is None or inliers is None or not np.isfinite(matrix).all():
        return invalid("fit_failed", method=method)
    flags = inliers.ravel().astype(bool)
    count = int(flags.sum())
    if count < 3:
        return invalid("few_inliers", method=method, tracked_points=len(previous))
    ratio = count / len(previous)
    predicted = previous @ matrix[:, :2].T + matrix[:, 2]
    errors = np.linalg.norm(predicted - current, axis=1)
    error = float(np.median(errors[flags])) if count else float("inf")
    h, w = shape[:2]
    cells = {(min(3, int(p[0] / w * 4)), min(2, int(p[1] / h * 3))) for p in previous[flags]}
    center = np.array([w / 2, h / 2])
    displacement = matrix[:, :2] @ center + matrix[:, 2] - center
    scale = float(np.hypot(matrix[0, 0], matrix[1, 0]))
    reasons = []
    if count < minimum:
        reasons.append("few_inliers")
    if ratio < .65:
        reasons.append("mixed_motion")
    if error > 2.5:
        reasons.append("large_residual")
    if minimum >= 18 and len(cells) < 4:
        reasons.append("poor_spatial_coverage")
    if not .90 <= scale <= 1.10:
        reasons.append("zoom_or_scene_change")
    if np.linalg.norm(displacement) > min(w, h) * .20:
        reasons.append("large_motion")
    # Diagnostic score, not a calibrated probability of correctness.
    confidence = ratio * min(1, count / 60) * max(0, 1 - error / 5) * min(1, len(cells) / 6)
    points = [{"previous": p.tolist(), "current": q.tolist(), "inlier": bool(flag)}
              for p, q, flag in zip(previous, current, flags)]
    # Uniformly subsample evidence for compact storage and UI overlays.
    if len(points) > 80:
        points = [points[i] for i in np.linspace(0, len(points) - 1, 80, dtype=int)]
    return {HORIZONTAL: round(float(displacement[0]), 4), VERTICAL: round(float(displacement[1]), 4),
            "valid": not reasons, "reviewed": False, "source": "auto" if method != "manual_points" else "manual",
            "reason": ";".join(reasons), "confidence": round(confidence, 4), "method": method,
            "tracked_points": len(previous), "inlier_count": count, "inlier_ratio": round(ratio, 4),
            "residual_px": round(error, 4), "scale": round(scale, 5),
            "rotation_deg": round(float(np.degrees(np.arctan2(matrix[1, 0], matrix[0, 0]))), 4),
            "points": points}


def prepare(image, max_width=960):
    if image is None:
        raise ValueError("无法读取图像")
    if image.ndim == 3:
        image = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    h, w = image.shape
    scale = min(1, max_width / w)
    resized = cv2.resize(image, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA)
    return resized


def has_scope(image):
    """Conservatively detect a large central lens enclosed by a dark scope ring.

    Lens imagery and the surrounding view use different projections; this generic
    estimator must not call a stable weapon outline reliable background motion.
    """
    h, w = image.shape[:2]
    for threshold in (35, 50, 70):
        contours, hierarchy = cv2.findContours((image < threshold).astype(np.uint8) * 255,
                                               cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
        if hierarchy is None:
            continue
        for contour, info in zip(contours, hierarchy[0]):
            if info[3] < 0:
                continue
            (x, y), radius = cv2.minEnclosingCircle(contour)
            if not (abs(x - w * .5) < w * .10 and abs(y - h * .5) < h * .18
                    and w * .045 < radius < w * .17):
                continue
            area, perimeter = cv2.contourArea(contour), cv2.arcLength(contour, True)
            if 4 * np.pi * area / max(1, perimeter * perimeter) > .60:
                return True
    return False


def estimate(previous, current, original_shape):
    if previous.shape != current.shape:
        return invalid("image_size_changed")
    if has_scope(previous) or has_scope(current):
        return invalid("scoped_view_requires_calibration")
    mask = background_mask(previous.shape)
    points = cv2.goodFeaturesToTrack(previous, maxCorners=500, qualityLevel=.01, minDistance=10, mask=mask, blockSize=7)
    result = invalid("insufficient_texture")
    sx, sy = original_shape[1] / previous.shape[1], original_shape[0] / previous.shape[0]
    conversion = np.array([sx, sy], np.float32)
    if points is not None and len(points) >= 18:
        parameters = dict(winSize=(31, 31), maxLevel=4,
                          criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 40, .01))
        forward, found, _ = cv2.calcOpticalFlowPyrLK(previous, current, points, None, **parameters)
        if forward is not None:
            backward, returned, _ = cv2.calcOpticalFlowPyrLK(current, previous, forward, None, **parameters)
            if backward is not None:
                p, q = points.reshape(-1, 2), forward.reshape(-1, 2)
                fb = np.linalg.norm((backward.reshape(-1, 2) - p) * conversion, axis=1)
                x, y = np.rint(q[:, 0]).astype(int), np.rint(q[:, 1]).astype(int)
                inside = (x >= 0) & (y >= 0) & (x < current.shape[1]) & (y < current.shape[0])
                eligible = np.zeros(len(q), bool)
                eligible[inside] = mask[y[inside], x[inside]] > 0
                keep = found.ravel().astype(bool) & returned.ravel().astype(bool) & (fb <= 1.5) & eligible
                result = fit_motion(p[keep] * conversion, q[keep] * conversion, original_shape, method="lk_ransac")
    if result["valid"]:
        return result
    # Descriptor matching handles displacements that exceed LK's local convergence.
    orb = cv2.ORB_create(nfeatures=1400, fastThreshold=12)
    kp1, desc1 = orb.detectAndCompute(previous, mask)
    kp2, desc2 = orb.detectAndCompute(current, mask)
    if desc1 is not None and desc2 is not None and len(desc2) >= 2:
        matches = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(desc1, desc2, k=2)
        good = [pair[0] for pair in matches if len(pair) == 2 and pair[0].distance < .7 * pair[1].distance]
        # Keep only the best match to each current-frame feature.
        unique = {}
        for match in sorted(good, key=lambda match: match.distance):
            unique.setdefault(match.trainIdx, match)
        good = list(unique.values())
        if len(good) >= 18:
            p = np.float32([kp1[m.queryIdx].pt for m in good]) * conversion
            q = np.float32([kp2[m.trainIdx].pt for m in good]) * conversion
            candidate = fit_motion(p, q, original_shape, method="orb_ransac")
            if candidate["valid"] or candidate["confidence"] > result.get("confidence", 0):
                result = candidate
    return result
