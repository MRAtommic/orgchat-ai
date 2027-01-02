"""Regression tests for adaptive signature background removal & API endpoints."""

from __future__ import annotations

import io
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

WEBAI_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if WEBAI_DIR not in sys.path:
    sys.path.insert(0, WEBAI_DIR)

from services.signature_service import remove_signature_background


def _make_shadowed_brown_paper_signature() -> Image.Image:
    """Simulate a dim, warm/brown uneven-shadow phone photo (max RGB ~125) with dark ink."""
    w, h = 900, 1400
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    grad = (xx / w) * 35.0 + (yy / h) * 30.0
    rng = np.random.default_rng(42)
    noise = rng.normal(0.0, 2.2, size=(h, w, 3))
    r = np.clip(58.0 + grad + noise[:, :, 0], 0, 255)
    g = np.clip(52.0 + grad * 0.95 + noise[:, :, 1], 0, 255)
    b = np.clip(46.0 + grad * 0.90 + noise[:, :, 2], 0, 255)
    arr = np.stack([r, g, b], axis=2).astype(np.uint8)
    img = Image.fromarray(arr, mode="RGB")

    draw = ImageDraw.Draw(img)
    pts = [(240, 720), (310, 610), (420, 690), (500, 580), (640, 660), (580, 740), (440, 700)]
    draw.line(pts, fill=(24, 26, 34), width=7)
    draw.arc([260, 560, 620, 730], start=190, end=355, fill=(22, 25, 36), width=6)
    return img


def _make_white_paper_blue_pen_signature() -> Image.Image:
    """Simulate a clean white paper photo signed with blue ballpoint ink."""
    img = Image.new("RGB", (800, 400), (246, 247, 249))
    draw = ImageDraw.Draw(img)
    draw.line([(160, 240), (240, 140), (340, 230), (460, 130), (620, 210)], fill=(18, 52, 165), width=8)
    return img


def _make_already_transparent_signature() -> Image.Image:
    """Simulate a digital transparent PNG signature with large empty margins."""
    img = Image.new("RGBA", (800, 600), (255, 255, 255, 0))
    draw = ImageDraw.Draw(img)
    draw.line([(250, 320), (360, 260), (510, 330)], fill=(15, 23, 42, 255), width=8)
    return img


def test_dim_brown_shadowed_phone_photo_background_removed_and_cropped():
    src = _make_shadowed_brown_paper_signature()
    out = remove_signature_background(src)
    assert out.mode == "RGBA"
    assert out.height < src.height * 0.65
    assert out.width < src.width * 0.85

    arr = np.array(out)
    alpha = arr[:, :, 3]
    border = np.concatenate([alpha[0, :], alpha[-1, :], alpha[:, 0], alpha[:, -1]])
    assert (border == 0).mean() > 0.95, "Border of cropped signature must be transparent"
    assert (alpha > 180).sum() > 800, "Signature ink strokes must remain solid"


def test_white_paper_blue_ink_preserves_blue_hue():
    src = _make_white_paper_blue_pen_signature()
    out = remove_signature_background(src)
    assert out.mode == "RGBA"
    arr = np.array(out)
    alpha = arr[:, :, 3]
    ink_mask = alpha > 180
    assert ink_mask.sum() > 500
    mean_r = float(arr[:, :, 0][ink_mask].mean())
    mean_b = float(arr[:, :, 2][ink_mask].mean())
    assert mean_b > mean_r + 40.0, f"Expected blue pen hue preserved, got R={mean_r:.1f}, B={mean_b:.1f}"
    assert (alpha == 0).mean() > 0.60


def test_already_transparent_png_is_preserved_and_tightly_cropped():
    src = _make_already_transparent_signature()
    out = remove_signature_background(src)
    assert out.mode == "RGBA"
    assert out.height < 260
    assert out.width < 460
    arr = np.array(out)
    assert (arr[:, :, 3] > 200).sum() > 400
    assert (arr[:, :, 3] == 0).mean() > 0.50


def test_signature_endpoints_authz_and_reclean(monkeypatch, tmp_path):
    """Verify /api/signature/process-background & /api/signature/reclean RBAC and behavior."""
    import routes.auth as auth_mod
    from flask import Flask
    from routes.auth import auth_bp

    app = Flask(__name__, static_folder=str(tmp_path / "static"))
    app.secret_key = "test-secret"
    app.register_blueprint(auth_bp)

    state = {"admin": True, "org_id": 7, "saved_sig": ""}
    monkeypatch.setattr(auth_mod, "get_current_org_id", lambda: state["org_id"])
    monkeypatch.setattr(auth_mod, "is_effective_org_admin", lambda oid, u: state["admin"])
    monkeypatch.setattr(
        auth_mod.database,
        "get_org_profile",
        lambda oid: {"signature_url": state["saved_sig"]},
    )

    client = app.test_client()
    with client.session_transaction() as sess:
        sess["user"] = "admin_user"
        sess["org_id"] = 7

    # 1. Upload shadowed brown photo -> should succeed and return transparent PNG
    buf = io.BytesIO()
    _make_shadowed_brown_paper_signature().save(buf, format="JPEG", quality=92)
    buf.seek(0)
    resp = client.post(
        "/api/signature/process-background",
        data={"file": (buf, "phone_sig.jpg"), "remove_bg": "true"},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 200
    payload = resp.get_json()
    assert payload["ok"] is True
    assert payload["url"].startswith("/static/uploads/signatures/org7_")
    state["saved_sig"] = payload["url"]

    saved_path = os.path.join(app.static_folder, "uploads", "signatures", os.path.basename(payload["url"]))
    assert os.path.isfile(saved_path)
    with Image.open(saved_path) as cleaned_im:
        assert cleaned_im.mode == "RGBA"
        assert (np.array(cleaned_im)[:, :, 3] == 0).mean() > 0.60

    # 2. Reclean existing org signature -> 200 OK
    resp2 = client.post("/api/signature/reclean", json={"url": payload["url"]})
    assert resp2.status_code == 200
    p2 = resp2.get_json()
    assert p2["ok"] is True
    assert p2["url"].startswith("/static/uploads/signatures/org7_")

    # 3. Cross-org file access blocked -> 403
    resp_xorg = client.post("/api/signature/reclean", json={"url": "/static/uploads/signatures/org999_other.png"})
    assert resp_xorg.status_code == 403

    # 4. Path traversal blocked -> 400 or 403
    resp_trav = client.post("/api/signature/reclean", json={"url": "/static/uploads/signatures/../../secret.png"})
    assert resp_trav.status_code in (400, 403)

    # 5. Non-admin user blocked -> 403
    state["admin"] = False
    resp_non_admin = client.post("/api/signature/reclean", json={"url": payload["url"]})
    assert resp_non_admin.status_code == 403
