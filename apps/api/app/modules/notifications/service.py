import uuid
from datetime import date, datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import set_platform_wide_context
from app.modules.academics.models import ClassSubject, SchoolClass, TeacherAssignment
from app.modules.attendance.models import AttendanceAbsenceEmailReminder, AttendanceRecord
from app.modules.fees.models import FeeOverdueEmailReminder, FeeOverdueSmsReminder, Payment
from app.modules.notifications.models import Notification
from app.modules.notifications.schemas import NotificationType
from app.modules.rbac.models import Role, UserRole
from app.modules.report_cards.models import ReportCard
from app.modules.students.models import Guardian, Student, StudentEnrollment, StudentGuardian
from app.modules.users.models import User

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100


async def create_notifications(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    school_id: uuid.UUID,
    recipient_user_ids: set[uuid.UUID],
    type_: NotificationType,
    title: str,
    body: str,
    student_fee_id: uuid.UUID | None = None,
) -> int:
    """Écriture en masse (un seul lot `add_all` + `flush`), jamais une boucle de requêtes
    individuelles — voir PHASE_21_DISCOVERY.md §15. `notifications` est la seule table de ce
    projet dont la policy RLS restreint la lecture à `recipient_user_id`, pas à l'organisation
    (voir migration 0011) : sous cette policy, une INSERT pour un destinataire qui n'est pas
    l'utilisateur courant serait refusée par `FORCE ROW LEVEL SECURITY` sans ce contexte
    plateforme — motif identique à `auth/service.py::register` (créer une ligne pour un tiers,
    sans exposer aucune donnée d'un autre tenant, puisque `recipient_user_ids` a déjà été résolu
    de façon tenant-sûre par l'appelant).

    IMPORTANT : élargit le contexte tenant de la transaction courante jusqu'à son commit — à
    appeler uniquement en toute fin de traitement, jamais avant une lecture sensible restante
    dans la même transaction (voir les points d'appel `notify_report_card_published`/
    `notify_payment_recorded`/`create_announcement`, chacun l'appelle en dernier)."""
    if not recipient_user_ids:
        return 0

    await set_platform_wide_context(db)
    for user_id in recipient_user_ids:
        db.add(
            Notification(
                id=uuid.uuid4(),
                school_id=school_id,
                organization_id=organization_id,
                recipient_user_id=user_id,
                type=type_,
                title=title,
                body=body,
                student_fee_id=student_fee_id,
            )
        )
    await db.flush()
    return len(recipient_user_ids)


async def resolve_guardian_user_ids_for_student(db: AsyncSession, student_id: uuid.UUID, school_id: uuid.UUID) -> set[uuid.UUID]:
    """Tuteurs de cet élève disposant d'un compte utilisateur (`Guardian.user_id` non nul) — un
    guardian sans compte n'a par définition aucune destination pour une notification in-app
    (contrairement à l'email, qui ne nécessite qu'une adresse — voir Discovery §10.A)."""
    result = await db.execute(
        select(Guardian.user_id)
        .join(StudentGuardian, StudentGuardian.guardian_id == Guardian.id)
        .where(
            StudentGuardian.student_id == student_id,
            StudentGuardian.school_id == school_id,
            Guardian.user_id.isnot(None),
        )
    )
    return {row[0] for row in result.all()}


async def notify_report_card_published(db: AsyncSession, report_card: ReportCard) -> None:
    student = await db.get(Student, report_card.student_id)
    if student is None:
        return
    recipient_ids = await resolve_guardian_user_ids_for_student(db, student.id, report_card.school_id)
    await create_notifications(
        db,
        organization_id=report_card.organization_id,
        school_id=report_card.school_id,
        recipient_user_ids=recipient_ids,
        type_="REPORT_CARD_PUBLISHED",
        title="Bulletin disponible",
        # Jamais de moyenne/rang/appréciation dans le corps — même principe que l'email existant
        # (report_cards/service.py::prepare_report_card_published_notifications), le détail reste
        # consultable uniquement après authentification dans l'app (voir Discovery §12/§30).
        body=f"Le bulletin de {student.first_name} {student.last_name} est disponible.",
    )


async def notify_payment_recorded(db: AsyncSession, student: Student, payment: Payment) -> None:
    recipient_ids = await resolve_guardian_user_ids_for_student(db, student.id, payment.school_id)
    await create_notifications(
        db,
        organization_id=payment.organization_id,
        school_id=payment.school_id,
        recipient_user_ids=recipient_ids,
        type_="PAYMENT_RECORDED",
        title="Paiement enregistré",
        # Contenu minimal, aucun montant/détail comptable — voir Discovery §29.
        body=f"Un paiement a été enregistré pour {student.first_name} {student.last_name}.",
    )


async def notify_student_absent(db: AsyncSession, student: Student, record: AttendanceRecord) -> None:
    """Phase 27 Sprint 1 — même pattern que `notify_payment_recorded`/`notify_report_card_published`
    ci-dessus : destinataires résolus via `resolve_guardian_user_ids_for_student` (tuteurs avec
    compte uniquement), contenu minimal (aucune mention de motif/justification — cohérent avec
    l'absence de détail comptable dans `notify_payment_recorded`). Accord de genre sur
    "marqué(e) absent(e)" via `Student.sex`, seule donnée déjà disponible pour ça. L'appelant
    (`attendance/service.py::maybe_notify_absence`) est seul responsable de la règle "uniquement
    quand le statut DEVIENT ABSENT" — cette fonction ne fait que créer la notification."""
    gender_suffix = "e" if student.sex == "F" else ""
    recipient_ids = await resolve_guardian_user_ids_for_student(db, student.id, record.school_id)
    await create_notifications(
        db,
        organization_id=record.organization_id,
        school_id=record.school_id,
        recipient_user_ids=recipient_ids,
        type_="STUDENT_ABSENT",
        title="Absence signalée",
        body=f"{student.first_name} {student.last_name} a été marqué{gender_suffix} absent{gender_suffix}.",
    )


async def existing_fee_overdue_recipient_ids(db: AsyncSession, student_fee_id: uuid.UUID) -> set[uuid.UUID]:
    """Destinataires ayant déjà reçu un rappel `FEE_OVERDUE` pour CETTE `StudentFee` — base de
    l'idempotence structurelle du job (Sprint 1.2, voir fees/overdue_reminders.py), pas une
    recherche par texte. Élargit le contexte tenant comme `create_notifications` : cette lecture
    doit voir les notifications de n'importe quelle organisation (le job est plateforme entière),
    jamais uniquement celles de l'appelant courant (qui n'existe pas ici, motif identique)."""
    await set_platform_wide_context(db)
    result = await db.execute(
        select(Notification.recipient_user_id).where(
            Notification.student_fee_id == student_fee_id, Notification.type == "FEE_OVERDUE"
        )
    )
    return {row[0] for row in result.all()}


async def resolve_guardian_emails_without_account_for_student(
    db: AsyncSession, student_id: uuid.UUID, school_id: uuid.UUID
) -> list[tuple[uuid.UUID, str, str]]:
    """Sprint 1.3 — pendant de `resolve_guardian_user_ids_for_student` ci-dessus pour le canal
    email : tuteurs de cet élève SANS compte utilisateur (`Guardian.user_id IS NULL`) mais avec
    une adresse email renseignée. Un tuteur avec compte n'apparaît jamais ici, même si son email
    est aussi renseigné — il reçoit uniquement le rappel in-app (`notify_fee_overdue`), jamais les
    deux canaux à la fois (voir fees/overdue_reminders.py)."""
    result = await db.execute(
        select(Guardian.id, Guardian.full_name, Guardian.email)
        .join(StudentGuardian, StudentGuardian.guardian_id == Guardian.id)
        .where(
            StudentGuardian.student_id == student_id,
            StudentGuardian.school_id == school_id,
            Guardian.user_id.is_(None),
            Guardian.email.isnot(None),
        )
    )
    return [
        (guardian_id, full_name, email) for guardian_id, full_name, email in result.all() if email is not None
    ]


async def resolve_guardian_user_ids_for_students(
    db: AsyncSession, student_school_pairs: set[tuple[uuid.UUID, uuid.UUID]]
) -> dict[tuple[uuid.UUID, uuid.UUID], set[uuid.UUID]]:
    """Version batchée de `resolve_guardian_user_ids_for_student` ci-dessus — Phase 27 Sprint
    1.2bis, corrige un N+1 confirmé par mesure dans `fees/overdue_reminders.py::
    send_overdue_fee_reminders` (une requête par élève, jusqu'à ~1400 élèves en une seule
    exécution du job plateforme). Une seule requête pour TOUS les couples (student_id, school_id)
    demandés plutôt qu'une par couple — le filtre `school_id` (pas exprimable proprement en une
    seule clause SQL pour plusieurs couples distincts) est réappliqué en mémoire, résultat
    strictement identique à N appels de la version non batchée. N'affecte aucun autre appelant :
    `resolve_guardian_user_ids_for_student` (singulier) reste inchangée, toujours utilisée telle
    quelle par `notify_report_card_published`/`notify_payment_recorded`/`notify_student_absent`."""
    if not student_school_pairs:
        return {}
    student_ids = {student_id for student_id, _ in student_school_pairs}
    result = await db.execute(
        select(StudentGuardian.student_id, StudentGuardian.school_id, Guardian.user_id)
        .join(Guardian, Guardian.id == StudentGuardian.guardian_id)
        .where(
            StudentGuardian.student_id.in_(student_ids),
            Guardian.user_id.isnot(None),
        )
    )
    by_pair: dict[tuple[uuid.UUID, uuid.UUID], set[uuid.UUID]] = {pair: set() for pair in student_school_pairs}
    for student_id, school_id, user_id in result.all():
        pair = (student_id, school_id)
        if pair in by_pair:
            by_pair[pair].add(user_id)
    return by_pair


async def resolve_guardians_without_account_for_students(
    db: AsyncSession, student_school_pairs: set[tuple[uuid.UUID, uuid.UUID]]
) -> dict[tuple[uuid.UUID, uuid.UUID], list[tuple[uuid.UUID, str, str | None, str | None]]]:
    """PR #16 — remplace `resolve_guardian_emails_without_account_for_students` : renvoie
    désormais À LA FOIS `email` et `phone` (chacun potentiellement `None`) pour chaque tuteur SANS
    compte utilisateur, plutôt que de ne sélectionner que ceux ayant un email — l'appelant
    (`fees/overdue_reminders.py`) décide seul, pour chaque tuteur, quel canal utiliser (SMS
    prioritaire si un numéro valide existe, email en repli sinon) : cette fonction ne filtre plus
    sur un canal précis, elle résout seulement "les tuteurs sans compte de ces élèves", une seule
    fois, en lot — même motif et mêmes garanties que `resolve_guardian_user_ids_for_students`
    (Phase 27 Sprint 1.2bis). N'affecte pas `attendance/service.py`
    (`resolve_guardian_emails_without_account_for_student`, version singulière, reste inchangée,
    seul appelant distinct)."""
    if not student_school_pairs:
        return {}
    student_ids = {student_id for student_id, _ in student_school_pairs}
    result = await db.execute(
        select(
            StudentGuardian.student_id,
            StudentGuardian.school_id,
            Guardian.id,
            Guardian.full_name,
            Guardian.email,
            Guardian.phone,
        )
        .join(Guardian, Guardian.id == StudentGuardian.guardian_id)
        .where(
            StudentGuardian.student_id.in_(student_ids),
            Guardian.user_id.is_(None),
        )
    )
    by_pair: dict[tuple[uuid.UUID, uuid.UUID], list[tuple[uuid.UUID, str, str | None, str | None]]] = {
        pair: [] for pair in student_school_pairs
    }
    for student_id, school_id, guardian_id, full_name, email, phone in result.all():
        pair = (student_id, school_id)
        if pair in by_pair:
            by_pair[pair].append((guardian_id, full_name, email, phone))
    return by_pair


async def existing_fee_overdue_emailed_guardian_ids(db: AsyncSession, student_fee_id: uuid.UUID) -> set[uuid.UUID]:
    """Sprint 1.3 — pendant de `existing_fee_overdue_recipient_ids` ci-dessus pour le canal email :
    lit `fee_overdue_email_reminders` plutôt que `notifications` (un tuteur sans compte n'a
    structurellement aucun `recipient_user_id` sous lequel apparaître dans cette dernière table —
    voir fees/models.py::FeeOverdueEmailReminder). Élargit le contexte tenant comme
    `existing_fee_overdue_recipient_ids` : le job est plateforme entière."""
    await set_platform_wide_context(db)
    result = await db.execute(
        select(FeeOverdueEmailReminder.guardian_id).where(
            FeeOverdueEmailReminder.student_fee_id == student_fee_id
        )
    )
    return {row[0] for row in result.all()}


async def existing_fee_overdue_recipient_stages_for_fees(
    db: AsyncSession, student_fee_ids: set[uuid.UUID]
) -> dict[uuid.UUID, dict[uuid.UUID, set[str]]]:
    """PR #15 — remplace `existing_fee_overdue_recipient_ids_for_fees` (même motif de batching,
    Phase 27 Sprint 1.2bis) : renvoie désormais, pour chaque frais et chaque destinataire, l'
    ENSEMBLE des paliers ("J0"/"J7"/"J30") déjà notifiés — plus un simple ensemble de
    destinataires — pour que l'appelant puisse déterminer le PROCHAIN palier non encore envoyé
    (voir `fees/overdue_reminders.py::_next_stage_to_send`). Un destinataire peut légitimement
    apparaître avec plusieurs paliers au fil des exécutions successives du job."""
    if not student_fee_ids:
        return {}
    await set_platform_wide_context(db)
    result = await db.execute(
        select(Notification.student_fee_id, Notification.recipient_user_id, Notification.reminder_stage).where(
            Notification.student_fee_id.in_(student_fee_ids), Notification.type == "FEE_OVERDUE"
        )
    )
    by_fee: dict[uuid.UUID, dict[uuid.UUID, set[str]]] = {fee_id: {} for fee_id in student_fee_ids}
    for fee_id, recipient_id, stage in result.all():
        if stage is None:
            continue
        by_fee[fee_id].setdefault(recipient_id, set()).add(stage)
    return by_fee


async def existing_fee_overdue_emailed_guardian_stages_for_fees(
    db: AsyncSession, student_fee_ids: set[uuid.UUID]
) -> dict[uuid.UUID, dict[uuid.UUID, set[str]]]:
    """PR #15 — pendant email de `existing_fee_overdue_recipient_stages_for_fees` ci-dessus,
    remplace `existing_fee_overdue_emailed_guardian_ids_for_fees` (même motif de batching)."""
    if not student_fee_ids:
        return {}
    await set_platform_wide_context(db)
    result = await db.execute(
        select(
            FeeOverdueEmailReminder.student_fee_id,
            FeeOverdueEmailReminder.guardian_id,
            FeeOverdueEmailReminder.reminder_stage,
        ).where(FeeOverdueEmailReminder.student_fee_id.in_(student_fee_ids))
    )
    by_fee: dict[uuid.UUID, dict[uuid.UUID, set[str]]] = {fee_id: {} for fee_id in student_fee_ids}
    for fee_id, guardian_id, stage in result.all():
        by_fee[fee_id].setdefault(guardian_id, set()).add(stage)
    return by_fee


async def existing_fee_overdue_sms_stages_for_fees(
    db: AsyncSession, student_fee_ids: set[uuid.UUID]
) -> dict[uuid.UUID, dict[uuid.UUID, set[str]]]:
    """PR #16 — pendant SMS de `existing_fee_overdue_emailed_guardian_stages_for_fees` ci-dessus,
    même motif de batching. Lit `fee_overdue_sms_reminders` par `guardian_id` — JAMAIS par numéro
    de téléphone (voir app/core/phone.py et fees/models.py::FeeOverdueSmsReminder) : un tuteur qui
    change de numéro entre deux exécutions reste le même destinataire pour la cadence."""
    if not student_fee_ids:
        return {}
    await set_platform_wide_context(db)
    result = await db.execute(
        select(
            FeeOverdueSmsReminder.student_fee_id,
            FeeOverdueSmsReminder.guardian_id,
            FeeOverdueSmsReminder.reminder_stage,
        ).where(FeeOverdueSmsReminder.student_fee_id.in_(student_fee_ids))
    )
    by_fee: dict[uuid.UUID, dict[uuid.UUID, set[str]]] = {fee_id: {} for fee_id in student_fee_ids}
    for fee_id, guardian_id, stage in result.all():
        by_fee[fee_id].setdefault(guardian_id, set()).add(stage)
    return by_fee


async def existing_absence_emailed_guardian_ids(
    db: AsyncSession, student_id: uuid.UUID, absence_date: date
) -> set[uuid.UUID]:
    """Sprint 1.8 — pendant de `existing_fee_overdue_emailed_guardian_ids` ci-dessus pour les
    absences : lit `attendance_absence_email_reminders` (un tuteur sans compte n'a structurellement
    aucun `recipient_user_id` sous lequel apparaître dans `notifications`). Contrairement à son
    équivalent frais (job plateforme entière), cette lecture s'exécute dans le contexte tenant
    normal de la requête en cours — aucun élargissement nécessaire, la policy RLS générique de
    cette table filtre déjà correctement par organisation."""
    result = await db.execute(
        select(AttendanceAbsenceEmailReminder.guardian_id).where(
            AttendanceAbsenceEmailReminder.student_id == student_id,
            AttendanceAbsenceEmailReminder.absence_date == absence_date,
        )
    )
    return {row[0] for row in result.all()}


async def notify_fee_overdue(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    school_id: uuid.UUID,
    student_id: uuid.UUID,
    student_fee_id: uuid.UUID,
    title: str,
    body: str,
) -> int:
    """Un seul rappel par (StudentFee, destinataire) — voir `existing_fee_overdue_recipient_ids`
    ci-dessus (contrôle applicatif) et l'index unique partiel `uq_notifications_fee_overdue_recipient`
    (migration 0013, dernière ligne de défense contre une double exécution concurrente)."""
    recipient_ids = await resolve_guardian_user_ids_for_student(db, student_id, school_id)
    already_notified = await existing_fee_overdue_recipient_ids(db, student_fee_id)
    to_notify = recipient_ids - already_notified
    return await create_notifications(
        db,
        organization_id=organization_id,
        school_id=school_id,
        recipient_user_ids=to_notify,
        type_="FEE_OVERDUE",
        title=title,
        body=body,
        student_fee_id=student_fee_id,
    )


async def resolve_school_member_user_ids(db: AsyncSession, school_id: uuid.UUID, organization_id: uuid.UUID) -> set[uuid.UUID]:
    """Tous les comptes rattachés à cette école : rôle scopé directement à cette école, OU rôle
    porté au niveau organisation SANS école précise (`school_id IS NULL` — ex. le SCHOOL_ADMIN créé
    à l'inscription, `auth/service.py::register`). Parents, enseignants, staff, administration
    inclus, puisque tous obtiennent une `UserRole` scopée de cette façon quel que soit leur rôle
    (voir PHASE_21_DISCOVERY.md §10).

    Volontairement PLUS STRICT que `users/service.py::list_users_for_school` (qui matche tout
    `organization_id` égal, sans exiger `school_id IS NULL` sur cette branche) : pour une
    fonctionnalité de diffusion de masse comme une annonce, laisser cette condition telle quelle
    inclurait aussi le personnel d'une AUTRE école de la même organisation dès lors qu'il a un
    rôle explicitement scopé à cette autre école — une fuite cross-école inacceptable pour une
    annonce, même si le risque pratique de `list_users_for_school` (un écran de gestion, pas de
    diffusion) est moindre. Non corrigé dans `list_users_for_school` lui-même : hors périmètre de
    cette phase."""
    result = await db.execute(
        select(UserRole.user_id.distinct()).where(
            or_(
                UserRole.school_id == school_id,
                and_(UserRole.organization_id == organization_id, UserRole.school_id.is_(None)),
            )
        )
    )
    return {row[0] for row in result.all()}


async def resolve_class_guardian_user_ids(db: AsyncSession, class_ids: list[uuid.UUID], school_id: uuid.UUID) -> set[uuid.UUID]:
    """Tuteurs avec compte des élèves activement inscrits dans une des classes ciblées."""
    result = await db.execute(
        select(Guardian.user_id.distinct())
        .join(StudentGuardian, StudentGuardian.guardian_id == Guardian.id)
        .join(Student, Student.id == StudentGuardian.student_id)
        .join(
            StudentEnrollment,
            (StudentEnrollment.student_id == Student.id) & (StudentEnrollment.status == "ACTIVE"),
        )
        .where(
            StudentEnrollment.class_id.in_(class_ids),
            StudentGuardian.school_id == school_id,
            Guardian.user_id.isnot(None),
        )
    )
    return {row[0] for row in result.all()}


async def resolve_class_teacher_user_ids(
    db: AsyncSession, class_ids: list[uuid.UUID], school_id: uuid.UUID, organization_id: uuid.UUID
) -> set[uuid.UUID]:
    """Enseignants réellement habilités à enseigner une des classes ciblées.

    Portail enseignant — une annonce de classe doit atteindre l'enseignant de cette classe (section
    2 de la Phase), ce qui annule la décision précédente (Discovery §14/§21, qui réservait les
    annonces de classe aux seuls tuteurs). Ajouté en UNION de `resolve_class_guardian_user_ids`,
    jamais à sa place : les tuteurs restent destinataires.

    La TeacherAssignment seule ne suffit pas : elle peut survivre à un rôle TEACHER révoqué (voir
    academics/router.py, aucune suppression en cascade de TeacherAssignment sur retrait du rôle).
    Exigés en plus, tous explicitement : un UserRole TEACHER actif rattaché à CETTE organisation ET
    CETTE école (même garde que `is_teacher_only`), un compte actif, jamais un platform admin."""
    result = await db.execute(
        select(TeacherAssignment.user_id.distinct())
        .join(ClassSubject, ClassSubject.id == TeacherAssignment.class_subject_id)
        .join(User, User.id == TeacherAssignment.user_id)
        .join(
            UserRole,
            and_(
                UserRole.user_id == TeacherAssignment.user_id,
                UserRole.organization_id == organization_id,
                UserRole.school_id == school_id,
            ),
        )
        .join(Role, and_(Role.id == UserRole.role_id, Role.code == "TEACHER"))
        .where(
            ClassSubject.class_id.in_(class_ids),
            ClassSubject.school_id == school_id,
            User.is_active.is_(True),
            User.is_platform_admin.is_(False),
        )
    )
    return {row[0] for row in result.all()}


# 2026-11-17 — « personnel de l'école » d'une annonce : direction, administration, comptabilité,
# caisse et personnel. Jamais un rôle plateforme ni partenaire (rôles hors école).
STAFF_ROLE_CODES: tuple[str, ...] = ("SCHOOL_ADMIN", "DIRECTOR", "STAFF", "ACCOUNTANT", "CAISSIER")


async def resolve_school_guardian_user_ids(db: AsyncSession, school_id: uuid.UUID) -> set[uuid.UUID]:
    """Tuteurs avec compte des élèves activement inscrits dans une classe de CETTE école — même
    règle que `resolve_class_guardian_user_ids`, appliquée à toutes les classes de l'école."""
    result = await db.execute(
        select(Guardian.user_id.distinct())
        .join(StudentGuardian, StudentGuardian.guardian_id == Guardian.id)
        .join(Student, Student.id == StudentGuardian.student_id)
        .join(
            StudentEnrollment,
            (StudentEnrollment.student_id == Student.id) & (StudentEnrollment.status == "ACTIVE"),
        )
        .join(SchoolClass, SchoolClass.id == StudentEnrollment.class_id)
        .where(
            SchoolClass.school_id == school_id,
            StudentGuardian.school_id == school_id,
            Guardian.user_id.isnot(None),
        )
    )
    return {row[0] for row in result.all()}


async def resolve_class_student_user_ids(
    db: AsyncSession, class_ids: list[uuid.UUID], school_id: uuid.UUID
) -> set[uuid.UUID]:
    """2026-12-01 (migration 0039) — comptes « Élève » actifs reliés à une fiche inscrite (ACTIVE)
    dans l'une des classes `class_ids` de CETTE école."""
    result = await db.execute(
        select(Student.user_id.distinct())
        .join(
            StudentEnrollment,
            (StudentEnrollment.student_id == Student.id) & (StudentEnrollment.status == "ACTIVE"),
        )
        .join(User, User.id == Student.user_id)
        .where(
            StudentEnrollment.class_id.in_(class_ids),
            Student.school_id == school_id,
            Student.user_id.isnot(None),
            User.is_active.is_(True),
        )
    )
    return {row[0] for row in result.all()}


async def resolve_school_role_user_ids(
    db: AsyncSession, school_id: uuid.UUID, organization_id: uuid.UUID, role_codes: tuple[str, ...]
) -> set[uuid.UUID]:
    """Comptes actifs ayant l'un de `role_codes` dans CETTE école — rôle scopé à l'école, ou porté
    au niveau organisation sans école précise (même portée stricte que
    `resolve_school_member_user_ids`). Jamais un platform admin."""
    result = await db.execute(
        select(UserRole.user_id.distinct())
        .join(Role, Role.id == UserRole.role_id)
        .join(User, User.id == UserRole.user_id)
        .where(
            Role.code.in_(role_codes),
            or_(
                UserRole.school_id == school_id,
                and_(UserRole.organization_id == organization_id, UserRole.school_id.is_(None)),
            ),
            User.is_active.is_(True),
            User.is_platform_admin.is_(False),
        )
    )
    return {row[0] for row in result.all()}


async def create_announcement(
    db: AsyncSession,
    *,
    school_id: uuid.UUID,
    organization_id: uuid.UUID,
    title: str,
    body: str,
    target_type: str,
    class_ids: list[uuid.UUID] | None,
    audience: str = "ALL",
) -> set[uuid.UUID]:
    """Renvoie les comptes notifiés (2026-11-17 : l'appelant leur envoie aussi la notification
    téléphone, voir notifications/push.py).

    Portée (`target_type`) : école entière ou classes. Destinataires (`audience`, 2026-11-17) :
    - ALL : comme avant — école entière = tous ses comptes ; classes = parents et enseignants ;
    - PARENTS : tuteurs avec compte des élèves inscrits (de l'école ou des classes choisies) ;
    - TEACHERS : enseignants de l'école, ou enseignants affectés aux classes choisies ;
    - STAFF : personnel de l'école (`STAFF_ROLE_CODES`), école entière seulement ;
    - STUDENTS (2026-12-01) : élèves qui ont un compte ; pour des classes, ceux qui y sont inscrits.
      ALL pour des classes inclut aussi ces élèves."""
    if target_type == "CLASS":
        if not class_ids:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="class_ids is required for CLASS target")
        if audience == "STAFF":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="The STAFF audience is only available for the whole school"
            )
        result = await db.execute(select(SchoolClass.id).where(SchoolClass.id.in_(class_ids), SchoolClass.school_id == school_id))
        found_ids = {row[0] for row in result.all()}
        if found_ids != set(class_ids):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="One or more classes do not belong to this school")
        recipient_ids: set[uuid.UUID] = set()
        if audience in ("ALL", "PARENTS"):
            recipient_ids |= await resolve_class_guardian_user_ids(db, class_ids, school_id)
        if audience in ("ALL", "TEACHERS"):
            recipient_ids |= await resolve_class_teacher_user_ids(db, class_ids, school_id, organization_id)
        if audience in ("ALL", "STUDENTS"):
            recipient_ids |= await resolve_class_student_user_ids(db, class_ids, school_id)
    else:  # SCHOOL
        if class_ids:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="SCHOOL target must not include class_ids")
        if audience == "PARENTS":
            recipient_ids = await resolve_school_guardian_user_ids(db, school_id)
        elif audience == "TEACHERS":
            recipient_ids = await resolve_school_role_user_ids(db, school_id, organization_id, ("TEACHER",))
        elif audience == "STAFF":
            recipient_ids = await resolve_school_role_user_ids(db, school_id, organization_id, STAFF_ROLE_CODES)
        elif audience == "STUDENTS":
            recipient_ids = await resolve_school_role_user_ids(db, school_id, organization_id, ("STUDENT",))
        else:
            recipient_ids = await resolve_school_member_user_ids(db, school_id, organization_id)

    await create_notifications(
        db,
        organization_id=organization_id,
        school_id=school_id,
        recipient_user_ids=recipient_ids,
        type_="ANNOUNCEMENT",
        title=title,
        body=body,
    )
    await db.commit()
    return recipient_ids


async def list_school_announcements(
    db: AsyncSession, school_id: uuid.UUID, organization_id: uuid.UUID, before: datetime | None, limit: int
) -> tuple[list[dict], datetime | None]:
    """Phase 22 — historique en lecture seule des annonces déjà envoyées pour une école, à
    l'usage de SCHOOL_ADMIN/DIRECTOR (même permission `announcements.manage` que l'envoi).

    `notifications` est restreinte par la policy RLS `recipient_user_id` (migration 0011) : un
    administrateur n'est pas forcément destinataire de ses propres annonces ciblées CLASS (seuls
    les tuteurs le sont, voir `resolve_class_guardian_user_ids`) — une lecture sous son contexte
    tenant normal ne verrait donc jamais ces envois-là. Bypass RLS explicite et délibéré via
    `set_platform_wide_context`, même motif que `create_notifications` : la tenant-sûreté est
    garantie ici par le filtre `school_id`/`organization_id` explicite ci-dessous, pas par la
    policy. Ne renvoie JAMAIS `recipient_user_id`/`read_at` (pas d'accusé de lecture par
    destinataire — hors périmètre, voir PHASE_21_IMPLEMENTATION.md §21) : uniquement un agrégat
    (titre/corps/type/date/nombre de destinataires), déjà connu de l'auteur au moment de l'envoi
    (`recipient_count` était déjà retourné par `POST /announcements`). Les lignes d'une même
    annonce partagent exactement le même `created_at` (une seule transaction, un seul `flush` —
    `now()` PostgreSQL est stable pour toute la transaction), d'où le regroupement par
    (title, body, type, created_at) sans nouvelle colonne "announcement_id"."""
    await set_platform_wide_context(db)

    page_size = min(max(limit, 1), MAX_PAGE_SIZE)
    stmt = (
        select(
            Notification.title,
            Notification.body,
            Notification.type,
            Notification.created_at,
            func.count().label("recipient_count"),
        )
        .where(
            Notification.school_id == school_id,
            Notification.organization_id == organization_id,
            Notification.type == "ANNOUNCEMENT",
        )
        .group_by(Notification.title, Notification.body, Notification.type, Notification.created_at)
    )
    if before is not None:
        stmt = stmt.where(Notification.created_at < before)
    stmt = stmt.order_by(Notification.created_at.desc()).limit(page_size + 1)

    result = await db.execute(stmt)
    rows = result.all()

    has_more = len(rows) > page_size
    items = rows[:page_size]
    next_before = items[-1].created_at if has_more else None
    entries = [
        {
            "title": row.title,
            "body": row.body,
            "type": row.type,
            "created_at": row.created_at,
            "recipient_count": row.recipient_count,
        }
        for row in items
    ]
    return entries, next_before


# --- Lecture / non-lue ---------------------------------------------------------------------------


async def list_notifications(
    db: AsyncSession, user_id: uuid.UUID, before: datetime | None, limit: int
) -> tuple[list[Notification], datetime | None]:
    page_size = min(max(limit, 1), MAX_PAGE_SIZE)
    stmt = select(Notification).where(Notification.recipient_user_id == user_id)
    if before is not None:
        stmt = stmt.where(Notification.created_at < before)
    stmt = stmt.order_by(Notification.created_at.desc()).limit(page_size + 1)

    result = await db.execute(stmt)
    rows = list(result.scalars().all())

    has_more = len(rows) > page_size
    items = rows[:page_size]
    next_before = items[-1].created_at if has_more else None
    return items, next_before


async def count_unread(db: AsyncSession, user_id: uuid.UUID) -> int:
    result = await db.execute(
        select(func.count())
        .select_from(Notification)
        .where(Notification.recipient_user_id == user_id, Notification.read_at.is_(None))
    )
    return result.scalar_one()


async def mark_read(db: AsyncSession, user_id: uuid.UUID, notification_id: uuid.UUID) -> Notification:
    notification = await db.get(Notification, notification_id)
    # RLS restreint déjà `db.get` aux notifications de `user_id` (ou contexte plateforme) — ce
    # contrôle applicatif reste une seconde ligne de défense, motif systématique de ce projet.
    if notification is None or notification.recipient_user_id != user_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found")
    if notification.read_at is None:
        notification.read_at = datetime.now(timezone.utc)
        await db.flush()
        await db.refresh(notification)
        await db.commit()
    return notification


async def mark_all_read(db: AsyncSession, user_id: uuid.UUID) -> int:
    result = await db.execute(
        select(Notification).where(Notification.recipient_user_id == user_id, Notification.read_at.is_(None))
    )
    rows = list(result.scalars().all())
    now = datetime.now(timezone.utc)
    for row in rows:
        row.read_at = now
    await db.flush()
    await db.commit()
    return len(rows)
