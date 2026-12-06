"""inkgrind-04 · 甲路径：结档封口与色相点改写押进同一数据库事务。

红线：结档后手改必须使正式色相点零改；研磨看板服务不得在结档后追加正式色相点。
"""

import pytest

import race_ig_f04_hue_duel as duel

ARCHIVED_HUE = duel.ARCHIVED_HUE
CHARCOAL = duel.CHARCOAL


def test_seed_lot_is_archived_and_schedulable(client, auth_headers):
    """种子：墨黑批次已在可调度且结档。"""
    lot = duel.find_archived_lot(client, auth_headers)
    assert lot["batch_archived"] is True
    assert lot["board_column"] == "可调度"
    assert lot["hue"]["l"] == pytest.approx(ARCHIVED_HUE["l"])
    assert lot["hue"]["a"] == pytest.approx(ARCHIVED_HUE["a"])
    assert lot["hue"]["b"] == pytest.approx(ARCHIVED_HUE["b"])

    queue = client.get("/api/dispatch/queue", headers=auth_headers).json()["queue"]
    codes = [row["sale_color_code"] for row in queue if row["lot_code"] == duel.ARCHIVED_LOT_CODE]
    assert codes == ["BK-900"]


def test_archive_blocks_board_hue_edit(client, auth_headers):
    """甲红线：结档后研磨看板手改被拒，正式色相点零改。"""
    lot = duel.seed_archived_flow_lot(client, auth_headers)
    assert lot["batch_archived"] is True
    lot_id = lot["id"]
    before = duel.detail(client, auth_headers, lot_id)["hue"]

    res = client.patch(f"/api/lots/{lot_id}/hue", headers=auth_headers, json=CHARCOAL)
    assert res.status_code == 422, "结档批次的手改色响应由结档封口拒绝"

    after = duel.detail(client, auth_headers, lot_id)["hue"]
    assert after["l"] == pytest.approx(before["l"])
    assert after["a"] == pytest.approx(before["a"])
    assert after["b"] == pytest.approx(before["b"])


def test_board_does_not_show_charcoal_point(client, auth_headers):
    """研磨看板不出现炭黑新点。"""
    lot = duel.seed_archived_flow_lot(client, auth_headers)
    sealed = duel.detail(client, auth_headers, lot["id"])["hue"]
    client.patch(f"/api/lots/{lot['id']}/hue", headers=auth_headers, json=CHARCOAL)

    board = client.get("/api/board", headers=auth_headers).json()
    cards = [card for col in board["columns"] for card in col["cards"]]
    card = next(c for c in cards if c["id"] == lot["id"])
    assert card["hue"]["l"] == pytest.approx(sealed["l"])
    assert card["hue"]["a"] == pytest.approx(sealed["a"])
    assert card["hue"]["b"] == pytest.approx(sealed["b"])


def test_archive_edit_attempt_leaves_other_pages_intact(client, auth_headers):
    """五页核：调度色号、分散釜、登录页会话不被这次手改带动作废。"""
    lot = duel.seed_archived_flow_lot(client, auth_headers)
    kettles_before = client.get("/api/kettles", headers=auth_headers).json()["kettles"]

    client.patch(f"/api/lots/{lot['id']}/hue", headers=auth_headers, json=CHARCOAL)

    queue = client.get("/api/dispatch/queue", headers=auth_headers).json()["queue"]
    row = next(r for r in queue if r["lot_code"] == duel.ARCHIVED_LOT_CODE)
    assert row["sale_color_code"] == "BK-900"
    assert row["hue_name"] == "墨黑"

    kettles_after = client.get("/api/kettles", headers=auth_headers).json()["kettles"]
    assert kettles_after == kettles_before

    me = client.get("/api/auth/me", headers=auth_headers).json()
    assert me["username"] == "mixer01", "登录页会话应属于当值调色员"
