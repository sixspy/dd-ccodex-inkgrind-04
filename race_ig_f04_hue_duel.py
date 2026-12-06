"""inkgrind-04 · 共用：造「已结档」批次、以及结档后双请求改点。

业务口径：批次流到「可调度」即结档，正式色相点封口只读。
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

ARCHIVED_LOT_CODE = "IG-2400-Z"
ARCHIVED_HUE = {"l": 18.0, "a": 0.5, "b": -1.0}
CHARCOAL = {"hue_l": 12.0, "hue_a": 0.0, "hue_b": 0.0}
INKY_BLUE = {"hue_l": 10.0, "hue_a": 1.0, "hue_b": 5.0}


def find_archived_lot(client, headers: dict[str, str]) -> dict[str, Any]:
    lots = client.get("/api/lots", headers=headers).json()["lots"]
    matches = [lot for lot in lots if lot["lot_code"] == ARCHIVED_LOT_CODE]
    assert len(matches) == 1, "种子批次 IG-2400-Z 应唯一存在"
    return matches[0]


def seed_archived_flow_lot(
    client, headers: dict[str, str], lot_code: str = "IG-F04-FLOW"
) -> dict[str, Any]:
    """新建批次并沿真实流转走到「可调度」（= 结档点）。"""
    create = client.post(
        "/api/lots",
        headers=headers,
        json={"lot_code": lot_code, "hue_name": "墨黑", "kettle_no": 1, "trial_batch": False},
    )
    assert create.status_code == 200, create.text
    lot_id = create.json()["id"]

    fin = client.post(f"/api/lots/{lot_id}/fineness", headers=headers, json={"hegman": 7.2})
    assert fin.status_code == 200, fin.text

    visc = client.post(
        "/api/viscosity/reading",
        headers=headers,
        json={"lot_id": lot_id, "reading_cp": 28.0, "instrument_online": True},
    )
    assert visc.status_code == 200, visc.text

    swatch = client.post(
        "/api/lab/swatch",
        headers=headers,
        json={
            "lot_id": lot_id,
            "target_l": ARCHIVED_HUE["l"],
            "target_a": ARCHIVED_HUE["a"],
            "target_b": ARCHIVED_HUE["b"],
            "measured_l": 18.1,
            "measured_a": 0.4,
            "measured_b": -1.0,
        },
    )
    assert swatch.status_code == 200, swatch.text

    lock = client.post("/api/lab/lock-formula", headers=headers, json={"lot_id": lot_id})
    assert lock.status_code == 200, lock.text

    stamp = client.post(f"/api/lots/{lot_id}/release-stamp", headers=headers)
    assert stamp.status_code == 200, stamp.text

    adv = client.post(f"/api/lots/{lot_id}/advance", headers=headers, json={})
    assert adv.status_code == 200, adv.text
    assert adv.json()["board_column"] == "可调度", "应已流到可调度（结档点）"
    return adv.json()


def detail(client, headers: dict[str, str], lot_id: int) -> dict[str, Any]:
    res = client.get(f"/api/lots/{lot_id}", headers=headers)
    assert res.status_code == 200, res.text
    return res.json()


def run_duel(client, headers: dict[str, str], lot_id: int) -> dict[str, Any]:
    """两人同时手改同一结档色相点。"""
    before = detail(client, headers, lot_id)["hue"]

    def patch(payload: dict[str, float]):
        return client.patch(f"/api/lots/{lot_id}/hue", headers=headers, json=payload)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(patch, CHARCOAL), pool.submit(patch, INKY_BLUE)]
        statuses = [f.result().status_code for f in futures]

    after = detail(client, headers, lot_id)["hue"]
    return {"before": before, "after": after, "statuses": statuses}


def main() -> None:  # pragma: no cover - 手工入口
    import os
    import tempfile

    fd, path = tempfile.mkstemp(suffix=".sqlite3")
    os.close(fd)
    os.environ["INKGRIND_DB"] = path

    import backend.sqlite_boot as boot

    boot._shared_db = None
    db = boot.Database(path)
    boot._shared_db = db
    try:
        from fastapi.testclient import TestClient
        from backend.main import app

        with TestClient(app) as client:
            res = client.post(
                "/api/auth/login", json={"username": "mixer01", "password": "mixer01"}
            )
            headers = {"Authorization": f"Bearer {res.json()['token']}"}
            lot = seed_archived_flow_lot(client, headers)
            result = run_duel(client, headers, lot["id"])
            print("statuses:", result["statuses"])
            print("before:", result["before"])
            print("after:", result["after"])
    finally:
        db.close()
        boot._shared_db = None
        try:
            os.remove(path)
        except OSError:
            pass


if __name__ == "__main__":
    main()
