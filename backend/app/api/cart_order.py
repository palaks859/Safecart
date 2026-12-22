from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth.deps import get_current_user
from app.db.models import User
from app.db.session import get_db
from app.services import cart as cart_service
from app.services import order as order_service

router = APIRouter(prefix="/api", tags=["cart-and-orders"])


class AddToCartRequest(BaseModel):
    dish_id: int
    quantity: int = Field(default=1, ge=1, le=50)


class PlaceOrderRequest(BaseModel):
    confirmation_id: str | None = None
    second_confirm: bool = False


@router.get("/cart")
def get_cart(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return cart_service.view_cart(db, user.id)


@router.post("/cart/items")
def add_item(
    body: AddToCartRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return cart_service.add_to_cart(db, user.id, body.dish_id, body.quantity)


@router.delete("/cart/items/{dish_id}")
def delete_item(
    dish_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return cart_service.remove_from_cart(db, user.id, dish_id)


@router.delete("/cart")
def clear_cart(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return cart_service.clear_cart(db, user.id)


@router.post("/orders/preview")
def preview_order(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return order_service.preview_order(db, user.id)


@router.post("/orders/place")
def place_order(
    body: PlaceOrderRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return order_service.place_order(db, user.id, body.confirmation_id, body.second_confirm)


@router.get("/orders")
def list_orders(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return {"orders": order_service.list_orders(db, user.id)}


@router.get("/orders/{order_id}")
def track_order(
    order_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return order_service.track_order(db, user.id, order_id)


@router.post("/orders/{order_id}/cancel")
def cancel_order(
    order_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return order_service.cancel_order(db, user.id, order_id)