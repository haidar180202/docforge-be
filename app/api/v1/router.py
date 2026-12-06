"""API v1 aggregation."""

from __future__ import annotations

from fastapi import APIRouter

from app.auth.router import router as auth_router
from app.jobs.router import router as jobs_router
from app.preferences.router import router as preferences_router
from app.templates.router import router as templates_router

api_router = APIRouter()
api_router.include_router(auth_router, prefix="/auth", tags=["auth"])
api_router.include_router(preferences_router, prefix="/preferences", tags=["preferences"])
api_router.include_router(templates_router, prefix="/templates", tags=["templates"])
api_router.include_router(jobs_router, prefix="/jobs", tags=["jobs"])

__all__ = ["api_router"]
