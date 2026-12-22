from datetime import datetime, timezone
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.db.models import Order

# Time-based order simulator thresholds (in seconds since placed_at)
STATUS_TIMELINE = [
    (0, "PLACED"),
    (30, "ACCEPTED"),
    (90, "PREPARING"),
    (240, "OUT_FOR_DELIVERY"),
    (420, "DELIVERED"),
]

CANCELLABLE_STATUSES = {"PLACED", "ACCEPTED"}


def compute_order_status(order: Order, now: datetime | None = None) -> str:
    if order.cancelled_at is not None:
        return "CANCELLED"

    if now is None:
        now = datetime.now(timezone.utc)

    placed_at = order.placed_at
    if placed_at.tzinfo is None:
        placed_at = placed_at.replace(tzinfo=timezone.utc)

    elapsed_seconds = max(0.0, (now - placed_at).total_seconds())
    status = "PLACED"
    for threshold, label in STATUS_TIMELINE:
        if elapsed_seconds >= threshold:
            status = label
    return status


def serialize_order(order: Order, now: datetime | None = None) -> dict:
    status = compute_order_status(order, now=now)
    return {
        "order_id": order.id,
        "restaurant_id": order.restaurant_id,
        "total": order.total,
        "status": status,
        "can_cancel": status in CANCELLABLE_STATUSES,
        "placed_at": order.placed_at.isoformat(),
        "cancelled_at": order.cancelled_at.isoformat() if order.cancelled_at else None,
        "items": [
            {
                "dish_id": item.dish_id,
                "name": item.name,
                "price": item.price,
                "quantity": item.quantity,
            }
            for item in order.items
        ],
    }


def list_orders(db: Session, user_id: int) -> list[dict]:
    orders = (
        db.query(Order)
        .filter(Order.user_id == user_id)
        .order_by(Order.placed_at.desc())
        .all()
    )
    return [serialize_order(o) for o in orders]


def track_order(db: Session, user_id: int, order_id: int) -> dict:
    order = db.query(Order).filter(Order.id == order_id, Order.user_id == user_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    return serialize_order(order)


def cancel_order(db: Session, user_id: int, order_id: int) -> dict:
    order = db.query(Order).filter(Order.id == order_id, Order.user_id == user_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    status = compute_order_status(order)
    if status == "CANCELLED":
        raise HTTPException(status_code=400, detail="Order is already cancelled")
    if status not in CANCELLABLE_STATUSES:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot cancel order in status {status}. Cancellation is only allowed before PREPARING.",
        )

    order.cancelled_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(order)
    return serialize_order(order)