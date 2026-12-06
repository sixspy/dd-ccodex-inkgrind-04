"""inkgrind-04 · 争用失败测：两人同时改同一结档色相点却都写成。"""

import pytest

import race_ig_f04_hue_duel as duel


def test_archive_hue_duel_cannot_both_write(client, auth_headers):
    lot = duel.seed_archived_flow_lot(client, auth_headers)
    sealed = duel.detail(client, auth_headers, lot["id"])["hue"]
    result = duel.run_duel(client, auth_headers, lot["id"])
    statuses = result["statuses"]

    # 结档口要么都拒，要么至多一支被接受；绝不两支都成功改写
    accepted = [s for s in statuses if 200 <= s < 300]
    assert len(accepted) <= 1, f"两人同时改结档色相点不得都写成：{statuses}"

    after = result["after"]
    assert after["l"] == pytest.approx(sealed["l"])
    assert after["a"] == pytest.approx(sealed["a"])
    assert after["b"] == pytest.approx(sealed["b"])
