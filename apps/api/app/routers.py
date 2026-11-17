from app import health
from app.modules.settings.router import router as settings_router

ROUTERS = (health.router, settings_router)
