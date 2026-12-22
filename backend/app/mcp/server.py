from contextvars import ContextVar
from typing import Any
from fastapi import HTTPException
import jwt
from mcp.server.mcpserver import MCPServer
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from app.auth.security import decode_access_token
from app.db.models import Dish, Profile, Restaurant, User
from app.db.session import SessionLocal
from app.rules.engine import check_dish_rules
from app.services import cart as cart_service
from app.services import order as order_service
from app.services import search as search_service

current_user_id_var: ContextVar[int | None] = ContextVar("current_user_id", default=None)

mcp = MCPServer("SafeCart (Twiggy Genie)")


def _require_user_id() -> int:
    uid = current_user_id_var.get()
    if uid is None:
        raise ValueError("Unauthorized: missing or invalid Bearer token")
    return uid


def _handle_http_error(exc: HTTPException) -> dict[str, Any]:
    return {"error": True, "status_code": exc.status_code, "message": str(exc.detail)}


@mcp.tool()
def search_restaurants(
    city: str | None = None,
    cuisine: str | None = None,
    veg_only: bool = False,
    max_price: float | None = None,
    min_rating: float | None = None,
    max_eta: int | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    """Search restaurants with filters for city, cuisine, veg, price, rating, and delivery ETA."""
    user_id = _require_user_id()
    db = SessionLocal()
    try:
        profile = db.query(Profile).filter(Profile.user_id == user_id).first()
        user_location = profile.location if profile else ""
        results = search_service.search_restaurants(
            db=db,
            user_location=user_location,
            city=city or (profile.city if profile else None),
            cuisine=cuisine,
            veg_only=veg_only,
            max_price=max_price,
            min_rating=min_rating,
            max_eta=max_eta,
            limit=limit,
        )
        return {"results": results, "count": len(results)}
    finally:
        db.close()


@mcp.tool()
def get_menu(restaurant_id: int) -> dict[str, Any]:
    """Get dishes of one restaurant, annotated with any safety blocked reasons for this user."""
    user_id = _require_user_id()
    db = SessionLocal()
    try:
        profile = db.query(Profile).filter(Profile.user_id == user_id).first()
        user_location = profile.location if profile else ""
        menu = search_service.get_menu(db=db, restaurant_id=restaurant_id, user_location=user_location)
        if not menu:
            return {"error": True, "message": f"Restaurant {restaurant_id} not found"}

        if profile:
            rest_obj = db.query(Restaurant).filter(Restaurant.id == restaurant_id).first()
            dish_map = {
                d.id: d for d in db.query(Dish).filter(Dish.restaurant_id == restaurant_id).all()
            }
            for item in menu["dishes"]:
                d_obj = dish_map.get(item["id"])
                if d_obj:
                    reasons = [
                        r.reason
                        for r in check_dish_rules(d_obj, rest_obj, profile)
                        if not r.passed and r.severity == "block"
                    ]
                    item["blocked"] = len(reasons) > 0
                    item["blocked_reasons"] = reasons
        return menu
    finally:
        db.close()


@mcp.tool()
def add_to_cart(dish_id: int, quantity: int = 1) -> dict[str, Any]:
    """Add a dish to the cart or update its quantity. Enforces diet, allergen, and open rules."""
    user_id = _require_user_id()
    db = SessionLocal()
    try:
        return cart_service.add_to_cart(db, user_id, dish_id, quantity)
    except HTTPException as exc:
        return _handle_http_error(exc)
    finally:
        db.close()


@mcp.tool()
def view_cart() -> dict[str, Any]:
    """View current cart items, total, and Trust Receipt checks."""
    user_id = _require_user_id()
    db = SessionLocal()
    try:
        return cart_service.view_cart(db, user_id)
    finally:
        db.close()


@mcp.tool()
def preview_order() -> dict[str, Any]:
    """Generate a Trust Receipt and a short-lived confirmation_id for the current cart."""
    user_id = _require_user_id()
    db = SessionLocal()
    try:
        return order_service.preview_order(db, user_id)
    except HTTPException as exc:
        return _handle_http_error(exc)
    finally:
        db.close()


@mcp.tool()
def place_order(confirmation_id: str, second_confirm: bool = False) -> dict[str, Any]:
    """Place an order using a valid confirmation_id from preview_order."""
    user_id = _require_user_id()
    db = SessionLocal()
    try:
        return order_service.place_order(db, user_id, confirmation_id, second_confirm)
    except HTTPException as exc:
        return _handle_http_error(exc)
    finally:
        db.close()


@mcp.tool()
def track_order(order_id: int) -> dict[str, Any]:
    """Get the current simulated status of an order."""
    user_id = _require_user_id()
    db = SessionLocal()
    try:
        return order_service.track_order(db, user_id, order_id)
    except HTTPException as exc:
        return _handle_http_error(exc)
    finally:
        db.close()


@mcp.tool()
def cancel_order(order_id: int) -> dict[str, Any]:
    """Cancel an order if it is still before PREPARING."""
    user_id = _require_user_id()
    db = SessionLocal()
    try:
        return order_service.cancel_order(db, user_id, order_id)
    except HTTPException as exc:
        return _handle_http_error(exc)
    finally:
        db.close()


class MCPBearerAuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return JSONResponse({"detail": "Missing Bearer token"}, status_code=401)
        token = auth[len("Bearer "):].strip()
        try:
            user_id = decode_access_token(token)
        except (jwt.PyJWTError, ValueError, KeyError):
            return JSONResponse({"detail": "Invalid or expired token"}, status_code=401)

        db = SessionLocal()
        try:
            exists = db.query(User.id).filter(User.id == user_id).first()
            if not exists:
                return JSONResponse({"detail": "User not found"}, status_code=401)
        finally:
            db.close()

        ctx_token = current_user_id_var.set(user_id)
        try:
            return await call_next(request)
        finally:
            current_user_id_var.reset(ctx_token)


def get_mcp_app():
    sub_app = mcp.streamable_http_app()
    sub_app.add_middleware(MCPBearerAuthMiddleware)
    return sub_app