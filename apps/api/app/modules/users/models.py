import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_platform_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Migration 0035 — compte supprimé par la plateforme : données personnelles effacées, ligne
    # gardée pour l'historique (voir platform/accounts.py). NULL tant que le compte existe.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL", name="fk_users_deleted_by"), nullable=True
    )
    # Migration 0036 — photo d'identité (chemin dans le stockage), voir users/photo.py.
    photo_path: Mapped[str | None] = mapped_column(String(500), nullable=True)

    # Migration 0041 — date à laquelle le compte a eu un mot de passe CONNU de quelqu'un : choisi par le titulaire
    # (lien reçu par e-mail), ou donné par la plateforme à la création. NULL : seulement le mot de passe aléatoire
    # d'une invitation, donc un compte qui n'a encore jamais pu servir.
    password_set_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    @property
    def has_chosen_password(self) -> bool:
        return self.password_set_at is not None or self.last_login_at is not None

    @property
    def has_photo(self) -> bool:
        return self.photo_path is not None
