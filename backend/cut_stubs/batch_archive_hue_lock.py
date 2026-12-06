"""批结档后禁手改色相点。"""

from __future__ import annotations

import sqlite3
from typing import Any


class ArchivedHueError(RuntimeError):
    pass


def is_archived(lot: dict[str, Any]) -> bool:
    return bool(lot.get("batch_archived"))


def assert_hue_editable_when_open(lot: dict[str, Any]) -> None:
    if is_archived(lot):
        raise ArchivedHueError("批已结档，禁止手改色相点")


def seal_archive(conn: sqlite3.Connection, lot: dict[str, Any], sealed_at: str) -> bool:
    """结档封口：置结档位并落正式色相点快照。

    必须在调用方已开启的同一数据库事务内执行；返回是否本次新封口。
    """
    if is_archived(lot):
        return False
    conn.execute(
        "UPDATE ink_lots SET batch_archived=1, updated_at=? WHERE id=?",
        (sealed_at, lot["id"]),
    )
    conn.execute(
        """
        INSERT OR REPLACE INTO batch_archive_seals(lot_id,hue_l,hue_a,hue_b,sealed_at)
        VALUES(?,?,?,?,?)
        """,
        (lot["id"], lot.get("hue_l"), lot.get("hue_a"), lot.get("hue_b"), sealed_at),
    )
    return True


def archive_snapshot(lot: dict[str, Any]) -> dict[str, Any]:
    return {
        "lot_code": lot.get("lot_code"),
        "hue_l": lot.get("hue_l"),
        "hue_a": lot.get("hue_a"),
        "hue_b": lot.get("hue_b"),
        "archived_at": lot.get("updated_at"),
    }
