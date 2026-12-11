import argparse
import json
import sys
from pathlib import Path

EXPRESSIONS = {
    "得意": {
        "file": "model.smug.exp3.json",
        "params": [
            ("ParamEyeLSmile", 0.8, "Overwrite"),
            ("ParamEyeRSmile", 0.5, "Overwrite"),
            ("ParamEyeLSquint", 0.1, "Add"),
            ("ParamEyeRSquint", 0.1, "Add"),
            ("ParamBrowLY", 0.2, "Add"),
            ("ParamBrowRY", 0.4, "Add"),
            ("ParamBrowLAngle", 0.3, "Add"),
            ("ParamBrowRAngle", 0.4, "Add"),
            ("ParamMouthForm", 0.6, "Overwrite"),
            ("ParamCheek", 0.3, "Add"),
            ("ParamEyeBallX", 0.2, "Overwrite"),
        ],
    },
    "疑惑": {
        "file": "model.confused.exp3.json",
        "params": [
            ("ParamBrowLY", 0.6, "Add"),
            ("ParamBrowRY", -0.2, "Add"),
            ("ParamBrowLAngle", 0.5, "Add"),
            ("ParamBrowRAngle", -0.2, "Add"),
            ("ParamEyeBallX", 0.4, "Overwrite"),
            ("ParamEyeBallY", 0.1, "Overwrite"),
            ("ParamMouthForm", -0.2, "Overwrite"),
            ("ParamEyeLOpen", 1.1, "Multiply"),
            ("ParamEyeROpen", 0.95, "Multiply"),
        ],
    },
    "嫌弃": {
        "file": "model.disgust.exp3.json",
        "params": [
            ("ParamEyeLSquint", 0.7, "Add"),
            ("ParamEyeRSquint", 0.3, "Add"),
            ("ParamEyeLSmile", 0.0, "Overwrite"),
            ("ParamEyeRSmile", 0.0, "Overwrite"),
            ("ParamBrowLY", -0.4, "Add"),
            ("ParamBrowRY", -0.2, "Add"),
            ("ParamBrowLAngle", -0.3, "Add"),
            ("ParamBrowRAngle", -0.1, "Add"),
            ("ParamMouthForm", -0.6, "Overwrite"),
            ("ParamEyeBallX", 0.4, "Overwrite"),
        ],
    },
    "兴奋": {
        "file": "model.excited.exp3.json",
        "params": [
            ("ParamEyeLSmile", 1.0, "Overwrite"),
            ("ParamEyeRSmile", 1.0, "Overwrite"),
            ("ParamEyeLOpen", 1.3, "Multiply"),
            ("ParamEyeROpen", 1.3, "Multiply"),
            ("ParamCheek", 0.9, "Add"),
            ("ParamMouthOpenY", 0.35, "Overwrite"),
            ("ParamMouthForm", 0.5, "Overwrite"),
            ("ParamBrowLY", 0.5, "Add"),
            ("ParamBrowRY", 0.5, "Add"),
            ("ParamBrowLAngle", 0.3, "Add"),
            ("ParamBrowRAngle", 0.3, "Add"),
        ],
    },
    "委屈": {
        "file": "model.aggrieved.exp3.json",
        "params": [
            ("ParamBrowLY", -0.6, "Add"),
            ("ParamBrowRY", -0.6, "Add"),
            ("ParamBrowLAngle", -0.5, "Add"),
            ("ParamBrowRAngle", -0.5, "Add"),
            ("ParamEyeLOpen", 0.8, "Multiply"),
            ("ParamEyeROpen", 0.8, "Multiply"),
            ("ParamEyeLSquint", 0.2, "Add"),
            ("ParamEyeRSquint", 0.2, "Add"),
            ("ParamMouthForm", -0.4, "Overwrite"),
            ("ParamCheek", 0.2, "Add"),
            ("ParamGloom", 0.3, "Add"),
        ],
    },
}


def build(name, spec):
    return {
        "Type": "Live2D Expression",
        "FadeInTime": 0.4,
        "FadeOutTime": 0.4,
        "Parameters": [
            {"Id": param, "Value": value, "Blend": blend}
            for param, value, blend in spec["params"]
        ],
    }


def install(pack):
    pack = Path(pack)
    dirs = [pack / "model"] + [
        p for p in sorted((pack / "variants").glob("*")) if (p / "model.model3.json").is_file()
    ]
    for directory in dirs:
        for name, spec in EXPRESSIONS.items():
            (directory / spec["file"]).write_text(
                json.dumps(build(name, spec), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        model3_path = directory / "model.model3.json"
        model3 = json.loads(model3_path.read_text(encoding="utf-8"))
        refs = model3.setdefault("FileReferences", {})
        expressions = refs.setdefault("Expressions", [])
        existing = {entry.get("Name") for entry in expressions}
        for name, spec in EXPRESSIONS.items():
            if name not in existing:
                expressions.append({"Name": name, "File": spec["file"]})
        model3_path.write_text(
            json.dumps(model3, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(directory, [entry.get("Name") for entry in expressions])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--pack", required=True)
    args = parser.parse_args()
    install(args.pack)