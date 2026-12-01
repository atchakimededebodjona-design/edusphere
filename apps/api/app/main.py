import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.health import router as health_router
from app.core.config import settings
from app.core.log_context import (
    generate_request_id,
    is_acceptable_request_id,
    organization_id_var,
    request_id_var,
    school_id_var,
)
from app.core.logging_config import configure_logging
from app.modules.academics.router import router as academics_router
from app.modules.attendance.router import router as attendance_router
from app.modules.audit.router import router as audit_router
from app.modules.auth.router import router as auth_router
from app.modules.cash.router import router as cash_router
from app.modules.cashier.router import router as cashier_router
from app.modules.fees.router import router as fees_router
from app.modules.grades.router import router as grades_router
from app.modules.notifications.router import router as notifications_router
from app.modules.organizations.router import router as organizations_router
from app.modules.parent.router import router as parent_router
from app.modules.student_portal.router import router as student_portal_router
from app.modules.timetable.router import router as timetable_router
from app.modules.partners.router import router as partners_router
from app.modules.platform.router import router as platform_router
from app.modules.teacher.router import router as teacher_router
from app.modules.rbac.router import router as rbac_router
from app.modules.report_cards.router import router as report_cards_router
from app.modules.schools.router import router as schools_router
from app.modules.students.router import router as students_router
from app.modules.subscriptions.router import router as subscriptions_router
from app.modules.commissions.router import router as commissions_router
from app.modules.users.router import router as users_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Phase 16 — observabilité minimale : sans ce basicConfig, LOG_LEVEL (présent depuis la
    # Phase 0) n'était jamais réellement appliqué et les logger.warning() existants (email.py,
    # rate_limit.py) dépendaient du comportement par défaut non configuré de la bibliothèque
    # standard.
    configure_logging()
    logger.info("EduLinkage API démarrée (environment=%s)", settings.environment)
    yield


# Phase 26.2 — durcissement pré-pilote : la documentation interactive (Swagger/ReDoc) et le
# schéma OpenAPI n'ont aucune raison d'être exposés publiquement en production (surface de
# reconnaissance inutile pour un attaquant : liste exhaustive des routes, schémas de payload...).
# Aucun composant de ce dépôt (frontend, scripts, tests) n'en dépend — voir grep sur
# `openapi_url`/`/docs`/`/redoc` avant ce changement. Désactivé uniquement quand
# `environment == "production"` : le comportement en développement/test/CI est inchangé.
_docs_enabled = settings.environment != "production"

app = FastAPI(
    title="EduLinkage API",
    version="0.0.0",
    lifespan=lifespan,
    docs_url="/docs" if _docs_enabled else None,
    redoc_url="/redoc" if _docs_enabled else None,
    openapi_url="/openapi.json" if _docs_enabled else None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allowed_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    """Phase 23 — corrélation des requêtes. Réutilise un `X-Request-Id` entrant s'il a une forme
    raisonnable (voir `log_context.is_acceptable_request_id`), en génère un nouveau sinon — jamais
    prévisible (`secrets`, pas `uuid4` "à la main" ni un compteur). Posé dans des ContextVar
    (jamais en base, jamais dans une nouvelle table) pour que `RequestContextFilter`
    (logging_config.py) l'attache automatiquement à chaque ligne de log émise pendant cette
    requête, sans toucher aux appelants existants (rate_limit.py, email.py, exception handler...).

    `school_id`/`organization_id` sont extraits, au mieux-effort, des paramètres de requête déjà
    nommés ainsi (ex. `GET /students?school_id=...`) — aucun endpoit métier n'a besoin d'être
    modifié pour ça. Quand ce n'est pas présent en query string (ex. un ID de ressource dans le
    chemin), le champ reste simplement absent du log plutôt que deviné : voir
    `permissions.py::get_current_user` pour `user_id`, seul champ garanti dès qu'une requête est
    authentifiée."""
    incoming = request.headers.get("x-request-id")
    request_id = incoming if incoming and is_acceptable_request_id(incoming) else generate_request_id()

    request_id_token = request_id_var.set(request_id)
    school_token = school_id_var.set(request.query_params.get("school_id"))
    organization_token = organization_id_var.set(request.query_params.get("organization_id"))
    try:
        response = await call_next(request)
    finally:
        request_id_var.reset(request_id_token)
        school_id_var.reset(school_token)
        organization_id_var.reset(organization_token)

    response.headers["X-Request-Id"] = request_id
    return response


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    """Phase 20 — en-têtes de sécurité de base, communs à toute API HTTP moderne, sans risque de
    casser un client existant (aucun ne change le comportement fonctionnel des réponses).

    Volontairement absents ici, avec justification (voir docs/deployment/PRODUCTION_CONFIGURATION.md) :
    - `Strict-Transport-Security` (HSTS) : n'a de sens que posé par le reverse proxy qui termine
      réellement le TLS — c'est lui, pas cette application, qui sait si la connexion est HTTPS.
      L'ajouter ici avant qu'un tel proxy existe serait une affirmation non vérifiable.
    - `Content-Security-Policy` : la cible pertinente est l'app Next.js (apps/web), pas cette API
      qui ne sert que du JSON — une CSP mal calibrée peut casser silencieusement Next.js sans un
      environnement de build/hébergement réel pour la valider (consigne explicite Phase 20).
    """
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=()"
    return response


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Phase 16 — garantit une ligne de log exploitable pour toute exception qui échapperait
    encore à la gestion explicite d'un module (ex. IntegrityError non interceptée, findings déjà
    documentés en Phase 14/15 Discovery), sans jamais exposer de trace technique au client.
    N'intercepte PAS HTTPException (401/403/404/409...) : FastAPI lui garde son propre
    gestionnaire, plus spécifique, qui reste prioritaire — comportement de ces réponses
    inchangé."""
    logger.error("Exception non gérée sur %s %s", request.method, request.url.path, exc_info=exc)
    return JSONResponse(status_code=500, content={"detail": "Internal Server Error"})


app.include_router(health_router, prefix=settings.api_v1_prefix, tags=["health"])
app.include_router(audit_router, prefix=settings.api_v1_prefix, tags=["audit"])
app.include_router(auth_router, prefix=f"{settings.api_v1_prefix}/auth", tags=["auth"])
app.include_router(organizations_router, prefix=f"{settings.api_v1_prefix}/organizations", tags=["organizations"])
app.include_router(schools_router, prefix=f"{settings.api_v1_prefix}/schools", tags=["schools"])
app.include_router(rbac_router, prefix=settings.api_v1_prefix, tags=["rbac"])
app.include_router(academics_router, prefix=settings.api_v1_prefix, tags=["academics"])
app.include_router(students_router, prefix=settings.api_v1_prefix, tags=["students"])
app.include_router(grades_router, prefix=settings.api_v1_prefix, tags=["grades"])
app.include_router(report_cards_router, prefix=settings.api_v1_prefix, tags=["report_cards"])
app.include_router(users_router, prefix=f"{settings.api_v1_prefix}/users", tags=["users"])
app.include_router(attendance_router, prefix=settings.api_v1_prefix, tags=["attendance"])
app.include_router(fees_router, prefix=settings.api_v1_prefix, tags=["fees"])
app.include_router(cashier_router, prefix=settings.api_v1_prefix, tags=["cashier"])
app.include_router(cash_router, prefix=settings.api_v1_prefix, tags=["cash"])
app.include_router(notifications_router, prefix=settings.api_v1_prefix, tags=["notifications"])
app.include_router(parent_router, prefix=settings.api_v1_prefix, tags=["parent"])
app.include_router(student_portal_router, prefix=settings.api_v1_prefix, tags=["student"])
app.include_router(timetable_router, prefix=settings.api_v1_prefix, tags=["timetable"])
app.include_router(platform_router, prefix=settings.api_v1_prefix, tags=["platform"])
app.include_router(partners_router, prefix=settings.api_v1_prefix, tags=["partners"])
app.include_router(teacher_router, prefix=settings.api_v1_prefix, tags=["teacher"])
app.include_router(subscriptions_router, prefix=settings.api_v1_prefix, tags=["subscriptions"])
app.include_router(commissions_router, prefix=settings.api_v1_prefix, tags=["commissions"])
