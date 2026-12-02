"""Leaf-disease screening: routing and fallback rules (controlled probabilities) and the API (real models)."""

import hashlib
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.core.config import get_settings
from app.vision import disease, recognizer
from tests.api.helpers import V1, err, make_zone, ok
from tests.conftest import ClientFor

FIX = Path(__file__).parents[1] / "fixtures"
CORN = (FIX / "corn_rust_field.jpg").read_bytes()
WHEAT = (FIX / "wheat_leaf_rust_field.jpg").read_bytes()
POTATO = (FIX / "potato_late_blight_field.jpg").read_bytes()
BANANA = (FIX / "banana.jpg").read_bytes()
ORANGE_CANKER = (FIX / "orange_citrus_canker_fruit.jpg").read_bytes()
ORANGE_HEALTHY = (FIX / "orange_healthy_fruit.jpg").read_bytes()
APPLE_ROT = (FIX / "apple_rot_fruit.jpg").read_bytes()
GUAVA_FLY = (FIX / "guava_fruitfly_fruit.jpg").read_bytes()
needs_models = pytest.mark.skipif(
    not (disease.model_available(disease.VIT) and disease.model_available(disease.PLANTVILLAGE)),
    reason="disease models not installed (docs/DISEASE_MODELS.md)",
)


def probs_for(m: disease.DiseaseModel, spec: dict[tuple[str | None, str | None], float]) -> np.ndarray:
    p = np.full(len(m.labels), 0.0)
    for lbl, v in spec.items():
        p[m.labels.index(lbl)] = v
    rest = (1 - p.sum()) / max(1, (p == 0).sum())
    return np.where(p == 0, rest, p)


@pytest.fixture
def fake_run(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Replace inference with chosen probabilities; also mark the photo as not-produce."""
    state: dict[str, Any] = {}
    monkeypatch.setattr(
        disease, "run", lambda m, img: (state.setdefault("models", []).append(m.key), state["p"](m))[1]
    )
    monkeypatch.setattr(
        recognizer,
        "recognize",
        lambda data, explain=True: {"outcome": "unsupported", "label": None, "confidence": 0},
    )
    return state


# --- routing ------------------------------------------------------------------------
def test_routing_prefers_the_crops_own_field_model_then_vit_then_plantvillage() -> None:
    for crop, key in (("apple", "leaf_apple"), ("grape", "leaf_grape"), ("corn", "leaf_maize"),
                      ("peach", "leaf_peach"), ("potato", "leaf_potato")):  # fmt: skip
        m = disease.model_for_crop(crop)
        assert m is not None and m.key == key and m.leaf_gate == 0.80
    assert disease.model_for_crop("rice") is disease.VIT  # its field model did worse on real photos
    assert disease.model_for_crop("wheat") is disease.VIT
    assert disease.model_for_crop("tomato") is disease.PLANTVILLAGE  # likewise
    assert disease.PLANTVILLAGE.leaf_gate == 0.0
    assert disease.model_for_crop("kiwi") is None
    assert disease.normalise_crop("Maize") == "corn" and disease.normalise_crop(" Paddy ") == "rice"


def test_preprocessing_shapes_and_normalisation() -> None:
    img = Image.new("RGB", (640, 300), (255, 0, 0))
    for m in (disease.VIT, disease.PLANTVILLAGE, disease.ORANGE_FRUIT, disease.IX_MODELS["mango"]):
        x = disease.preprocess(m, img)
        assert x.shape == (1, 3, 224, 224) and x.dtype == np.float32
        hi, lo = (1 - m.mean[0]) / m.std[0], (0 - m.mean[1]) / m.std[1]
        assert x[0, 0].max() == pytest.approx(hi, rel=1e-5) and x[0, 1].min() == pytest.approx(lo, rel=1e-5)


def test_label_tables_match_model_outputs() -> None:
    assert len(disease.VIT.labels) == 13 and disease.VIT.labels[3] == (None, None)  # "Invalid"
    assert len(disease.PLANTVILLAGE.labels) == 38 and disease.PLANTVILLAGE.labels[37] == ("tomato", None)


# --- decision rules (controlled probabilities) --------------------------------------
def test_confident_answer_for_chosen_crop_is_a_possible_disease(fake_run: Any) -> None:
    fake_run["p"] = lambda m: probs_for(m, {("tomato", "Early blight"): 0.9})
    r = disease.screen(CORN, "tomato")
    assert fake_run["models"] == ["plantvillage"]
    assert (r["outcome"], r["label"], r["is_healthy"]) == ("possible_disease", "Tomato: Early blight", False)
    assert r["severity"] in ("low", "moderate", "high") and r["model"]["key"] == "plantvillage"
    assert all(c["passed"] for c in r["checks"])
    assert any("not a diagnosis" in lim for lim in r["limitations"])


def test_healthy_answer(fake_run: Any) -> None:
    fake_run["p"] = lambda m: probs_for(m, {("rice", None): 0.95})
    r = disease.screen(CORN, "rice")
    assert (r["outcome"], r["severity"], r["affected_area_pct"]) == ("possible_healthy", "none", None)


def test_model_naming_another_crop_is_refused_not_rescored(fake_run: Any) -> None:
    # The tomato-as-potato failure seen in the smoke test.
    fake_run["p"] = lambda m: probs_for(m, {("potato", "Early blight"): 0.99})
    r = disease.screen(CORN, "rice")  # the crop ViT also knows potato classes
    assert r["outcome"] == "cannot_identify" and r["label"] is None
    assert "potato class" in r["reason"]


def test_invalid_class_is_refused(fake_run: Any) -> None:
    fake_run["p"] = lambda m: probs_for(m, {(None, None): 0.7})
    r = disease.screen(CORN, "wheat")
    assert r["outcome"] == "cannot_identify" and "Invalid" in r["reason"]


@pytest.mark.parametrize(("top", "second"), [(0.55, 0.10), (0.62, 0.45)])
def test_low_confidence_or_small_margin_is_uncertain(fake_run: Any, top: float, second: float) -> None:
    fake_run["p"] = lambda m: probs_for(m, {("rice", "Brown spot"): top, ("rice", "Leaf blast"): second})
    r = disease.screen(CORN, "rice")
    assert r["outcome"] == "uncertain" and r["label"] == "Rice: Brown spot" and r["severity"] is None
    assert r["candidates"][1]["label"] == "Rice: Leaf blast"


def test_missing_or_unsupported_crop(fake_run: Any) -> None:
    fake_run["p"] = lambda m: probs_for(m, {})
    assert disease.screen(CORN, None)["outcome"] == "cannot_identify"
    r = disease.screen(CORN, "kiwi")
    assert r["outcome"] == "unsupported_crop" and "Supported for leaves:" in r["reason"]
    assert "models" not in fake_run  # no model was run


def test_lesion_area_heuristic() -> None:
    img = Image.new("RGB", (200, 200), (40, 140, 40))
    img.paste((140, 90, 30), (0, 0, 100, 100))  # brown quarter
    assert disease.lesion_area(img) == pytest.approx(25, abs=1)
    assert disease.lesion_area(Image.new("RGB", (200, 200), (255, 255, 255))) is None


def test_checksum_mismatch_is_reported(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    bad = tmp_path / "x.onnx"
    bad.write_bytes(b"not the model")
    m = disease.DiseaseModel(**{**disease.VIT.__dict__, "key": "tmp", "file": str(bad)})
    monkeypatch.setattr(disease, "MODEL_DIR", tmp_path)
    with pytest.raises(recognizer.ModelUnavailableError, match="checksum"):
        disease._session(m)
    assert hashlib.sha256(b"not the model").hexdigest() != m.sha256


# --- real models ---------------------------------------------------------------------
@needs_models
def test_real_models_on_field_photos_and_produce() -> None:
    # Known, documented behaviour (docs/DISEASE_MODELS.md): the field corn-rust photo is "uncertain" with
    # the maize model (the old ViT called it gray leaf spot at 92 %); the potato late-blight photo is found;
    # a wheat leaf-rust photo is refused; a banana is "not a leaf".
    corn = disease.screen(CORN, "corn")
    assert corn["outcome"] == "uncertain" and corn["model"]["key"] == "leaf_maize"
    potato = disease.screen(POTATO, "potato")
    assert (potato["outcome"], potato["label"]) == ("possible_disease", "Potato: Late Blight")
    assert disease.screen(WHEAT, "wheat")["outcome"] == "cannot_identify"
    assert disease.screen(BANANA, "rice")["outcome"] == "not_a_leaf"


@pytest.mark.parametrize(("crop", "confidence", "refused"), [
    ("grape", 0.65, False),  # field model: a weak produce label no longer refuses a leaf
    ("grape", 0.85, True),  # a confident one still does
    ("tomato", 0.35, True),  # PlantVillage keeps the strict gate (prevents false alarms on field photos)
])  # fmt: skip
def test_leaf_gate_depends_on_the_model(
    fake_run: Any, monkeypatch: pytest.MonkeyPatch, crop: str, confidence: float, refused: bool
) -> None:
    monkeypatch.setattr(
        recognizer,
        "recognize",
        lambda data, explain=True: {"outcome": "recognized", "label": "fig", "confidence": confidence},
    )
    fake_run["p"] = lambda m: probs_for(m, {(crop, None): 0.9})
    r = disease.screen(CORN, crop)
    assert (r["outcome"] == "not_a_leaf") is refused
    leaf = r["checks"][1]
    assert leaf["rule"] == "looks_like_leaf" and leaf["passed"] is not refused
    assert ("below the 80% needed" in leaf["detail"]) is (not refused)


@pytest.fixture(autouse=True)
def uploads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(get_settings(), "upload_dir", tmp_path)
    return tmp_path


@pytest.fixture
def farm(api: TestClient) -> dict[str, Any]:
    f: dict[str, Any] = ok(api.post(f"{V1}/farms", json={"name": "Disease Farm", "timezone": "UTC"}), 201)
    return f


def screen(client: TestClient, farm_id: int, data: bytes, **form: Any) -> Any:
    files = {"file": ("leaf.jpg", data, "image/jpeg")}
    return client.post(f"{V1}/farms/{farm_id}/vision/disease-checks", files=files, data=form)


def test_models_endpoint(api: TestClient) -> None:
    info = ok(api.get(f"{V1}/vision/disease/models"))
    keys = [m["key"] for m in info["models"]]
    assert keys[:4] == ["crop_vit", "plantvillage", "orange_fruit", "fruit_effnet"]
    assert len(info["models"]) == 21 and info["supported_crops"]["mango"] == "leaf_mango"
    assert (
        info["supported_crops"]["grape"] == "leaf_grape" and info["supported_crops"]["corn"] == "leaf_maize"
    )
    assert info["crop_groups"]["mango"] == "fruit" and info["crop_groups"]["okra"] == "vegetable"
    assert info["supported_fruits"] == {
        "apple": "fruit_effnet", "guava": "fruit_effnet", "mango": "fruit_effnet",
        "orange": "orange_fruit", "pomegranate": "fruit_effnet",
    }  # fmt: skip
    assert info["models"][2]["part"] == "fruit" and info["models"][3]["part"] == "fruit"
    assert "orange" in info["models"][1]["used_for"] and info["models"][2]["used_for"] == ["orange"]
    assert info["models"][3]["used_for"] == ["apple", "guava", "mango", "pomegranate"]
    assert (
        info["supported_crops"]["rice"] == "crop_vit" and info["supported_crops"]["tomato"] == "plantvillage"
    )
    assert info["thresholds"] == {"min_top1": 0.6, "min_margin": 0.2}
    assert "Conflicting" in info["models"][1]["published_accuracy"]


@needs_models
def test_screen_store_list_image_delete(
    api: TestClient, admin: TestClient, farm: dict[str, Any], uploads: Path
) -> None:
    zone = make_zone(api, farm["id"])
    crop = ok(admin.post(f"{V1}/crops", json={"common_name": "Maize", "category": "cereal"}), 201)
    ok(
        api.post(f"{V1}/zones/{zone['id']}/crop-cycles", json={"crop_id": crop["id"], "status": "growing"}),
        201,
    )

    r = ok(screen(api, farm["id"], CORN, zone_id=zone["id"]), 201)  # crop taken from the zone
    assert (r["crop"], r["crop_source"], r["model"]["key"]) == ("corn", "zone crop cycle", "leaf_maize")
    assert r["saved"] and r["model"]["id"]
    det = ok(api.get(f"{V1}/vision/disease-checks/{r['detection_id']}"))
    assert det["explanation"]["model"]["name"] == "maize-disease-convnext" and det["explanation"]["checks"]
    assert ok(api.get(f"{V1}/farms/{farm['id']}/vision/disease-checks"))["total"] == 1
    img = api.get(f"{V1}/vision/disease-checks/{det['id']}/image")
    assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg"
    assert api.delete(f"{V1}/vision/disease-checks/{det['id']}").status_code == 204
    assert not list(uploads.rglob("*.jpg"))


@needs_models
def test_refusals_are_returned_but_not_stored(api: TestClient, farm: dict[str, Any]) -> None:
    for data, crop, outcome in (
        (WHEAT, "wheat", "cannot_identify"),
        (BANANA, "rice", "not_a_leaf"),
        (CORN, "kiwi", "unsupported_crop"),
    ):
        r = ok(screen(api, farm["id"], data, crop=crop), 201)
        assert (r["outcome"], r["saved"]) == (outcome, False)
    r = ok(screen(api, farm["id"], CORN), 201)  # no crop, no zone
    assert r["outcome"] == "cannot_identify" and "Choose the crop" in r["reason"]
    assert ok(api.get(f"{V1}/farms/{farm['id']}/vision/disease-checks"))["total"] == 0


def test_bad_upload_and_isolation(client_for: ClientFor, api: TestClient, farm: dict[str, Any]) -> None:
    err(
        api.post(
            f"{V1}/farms/{farm['id']}/vision/disease-checks", files={"file": ("a.txt", b"x", "text/plain")}
        ),
        422,
        "invalid",
    )
    mallory = client_for("mallory@example.com")
    err(screen(mallory, farm["id"], CORN, crop="corn"), 404, "not_found")
    err(mallory.get(f"{V1}/farms/{farm['id']}/vision/disease-checks"), 404, "not_found")


@needs_models
def test_healthy_field_leaf_is_refused_not_misdiagnosed() -> None:
    """TEST 3 (real models): a healthy tomato field photo (CC0, Wikimedia Commons).

    The disease model alone says 'Tomato: Late blight' at about 77 %, a false positive that would pass the
    thresholds; the produce gate refuses the photo first. The app must never report this leaf as diseased.
    """
    data = (FIX / "tomato_healthy_field.jpg").read_bytes()
    r = disease.screen(data, "tomato")
    assert r["outcome"] == "not_a_leaf" and r["disease"] is None
    raw = disease.run(disease.PLANTVILLAGE, disease.decode(data))
    assert (
        disease.label_text(disease.PLANTVILLAGE, int(raw.argmax())) == "Tomato: Late blight"
    )  # documented model error


# --- fruit (orange) -----------------------------------------------------------------
needs_fruit_model = pytest.mark.skipif(
    not disease.model_available(disease.ORANGE_FRUIT), reason="orange fruit model not installed"
)


def test_fruit_routing_and_unsupported_fruit(fake_run: Any) -> None:
    assert disease.model_for_crop("orange", "fruit") is disease.ORANGE_FRUIT
    assert disease.model_for_crop("orange", "leaf") is disease.PLANTVILLAGE  # citrus greening, a leaf model
    for fruit in ("apple", "guava", "mango", "pomegranate"):
        assert disease.model_for_crop(fruit, "fruit") is disease.FRUIT_MULTI
    assert disease.model_for_crop("banana", "fruit") is None
    r = disease.screen(BANANA, "banana", "fruit")
    assert r["outcome"] == "unsupported_crop"
    assert "Supported for fruits: apple, guava, mango, orange, pomegranate" in r["reason"]
    with pytest.raises(ValueError):
        disease.screen(BANANA, "orange", "stem")


def test_fruit_rules_with_controlled_probabilities(fake_run: Any) -> None:
    fake_run["p"] = lambda m: probs_for(m, {("orange", "Citrus canker"): 0.85})
    r = disease.screen(ORANGE_CANKER, "orange", "fruit")
    assert (r["outcome"], r["label"], r["part"]) == ("possible_disease", "Orange: Citrus canker", "fruit")
    assert r["affected_area_pct"] is None and r["severity"] == "low"  # leaf heuristic not applied to fruit
    assert any("not estimated for fruit" in x for x in r["limitations"])
    assert [c["rule"] for c in r["checks"]][:2] == ["crop_supported", "looks_like_chosen_fruit"]
    fake_run["p"] = lambda m: probs_for(m, {("orange", "Melanose"): 0.5, ("orange", None): 0.4})
    assert disease.screen(ORANGE_CANKER, "orange", "fruit")["outcome"] == "uncertain"


def test_a_different_fruit_is_refused_for_an_orange_check(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        recognizer,
        "recognize",
        lambda data, explain=True: {"outcome": "recognized", "label": "banana", "confidence": 0.9},
    )
    r = disease.screen(BANANA, "orange", "fruit")
    assert r["outcome"] == "not_a_leaf" and "looks like banana, not orange" in r["reason"]


@needs_fruit_model
def test_real_orange_model_on_real_fruit_photos(api: TestClient, farm: dict[str, Any]) -> None:
    sick = ok(screen(api, farm["id"], ORANGE_CANKER, crop="orange", part="fruit"), 201)
    assert (sick["outcome"], sick["label"], sick["model"]["key"]) == (
        "possible_disease",
        "Orange: Citrus canker",
        "orange_fruit",
    )
    assert sick["confidence"] > 0.7 and sick["knowledge_key"] == "citrus_canker"
    assert sick["knowledge"]["pathogen"].startswith("Xanthomonas")
    rec = ok(api.get(f"{V1}/vision/disease-checks/{sick['detection_id']}"))
    assert rec["explanation"]["part"] == "fruit" and rec["knowledge_key"] == "citrus_canker"
    well = ok(screen(api, farm["id"], ORANGE_HEALTHY, crop="orange", part="fruit"), 201)
    assert (well["outcome"], well["label"]) == ("possible_healthy", "Orange: healthy")


# --- fruit (apple, guava, mango, pomegranate: multi-fruit EfficientNet) ------------------
needs_multi_fruit_model = pytest.mark.skipif(
    not disease.model_available(disease.FRUIT_MULTI), reason="multi-fruit model not installed"
)


def test_multi_fruit_preprocessing_is_raw_nhwc_and_probs_are_not_softmaxed_twice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    img = Image.new("RGB", (300, 200), (200, 100, 50))
    x = disease.preprocess(disease.FRUIT_MULTI, img)
    assert x.shape == (1, 224, 224, 3) and x.dtype == np.float32
    assert float(x.max()) == 200.0 and float(x.min()) == 50.0  # raw 0-255, no normalisation

    class Session:
        def run(self, _out: Any, feeds: dict[str, np.ndarray]) -> list[np.ndarray]:
            assert set(feeds) == {"pixel_values"}
            p = np.zeros((1, len(disease.FRUIT_MULTI.labels)), np.float32)
            p[0, 0], p[0, 1] = 0.75, 0.25
            return [p]

    monkeypatch.setattr(disease, "_session", lambda m: Session())
    probs = disease.run(disease.FRUIT_MULTI, img)
    assert probs[0] == pytest.approx(0.75) and probs[1] == pytest.approx(0.25)  # used as is


def test_multi_fruit_rules_and_wrong_fruit_detection(fake_run: Any) -> None:
    fake_run["p"] = lambda m: probs_for(m, {("guava", "Fruit fly damage"): 0.9})
    r = disease.screen(GUAVA_FLY, "guava", "fruit")
    assert (r["outcome"], r["label"], r["model"]["key"]) == (
        "possible_disease",
        "Guava: Fruit fly damage",
        "fruit_effnet",
    )
    fake_run["p"] = lambda m: probs_for(m, {("apple", "Fruit rot (black / bitter rot)"): 0.95})
    r = disease.screen(APPLE_ROT, "pomegranate", "fruit")  # the model says it is an apple
    assert r["outcome"] == "cannot_identify" and "an apple class, not pomegranate" in r["reason"]


@pytest.mark.parametrize(
    ("crop", "seen", "refused"),
    [
        ("guava", "fig", False),  # look-alike labels say nothing about guava, mango or apple
        ("apple", "pomegranate", False),
        ("mango", "apple (Granny Smith)", False),
        ("apple", "spaghetti squash", False),
        ("mango", "banana", True),  # a clearly different fruit is refused
        ("apple", "orange", True),
        ("orange", "pomegranate", True),  # orange keeps the strict rule
    ],
)
def test_fruit_gate_ignores_lookalike_labels(
    fake_run: Any, monkeypatch: pytest.MonkeyPatch, crop: str, seen: str, refused: bool
) -> None:
    monkeypatch.setattr(
        recognizer,
        "recognize",
        lambda data, explain=True: {"outcome": "recognized", "label": seen, "confidence": 0.8},
    )
    fake_run["p"] = lambda m: probs_for(m, {(crop, None): 0.9})
    r = disease.screen(APPLE_ROT, crop, "fruit")
    assert (r["outcome"] == "not_a_leaf") is refused
    assert r["checks"][1] == {
        "rule": "looks_like_chosen_fruit",
        "passed": not refused,
        "detail": f"produce model: {seen} 80%",
    }


@needs_multi_fruit_model
def test_real_multi_fruit_model_on_real_fruit_photos(api: TestClient, farm: dict[str, Any]) -> None:
    fly = ok(screen(api, farm["id"], GUAVA_FLY, crop="guava", part="fruit"), 201)
    assert (fly["outcome"], fly["label"], fly["knowledge_key"]) == (
        "possible_disease",
        "Guava: Fruit fly damage",
        "guava_fruit_fly",
    )
    assert fly["confidence"] > 0.9 and "Bactrocera" in fly["knowledge"]["pathogen"]
    rot = ok(screen(api, farm["id"], APPLE_ROT, crop="apple", part="fruit"), 201)
    assert (rot["outcome"], rot["label"], rot["knowledge_key"]) == (
        "possible_disease",
        "Apple: Fruit rot (black / bitter rot)",
        "apple_fruit_rot",
    )


# --- downloadable PDF report -------------------------------------------------------
def test_pdf_report_download(api: TestClient, farm: dict[str, Any], fake_run: Any) -> None:
    fake_run["p"] = lambda m: probs_for(m, {("guava", "Fruit fly damage"): 0.9})
    sick = ok(screen(api, farm["id"], GUAVA_FLY, crop="guava", part="fruit"), 201)
    res = api.get(f"{V1}/vision/disease-checks/{sick['detection_id']}/report.pdf")
    assert res.status_code == 200 and res.headers["content-type"] == "application/pdf"
    assert res.content.startswith(b"%PDF") and len(res.content) > 5000  # includes the photo
    assert f"agri-sense-disease-report-{sick['detection_id']}.pdf" in res.headers["content-disposition"]
    assert res.headers["cache-control"] == "private, no-store"
    variants = [
        ("healthy", {("guava", None): 0.9}),
        ("uncertain", {("guava", None): 0.5, ("guava", "Anthracnose"): 0.4}),
    ]
    for kind, spec in variants:
        fake_run["p"] = lambda m, spec=spec: probs_for(m, spec)
        rec = ok(screen(api, farm["id"], GUAVA_FLY, crop="guava", part="fruit"), 201)
        pdf = api.get(f"{V1}/vision/disease-checks/{rec['detection_id']}/report.pdf")
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF"), kind
    assert api.get(f"{V1}/vision/disease-checks/999999/report.pdf").status_code == 404


def test_pdf_report_without_photo_and_text_cleaning() -> None:
    from datetime import UTC, datetime

    from app.models import DiseaseDetection
    from app.services import disease_report

    label = "Mango: Stem-end rot (Lasiodiplodia)"
    rec = DiseaseDetection(
        id=7,
        disease_label=label,
        is_healthy=False,
        confidence=0.81,
        severity="low",
        affected_area_pct=None,
        top_k=[{"label": label, "confidence": 0.81}],
        detected_at=datetime(2026, 12, 2, 10, 0, tzinfo=UTC),
        explanation={
            "part": "leaf",
            "outcome": "possible_disease",
            "crop": "mango",
            "crop_source": "zone",
            "margin": 0.7,
            "model": {"name": "fruit-disease-efficientnet-b0", "version": "v"},
            "checks": [{"rule": "crop_supported", "passed": True, "detail": "mango \u2265 ok"}],
            "reason": "Passed all checks.",
            "limitations": ["Screening aid only."],
        },
    )
    assert disease_report.build_pdf(rec, FIX / "missing.jpg").startswith(b"%PDF")  # no photo: still valid
    assert disease_report._t("a \u2265 b & <c>") == "a &gt;= b &amp; &lt;c&gt;"


# --- fruit and vegetable crops (ixrbhii leaf models) --------------------------------
def test_new_crops_route_to_their_own_leaf_model_and_aliases_work() -> None:
    for crop in (
        "mango",
        "banana",
        "guava",
        "papaya",
        "pomegranate",
        "lemon",
        "brinjal",
        "okra",
        "cucumber",
        "bitter gourd",
        "bottle gourd",
        "watermelon",
    ):
        m = disease.model_for_crop(crop)
        assert m is not None and m.crops == [crop] and m.mean == (0.485, 0.456, 0.406)
    assert disease.normalise_crop("Eggplant") == "brinjal" and disease.normalise_crop("bhindi") == "okra"
    assert disease.model_for_crop("orange") is disease.PLANTVILLAGE  # orange leaves keep their model
    assert set(disease.supported_crops()) <= set(disease.CROP_GROUPS)


def test_only_a_few_models_stay_loaded(monkeypatch: pytest.MonkeyPatch) -> None:
    import onnxruntime as ort

    monkeypatch.setattr(disease, "_sessions", disease.OrderedDict())
    monkeypatch.setattr(disease, "_file_sha256", lambda path: "")
    monkeypatch.setattr(ort, "InferenceSession", lambda *a, **k: object())
    fakes = [
        disease.DiseaseModel(**{**disease.IX_MODELS[c].__dict__, "sha256": ""})
        for c in ("mango", "okra", "guava", "papaya")
    ]
    monkeypatch.setattr(disease, "model_available", lambda m: True)
    for m in fakes:
        disease._session(m)
    assert list(disease._sessions) == ["leaf_guava", "leaf_papaya"]  # the least recently used were unloaded


needs_ix = pytest.mark.skipif(
    not disease.model_available(disease.IX_MODELS["banana"]), reason="leaf models not installed"
)


@needs_ix
def test_real_leaf_models_on_real_field_photos(api: TestClient, farm: dict[str, Any]) -> None:
    banana = ok(
        screen(api, farm["id"], (FIX / "banana_black_streak_leaf.jpg").read_bytes(), crop="banana"), 201
    )
    assert (banana["outcome"], banana["label"]) == ("possible_disease", "Banana: Black Streak")
    assert banana["confidence"] > 0.85 and banana["knowledge_key"] == "banana_black_sigatoka"
    brinjal = ok(
        screen(api, farm["id"], (FIX / "brinjal_cercospora_leaf.jpg").read_bytes(), crop="eggplant"), 201
    )
    assert (brinjal["crop"], brinjal["label"]) == ("brinjal", "Brinjal: Cercospora Spot")
    assert brinjal["knowledge"]["name"].startswith("Cercospora")
