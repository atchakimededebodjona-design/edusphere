import uuid
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.email import send_email_best_effort
from app.core.rate_limit import ensure_refresh_not_rate_limited, register_refresh_attempt
from app.core.security import (
    create_access_token,
    generate_opaque_token,
    hash_opaque_token,
    hash_password,
    refresh_token_expiry,
    verify_password,
)
from app.core.tenancy import apply_tenant_context, set_platform_wide_context
from app.modules.auth.models import PasswordResetToken, UserSession
from app.modules.auth.schemas import TokenPair
from app.modules.rbac.models import UserRole
from app.modules.schools.models import School
from app.modules.schools.status import DEACTIVATED_SCHOOL_DETAIL, has_usable_role
from app.modules.users.models import User

PASSWORD_RESET_TOKEN_EXPIRE_MINUTES = 30

# 2026-11-24 — décision produit : l'écran de connexion dit pourquoi elle échoue. Seuls les comptes
# déjà enregistrés sur la plateforme (créés par l'administration, jamais par inscription libre)
# peuvent se connecter ; une adresse inconnue reçoit « Compte inexistant ». Ce choix remplace le
# message unique de la Phase 13 (HIGH #2), qui cachait volontairement l'existence d'un compte : il
# devient possible de vérifier qu'une adresse a un compte. Ce qui freine les essais en masse reste
# la limitation de débit (app/core/rate_limit.py) : 5 échecs par adresse en 5 minutes, 50 échecs par
# adresse IP en 15 minutes, une adresse inconnue comptant comme un échec. Le statut reste 401 dans
# tous les cas, donc le comptage de app/modules/auth/router.py::login est inchangé.
UNKNOWN_ACCOUNT_DETAIL = (
    "Compte inexistant. Vérifiez l'adresse email : les comptes sont créés par l'administration de l'école."
)
WRONG_PASSWORD_DETAIL = "Mot de passe incorrect."
# Annoncé seulement avec le BON mot de passe : un tiers qui ne le connaît pas lit « Mot de passe
# incorrect » et n'apprend pas que le compte est désactivé.
INACTIVE_ACCOUNT_DETAIL = "Ce compte est désactivé. Contactez l'administration de votre école."

# Phase 13 : hash bcrypt précalculé une seule fois, au chargement du module. `authenticate()` le
# vérifie pour une adresse inconnue : chaque essai coûte le même travail, que le compte existe ou
# non. Le mot de passe d'origine n'a aucune importance : ce hash n'est jamais censé correspondre.
_DUMMY_PASSWORD_HASH = hash_password("edusphere-timing-mitigation-placeholder")


async def authenticate(db: AsyncSession, email: str, password: str) -> User:
    result = await db.execute(select(User).where(User.email == email.lower()))
    user = result.scalar_one_or_none()

    if user is None:
        # Un compte supprimé par la plateforme arrive aussi ici : son adresse a été effacée
        # (platform/accounts.py::delete_account).
        verify_password(password, _DUMMY_PASSWORD_HASH)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=UNKNOWN_ACCOUNT_DETAIL)

    if not verify_password(password, user.hashed_password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=WRONG_PASSWORD_DETAIL)

    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=INACTIVE_ACCOUNT_DETAIL)

    # 2026-12-01 (migration 0038) — école désactivée par la plateforme : refus si AUCUN rôle du compte
    # n'est encore utilisable (un rôle dans une autre école en service suffit). Annoncé seulement avec
    # le bon mot de passe, comme un compte désactivé. Contexte du compte posé pour lire ses rôles.
    await apply_tenant_context(db, user.id)
    if not await has_usable_role(db, user.id):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=DEACTIVATED_SCHOOL_DETAIL)

    user.last_login_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(user)
    return user


async def _issue_tokens(
    db: AsyncSession, user: User, device_id: str | None, ip: str | None, user_agent: str | None
) -> TokenPair:
    # Phase 22 — `user_sessions` a désormais une policy RLS restreinte à `user_id =
    # app.current_user_id` (voir migration 0012). Ce point d'appel (login/register/refresh) crée
    # toujours la ligne dans une transaction qui vient de démarrer après un commit précédent (le
    # SET LOCAL d'un contexte tenant antérieur, s'il existait, a déjà expiré) : bypass explicite
    # et légitime, même motif que `create_organization_with_admin`/`get_report_card_by_verification_code` — `user`
    # est déjà authentifié à ce stade (mot de passe vérifié ou refresh token valide résolu),
    # créer sa propre session ne peut exposer aucune donnée d'un autre utilisateur.
    await set_platform_wide_context(db)
    refresh_token = generate_opaque_token()
    session = UserSession(
        id=uuid.uuid4(),
        user_id=user.id,
        refresh_token_hash=hash_opaque_token(refresh_token),
        device_id=device_id,
        ip=ip,
        user_agent=user_agent,
        expires_at=refresh_token_expiry(),
    )
    db.add(session)
    await db.commit()

    access_token = create_access_token(user.id)
    return TokenPair(access_token=access_token, refresh_token=refresh_token)


async def login(
    db: AsyncSession, email: str, password: str, device_id: str | None, ip: str | None, user_agent: str | None
) -> TokenPair:
    user = await authenticate(db, email, password)
    return await _issue_tokens(db, user, device_id, ip, user_agent)


async def _get_active_session(db: AsyncSession, refresh_token: str) -> UserSession:
    # Appelée uniquement par refresh()/logout(), avant toute authentification (le refresh token
    # opaque EST l'autorisation, comme le code de vérification de bulletin) — aucun contexte
    # tenant n'a jamais été appliqué à ce stade. Bypass RLS explicite, même motif que
    # `get_report_card_by_verification_code` (Phase 22 — voir migration 0012).
    await set_platform_wide_context(db)
    token_hash = hash_opaque_token(refresh_token)
    result = await db.execute(select(UserSession).where(UserSession.refresh_token_hash == token_hash))
    session = result.scalar_one_or_none()

    invalid = HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired refresh token")
    if session is None:
        raise invalid
    now = datetime.now(timezone.utc)
    if session.revoked_at is not None or session.expires_at < now:
        raise invalid
    return session


async def refresh(db: AsyncSession, refresh_token: str, ip: str | None, user_agent: str | None) -> TokenPair:
    session = await _get_active_session(db, refresh_token)

    user = await db.get(User, session.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired refresh token")
    # 2026-12-01 — même règle qu'à la connexion (contexte plateforme déjà posé par _get_active_session).
    if not await has_usable_role(db, user.id):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=DEACTIVATED_SCHOOL_DETAIL)

    # Phase 20 — vérifié seulement après validation du token présenté (session active, utilisateur
    # trouvé) et AVANT toute mutation : un jeton invalide ne consomme jamais le compteur d'un vrai
    # utilisateur, et une requête rate-limitée ne brûle jamais le jeton encore valide du client
    # (voir app/core/rate_limit.py::ensure_refresh_not_rate_limited pour le choix de la clé user_id).
    await ensure_refresh_not_rate_limited(user.id)
    await register_refresh_attempt(user.id)

    session.revoked_at = datetime.now(timezone.utc)
    await db.commit()

    return await _issue_tokens(db, user, session.device_id, ip, user_agent)


async def logout(db: AsyncSession, refresh_token: str) -> None:
    session = await _get_active_session(db, refresh_token)
    session.revoked_at = datetime.now(timezone.utc)
    await db.commit()


async def list_sessions(db: AsyncSession, user_id: uuid.UUID) -> list[UserSession]:
    now = datetime.now(timezone.utc)
    result = await db.execute(
        select(UserSession)
        .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None), UserSession.expires_at > now)
        .order_by(UserSession.created_at.desc())
    )
    return list(result.scalars().all())


async def revoke_session(db: AsyncSession, user_id: uuid.UUID, session_id: uuid.UUID) -> None:
    session = await db.get(UserSession, session_id)
    if session is None or session.user_id != user_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    session.revoked_at = datetime.now(timezone.utc)
    await db.commit()


async def _resolve_single_school_for_user(db: AsyncSession, user_id: uuid.UUID) -> School | None:
    """Phase 24B — identité d'expéditeur pour l'email de réinitialisation de mot de passe.

    Règle explicite et volontairement stricte (aucun choix arbitraire) : seule une école
    UNIQUE et non ambiguë devient l'identité affichée. Un utilisateur sans rattachement scolaire
    (rôle plateforme, ou rôle scopé uniquement à l'organisation — `school_id` NULL, ex. le
    SCHOOL_ADMIN créé par `create_organization_with_admin`) ou rattaché à PLUSIEURS écoles (ex. un enseignant
    intervenant dans deux établissements) retombe sur l'identité plateforme (EduLinkage) —
    jamais une école choisie au hasard parmi plusieurs possibles.

    `user_roles` a une policy RLS scopée par tenant (migration 0002) : cette fonction doit être
    appelée alors que `set_platform_wide_context` est déjà actif sur `db` (comme c'est déjà le
    cas dans `request_password_reset` pour l'écriture du `PasswordResetToken`), et AVANT le
    `db.commit()` qui suit — un commit réinitialise ce contexte (`SET LOCAL`), même piège déjà
    documenté partout ailleurs dans ce projet pour cette même raison."""
    result = await db.execute(
        select(UserRole.school_id).where(UserRole.user_id == user_id, UserRole.school_id.isnot(None)).distinct()
    )
    school_ids = [row[0] for row in result.all()]
    if len(school_ids) != 1:
        return None
    return await db.get(School, school_ids[0])


async def request_password_reset(db: AsyncSession, email: str) -> str | None:
    """Retourne le token brut uniquement hors production (email non intégré en Phase 1).

    Phase 13 (HIGH #2) : un travail équivalent (génération + hachage d'un token) est effectué
    même pour un email inexistant, pour réduire l'écart de coût CPU par rapport à la branche
    "compte existant" ci-dessous. Mitigation PARTIELLE, documentée comme telle (voir
    PHASE_13_IMPLEMENTATION.md) : le principal facteur de latence restant — l'écriture en base
    puis l'envoi de l'email, potentiellement un appel réseau SMTP variable — n'est pas équilibré
    ici. Le faire proprement demanderait soit un délai artificiel disproportionné sur toutes les
    requêtes, soit une file d'attente différée : les deux sont explicitement hors périmètre de
    cette phase (pas de queue/worker sans besoin démontré). La limitation de débit déjà en place
    (Phase 10.1 — 3 tentatives/15 min par email) reste la protection principale contre une
    exploitation pratique de ce résidu."""
    result = await db.execute(select(User).where(User.email == email.lower()))
    user = result.scalar_one_or_none()
    if user is None:
        # Travail factice de coût comparable à la préparation du token réel ci-dessous, sans
        # écriture en base ni envoi d'email (jamais d'email supplémentaire pour un compte
        # inexistant — voir docstring).
        hash_opaque_token(generate_opaque_token())
        return None  # ne pas révéler si l'email existe

    raw_token = generate_opaque_token()
    # Unauthenticated (identifié seulement par email) — bypass RLS explicite pour cet INSERT :
    # un INSERT ORM déclenche un RETURNING implicite (colonnes à valeur par défaut serveur,
    # `created_at`) qui exige que la ligne soit aussi visible via la policy de SELECT, pas
    # seulement autorisée en écriture (Phase 22 — voir migration 0012).
    await set_platform_wide_context(db)
    reset_token = PasswordResetToken(
        id=uuid.uuid4(),
        user_id=user.id,
        token_hash=hash_opaque_token(raw_token),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=PASSWORD_RESET_TOKEN_EXPIRE_MINUTES),
    )
    db.add(reset_token)
    # Phase 24B — résolu AVANT le commit ci-dessous (voir docstring de
    # `_resolve_single_school_for_user` : le contexte platform-wide déjà actif quelques lignes
    # plus haut est nécessaire pour lire `user_roles` sous RLS, et un commit le réinitialise).
    # Ne révèle rien sur l'existence du compte : cette résolution n'a lieu que sur la branche où
    # `user` existe déjà, exactement comme l'écriture du token juste au-dessus — aucune nouvelle
    # distinction observable par rapport au comportement déjà en place.
    school = await _resolve_single_school_for_user(db, user.id)
    await db.commit()

    await send_email_best_effort(
        user.email,
        "Réinitialisation de votre mot de passe EduLinkage",
        f"Pour définir un nouveau mot de passe, ouvrez ce lien (valable "
        f"{PASSWORD_RESET_TOKEN_EXPIRE_MINUTES} minutes) :\n"
        f"{settings.public_web_base_url}/reset-password?token={raw_token}",
        from_name=school.name if school else None,
        reply_to=school.email if school else None,
        school_id=school.id if school else None,
    )

    return None if settings.environment == "production" else raw_token


async def reset_password(db: AsyncSession, token: str, new_password: str) -> None:
    # Unauthenticated (le token opaque EST l'autorisation) — bypass RLS explicite pour pouvoir
    # lire/marquer utilisé ce PasswordResetToken (Phase 22 — voir migration 0012).
    await set_platform_wide_context(db)
    token_hash = hash_opaque_token(token)
    result = await db.execute(select(PasswordResetToken).where(PasswordResetToken.token_hash == token_hash))
    reset_token = result.scalar_one_or_none()

    invalid = HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired reset token")
    now = datetime.now(timezone.utc)
    if reset_token is None or reset_token.used_at is not None or reset_token.expires_at < now:
        raise invalid

    user = await db.get(User, reset_token.user_id)
    if user is None:
        raise invalid

    user.hashed_password = hash_password(new_password)
    user.password_set_at = now
    reset_token.used_at = now
    # 2026-11-17 (revue de sécurité) — un nouveau mot de passe ferme TOUTES les sessions ouvertes du
    # compte : quelqu'un qui aurait volé une session (téléphone perdu, poste partagé) en est exclu,
    # au lieu de rester connecté jusqu'à 30 jours. Les autres jetons de réinitialisation encore
    # valides sont aussi rendus inutilisables.
    await db.execute(
        update(UserSession)
        .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await db.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None))
        .values(used_at=now)
    )
    await db.commit()
