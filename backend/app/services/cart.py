from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.db.models import Cart, CartItem, Dish, Restaurant


def get_or_create_cart(db: Session, user_id: int) -> Cart:
    cart = db.query(Cart).filter(Cart.user_id == user_id).first()
    if not cart:
        cart = Cart(user_id=user_id, restaurant_id=None, version=1)
        db.add(cart)
        db.commit()
        db.refresh(cart)
    return cart


def view_cart(db: Session, user_id: int) -> dict:
    cart = get_or_create_cart(db, user_id)
    items_out = []
    total = 0.0

    for item in cart.items:
        dish = db.query(Dish).filter(Dish.id == item.dish_id).first()
        if not dish:
            continue
        subtotal = round(dish.price * item.quantity, 2)
        total += subtotal
        items_out.append(
            {
                "dish_id": dish.id,
                "name": dish.name,
                "price": dish.price,
                "quantity": item.quantity,
                "subtotal": subtotal,
                "veg": dish.veg,
                "jain": dish.jain,
                "allergens": dish.allergens,
            }
        )

    restaurant = None
    if cart.restaurant_id:
        r = db.query(Restaurant).filter(Restaurant.id == cart.restaurant_id).first()
        if r:
            restaurant = {"id": r.id, "name": r.name, "is_open": r.is_open}

    return {
        "cart_id": cart.id,
        "version": cart.version,
        "restaurant": restaurant,
        "items": items_out,
        "total": round(total, 2),
    }


def add_to_cart(db: Session, user_id: int, dish_id: int, quantity: int = 1) -> dict:
    if quantity <= 0:
        raise HTTPException(status_code=400, detail="Quantity must be at least 1")

    dish = db.query(Dish).filter(Dish.id == dish_id).first()
    if not dish:
        raise HTTPException(status_code=404, detail="Dish not found")

    restaurant = db.query(Restaurant).filter(Restaurant.id == dish.restaurant_id).first()
    if not restaurant or not restaurant.is_open:
        raise HTTPException(status_code=400, detail="Blocked: restaurant is currently closed")

    cart = get_or_create_cart(db, user_id)

    # Keep one restaurant per cart
    if cart.restaurant_id is not None and cart.restaurant_id != dish.restaurant_id:
        raise HTTPException(
            status_code=409,
            detail="Cart can only contain items from one restaurant. Clear cart first.",
        )

    cart.restaurant_id = dish.restaurant_id
    existing = (
        db.query(CartItem)
        .filter(CartItem.cart_id == cart.id, CartItem.dish_id == dish.id)
        .first()
    )
    if existing:
        existing.quantity = quantity
    else:
        db.add(CartItem(cart_id=cart.id, dish_id=dish.id, quantity=quantity))

    cart.version += 1
    db.commit()
    return view_cart(db, user_id)


def remove_from_cart(db: Session, user_id: int, dish_id: int) -> dict:
    cart = get_or_create_cart(db, user_id)
    item = (
        db.query(CartItem)
        .filter(CartItem.cart_id == cart.id, CartItem.dish_id == dish_id)
        .first()
    )
    if not item:
        raise HTTPException(status_code=404, detail="Item not in cart")

    db.delete(item)
    db.flush()

    remaining = db.query(CartItem).filter(CartItem.cart_id == cart.id).count()
    if remaining == 0:
        cart.restaurant_id = None

    cart.version += 1
    db.commit()
    return view_cart(db, user_id)


def clear_cart(db: Session, user_id: int) -> dict:
    cart = get_or_create_cart(db, user_id)
    db.query(CartItem).filter(CartItem.cart_id == cart.id).delete()
    cart.restaurant_id = None
    cart.version += 1
    db.commit()
    return view_cart(db, user_id)