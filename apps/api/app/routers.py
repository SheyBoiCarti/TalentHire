from app import health
from app.modules.settings.router import router as settings_router
from app.modules.vacancies.router import router as vacancies_router

ROUTERS = (health.router, settings_router, vacancies_router)
