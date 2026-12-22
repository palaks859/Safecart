from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.auth.deps import get_current_user
from app.db.models import Profile, User
from app.db.session import get_db
from app.services import search as search_service

router = APIRouter(prefix="/api", tags=["commerce"])


@router.get("/restaurants/search")
def search_restaurants(
    city: str | None = Query(default=None),
    cuisine: str | None = Query(default=None),
    veg_only: bool = Query(default=False),
    max_price: float | None = Query(default=None),
    min_rating: float | None = Query(default=None),
    max_eta: int | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    profile = db.query(Profile).filter(Profile.user_id == user.id).first()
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


@router.get("/restaurants/{restaurant_id}/menu")
def get_restaurant_menu(
    restaurant_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    profile = db.query(Profile).filter(Profile.user_id == user.id).first()
    user_location = profile.location if profile else ""
    menu = search_service.get_menu(db=db, restaurant_id=restaurant_id, user_location=user_location)
    if not menu:
        raise HTTPException(status_code=404, detail="Restaurant not found")
    return menu