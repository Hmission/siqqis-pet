import argparse
import json
import math
import sys
from pathlib import Path

RANGES = {
    "ParamAngleX": (-45, 45),
    "ParamAngleY": (-30, 30),
    "ParamAngleZ": (-30, 30),
    "ParamBodyAngleX": (-10, 10),
    "ParamBodyAngleY": (-10, 10),
    "ParamBodyAngleZ": (-10, 10),
    "ParamBodyLean": (-10, 10),
    "ParamProportion": (-10, 10),
    "ParamBreath": (0, 1),
    "ParamEyeLOpen": (0, 2),
    "ParamEyeROpen": (0, 2),
    "ParamEyeBallX": (-1, 1),
    "ParamEyeBallY": (-1, 1),
    "ParamEyeLSmile": (0, 1),
    "ParamEyeRSmile": (0, 1),
    "ParamEyeLSquint": (0, 1),
    "ParamEyeRSquint": (0, 1),
    "ParamMouthForm": (-1, 1),
    "ParamMouthOpenY": (0, 1),
    "ParamCheek": (0, 1),
    "ParamBrowLY": (-1, 1),
    "ParamBrowRY": (-1, 1),
}

MOTIONS = {
    "LookAround": (
        2.6,
        {
            "ParamAngleX": [(0, 0), (0.3, 0), (0.7, -25), (1.0, -25), (1.4, 25), (1.8, 25), (2.3, 0), (2.6, 0)],
            "ParamAngleY": [(0, 0), (0.7, 6), (1.4, 6), (1.8, -4), (2.3, 0), (2.6, 0)],
            "ParamEyeBallX": [(0, 0), (0.7, -0.8), (1.4, 0.8), (2.3, 0), (2.6, 0)],
            "ParamEyeBallY": [(0, 0), (0.7, 0.2), (1.4, 0.2), (1.8, -0.1), (2.3, 0), (2.6, 0)],
            "ParamBodyAngleX": [(0, 0), (0.7, -4), (1.4, 4), (2.3, 0), (2.6, 0)],
            "ParamBodyAngleZ": [(0, 0), (1.0, 2), (1.8, -2), (2.6, 0)],
        },
    ),
    "Shy": (
        2.4,
        {
            "ParamAngleY": [(0, 0), (0.5, -10), (1.8, -10), (2.4, 0)],
            "ParamAngleZ": [(0, 0), (0.5, 8), (1.8, 8), (2.4, 0)],
            "ParamBodyAngleZ": [(0, 0), (0.5, 3), (1.8, 3), (2.4, 0)],
            "ParamCheek": [(0, 0), (0.4, 0.8), (1.8, 0.8), (2.4, 0)],
            "ParamEyeLSmile": [(0, 0), (0.4, 0.8), (1.8, 0.8), (2.4, 0)],
            "ParamEyeRSmile": [(0, 0), (0.4, 0.8), (1.8, 0.8), (2.4, 0)],
            "ParamEyeLSquint": [(0, 0), (0.4, 0.4), (1.8, 0.4), (2.4, 0)],
            "ParamEyeRSquint": [(0, 0), (0.4, 0.4), (1.8, 0.4), (2.4, 0)],
            "ParamMouthForm": [(0, 0), (0.5, 0.4), (1.8, 0.4), (2.4, 0)],
            "ParamBrowLY": [(0, 0), (0.5, -0.3), (1.8, -0.3), (2.4, 0)],
            "ParamBrowRY": [(0, 0), (0.5, -0.3), (1.8, -0.3), (2.4, 0)],
        },
    ),
    "Sleepy": (
        3.2,
        {
            "ParamEyeLOpen": [(0, 1), (0.7, 0.15), (2.2, 0.15), (3.2, 1)],
            "ParamEyeROpen": [(0, 1), (0.7, 0.15), (2.2, 0.15), (3.2, 1)],
            "ParamAngleY": [(0, 0), (0.8, -16), (2.4, -16), (3.2, 0)],
            "ParamAngleZ": [(0, 0), (0.8, -8), (2.4, -8), (3.2, 0)],
            "ParamBodyAngleY": [(0, 0), (0.8, -4), (2.4, -4), (3.2, 0)],
            "ParamBodyAngleZ": [(0, 0), (0.8, -3), (2.4, -3), (3.2, 0)],
            "ParamMouthOpenY": [(0, 0), (0.8, 0.12), (2.4, 0.12), (3.2, 0)],
            "ParamBreath": [(0, 0), (0.8, 0.2), (2.4, 0.6), (3.2, 0)],
            "ParamBrowLY": [(0, 0), (0.8, -0.3), (2.4, -0.3), (3.2, 0)],
            "ParamBrowRY": [(0, 0), (0.8, -0.3), (2.4, -0.3), (3.2, 0)],
        },
    ),
    "Curious": (
        2.2,
        {
            "ParamAngleY": [(0, 0), (0.5, 18), (1.7, 18), (2.2, 0)],
            "ParamAngleZ": [(0, 0), (0.5, -18), (1.7, -18), (2.2, 0)],
            "ParamBodyAngleX": [(0, 0), (0.5, 5), (1.7, 5), (2.2, 0)],
            "ParamBodyAngleZ": [(0, 0), (0.5, -4), (1.7, -4), (2.2, 0)],
            "ParamEyeLOpen": [(0, 1), (0.5, 1.2), (1.7, 1.2), (2.2, 1)],
            "ParamEyeROpen": [(0, 1), (0.5, 1.2), (1.7, 1.2), (2.2, 1)],
            "ParamEyeBallY": [(0, 0), (0.5, 0.4), (1.7, 0.4), (2.2, 0)],
            "ParamBrowLY": [(0, 0), (0.5, 0.4), (1.7, 0.4), (2.2, 0)],
            "ParamBrowRY": [(0, 0), (0.5, 0.4), (1.7, 0.4), (2.2, 0)],
        },
    ),
    "Surprise": (
        1.0,
        {
            "ParamEyeLOpen": [(0, 1), (0.1, 2.0), (0.5, 2.0), (0.8, 1)],
            "ParamEyeROpen": [(0, 1), (0.1, 2.0), (0.5, 2.0), (0.8, 1)],
            "ParamMouthOpenY": [(0, 0), (0.1, 0.7), (0.5, 0.7), (0.8, 0)],
            "ParamAngleY": [(0, 0), (0.1, 8), (0.4, 8), (1.0, 0)],
            "ParamBodyAngleY": [(0, 0), (0.1, -3), (0.4, -3), (1.0, 0)],
            "ParamBreath": [(0, 0), (0.1, 0.9), (0.4, 0.9), (0.8, 0)],
            "ParamBrowLY": [(0, 0), (0.1, 0.7), (0.4, 0.7), (1.0, 0)],
            "ParamBrowRY": [(0, 0), (0.1, 0.7), (0.4, 0.7), (1.0, 0)],
        },
    ),
    "Lean": (
        2.4,
        {
            "ParamBodyLean": [(0, 0), (0.6, 7), (1.6, 7), (2.4, 0)],
            "ParamBodyAngleZ": [(0, 0), (0.6, -7), (1.6, -7), (2.4, 0)],
            "ParamBodyAngleX": [(0, 0), (0.6, 4), (1.6, 4), (2.4, 0)],
            "ParamAngleZ": [(0, 0), (0.6, 4), (1.6, 4), (2.4, 0)],
            "ParamAngleX": [(0, 0), (0.6, 6), (1.6, 6), (2.4, 0)],
            "ParamEyeBallX": [(0, 0), (0.6, 0.2), (1.6, 0.2), (2.4, 0)],
        },
    ),
    "Sway": (
        3.6,
        {
            "ParamBodyAngleZ": [(0, 0), (1.0, 6), (2.4, -6), (3.6, 0)],
            "ParamBodyAngleX": [(0, 0), (1.2, 3), (2.8, -3), (3.6, 0)],
            "ParamAngleZ": [(0, 0), (1.0, 4), (2.4, -4), (3.6, 0)],
            "ParamBreath": [(0, 0), (1.2, 0.5), (2.4, 0.2), (3.6, 0)],
        },
    ),
    "Bounce": (
        1.2,
        {
            "ParamBodyAngleY": [(0, 0), (0.2, -6), (0.5, 0), (0.8, -4), (1.2, 0)],
            "ParamBodyAngleX": [(0, 0), (0.2, 2), (0.5, 0), (0.8, 1), (1.2, 0)],
            "ParamBreath": [(0, 0), (0.2, 0.7), (0.5, 0.2), (0.8, 0.6), (1.2, 0)],
            "ParamProportion": [(0, 0), (0.2, 2), (0.5, 0), (0.8, 1), (1.2, 0)],
        },
    ),
    "Happy": (
        2.0,
        {
            "ParamEyeLSmile": [(0, 0), (0.3, 1), (1.5, 1), (2.0, 0)],
            "ParamEyeRSmile": [(0, 0), (0.3, 1), (1.5, 1), (2.0, 0)],
            "ParamCheek": [(0, 0), (0.3, 0.8), (1.5, 0.8), (2.0, 0)],
            "ParamMouthForm": [(0, 0), (0.3, 0.7), (1.5, 0.7), (2.0, 0)],
            "ParamAngleY": [(0, 0), (0.3, 6), (1.5, 6), (2.0, 0)],
            "ParamBodyAngleY": [(0, 0), (0.3, -3), (1.5, -3), (2.0, 0)],
            "ParamBreath": [(0, 0), (0.3, 0.8), (1.5, 0.8), (2.0, 0)],
        },
    ),
    "TurnLook": (
        2.8,
        {
            "ParamAngleX": [(0, 0), (0.6, -40), (0.9, -40), (1.5, 40), (1.8, 40), (2.4, 0), (2.8, 0)],
            "ParamBodyAngleX": [(0, 0), (0.6, -7), (0.9, -7), (1.5, 7), (1.8, 7), (2.4, 0), (2.8, 0)],
            "ParamAngleZ": [(0, 0), (0.6, -6), (0.9, -6), (1.5, 6), (1.8, 6), (2.4, 0), (2.8, 0)],
            "ParamEyeBallX": [(0, 0), (0.6, -1), (0.9, -1), (1.5, 1), (1.8, 1), (2.4, 0), (2.8, 0)],
        },
    ),
    "Stretch": (
        2.6,
        {
            "ParamBodyAngleX": [(0, 0), (0.8, -6), (1.6, -6), (2.6, 0)],
            "ParamBodyAngleY": [(0, 0), (0.8, -5), (1.6, -5), (2.6, 0)],
            "ParamProportion": [(0, 0), (0.8, 4), (1.6, 4), (2.6, 0)],
            "ParamBreath": [(0, 0), (0.8, 0.9), (1.6, 0.9), (2.6, 0)],
            "ParamEyeLOpen": [(0, 1), (0.8, 0.7), (1.6, 0.7), (2.6, 1)],
            "ParamEyeROpen": [(0, 1), (0.8, 0.7), (1.6, 0.7), (2.6, 1)],
            "ParamMouthOpenY": [(0, 0), (0.8, 0.3), (1.6, 0.3), (2.6, 0)],
        },
    ),
}


def normalize(points, duration):
    points = sorted((float(t), float(v)) for t, v in points)
    if not points:
        points = [(0.0, 0.0)]
    if points[0][0] > 0:
        points.insert(0, (0.0, points[0][1]))
    if points[-1][0] < duration:
        points.append((duration, points[-1][1]))
    return points


def build_curve(param, points, duration):
    lo, hi = RANGES[param]
    points = normalize([(t, min(hi, max(lo, v))) for t, v in points], duration)
    segments = [points[0][0], points[0][1]]
    for (t0, v0), (t1, v1) in zip(points, points[1:]):
        if t1 <= t0:
            continue
        c1 = t0 + (t1 - t0) / 3.0
        c2 = t0 + 2.0 * (t1 - t0) / 3.0
        segments.extend([1, c1, v0, c2, v1, t1, v1])
    return {"Target": "Parameter", "Id": param, "Segments": segments}


def build_motion(name):
    duration, curves = MOTIONS[name]
    built = [build_curve(param, points, duration) for param, points in curves.items()]
    segments = sum(len(curve["Segments"]) for curve in built)
    total_segments = sum((len(curve["Segments"]) - 2) // 7 for curve in built)
    total_points = sum(1 + 3 * ((len(curve["Segments"]) - 2) // 7) for curve in built)
    return {
        "Version": 3,
        "Meta": {
            "Duration": float(duration),
            "Fps": 30.0,
            "Loop": False,
            "AreBeziersRestricted": True,
            "CurveCount": len(built),
            "TotalSegmentCount": total_segments,
            "TotalPointCount": total_points,
            "UserDataCount": 0,
            "TotalUserDataSize": 0,
        },
        "Curves": built,
    }


def install(pack):
    pack = Path(pack)
    model_dirs = [pack / "model"] + [
        p for p in sorted((pack / "variants").glob("*")) if (p / "model.model3.json").is_file()
    ]
    for directory in model_dirs:
        for name in MOTIONS:
            filename = f"model.{name.lower()}.motion3.json"
            (directory / filename).write_text(
                json.dumps(build_motion(name), ensure_ascii=False, indent=2), encoding="utf-8"
            )
        model3_path = directory / "model.model3.json"
        model3 = json.loads(model3_path.read_text(encoding="utf-8"))
        motions = model3.setdefault("FileReferences", {}).setdefault("Motions", {})
        for name in MOTIONS:
            motions.setdefault(name, [{"File": f"model.{name.lower()}.motion3.json"}])
        model3_path.write_text(
            json.dumps(model3, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(directory, sorted(motions))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--pack", required=True)
    args = parser.parse_args()
    install(args.pack)