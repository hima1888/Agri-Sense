"""One-off: convert the multi-fruit EfficientNet-B0 TFLite model (MIT) to ONNX and verify it.

NOT part of the application. Run it in a separate, throwaway virtual environment:

    python -m venv /tmp/convert
    /tmp/convert/bin/pip install tensorflow-cpu tf2onnx onnx onnxruntime pillow numpy
    /tmp/convert/bin/python scripts/convert_fruit_effnet.py --tflite model.tflite --out backend/ml_models [--photos DIR]

Source: https://huggingface.co/thietnt/Fruit_Disease_EfficientNetB0 (model/EfficientNetB0_model.tflite,
17 fruit-photo classes for apple, guava, mango and pomegranate). Input: 224 x 224 RGB, raw 0-255, NHWC (the
Keras EfficientNet rescales inside the model). Output: softmax probabilities. tf2onnx converts it to ONNX
opset 17; the input is renamed to "pixel_values" to match the app. The script reports the largest difference
between the TFLite and ONNX outputs on random inputs and, with --photos, both answers for each photo.
"""

# ruff: noqa: E501  (usage text and report lines read better unwrapped)
import argparse
import subprocess
import sys
from pathlib import Path

import numpy as np
import onnx
import onnxruntime as ort
import tensorflow as tf
from PIL import Image


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tflite", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--labels", type=Path, help="EfficientNetB0_model_labels.txt")
    ap.add_argument("--photos", type=Path)
    a = ap.parse_args()
    raw = a.out / "fruit_effnet_raw.onnx"
    dst = a.out / "fruit_effnet_b0.onnx"
    cmd = [
        sys.executable,
        "-m",
        "tf2onnx.convert",
        "--tflite",
        str(a.tflite),
        "--output",
        str(raw),
        "--opset",
        "17",
    ]
    subprocess.run(cmd, check=True)  # noqa: S603  (fixed arguments)
    m = onnx.load(raw)
    old = m.graph.input[0].name
    for node in m.graph.node:
        node.input[:] = ["pixel_values" if x == old else x for x in node.input]
    m.graph.input[0].name = "pixel_values"
    onnx.checker.check_model(m)
    onnx.save(m, dst)
    raw.unlink()

    it = tf.lite.Interpreter(model_path=str(a.tflite))
    it.allocate_tensors()
    i0, o0 = it.get_input_details()[0], it.get_output_details()[0]
    sess = ort.InferenceSession(str(dst), providers=["CPUExecutionProvider"])

    def both(x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        it.set_tensor(i0["index"], x)
        it.invoke()
        return it.get_tensor(o0["index"])[0], sess.run(None, {"pixel_values": x})[0][0]

    rng = np.random.default_rng(0)
    t, o = both((rng.random((1, 224, 224, 3)) * 255).astype(np.float32))
    print(f"random input: max |TFLite - ONNX| = {np.abs(t - o).max():.4f}")
    labels = a.labels.read_text().split("\n") if a.labels else [str(i) for i in range(len(t))]
    for p in sorted(a.photos.iterdir()) if a.photos else []:
        x = np.asarray(Image.open(p).convert("RGB").resize((224, 224)), dtype=np.float32)[None]
        t, o = both(x)
        print(
            f"{p.name}: tflite {labels[int(t.argmax())]} {t.max():.3f} | onnx {labels[int(o.argmax())]} {o.max():.3f}"
        )


if __name__ == "__main__":
    main()
