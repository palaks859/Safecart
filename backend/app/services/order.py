import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import Cart, CartItem, Confirmation, Dish, Order, OrderItem, Profile, Restaurant
from app.rules.engine import evaluate_cart

STATUS_TIMELINE = [
    (0, "PLACED"),
    (30, "ACCEPTED"),
    (90, "PREPARING"),
    (240, "OUT_FOR_DELIVERY"),
    (420, "DELIVERED"),
]

CANCELLABLE_STATUSES = {"PLACED", "ACCEPTED"}


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def _load_cart_bundle(db: Session, user_id: int) -> tuple[Cart, list[tuple[Dish, int]], Restaurant | None, Profile]:
    cart = db.query(Cart).filter(Cart.user_id == user_id).first()
    if not cart or not cart.items:
        raise HTTPException(status_code=400, detail="Cart is empty")

    profile = db.query(Profile).filter(Profile.user_id == user_id).first()
    if not profile:
        raise HTTPException(status_code=404, detail="Profile not found")

    items_with_dishes: list[tuple[Dish, int]] = []
    for item in cart.items:
        dish = db.query(Dish).filter(Dish.id == item.dish_id).first()
        if not dish:
            raise HTTPException(status_code=400, detail=f"Dish {item.dish_id} no longer exists")
        items_with_dishes.append((dish, item.quantity))

    restaurant = (
        db.query(Restaurant).filter(Restaurant.id == cart.restaurant_id).first()
        if cart.restaurant_id
        else None
    )
    return cart, items_with_dishes, restaurant, profile


def compute_cart_hash(items_with_dishes: list[tuple[Dish, int]], address: str) -> str:
    payload = {
        "address": (address or "").strip(),
        "items": sorted(
            [
                {
                    "dish_id": d.id,
                    "quantity": qty,
                    "price": round(float(d.price), 2),
                }
                for d, qty in items_with_dishes
            ],
            key=lambda x: x["dish_id"],
        ),
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def preview_order(db: Session, user_id: int) -> dict:
    cart, items_with_dishes, restaurant, profile = _load_cart_bundle(db, user_id)
    receipt = evaluate_cart(items_with_dishes, restaurant, profile)
    if not receipt["safe_to_order"]:
        reasons = "; ".join(b["reason"] for b in receipt["blocked"]) or "Safety rule failed"
        raise HTTPException(status_code=400, detail=reasons)

    cart_hash = compute_cart_hash(items_with_dishes, profile.address)
    conf_id = f"conf_{secrets.token_hex(12)}"
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=settings.CONFIRMATION_EXPIRY_SECONDS)

    conf = Confirmation(
        id=conf_id,
        user_id=user_id,
        cart_hash=cart_hash,
        total=receipt["total"],
        expires_at=expires_at,
        used_at=None,
    )
    db.add(conf)
    db.commit()

    return {
        "confirmation_id": conf_id,
        "expires_at": expires_at.isoformat(),
        "cart_hash": cart_hash,
        "restaurant": {"id": restaurant.id, "name": restaurant.name} if restaurant else None,
        "items": [
            {
                "dish_id": d.id,
                "name": d.name,
                "price": d.price,
                "quantity": qty,
                "subtotal": round(d.price * qty, 2),
            }
            for d, qty in items_with_dishes
        ],
        "trust_receipt": receipt,
    }


def place_order(
    db: Session,
    user_id: int,
    confirmation_id: str | None,
    second_confirm: bool = False,
) -> dict:
    if not confirmation_id:
        raise HTTPException(status_code=400, detail="Missing confirmation_id. Call preview_order first.")

    conf = db.query(Confirmation).filter(Confirmation.id == confirmation_id).first()
    if not conf or conf.user_id != user_id:
        raise HTTPException(status_code=403, detail="Invalid confirmation_id for this user")

    if conf.used_at is not None:
        raise HTTPException(status_code=409, detail="Confirmation ID has already been used")

    now = datetime.now(timezone.utc)
    if _ensure_utc(conf.expires_at) < now:
        raise HTTPException(status_code=410, detail="Confirmation ID has expired. Call preview_order again.")

    cart, items_with_dishes, restaurant, profile = _load_cart_bundle(db, user_id)

    current_hash = compute_cart_hash(items_with_dishes, profile.address)
    if current_hash != conf.cart_hash:
        raise HTTPException(
            status_code=409,
            detail="Cart or address changed since preview. Call preview_order again.",
        )

    # Re-run all safety rules (profile may have changed since preview)
    receipt = evaluate_cart(items_with_dishes, restaurant, profile)
    if not receipt["safe_to_order"]:
        reasons = "; ".join(b["reason"] for b in receipt["blocked"]) or "Safety rule failed"
        raise HTTPException(status_code=400, detail=reasons)

    if receipt["high_value_requires_second_confirm"] and not second_confirm:
        raise HTTPException(
            status_code=400,
            detail=f"High-value order (> ₹{settings.HIGH_VALUE_THRESHOLD_INR}) requires second_confirm=true",
        )

    # Atomic transaction: mark confirmation used, create order + items, clear cart
    conf.used_at = now
    order = Order(
        user_id=user_id,
        confirmation_id=conf.id,
        restaurant_id=cart.restaurant_id,
        total=receipt["total"],
        placed_at=now,
        cancelled_at=None,
    )
    db.add(order)
    db.flush()

    for dish, qty in items_with_dishes:
        db.add(
            OrderItem(
                order_id=order.id,
                dish_id=dish.id,
                name=dish.name,
                price=dish.price,
                quantity=qty,
            )
        )

    db.query(CartItem).filter(CartItem.cart_id == cart.id).delete()
    cart.restaurant_id = None
    cart.version += 1

    db.commit()
    db.refresh(order)
    return serialize_order(order, now=now)


def compute_order_status(order: Order, now: datetime | None = None) -> str:
    if order.cancelled_at is not None:
        return "CANCELLED"

    if now is None:
        now = datetime.now(timezone.utc)

    elapsed_seconds = max(0.0, (_ensure_utc(now) - _ensure_utc(order.placed_at)).total_seconds())
    status = "PLACED"
    for threshold, label in STATUS_TIMELINE:
        if elapsed_seconds >= threshold:
            status = label
    return status


def serialize_order(order: Order, now: datetime | None = None) -> dict:
    status = compute_order_status(order, now=now)
    return {
        "order_id": order.id,
        "confirmation_id": order.confirmation_id,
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