"""Aggregate API router."""
from fastapi import APIRouter

from app.api import analytics, audit, auth, campaigns, deliveries, drafts, imports, integrations, leads, scoring, workflows

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(imports.router)
api_router.include_router(leads.router)
api_router.include_router(scoring.router)
api_router.include_router(campaigns.router)
api_router.include_router(drafts.router)
api_router.include_router(workflows.router)
api_router.include_router(deliveries.router)
api_router.include_router(analytics.router)
api_router.include_router(integrations.router)
api_router.include_router(audit.router)
