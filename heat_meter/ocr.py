"""Conservative seven-segment reader. Coordinates are calibrated per installation."""
import json
from pathlib import Path

import numpy as np
from PIL import Image

# Segment order: top, upper right, lower right, bottom, lower left,
# upper left, middle. No nearest-digit guessing is allowed.
PATTERNS = {
    "1111110": "0", "0110000": "1", "1101101": "2",
    "1111001": "3", "0110011": "4", "1011011": "5",
    "1011111": "6", "1110000": "7", "1111111": "8",
    "1111011": "9",
}
PROBES = [(0.5, .07), (.88, .27), (.88, .74), (.5, .93),
          (.12, .74), (.12, .27), (.5, .5)]


def validate_calibration(config):
    size = config.get("image_size", [])
    if len(size) != 2 or any(not isinstance(v, int) or v < 1 for v in size):
        raise ValueError("image_size must contain width and height")
    digits = config.get("digits", [])
    if len(digits) != 8:
        raise ValueError("Select 5 upper digits followed by 3 lower digits")
    for quad in digits:
        if len(quad) != 4 or any(len(p) != 2 for p in quad):
            raise ValueError("Each digit needs TL, TR, BR, BL corners")
        p = np.asarray(quad, dtype=float)
        if not np.isfinite(p).all() or (p < 0).any() or (p > 1).any():
            raise ValueError("Coordinates must be between 0 and 1")
        edges = np.roll(p, -1, axis=0) - p
        cross = edges[:, 0] * np.roll(edges[:, 1], -1) - edges[:, 1] * np.roll(edges[:, 0], -1)
        if (cross <= 0).any():
            raise ValueError("Digit corners must form a clockwise convex quadrilateral")
        if np.linalg.norm((p[1] - p[0]) * size) < 8 or np.linalg.norm((p[3] - p[0]) * size) < 16:
            raise ValueError("Digits too small: increase resolution or move the camera closer")


def digit_image(image, quad):
    width, height = image.size
    points = [(x * width, y * height) for x, y in quad]
    # Pillow QUAD order is TL, BL, BR, TR.
    data = tuple(v for i in (0, 3, 2, 1) for v in points[i])
    return image.convert("RGB").transform((80, 140), Image.Transform.QUAD, data,
                                           resample=Image.Resampling.BILINEAR)


def decode_digit(tile):
    gray = np.asarray(tile.convert("L"), dtype=float)
    # Robust local contrast accommodates the different lighting of the two rows.
    # Empty centers of the upper/lower loops estimate a vertical lighting ramp.
    top_bg = float(np.median(gray[28:42, 32:48]))
    bottom_bg = float(np.median(gray[98:112, 32:48]))
    background = (top_bg + (np.arange(140) - 35) * (bottom_bg - top_bg) / 70)[:, None]
    ink = background - gray
    contrast = float(np.percentile(ink, 90))
    if contrast < 18:
        raise ValueError("Insufficient LCD contrast")
    threshold = contrast / 2
    samples = []
    for x, y in PROBES:
        cx, cy = round(x * 79), round(y * 139)
        patch = ink[max(0, cy-3):cy+4, max(0, cx-3):cx+4]
        samples.append(float(np.mean(patch > threshold)))
    if any(.25 < score < .65 for score in samples):
        raise ValueError("Ambiguous segment: " + str([round(v, 2) for v in samples]))
    pattern = "".join("1" if score >= .65 else "0" for score in samples)
    if pattern not in PATTERNS:
        raise ValueError("Invalid seven-segment pattern: " + pattern)
    return PATTERNS[pattern], samples


def read_meter(image, config):
    validate_calibration(config)
    if tuple(config["image_size"]) != image.size:
        raise ValueError("Image resolution changed: recalibrate before recording")
    digits, scores = [], []
    for index, quad in enumerate(config["digits"]):
        try:
            digit, score = decode_digit(digit_image(image, quad))
        except ValueError as error:
            raise ValueError(f"Digit {index + 1}: {error}") from error
        digits.append(digit)
        scores.append(score)
    upper, lower = "".join(digits[:5]), "".join(digits[5:])
    return {"upper": upper, "lower": lower, "kwh": int(upper) * 1000 + int(lower),
            "mwh": f"{int(upper)}.{lower}", "segment_scores": scores}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("image", type=Path)
    parser.add_argument("calibration", type=Path)
    args = parser.parse_args()
    result = read_meter(Image.open(args.image), json.loads(args.calibration.read_text()))
    print(json.dumps(result, indent=2))
