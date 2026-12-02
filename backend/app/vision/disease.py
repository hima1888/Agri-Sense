"""Leaf-disease screening with two community models, converted to ONNX (see docs/DISEASE_MODELS.md).

Rules (agreed in Phase 10; thresholds are untuned starting points from an 11-image smoke test):
1. The crop comes from the user or the zone, never from the model. Corn/potato/rice/wheat use the
   Crop ViT; crops the ViT lacks use PlantVillage MobileNetV2; anything else is refused.
2. If the model's top-1 over ALL its classes is another crop (or the ViT's "Invalid"), the answer
   is "cannot reliably identify". We never re-score within the chosen crop to force an answer.
3. A disease/healthy call needs top-1 >= 0.60 and a margin >= 0.20 over the second class;
   otherwise the result is "uncertain" with the candidates.
4. If the Phase 9 produce model recognises the photo as fruit/vegetable, it is refused as "not a leaf".
5. Results are "possible", with the model, its raw softmax confidence and limitations.
"""

# ruff: noqa: E501  (label tables and user-facing messages read better unwrapped)
from __future__ import annotations

import gc
import hashlib
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from app.vision import recognizer
from app.vision.recognizer import MODEL_DIR, BadImageError, ModelUnavailableError, decode, quality

MIN_TOP1 = 0.60
MIN_MARGIN = 0.20

# Each label: (crop key or None for "Invalid", disease name or None when healthy)
Label = tuple[str | None, str | None]


@dataclass(frozen=True)
class DiseaseModel:
    key: str
    name: str
    version: str
    file: str
    sha256: str
    source: str
    weights_source: str
    licence: str
    architecture: str
    preprocessing: str
    labels: list[Label]
    published_accuracy: str
    limitations: list[str] = field(default_factory=list)
    part: str = "leaf"  # what the photo must show: "leaf" or "fruit"
    resize: str = (
        "square"  # "square": straight to 224x224; "short256"/"short224": shortest edge, then centre crop 224
    )
    mean: tuple[float, float, float] = (0.5, 0.5, 0.5)
    std: tuple[float, float, float] = (0.5, 0.5, 0.5)
    pixels: str = "normalised"  # "normalised": /255 then (x - mean) / std, NCHW; "raw_nhwc": 0-255 RGB, NHWC
    resample: str = "bilinear"  # resize filter used by the model's own preprocessing
    output: str = "logits"  # "logits": softmax applied here; "probs": the model already outputs probabilities
    # Leaf photos are refused as "not a leaf" when the produce model names a fruit/vegetable at or above this
    # confidence. Field-trained models use 0.80: below that the produce model mostly mislabels real leaves
    # (measured on 60 real photos: wrong refusals at 24-65 %, correct ones at 84-97 %). The PlantVillage lab-photo
    # model keeps the strict 0.0 (any produce label), because on field photos it raises false alarms that this
    # gate stops (e.g. a healthy tomato field leaf called late blight at 77 %).
    leaf_gate: float = 0.80

    @property
    def path(self) -> Path:
        return MODEL_DIR / self.file

    @property
    def crops(self) -> list[str]:
        return sorted({c for c, _ in self.labels if c})


VIT = DiseaseModel(
    key="crop_vit",
    name="crop-leaf-diseases-vit",
    version="hf-wambugu71-onnx17",
    file="crop_leaf_vit.onnx",
    sha256="6a048bf3c18575aa5c844f9cd34624d308c024470480d120081196f6a7a60c00",
    source="https://huggingface.co/wambugu71/crop_leaf_diseases_vit",
    weights_source="model.safetensors (main)",
    licence="MIT per metadata (card text also says Apache 2.0)",
    architecture="ViT-tiny (patch 16, hidden 192, 12 layers), 5.53 M parameters",
    preprocessing="resize to 224x224 bilinear, /255, (x - 0.5) / 0.5",
    labels=[
        ("corn", "Common rust"),
        ("corn", "Gray leaf spot"),
        ("corn", None),
        (None, None),
        ("potato", "Early blight"),
        ("potato", None),
        ("potato", "Late blight"),
        ("rice", "Brown spot"),
        ("rice", None),
        ("rice", "Leaf blast"),
        ("wheat", "Brown rust"),
        ("wheat", None),
        ("wheat", "Yellow (stripe) rust"),
    ],
    published_accuracy="98 % self-reported on a 20 % split of its own (partly private) data; unverified",
    limitations=[
        "Its 'Invalid' class does not reliably reject non-leaf or other-crop photos.",
    ],
)

PLANTVILLAGE = DiseaseModel(
    key="plantvillage",
    name="plantvillage-mobilenet-v2",
    version="hf-linkanjarad-onnx17",
    file="plantvillage_mnv2.onnx",
    sha256="c5021fe9b56a4bde2b7c2feab0816c2ce9e576f6b210bb2df216dd7ec247cb5e",
    source="https://huggingface.co/linkanjarad/mobilenet_v2_1.0_224-plant-disease-identification",
    weights_source="model.safetensors from HF conversion-bot PR #2 (bit-identical to the pickle)",
    licence="'other' (unspecified)",
    architecture="MobileNetV2 1.0, 2.27 M parameters",
    preprocessing="shortest edge 256 bilinear (long side floored), centre crop 224, /255, (x - 0.5) / 0.5",
    resize="short256",
    leaf_gate=0.0,
    labels=[
        ("apple", "Apple scab"),
        ("apple", "Black rot"),
        ("apple", "Cedar apple rust"),
        ("apple", None),
        ("blueberry", None),
        ("cherry", "Powdery mildew"),
        ("cherry", None),
        ("corn", "Cercospora / gray leaf spot"),
        ("corn", "Common rust"),
        ("corn", "Northern leaf blight"),
        ("corn", None),
        ("grape", "Black rot"),
        ("grape", "Esca (black measles)"),
        ("grape", "Isariopsis leaf spot"),
        ("grape", None),
        ("orange", "Citrus greening (HLB)"),
        ("peach", "Bacterial spot"),
        ("peach", None),
        ("bell pepper", "Bacterial spot"),
        ("bell pepper", None),
        ("potato", "Early blight"),
        ("potato", "Late blight"),
        ("potato", None),
        ("raspberry", None),
        ("soybean", None),
        ("squash", "Powdery mildew"),
        ("strawberry", "Leaf scorch"),
        ("strawberry", None),
        ("tomato", "Bacterial spot"),
        ("tomato", "Early blight"),
        ("tomato", "Late blight"),
        ("tomato", "Leaf mold"),
        ("tomato", "Septoria leaf spot"),
        ("tomato", "Spider mites"),
        ("tomato", "Target spot"),
        ("tomato", "Yellow leaf curl virus"),
        ("tomato", "Mosaic virus"),
        ("tomato", None),
    ],
    published_accuracy="Conflicting: 95.41 % (model card) vs 78.58 % (repo eval_results.json), "
    "on PlantVillage lab photos",
    limitations=[
        "Trained on PlantVillage lab photos (single leaf, plain background); transfers poorly to field photos.",
    ],
)

ORANGE_FRUIT = DiseaseModel(
    key="orange_fruit",
    name="orange-fruit-disease-vit",
    version="hf-dima806-onnx17-int8",
    file="orange_fruit_vit_int8.onnx",
    sha256="6be1fcb22f55eec8ef6b0a62c8fbf75366671d9b2cb09175108478c564985ec7",
    source="https://huggingface.co/dima806/orange_fruit_disease_detection",
    weights_source="model.safetensors (main), ONNX opset 17, weights dynamically quantised to int8",
    licence="Apache-2.0",
    architecture="ViT-base (patch 16, hidden 768, 12 layers), 85.8 M parameters",
    preprocessing="resize to 224x224 bilinear, /255, (x - 0.5) / 0.5",
    labels=[("orange", "Citrus canker"), ("orange", None), ("orange", "Melanose")],
    published_accuracy="97.9 % self-reported on 3,600 images of its own dataset; unverified",
    limitations=[
        "Orange fruit photos only. It knows three answers (citrus canker, melanose, healthy) and has no "
        "'not an orange' class, so every photo gets one of the three.",
        "Weights compressed to int8 to fit the server; see docs/DISEASE_MODELS.md for the measured drift.",
    ],
    part="fruit",
)

# Multi-fruit model (apple, guava, mango, pomegranate FRUIT photos), converted by scripts/convert_fruit_effnet.py.
FRUIT_MULTI = DiseaseModel(
    key="fruit_effnet",
    name="fruit-disease-efficientnet-b0",
    version="hf-thietnt-tflite-onnx17",
    file="fruit_effnet_b0.onnx",
    sha256="cd3a66ac487aff370177a7d5da1c78aea972066d941a1a11e70db4c2b047e0e1",
    source="https://huggingface.co/thietnt/Fruit_Disease_EfficientNetB0",
    weights_source="model/EfficientNetB0_model.tflite (main), converted to ONNX opset 17 with tf2onnx",
    licence="MIT",
    architecture="EfficientNet-B0 (Keras), about 4 M parameters",
    preprocessing="resize to 224x224 bicubic, raw 0-255 RGB, NHWC (EfficientNet rescales inside the model)",
    labels=[
        ("apple", "Marssonina blotch"),
        ("apple", None),
        ("apple", "Fruit rot (black / bitter rot)"),
        ("apple", "Apple scab"),
        ("guava", "Anthracnose"),
        ("guava", "Fruit fly damage"),
        ("guava", None),
        ("mango", "Alternaria black spot"),
        ("mango", "Anthracnose"),
        ("mango", "Black mould rot (Aspergillus)"),
        ("mango", None),
        ("mango", "Stem-end rot (Lasiodiplodia)"),
        ("pomegranate", "Alternaria"),
        ("pomegranate", "Anthracnose"),
        ("pomegranate", "Bacterial Blight"),
        ("pomegranate", "Cercospora"),
        ("pomegranate", None),
    ],
    published_accuracy="88.6 % self-reported test accuracy (F1 88.5 %) on its own fruit-photo dataset; unverified",
    limitations=[
        "Fruit photos of apple, guava, mango and pomegranate only; it has no 'other fruit' class.",
        "Our check: the publisher's 6 sample photos were all right; of 3 independent disease photos, 2 were right "
        "(an apple black-rot close-up was called healthy).",
    ],
    part="fruit",
    pixels="raw_nhwc",
    resample="bicubic",
    output="probs",
)

# ixrbhii ConvNeXt-Small leaf models (CC BY 4.0), converted by scripts/convert_leaf_models.py.
# crop key -> (repo crop name, labels in model order, self-reported test accuracy, test photos)
_IX: dict[str, tuple[str, list[str], str, int]] = {
    "mango": (
        "mango",
        [
            "Anthracnose",
            "Bacterial Canker",
            "Cutting Weevil",
            "Die Back",
            "Gall Midge",
            "Healthy",
            "Powdery Mildew",
            "Sooty Mould",
        ],
        "99.8",
        0,
    ),
    "banana": (
        "banana",
        [
            "Bract Mosaic Virus Disease",
            "Healthy",
            "Insect Pest Damage",
            "Moko Disease",
            "Yellow Sigatoka Disease",
            "Black Streak",
            "Bunchy Top",
            "Cordana Spot",
            "Fruit Anthracnose",
            "Panama Disease (Fusarium Wilt)",
        ],
        "98.8",
        748,
    ),
    "guava": (
        "guava",
        [
            "Healthy",
            "Rust / Leaf Spot",
            "Tea Mosquito Bug / Thrips",
            "Anthracnose",
            "Multiple Diseases",
            "YLD",
        ],
        "100.0",
        1345,
    ),
    "papaya": (
        "papaya",
        [
            "Anthracnose",
            "Bacterial Spot",
            "Leaf Curl",
            "Healthy",
            "Mealybug",
            "Mite Disease",
            "Mosaic",
            "Ringspot",
        ],
        "97.1",
        0,
    ),
    "pomegranate": (
        "pomegranate",
        ["Alternaria", "Anthracnose", "Bacterial Blight", "Cercospora", "Healthy"],
        "99.2",
        638,
    ),
    "lemon": (
        "citrus",
        [
            "Bacterial Blight",
            "Black Spot",
            "Canker",
            "Dry Leaf",
            "Healthy",
            "Leaf Curl Virus",
            "Sooty Mould",
            "Spider Mites",
        ],
        "99.5",
        0,
    ),
    "brinjal": (
        "brinjal",
        [
            "Begomovirus",
            "Verticillium Wilt",
            "Nutrient Deficiency",
            "Shoot and Fruit Borer",
            "MIT/EB Pest Damage",
            "Healthy",
            "Cercospora Spot",
            "Phomopsis Fruit Rot",
        ],
        "98.0",
        0,
    ),
    "okra": (
        "okra",
        [
            "Alternaria Leaf Spot",
            "Cercospora Leaf Spot",
            "Downy Mildew",
            "Healthy",
            "Leaf Curl Virus",
            "Phyllosticta Leaf Spot",
        ],
        "97.5",
        0,
    ),
    "cucumber": (
        "cucumber",
        [
            "Angular Leaf Spot",
            "Anthracnose",
            "Bacterial Wilt",
            "Downy Mildew",
            "Gummy Stem Blight",
            "Healthy",
            "Nutrient Deficiency",
            "Powdery Mildew",
        ],
        "97.9",
        819,
    ),
    "bitter gourd": (
        "bitter-gourd",
        ["Downy Mildew", "Fusarium Wilt", "Healthy", "Mosaic Virus", "Nutrient Deficiency"],
        "94.9",
        0,
    ),
    "bottle gourd": (
        "bottle-gourd",
        [
            "Alternaria Leaf Blight",
            "Anthracnose",
            "Downy Mildew",
            "Healthy",
            "Mosaic Virus",
            "Nutrient Deficiency",
        ],
        "92.8",
        0,
    ),
    "watermelon": ("watermelon", ["Anthracnose", "Downy Mildew", "Healthy", "Mosaic Virus"], "100.0", 0),
    # Field-trained models that replaced PlantVillage / the crop ViT for these crops after a real-photo comparison
    # (docs/DISEASE_MODELS.md): they answered more real field photos correctly and refused fewer.
    "apple": (
        "apple",
        ["Apple Scab & Rust", "Gray Spot", "Apple Scab", "Brown Spot", "Alternaria Leaf Spot", "Healthy",
         "Marssonina Blotch", "Root Rot / Collar Rot"],
        "99.2",
        2308,
    ),
    "grape": (
        "grape",
        ["Anthracnose", "Bacterial Rot", "Black Rot", "Brown Spot", "Downy Mildew", "Esca Black Measles", "Healthy",
         "Leaf Blight", "Mites", "Powdery Mildew", "Shot Hole"],
        "94.0",
        1461,
    ),
    "corn": (
        "maize",
        ["Common Rust", "Fall Armyworm", "Grasshopper Damage", "Gray Leaf Spot", "Healthy", "Holcus Leaf Spot",
         "Leaf Beetle", "Lethal Necrosis", "Streak Virus", "Northern Leaf Blight", "Smut"],
        "92.9",
        1281,
    ),
    "peach": ("peach", ["Bacterial Spot", "Brown Rot", "Healthy", "Leaf Curl"], "98.2", 284),
    "potato": ("potato", ["Early Blight", "Healthy", "Late Blight"], "96.0", 247),
}  # fmt: skip
IX_SHA256: dict[str, str] = {  # checksums of the converted files
    "banana": "035b51739236d76ee5488b227a80992d3e3855fc408889ad8ecb41a716d4c5de",
    "bitter_gourd": "41d3db7d5864de6fb8ddaae94f115e6980f6f9e2179fa0e5b95470e82a67eb30",
    "bottle_gourd": "7428a4c7786bffefa737edfa7e1655452db8418e484e0eadc1ebf7757f727e2c",
    "brinjal": "a094bb86a6e219c007f429d481da7f009ebcbca7dea36b3e474946777a2e489b",
    "citrus": "a26f1fcc894000a89c54e997fd165e2e94847d0a63f653becdc52dee6b36850b",
    "cucumber": "f7062585cf1bacbed95ff1725f4f4f6be1e9d2473a4d280f66f51844c312f507",
    "guava": "486a4a81b17ce833d802e03a3c0977ebd3a2efcbc0385cd1bfec3e187cd9eed5",
    "mango": "2d0681a6e4f5c960d06ccea805d9a4844239a0e464bb112c5420379fa210192a",
    "okra": "f9aca05e34c6754e21c3ccac9085b6a4d9ef7e2ca00b713ff76b8b1bab294c0b",
    "papaya": "d40d0917c73d03f54ccc9498140a899fbb9f19c3ca48aa5fb7a6473fef75ab28",
    "pomegranate": "93d7fa90628b31f6183b029273911db5dd5b7eb17c954731232f2af97a440fbe",
    "watermelon": "9ee68dc9e1f9e0c931768b226436a5d6c614d4c0b30a958ccf891c7815862cdc",
    "apple": "6375cc490d6697369c419946d1b2ee5f58032ce7587d643a474ea27fef3d4908",
    "grape": "e009f8d4c7d9bcf34da69b75a54b77582e734357560978895fa38122f97413e6",
    "maize": "e09642e1beec4f64dbc3659005dd35bb6bcfe21841d154775926465bdfd57dcc",
    "peach": "1b92324e11bafd2208b139e805d7c2c2d27d76f4d57e9785ac1b2ea41cb4a06f",
    "potato": "17da303c62a9df7e7b77d64ff2f3b38bb124aa112291f41fad1dbcbaaa069aa8",
}


def _ix_model(crop: str) -> DiseaseModel:
    repo, labels, acc, n = _IX[crop]
    slug = repo.replace("-", "_")
    return DiseaseModel(
        key=f"leaf_{slug}",
        name=f"{repo}-disease-convnext",
        version="hf-ixrbhii-onnx17-int8",
        file=f"leaf_{slug}_int8.onnx",
        sha256=IX_SHA256.get(slug, ""),
        source=f"https://huggingface.co/ixrbhii/{repo}-disease-convnext",
        weights_source="model.safetensors (main, half precision), ONNX opset 17, weights quantised to int8",
        licence="CC BY 4.0 (credit: ixrbhii on Hugging Face)",
        architecture="ConvNeXt-Small (timm convnext_small), 49.5 M parameters",
        preprocessing="shortest edge 224 bilinear, centre crop 224, /255, ImageNet mean/std",
        labels=[(crop, None if lbl == "Healthy" else lbl) for lbl in labels],
        published_accuracy=f"{acc} % self-reported on held-out photos from its own datasets{f' ({n:,} photos)' if n else ''}; unverified",
        limitations=[
            "Trained on photos from public datasets; field photos usually score lower than the published accuracy.",
            "Single-crop model: it has no 'other crop' class, so a leaf of another crop still gets one of its answers.",
        ],
        resize="short224",
        mean=(0.485, 0.456, 0.406),
        std=(0.229, 0.224, 0.225),
    )


MODELS = {m.key: m for m in (VIT, PLANTVILLAGE, ORANGE_FRUIT, FRUIT_MULTI)}
IX_MODELS = {c: _ix_model(c) for c in _IX}
MODELS.update({m.key: m for m in IX_MODELS.values()})
FRUIT_MODELS = {c: m for m in (ORANGE_FRUIT, FRUIT_MULTI) for c in m.crops}
PARTS = ("leaf", "fruit")
CROP_ALIASES = {
    "maize": "corn", "capsicum": "bell pepper", "sweet pepper": "bell pepper", "paddy": "rice",
    "eggplant": "brinjal", "aubergine": "brinjal", "lady finger": "okra", "bhindi": "okra",
    "karela": "bitter gourd", "lauki": "bottle gourd", "citrus": "lemon",
}  # fmt: skip

# How the crop list is grouped in the app.
CROP_GROUPS: dict[str, str] = {
    **{
        c: "fruit"
        for c in (
            "apple",
            "banana",
            "blueberry",
            "cherry",
            "grape",
            "guava",
            "lemon",
            "mango",
            "orange",
            "papaya",
            "peach",
            "pomegranate",
            "raspberry",
            "strawberry",
        )
    },
    **{
        c: "vegetable"
        for c in (
            "bell pepper",
            "bitter gourd",
            "bottle gourd",
            "brinjal",
            "cucumber",
            "okra",
            "potato",
            "squash",
            "tomato",
            "watermelon",
        )
    },
    **{c: "field" for c in ("corn", "rice", "soybean", "wheat")},
}

# Fruit gate: ImageNet produce labels that diseased or unfamiliar round fruit is often mistaken for. For the
# multi-fruit model's crops these say nothing about the fruit, so they are not grounds to refuse the photo
# (measured: healthy guava -> "fig", apple -> "pomegranate", mango -> "apple (Granny Smith)", rotten apple ->
# "spaghetti squash"). The orange model keeps the strict rule: any other produce label is refused.
FRUIT_LOOKALIKES = frozenset(
    {
        "fig",
        "custard apple",
        "jackfruit",
        "pomegranate",
        "apple (Granny Smith)",
        "spaghetti squash",
        "acorn squash",
        "butternut squash",
    }
)


def fruit_labels_ok(crop: str) -> frozenset[str]:
    """Produce-recognizer labels that do not contradict the chosen fruit."""
    if crop == "orange":
        return frozenset({"orange"})
    return FRUIT_LOOKALIKES | {crop}


COMMON_LIMITATIONS = [
    "Screening aid only, not a diagnosis. Confirm with an agronomist or extension officer before any treatment.",
    "Community fine-tuned model; accuracy on field photos has not been measured. In our 11-image smoke "
    "test neither model identified any of 5 field photos correctly.",
    "Confidence is the model's uncalibrated softmax probability; wrong answers at 70 to 100 % were observed.",
    "Thresholds (top-1 >= 60 %, margin >= 20 points) are untuned starting points.",
]


def normalise_crop(name: str | None) -> str | None:
    if not name:
        return None
    n = name.strip().lower()
    return CROP_ALIASES.get(n, n)


def model_for_crop(crop: str, part: str = "leaf") -> DiseaseModel | None:
    """Fruit: the fruit model for that crop. Leaf: the crop's own field-trained model if there is one, else the ViT
    for the crops it covers, else PlantVillage."""
    if part == "fruit":
        return FRUIT_MODELS.get(crop)
    if crop in IX_MODELS:
        return IX_MODELS[crop]
    if crop in VIT.crops:
        return VIT
    if crop in PLANTVILLAGE.crops:
        return PLANTVILLAGE
    return None


def supported_fruits() -> dict[str, str]:
    return {c: m.key for c, m in sorted(FRUIT_MODELS.items())}


def supported_crops() -> dict[str, str]:
    return {
        c: (m.key if (m := model_for_crop(c)) else "")
        for c in sorted(set(VIT.crops) | set(PLANTVILLAGE.crops) | set(IX_MODELS))
    }


# ------------------------------------------------------------------ inference
_lock = threading.Lock()
_sessions: OrderedDict[str, Any] = OrderedDict()
MAX_LOADED = 2  # keep memory within a 512 MB server: the least recently used model is unloaded first


def model_available(m: DiseaseModel) -> bool:
    return m.path.is_file()


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _session(m: DiseaseModel) -> Any:
    with _lock:
        if m.key not in _sessions:
            if not model_available(m):
                raise ModelUnavailableError(
                    f"Disease model {m.name} is not installed. See docs/DISEASE_MODELS.md (scripts/convert_disease_models.py)."
                )
            if _file_sha256(m.path) != m.sha256:
                raise ModelUnavailableError(f"Disease model {m.name} failed its checksum; reinstall it.")
            import onnxruntime as ort  # type: ignore[import-untyped]

            opts = ort.SessionOptions()
            opts.log_severity_level = 3
            opts.enable_cpu_mem_arena = False  # give memory back when a model is unloaded
            while len(_sessions) >= MAX_LOADED:
                _sessions.popitem(last=False)
                gc.collect()
            _sessions[m.key] = ort.InferenceSession(str(m.path), opts, providers=["CPUExecutionProvider"])
        _sessions.move_to_end(m.key)
        return _sessions[m.key]


def preprocess(m: DiseaseModel, img: Image.Image) -> np.ndarray:
    """Matches each model's own image processor (Hugging Face or timm)."""
    if m.resize == "square":
        filt = Image.Resampling.BICUBIC if m.resample == "bicubic" else Image.Resampling.BILINEAR
        img = img.resize((224, 224), filt)
    else:
        size = 256 if m.resize == "short256" else 224
        w, h = img.size
        if m.resize == "short256":  # HF processor floors the long side
            nw, nh = (size, int(size * h / w)) if w <= h else (int(size * w / h), size)
        else:  # timm rounds it
            nw, nh = (
                (size, max(size, round(size * h / w))) if w <= h else (max(size, round(size * w / h)), size)
            )
        img = img.resize((nw, nh), Image.Resampling.BILINEAR)
        left, top = (nw - 224) // 2, (nh - 224) // 2
        img = img.crop((left, top, left + 224, top + 224))
    if m.pixels == "raw_nhwc":
        return np.asarray(np.asarray(img, dtype=np.float32)[None], dtype=np.float32)
    a = np.asarray(img, dtype=np.float32) / 255.0
    mean, std = np.asarray(m.mean, dtype=np.float32), np.asarray(m.std, dtype=np.float32)
    return np.asarray(((a - mean) / std).transpose(2, 0, 1)[None], dtype=np.float32)


def run(m: DiseaseModel, img: Image.Image) -> np.ndarray:
    out = _session(m).run(None, {"pixel_values": preprocess(m, img)})[0][0]
    if m.output == "probs":
        return np.asarray(out / out.sum(), dtype=np.float64)
    logits = out
    e = np.exp(logits - np.max(logits))
    return np.asarray(e / e.sum())


def label_text(m: DiseaseModel, i: int) -> str:
    crop, disease = m.labels[i]
    if crop is None:
        return "Not a recognisable crop leaf (model's 'Invalid' class)"
    return f"{crop.capitalize()}: {disease or 'healthy'}"


def lesion_area(img: Image.Image) -> float | None:
    """HEURISTIC share of leaf-coloured pixels that are discoloured (brown/yellow), in %.

    Leaf pixels: not near-white/near-black background and reasonably saturated. Discoloured: hue
    outside the green band. Not a measured severity; fails on busy backgrounds and non-green leaves.
    """
    hsv = np.asarray(img.convert("RGB").resize((224, 224)).convert("HSV"), dtype=np.float32)
    h, s, v = hsv[..., 0] * 360 / 255, hsv[..., 1] / 255, hsv[..., 2] / 255
    leaf = (s > 0.18) & (v > 0.15) & (v < 0.97)
    n_leaf = int(leaf.sum())
    if n_leaf < 224 * 224 * 0.05:
        return None
    green = (h >= 65) & (h <= 170)
    return round(int((leaf & ~green).sum()) / n_leaf * 100, 1)


def severity_from_area(area: float | None) -> str:
    if area is None:
        return "low"
    return "low" if area < 10 else "moderate" if area < 30 else "high"


# ------------------------------------------------------------------ screening
def screen(data: bytes, crop_name: str | None, part: str = "leaf") -> dict[str, Any]:
    if part not in PARTS:
        raise ValueError(f"part must be one of {PARTS}")
    crop = normalise_crop(crop_name)
    img = decode(data)
    checks: list[dict[str, Any]] = []
    base: dict[str, Any] = {
        "part": part,
        "crop": crop,
        "model": None,
        "outcome": "cannot_identify",
        "label": None,
        "disease": None,
        "is_healthy": None,
        "confidence": None,
        "margin": None,
        "candidates": [],
        "checks": checks,
        "quality": quality(img, recognizer.preprocess(img)),
        "affected_area_pct": None,
        "severity": None,
        "image_sha256": hashlib.sha256(data).hexdigest(),
        "image_size": list(img.size),
    }

    def done(reason: str, limitations: list[str] | None = None) -> dict[str, Any]:
        base["reason"] = reason
        base["limitations"] = (limitations or []) + COMMON_LIMITATIONS
        return base

    # Rule 1: route by the supplied crop.
    if crop is None:
        checks.append(
            {
                "rule": "crop_known",
                "passed": False,
                "detail": "No crop given and the zone has no active crop.",
            }
        )
        return done("Choose the crop in the photo; the models cannot be trusted to tell crops apart.")
    m = model_for_crop(crop, part)
    checks.append({"rule": "crop_supported", "passed": m is not None,
                   "detail": f"{crop} {part} -> {m.name if m else 'no model covers this'}"})  # fmt: skip
    if m is None:
        base["outcome"] = "unsupported_crop"
        listed = ", ".join(supported_fruits() if part == "fruit" else supported_crops())
        plural = "leaves" if part == "leaf" else "fruits"
        return done(f"No installed model checks {crop} {plural}. Supported for {plural}: {listed}.")
    base["model"] = {"key": m.key, "name": m.name, "version": m.version}

    produce = recognizer.recognize(data, explain=False)
    is_produce = produce["outcome"] == "recognized"
    seen = f"produce model: {produce['label']} {produce['confidence']:.0%}" if is_produce else ""
    if part == "leaf":
        # Rule 4: produce photos are not leaves (how sure the produce model must be depends on the model).
        refuse = is_produce and float(produce["confidence"]) >= m.leaf_gate
        detail = seen or "produce model did not recognise fruit/vegetable"
        if is_produce and not refuse:
            detail += f" (below the {m.leaf_gate:.0%} needed to refuse a leaf photo)"
        checks.append({"rule": "looks_like_leaf", "passed": not refuse, "detail": detail})
        if refuse:
            base["outcome"] = "not_a_leaf"
            return done(
                f"The photo looks like {produce['label']} (produce), not a leaf. Photograph a single affected leaf."
            )
    else:
        # Rule 4 (fruit): refuse when the produce model confidently sees a different fruit or vegetable.
        other = is_produce and produce["label"] not in fruit_labels_ok(crop)
        checks.append({"rule": "looks_like_chosen_fruit", "passed": not other,
                       "detail": seen or "produce model named no fruit (diseased fruit often is not recognised)"})  # fmt: skip
        if other:
            base["outcome"] = "not_a_leaf"
            return done(f"The photo looks like {produce['label']}, not {crop}. Photograph one {crop} fruit.")

    probs = run(m, img)
    order = [int(i) for i in np.argsort(probs)[::-1]]
    top, second = order[0], order[1]
    base["candidates"] = [
        {"label": label_text(m, i), "crop": m.labels[i][0], "disease": m.labels[i][1],
         "is_healthy": m.labels[i][0] is not None and m.labels[i][1] is None, "confidence": round(float(probs[i]), 4)}
        for i in order[:5]
    ]  # fmt: skip
    top_crop, top_disease = m.labels[top]
    p1, margin = float(probs[top]), float(probs[top] - probs[second])
    base["confidence"], base["margin"] = round(p1, 4), round(margin, 4)

    # Rule 2: the model's own top-1 must be the chosen crop.
    same_crop = top_crop == crop
    checks.append({"rule": "model_agrees_on_crop", "passed": same_crop,
                   "detail": f"model top-1: {label_text(m, top)} {p1:.1%}"})  # fmt: skip
    if not same_crop:
        article = "an" if (top_crop or "")[:1] in "aeiou" else "a"
        why = "the model's 'Invalid' class" if top_crop is None else f"{article} {top_crop} class"
        return done(f"Cannot reliably identify: the model's top answer is {why}, not {crop}.")

    # Rule 3: confidence and margin.
    ok_conf, ok_margin = p1 >= MIN_TOP1, margin >= MIN_MARGIN
    checks.append({"rule": "confidence", "passed": ok_conf, "detail": f"{p1:.1%} (need >= {MIN_TOP1:.0%})"})
    checks.append({"rule": "margin", "passed": ok_margin,
                   "detail": f"{margin * 100:.1f} points over the 2nd class (need >= {MIN_MARGIN * 100:.0f})"})  # fmt: skip
    base["label"] = label_text(m, top)
    base["disease"] = top_disease
    base["is_healthy"] = top_disease is None
    if not (ok_conf and ok_margin):
        base["outcome"] = "uncertain"
        return done("Uncertain: confidence or margin too low. See the candidates.", m.limitations)

    base["outcome"] = "possible_healthy" if top_disease is None else "possible_disease"
    if top_disease is not None and part == "leaf":
        base["affected_area_pct"] = lesion_area(img)
        base["severity"] = severity_from_area(base["affected_area_pct"])
    elif top_disease is not None:
        base["severity"] = "low"  # not estimated: the leaf colour heuristic does not apply to fruit
    else:
        base["severity"] = "none"
    extra = list(m.limitations)
    if top_disease is not None and part == "fruit":
        extra.append("Severity is not estimated for fruit photos; 'low' is stored only as a placeholder.")
    elif top_disease is not None:
        extra.append(
            "Affected area is a colour heuristic (non-green share of leaf pixels), not a measured severity."
        )
    return done("Passed all checks. Treat as a possible finding to confirm, not a diagnosis.", extra)


def models_info() -> list[dict[str, Any]]:
    return [
        {
            "key": m.key, "name": m.name, "version": m.version, "available": model_available(m),
            "source": m.source, "weights_source": m.weights_source, "licence": m.licence,
            "architecture": m.architecture, "preprocessing": m.preprocessing, "input": [1, 3, 224, 224],
            "crops": m.crops, "classes": [label_text(m, i) for i in range(len(m.labels))],
            "used_for": [c for c, k in (supported_fruits() if m.part == "fruit" else supported_crops()).items() if k == m.key],
            "part": m.part,
            "published_accuracy": m.published_accuracy, "limitations": m.limitations,
        }
        for m in MODELS.values()
    ]  # fmt: skip


__all__ = [
    "BadImageError",
    "ModelUnavailableError",
    "models_info",
    "screen",
    "supported_crops",
    "supported_fruits",
]
