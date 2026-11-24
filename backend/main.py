import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from app.error_handlers import register_error_handlers

from app.amenities import router as amenities
from app.images import router as images
from app.images.resize import SIZED_DIR
from app.requote import router as requote
from app.my_reservations import router as my_reservations
from app.member_rates import router as member_rates
from app.routers import auth_tokens, breakdown, cancel, health, hotels, login, logout, modify, payment, points, redemption, register, reservations, search, verify_total

app = FastAPI(title="SuiteSpot API", version="0.1.0")
register_error_handlers(app)

# Comma-separated. Trailing "/" is stripped because browsers send Origin without one.
CORS_ORIGINS = [
    o.strip().rstrip("/")
    for o in os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",")
    if o.strip()
]
# Vercel preview deploys for this project only (team-scoped URLs). Set to "" to disable.
CORS_ORIGIN_REGEX = os.getenv(
    "CORS_ORIGIN_REGEX",
    r"https://suitespot(-[a-z0-9-]+)?-buyans-projects-56ef48dc\.vercel\.app",
) or None

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_origin_regex=CORS_ORIGIN_REGEX,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(search.router)
app.include_router(auth_tokens.router)
app.include_router(register.router)
app.include_router(login.router)
app.include_router(hotels.router)
app.include_router(reservations.router)
app.include_router(payment.router)
app.include_router(logout.router)
app.include_router(cancel.router)
app.include_router(verify_total.router)
app.include_router(modify.router)
app.include_router(breakdown.router)
app.include_router(redemption.router)
app.include_router(points.router)
app.include_router(images.router)
app.include_router(amenities.router)
app.include_router(requote.router)
app.include_router(my_reservations.router)
app.include_router(member_rates.router)

# Resized hotel photos (1.3.1), built by `python -m app.images` or the seed.
app.mount("/media", StaticFiles(directory=SIZED_DIR, check_dir=False), name="media")
