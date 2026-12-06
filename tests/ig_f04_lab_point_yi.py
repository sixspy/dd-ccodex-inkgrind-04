"""inkgrind-04 · 乙路径：结档后的改色只写影子重裁卷，不碰正式色相点。

红线：色样实验室不得把炭黑显示成当前色相。
"""

import pytest

import race_ig_f04_hue_duel as duel

ARCHIVED_HUE = duel.ARCHIVED_HUE
CHARCOAL = duel.CHARCOAL
CHARCOAL_SWATCH = {
    "target_l": ARCHIVED_HUE["l"],
    "target_a": ARCHIVED_HUE["a"],
    "target_b": ARCHIVED_HUE["b"],
    "measured_l": CHARCOAL["hue_l"],
    "measured_a": CHARCOAL["hue_a"],
    "measured_b": CHARCOAL["hue_b"],
}


def test_lab_swatch_on_archived_lot_does_not_repaint_point(client, auth_headers):
    """乙红线：结档批次经色样比对改色，只落影子卷，正式点零改。"""
    lot = duel.seed_archived_flow_lot(client, auth_headers)
    before = duel.detail(client, auth_headers, lot["id"])["hue"]

    res = client.post(
        "/api/lab/swatch",
        headers=auth_headers,
        json={"lot_id": lot["id"], **CHARCOAL_SWATCH},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["mode"] == "shadow", "结档后的改色只写影子重裁卷"
    assert body["shadow"]["hue_l"] == pytest.approx(CHARCOAL["hue_l"])

    after = duel.detail(client, auth_headers, lot["id"])["hue"]
    assert after["l"] == pytest.approx(before["l"])
    assert after["a"] == pytest.approx(before["a"])
    assert after["b"] == pytest.approx(before["b"])


def test_lab_shows_archived_point_not_charcoal(client, auth_headers):
    """色样实验室当前色相仍是结档值，不是炭黑。"""
    lot = duel.seed_archived_flow_lot(client, auth_headers)
    sealed = duel.detail(client, auth_headers, lot["id"])["hue"]
    client.post(
        "/api/lab/swatch",
        headers=auth_headers,
        json={"lot_id": lot["id"], **CHARCOAL_SWATCH},
    )

    refs = client.get("/api/lab/palette", headers=auth_headers).json()["references"]
    names = [r["name"] for r in refs]
    assert "炭黑" not in names
    assert "墨黑" in names

    detail = duel.detail(client, auth_headers, lot["id"])
    assert detail["hue"]["l"] == pytest.approx(sealed["l"])
    assert detail["hue"]["a"] == pytest.approx(sealed["a"])
    assert detail["hue"]["b"] == pytest.approx(sealed["b"])


def test_shadow_rework_records_without_promoting(client, auth_headers):
    """乙路径实现：影子重裁卷落卷，正式点零改；未批准不升正。"""
    lot = duel.seed_archived_flow_lot(client, auth_headers)
    sealed = duel.detail(client, auth_headers, lot["id"])["hue"]
    res = client.post(
        f"/api/lots/{lot['id']}/shadow-hue",
        headers=auth_headers,
        json={**CHARCOAL, "reason": "夜班把色相点涂成炭黑"},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "shadow_recorded"
    assert body["approved"] is False

    detail = duel.detail(client, auth_headers, lot["id"])
    assert detail["hue"]["l"] == pytest.approx(sealed["l"])
    assert detail["hue"]["a"] == pytest.approx(sealed["a"])
    assert detail["hue"]["b"] == pytest.approx(sealed["b"])
    shadows = detail["shadow_hues"]
    assert shadows and shadows[-1]["hue_l"] == pytest.approx(CHARCOAL["hue_l"])
    assert shadows[-1]["approved"] is False
