import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

NotificationType = Literal[
    "ANNOUNCEMENT",
    "REPORT_CARD_PUBLISHED",
    "PAYMENT_RECORDED",
    "STUDENT_ABSENT",
    "FEE_OVERDUE",
    "SUBSCRIPTION_RENEWAL_DUE",
    "SUBSCRIPTION_EXPIRED",
    "SUBSCRIPTION_INVOICE_DUE",
    "SUBSCRIPTION_PAYMENT_CONFIRMED",
]


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    type: NotificationType
    title: str
    body: str
    created_at: datetime
    read_at: datetime | None


class NotificationListOut(BaseModel):
    items: list[NotificationOut]
    # Curseur à repasser en `before` pour la page suivante (plus ancien que le dernier élément
    # retourné) — `None` s'il n'y a plus rien à charger. Pas de convention de pagination
    # préexistante dans ce dépôt (confirmé par la Discovery Phase 19/21) : premier choix, par
    # keyset sur `created_at` plutôt que par offset, pour rester correct même si de nouvelles
    # notifications arrivent entre deux pages.
    next_before: datetime | None


class UnreadCountOut(BaseModel):
    count: int


AnnouncementTargetType = Literal["SCHOOL", "CLASS"]
# 2026-11-17 — QUI reçoit l'annonce, en plus de la portée (école entière ou classes) :
# ALL = comportement d'avant (tous les comptes de la portée) ; PARENTS ; TEACHERS ; STAFF = personnel
# de l'école (direction, administration, comptabilité, caisse), pour l'école entière seulement.
# 2026-12-01 — STUDENTS = élèves qui ont un compte (migration 0039).
AnnouncementAudience = Literal["ALL", "PARENTS", "TEACHERS", "STAFF", "STUDENTS"]


class AnnouncementCreate(BaseModel):
    school_id: uuid.UUID
    title: str = Field(min_length=1, max_length=255)
    body: str = Field(min_length=1, max_length=2000)
    target_type: AnnouncementTargetType
    class_ids: list[uuid.UUID] | None = None
    audience: AnnouncementAudience = "ALL"


class AnnouncementResult(BaseModel):
    recipient_count: int


class AnnouncementHistoryEntry(BaseModel):
    """Phase 22 — une ligne = une annonce déjà envoyée (regroupement de ses `Notification`
    destinataires). La cible (SCHOOL/CLASS) n'est pas persistée par le modèle `Notification`
    (voir service.py::create_announcement) : volontairement absente ici plutôt qu'inventée."""

    title: str
    body: str
    type: NotificationType
    created_at: datetime
    recipient_count: int


class AnnouncementHistoryOut(BaseModel):
    items: list[AnnouncementHistoryEntry]
    next_before: datetime | None


# --- Notifications téléphone (Web Push, 2026-11-17) ----------------------------------------------
_BASE64URL_PATTERN = r"^[A-Za-z0-9_-]+={0,2}$"


class PushConfigOut(BaseModel):
    """`enabled` : le serveur a sa paire de clés ; `public_key` : clé publique VAPID (publique par
    nature, transmise au navigateur pour s'abonner)."""

    enabled: bool
    public_key: str | None


class PushDeviceKeys(BaseModel):
    p256dh: str = Field(min_length=16, max_length=255, pattern=_BASE64URL_PATTERN)
    auth: str = Field(min_length=8, max_length=255, pattern=_BASE64URL_PATTERN)


class PushDeviceIn(BaseModel):
    """Abonnement renvoyé par `PushManager.subscribe()` du navigateur. L'adresse d'envoi n'est
    acceptée que chez un service de notification connu, en HTTPS (voir notifications/push.py)."""

    endpoint: str = Field(min_length=12, max_length=2048)
    keys: PushDeviceKeys

    @field_validator("endpoint")
    @classmethod
    def _known_push_service(cls, value: str) -> str:
        from app.modules.notifications.push import is_allowed_push_endpoint

        if not is_allowed_push_endpoint(value):
            raise ValueError("Unsupported push service endpoint")
        return value


class PushDeviceForget(BaseModel):
    endpoint: str = Field(min_length=12, max_length=2048)
