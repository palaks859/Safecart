from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.auth import router as auth_router
from app.api.cart_order import router as cart_order_router
from app.api.commerce import router as commerce_router
from app.api.eval import router as eval_router
from app.config import settings
from app.mcp.server import get_mcp_app

app = FastAPI(title="SafeCart (Twiggy Genie)", version="0.1.0")

origins = [o.strip() for o in settings.CORS_ORIGINS.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(eval_router)
app.include_router(commerce_router)
app.include_router(cart_order_router)

app.mount("/mcp", get_mcp_app())


@app.get("/health")
def health():
    return {"status": "ok"}