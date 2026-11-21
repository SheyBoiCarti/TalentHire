from app import demo, health
from app.jobs.router import router as jobs_router
from app.modules.applications.router import router as applications_router
from app.modules.candidates.profile_router import router as profile_router
from app.modules.candidates.router import router as candidates_router
from app.modules.documents.router import router as documents_router
from app.modules.evaluation.router import router as evaluations_router
from app.modules.settings.router import router as settings_router
from app.modules.vacancies.router import router as vacancies_router

ROUTERS = (
    health.router,
    settings_router,
    vacancies_router,
    candidates_router,
    profile_router,
    applications_router,
    evaluations_router,
    jobs_router,
    documents_router,
    demo.router,
)
