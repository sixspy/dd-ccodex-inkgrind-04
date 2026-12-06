"""看板列与批次卡片。"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from backend.auth_session import require_user
from backend.cut_stubs.fineness_block_release import FinenessGateError, assert_fineness_before_release
from backend.cut_stubs.release_dual_stamp import DualStampError, assert_dual_stamp_on_release
from backend.cut_stubs.swatch_before_lock import SwatchLockGateError
from backend.sqlite_boot import (
    BOARD_COLUMNS,
    Database,
    fetch_all,
    fetch_one,
    get_database,
)

router = APIRouter(tags=["board"])


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


COLUMN_ORDER = {name: idx for idx, name in enumerate(BOARD_COLUMNS)}


def next_column(current: str) -> str | None:
    idx = COLUMN_ORDER.get(current)
    if idx is None or idx >= len(BOARD_COLUMNS) - 1:
        return None
    return BOARD_COLUMNS[idx + 1]


def lot_card(conn, lot_id: int) -> dict[str, Any]:
    lot = fetch_one(conn, "SELECT * FROM ink_lots WHERE id=?", (lot_id,))
    if not lot:
        return {}
    sw = fetch_one(conn, "SELECT * FROM swatch_board WHERE lot_id=?", (lot_id,))
    disp = fetch_one(conn, "SELECT * FROM dispatch_slots WHERE lot_id=?", (lot_id,))
    feeds = fetch_all(
        conn,
        "SELECT * FROM feed_registrations WHERE lot_id=? ORDER BY id DESC LIMIT 5",
        (lot_id,),
    )
    visc = fetch_all(
        conn,
        "SELECT * FROM viscosity_readings WHERE lot_id=? ORDER BY id DESC LIMIT 3",
        (lot_id,),
    )
    shadows = fetch_all(
        conn,
        "SELECT * FROM shadow_hue_reworks WHERE lot_id=? ORDER BY id",
        (lot_id,),
    )
    return {
        "id": lot["id"],
        "lot_code": lot["lot_code"],
        "hue_name": lot["hue_name"],
        "board_column": lot["board_column"],
        "kettle_no": lot["kettle_no"],
        "trial_batch": bool(lot["trial_batch"]),
        "sale_color_code": lot["sale_color_code"],
        "formula_locked": bool(lot["formula_locked"]),
        "lock_effective_at": lot["lock_effective_at"],
        "fineness_pass": bool(lot["fineness_pass"]),
        "fineness_hegman": lot["fineness_hegman"],
        "viscosity_pass": bool(lot["viscosity_pass"]),
        "swatch_compared": bool(lot["swatch_compared"]),
        "batch_archived": bool(lot["batch_archived"]),
        "hue": {"l": lot["hue_l"], "a": lot["hue_a"], "b": lot["hue_b"]},
        "release_stamped": bool(lot["release_stamped"]),
        "grind_timer_started": bool(lot["grind_timer_started"]),
        "notes": lot["notes"],
        "swatch": sw,
        "dispatch": disp,
        "recent_feeds": feeds,
        "recent_viscosity": visc,
        "shadow_hues": [
            {
                "id": s["id"],
                "hue_l": s["hue_l"],
                "hue_a": s["hue_a"],
                "hue_b": s["hue_b"],
                "reason": s["reason"],
                "approved": bool(s["approved"]),
                "created_at": s["created_at"],
                "approved_at": s["approved_at"],
            }
            for s in shadows
        ],
        "created_at": lot["created_at"],
        "updated_at": lot["updated_at"],
    }


@router.get("/api/board")
def get_board(
    user: dict[str, Any] = Depends(require_user),
    db: Database = Depends(get_database),
) -> dict[str, Any]:
    columns: list[dict[str, Any]] = []
    for col in BOARD_COLUMNS:
        rows = fetch_all(
            db.conn,
            """
            SELECT id FROM ink_lots WHERE board_column=? ORDER BY updated_at DESC
            """,
            (col,),
        )
        cards = [lot_card(db.conn, r["id"]) for r in rows]
        columns.append({"name": col, "cards": cards, "count": len(cards)})
    stats = fetch_all(
        db.conn,
        """
        SELECT board_column AS name, COUNT(*) AS count
        FROM ink_lots GROUP BY board_column
        """,
    )
    return {
        "columns": columns,
        "stats": stats,
        "theme": {"accent": "amber-violet", "layout": "kanban"},
    }


class LotCreate(BaseModel):
    lot_code: str = Field(min_length=3, max_length=24)
    hue_name: str = Field(min_length=2, max_length=48)
    kettle_no: int | None = None
    trial_batch: bool = False
    notes: str = ""


@router.get("/api/lots")
def list_lots(
    column: str | None = Query(default=None),
    user: dict[str, Any] = Depends(require_user),
    db: Database = Depends(get_database),
) -> dict[str, Any]:
    if column:
        rows = fetch_all(
            db.conn,
            "SELECT id FROM ink_lots WHERE board_column=? ORDER BY id DESC",
            (column,),
        )
    else:
        rows = fetch_all(db.conn, "SELECT id FROM ink_lots ORDER BY id DESC")
    return {"lots": [lot_card(db.conn, r["id"]) for r in rows]}


@router.post("/api/lots")
def create_lot(
    body: LotCreate,
    user: dict[str, Any] = Depends(require_user),
    db: Database = Depends(get_database),
) -> dict[str, Any]:
    dup = fetch_one(db.conn, "SELECT id FROM ink_lots WHERE lot_code=?", (body.lot_code,))
    if dup:
        raise HTTPException(status_code=409, detail="批号已存在")
    now = _now()
    cur = db.conn.execute(
        """
        INSERT INTO ink_lots(
            lot_code,hue_name,board_column,kettle_no,trial_batch,notes,created_at,updated_at
        ) VALUES(?,?,?,?,?,?,?,?)
        """,
        (
            body.lot_code,
            body.hue_name,
            BOARD_COLUMNS[0],
            body.kettle_no,
            1 if body.trial_batch else 0,
            body.notes,
            now,
            now,
        ),
    )
    lot_id = cur.lastrowid
    db.conn.execute(
        "INSERT INTO dispatch_slots(lot_id,schedulable,marked_retail,priority) VALUES(?,0,0,50)",
        (lot_id,),
    )
    db.conn.commit()
    db.conn.execute(
        """
        INSERT INTO board_audit(lot_id,from_column,to_column,actor,detail,created_at)
        VALUES(?,?,?,?,?,?)
        """,
        (lot_id, None, BOARD_COLUMNS[0], user["username"], "新建批次", now),
    )
    db.conn.commit()
    return lot_card(db.conn, lot_id)


class AdvanceBody(BaseModel):
    target_column: str | None = None


@router.post("/api/lots/{lot_id}/advance")
def advance_lot(
    lot_id: int,
    body: AdvanceBody | None = None,
    user: dict[str, Any] = Depends(require_user),
    db: Database = Depends(get_database),
) -> dict[str, Any]:
    from backend.cut_stubs.batch_archive_hue_lock import seal_archive

    # 结档封口与移栏押进同一数据库事务：自家读到封口为止，别的写者进不来
    with db.write_tx() as conn:
        lot = fetch_one(conn, "SELECT * FROM ink_lots WHERE id=?", (lot_id,))
        if not lot:
            raise HTTPException(status_code=404, detail="批次不存在")
        current = lot["board_column"]
        target = (body.target_column if body and body.target_column else None) or next_column(current)
        if not target:
            raise HTTPException(status_code=400, detail="已在最后一栏")
        if target not in BOARD_COLUMNS:
            raise HTTPException(status_code=400, detail="未知看板列")
        # 只能前进一栏
        if COLUMN_ORDER[target] != COLUMN_ORDER[current] + 1:
            raise HTTPException(status_code=400, detail="只能移入下一栏")
        try:
            assert_fineness_before_release(lot, target)
            if target in ("可调度",) and current == "已锁定配方":
                assert_dual_stamp_on_release(lot)
            if target == "已锁定配方" and not lot["formula_locked"]:
                sw = fetch_one(conn, "SELECT * FROM swatch_board WHERE lot_id=?", (lot_id,))
                if not sw or not sw.get("approved"):
                    raise SwatchLockGateError("色样未比对，禁止进入已锁定配方栏")
        except (FinenessGateError, DualStampError, SwatchLockGateError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        now = _now()
        conn.execute(
            "UPDATE ink_lots SET board_column=?, updated_at=? WHERE id=?",
            (target, now, lot_id),
        )
        if target == "可调度":
            conn.execute(
                "UPDATE dispatch_slots SET schedulable=1 WHERE lot_id=?",
                (lot_id,),
            )
            # 墨黑批次流到可调度即结档：同一事务里封住正式色相点
            seal_archive(conn, lot, now)
        conn.execute(
            """
            INSERT INTO board_audit(lot_id,from_column,to_column,actor,detail,created_at)
            VALUES(?,?,?,?,?,?)
            """,
            (lot_id, current, target, user["username"], "看板移栏", now),
        )
    return lot_card(db.conn, lot_id)


@router.get("/api/lots/{lot_id}")
def get_lot(
    lot_id: int,
    user: dict[str, Any] = Depends(require_user),
    db: Database = Depends(get_database),
) -> dict[str, Any]:
    card = lot_card(db.conn, lot_id)
    if not card:
        raise HTTPException(status_code=404, detail="批次不存在")
    audit = fetch_all(
        db.conn,
        "SELECT * FROM board_audit WHERE lot_id=? ORDER BY id DESC LIMIT 20",
        (lot_id,),
    )
    card["audit"] = audit
    return card


class FinenessBody(BaseModel):
    hegman: float = Field(ge=0, le=15)


@router.post("/api/lots/{lot_id}/fineness")
def record_fineness(
    lot_id: int,
    body: FinenessBody,
    user: dict[str, Any] = Depends(require_user),
    db: Database = Depends(get_database),
) -> dict[str, Any]:
    passed = body.hegman >= 7.0
    db.conn.execute(
        """
        UPDATE ink_lots SET fineness_hegman=?, fineness_pass=?, updated_at=? WHERE id=?
        """,
        (body.hegman, 1 if passed else 0, _now(), lot_id),
    )
    db.conn.commit()
    return lot_card(db.conn, lot_id)


class HueBody(BaseModel):
    hue_l: float
    hue_a: float
    hue_b: float


@router.patch("/api/lots/{lot_id}/hue")
def patch_hue(
    lot_id: int,
    body: HueBody,
    user: dict[str, Any] = Depends(require_user),
    db: Database = Depends(get_database),
) -> dict[str, Any]:
    from backend.cut_stubs.batch_archive_hue_lock import ArchivedHueError, assert_hue_editable_when_open
    from backend.cut_stubs.prelock_hue_edit import PrelockHueError, assert_hue_locked_when_formula_pending

    # 读-校验-写整段在同一写事务里；结档封口与手改不交错
    with db.write_tx() as conn:
        lot = fetch_one(conn, "SELECT * FROM ink_lots WHERE id=?", (lot_id,))
        if not lot:
            raise HTTPException(status_code=404, detail="批次不存在")
        try:
            assert_hue_editable_when_open(lot)
            assert_hue_locked_when_formula_pending(lot, editing=True)
        except (ArchivedHueError, PrelockHueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        conn.execute(
            """
            UPDATE ink_lots SET hue_l=?, hue_a=?, hue_b=?, updated_at=? WHERE id=?
            """,
            (body.hue_l, body.hue_a, body.hue_b, _now(), lot_id),
        )
    return lot_card(db.conn, lot_id)


@router.post("/api/lots/{lot_id}/release-stamp")
def apply_release_stamp(
    lot_id: int,
    user: dict[str, Any] = Depends(require_user),
    db: Database = Depends(get_database),
) -> dict[str, Any]:
    lot = fetch_one(db.conn, "SELECT * FROM ink_lots WHERE id=?", (lot_id,))
    if not lot or not lot["fineness_pass"] or not lot["viscosity_pass"]:
        raise HTTPException(status_code=422, detail="细度或粘度未达标，无法双戳")
    db.conn.execute(
        "UPDATE ink_lots SET release_stamped=1, updated_at=? WHERE id=?",
        (_now(), lot_id),
    )
    db.conn.commit()
    return lot_card(db.conn, lot_id)


class ShadowHueBody(BaseModel):
    hue_l: float
    hue_a: float
    hue_b: float
    reason: str = Field(min_length=2, max_length=200)


@router.post("/api/lots/{lot_id}/shadow-hue")
def record_shadow_hue(
    lot_id: int,
    body: ShadowHueBody,
    user: dict[str, Any] = Depends(require_user),
    db: Database = Depends(get_database),
) -> dict[str, Any]:
    """乙路径：结档后的改色只写影子重裁卷，正式色相点零改。"""
    with db.write_tx() as conn:
        lot = fetch_one(conn, "SELECT * FROM ink_lots WHERE id=?", (lot_id,))
        if not lot:
            raise HTTPException(status_code=404, detail="批次不存在")
        if not lot["batch_archived"]:
            # 口径不得混用：未结档仍走正式色相点手动修改
            raise HTTPException(status_code=409, detail="批次未结档，不走影子重裁卷")
        now = _now()
        conn.execute(
            """
            INSERT INTO shadow_hue_reworks(lot_id,hue_l,hue_a,hue_b,reason,approved,created_at)
            VALUES(?,?,?,?,?,0,?)
            """,
            (lot_id, body.hue_l, body.hue_a, body.hue_b, body.reason, now),
        )
        shadow_id = conn.execute(
            "SELECT id FROM shadow_hue_reworks WHERE lot_id=? ORDER BY id DESC LIMIT 1",
            (lot_id,),
        ).fetchone()["id"]
        conn.execute(
            """
            INSERT INTO board_audit(lot_id,from_column,to_column,actor,detail,created_at)
            VALUES(?,?,?,?,?,?)
            """,
            (
                lot_id,
                lot["board_column"],
                lot["board_column"],
                user["username"],
                "影子重裁卷落卷",
                now,
            ),
        )
    shadow = fetch_one(db.conn, "SELECT * FROM shadow_hue_reworks WHERE id=?", (shadow_id,))
    return {"status": "shadow_recorded", "shadow": shadow, "approved": False}


class ShadowApproveBody(BaseModel):
    approve: bool = True


@router.post("/api/lots/{lot_id}/shadow-hue/approve")
def approve_shadow_hue(
    lot_id: int,
    body: ShadowApproveBody,
    user: dict[str, Any] = Depends(require_user),
    db: Database = Depends(get_database),
) -> dict[str, Any]:
    """乙路径：批准后原子升正，替换正式色相点。

    批准与替换押进同一写事务；未批准仍留在影子卷。
    """
    with db.write_tx() as conn:
        lot = fetch_one(conn, "SELECT * FROM ink_lots WHERE id=?", (lot_id,))
        if not lot:
            raise HTTPException(status_code=404, detail="批次不存在")
        shadow = fetch_one(
            conn,
            "SELECT * FROM shadow_hue_reworks WHERE lot_id=? AND approved=0 ORDER BY id DESC LIMIT 1",
            (lot_id,),
        )
        if not shadow:
            raise HTTPException(status_code=404, detail="无待批准的影子重裁卷")
        if not body.approve:
            return {"status": "kept_shadow", "shadow": shadow, "approved": False}
        now = _now()
        conn.execute(
            """
            UPDATE shadow_hue_reworks SET approved=1, approved_at=? WHERE id=?
            """,
            (now, shadow["id"]),
        )
        conn.execute(
            """
            UPDATE ink_lots SET hue_l=?, hue_a=?, hue_b=?, updated_at=? WHERE id=?
            """,
            (shadow["hue_l"], shadow["hue_a"], shadow["hue_b"], now, lot_id),
        )
        conn.execute(
            """
            UPDATE batch_archive_seals SET hue_l=?, hue_a=?, hue_b=?, sealed_at=? WHERE lot_id=?
            """,
            (shadow["hue_l"], shadow["hue_a"], shadow["hue_b"], now, lot_id),
        )
        conn.execute(
            """
            INSERT INTO board_audit(lot_id,from_column,to_column,actor,detail,created_at)
            VALUES(?,?,?,?,?,?)
            """,
            (lot_id, lot["board_column"], lot["board_column"], user["username"], "影子升正", now),
        )
    shadow = fetch_one(db.conn, "SELECT * FROM shadow_hue_reworks WHERE id=?", (shadow["id"],))
    return {"status": "promoted", "shadow": shadow, "approved": True}
