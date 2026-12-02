import logging
from datetime import date
from decimal import Decimal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: str = "development"
    log_level: str = "info"

    api_v1_prefix: str = "/api/v1"
    cors_allowed_origins: str = "http://localhost:3000"

    @property
    def cors_allowed_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_allowed_origins.split(",") if origin.strip()]

    database_url: str = "postgresql+asyncpg://edusphere:changeme_local_only@localhost:5432/edusphere"
    app_database_url: str = "postgresql+asyncpg://edusphere_app:changeme_app_role_local_only@localhost:5432/edusphere"

    redis_url: str = "redis://localhost:6379/0"

    # Rate limiting login (Phase 7.2 — durcissement pré-pilote). Compteur par email (pas par IP :
    # une école entière peut partager une IP, un compteur par IP bloquerait des utilisateurs
    # légitimes) — voir app/core/rate_limit.py.
    login_rate_limit_max_attempts: int = 5
    login_rate_limit_window_seconds: int = 300
    # 2026-11-17 — échecs de connexion par adresse IP réelle (voir app/core/rate_limit.py).
    login_ip_rate_limit_max_failures: int = 50
    login_ip_rate_limit_window_seconds: int = 900

    # Rate limiting mot de passe oublié (Phase 10.1 — depuis la Phase 9, cet endpoint déclenche
    # un vrai envoi d'email : sans limite c'est un vecteur d'email bombing). Seuil plus bas et
    # fenêtre plus longue que le login : un envoi d'email coûte plus cher qu'une vérification de
    # mot de passe, et une vraie demande de réinitialisation est un événement rare pour un
    # utilisateur légitime.
    forgot_password_rate_limit_max_attempts: int = 3
    forgot_password_rate_limit_window_seconds: int = 900
    # 2026-11-24 (protection anti-spam) — la limite par email ne freine pas un robot qui fait envoyer
    # des emails à des centaines d'adresses DIFFÉRENTES depuis la même machine : limite par adresse IP
    # en plus. 10 demandes par heure suffisent largement à toute une école derrière la même connexion.
    forgot_password_ip_rate_limit_max_attempts: int = 10
    forgot_password_ip_rate_limit_window_seconds: int = 3600

    # Rate limiting refresh (Phase 20). Clé user_id (résolu après validation du refresh token,
    # avant toute mutation) : le token de refresh tourne à chaque appel (rotation déjà en place
    # depuis la Phase 1), donc une clé basée sur le token lui-même ne verrait jamais plus d'une
    # requête par fenêtre. 30/5 min reste large au-delà du rythme normal (access token = 15 min,
    # voir jwt_access_token_expire_minutes) pour absorber les reprises après coupure réseau.
    refresh_rate_limit_max_attempts: int = 30
    refresh_rate_limit_window_seconds: int = 300

    # Rate limiting de la vérification publique de bulletin (Phase 20 — /report-cards/verify/{code}).
    # Clé IP : endpoint non authentifié, aucune autre clé disponible. Le code lui-même a 384 bits
    # d'entropie (secrets.token_urlsafe(48)) — le brute-force reste infaisable indépendamment de
    # cette limite ; son seul rôle réel est de décourager un scraping automatisé à haut débit,
    # d'où un seuil volontairement généreux (plusieurs parents d'une même école, sur le même
    # réseau, scannant chacun leur propre QR le même jour, ne doivent jamais être bloqués).
    report_card_verify_rate_limit_max_attempts: int = 30
    report_card_verify_rate_limit_window_seconds: int = 60

    # Rate limiting reset-password (Phase 22 — gap identifié en Discovery : seul endpoint
    # d'authentification pré-connexion sans aucune limite, contrairement à login/forgot-password/
    # register/refresh). Clé IP (endpoint non authentifié, pas d'email dans le payload) — même
    # motif que register/report-card-verify. Le jeton lui-même a 384 bits d'entropie
    # (generate_opaque_token) donc le brute-force reste infaisable indépendamment de cette limite ;
    # son rôle est de borner un abus/DoS applicatif sur cet endpoint. Seuil plus généreux que
    # forgot-password (3/900s) puisqu'aucun email n'est envoyé ici (coût nettement plus faible).
    reset_password_rate_limit_max_attempts: int = 10
    reset_password_rate_limit_window_seconds: int = 900

    # Rate limiting des mutations financières (Phase 22 — POST /payments et /payments/{id}/cancel,
    # même compteur partagé : même surface d'abus, même acteur authentifié). Clé user_id (comme
    # refresh) — protégé avant tout par RBAC (payments.manage), cette limite est une défense en
    # profondeur contre un compte compromis/un script buggy mutant des paiements en rafale, pas
    # une contrainte sur l'usage normal (un comptable saisissant plusieurs dizaines de paiements
    # lors d'une journée d'inscription reste largement sous ce seuil).
    payments_rate_limit_max_attempts: int = 60
    payments_rate_limit_window_seconds: int = 60

    # Rate limiting des annonces (Phase 22 — POST /announcements, diffusion de masse). Clé
    # user_id. 10/heure reste largement au-dessus de l'usage réel d'une école (quelques annonces
    # par jour au plus) tout en bornant un abus par un compte admin compromis.
    announcements_rate_limit_max_attempts: int = 10
    announcements_rate_limit_window_seconds: int = 3600

    jwt_secret_key: str = "replace_with_a_long_random_secret"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 15
    jwt_refresh_token_expire_days: int = 30

    storage_provider: str = "local"
    storage_local_path: str = "./storage"

    # Email transactionnel (Phase 9 — invitation de compte / réinitialisation de mot de passe).
    # "local" en dev/tests : rien n'est réellement envoyé, chaque email est écrit en fichier sous
    # email_local_path (voir app/core/email.py) — même principe que StorageProvider.
    email_provider: str = "local"
    email_local_path: str = "./emails"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from_address: str = "no-reply@edulinkage.local"
    # Sprint 1.7.1 — nom d'affichage de l'expéditeur (ex. "EduLinkage <no-reply@...>" dans un
    # client mail), distinct de l'adresse elle-même. Chaîne vide par défaut : `SmtpEmailProvider`
    # retombe alors sur l'adresse seule (voir app/core/email.py), comportement des environnements
    # existants strictement inchangé tant que cette variable n'est pas définie.
    smtp_from_name: str = ""
    smtp_use_tls: bool = True
    # Phase 16 — configurable pour permettre aux tests de vérifier un dépassement de délai en
    # quelques secondes plutôt que d'attendre la valeur de production ; 10s reste la valeur par
    # défaut (comportement inchangé si la variable n'est pas définie).
    smtp_timeout_seconds: int = 10

    # SMS transactionnel (PR #16 — canal SMS pour les rappels de frais en retard, interface
    # abstraite SmsProvider, même principe qu'EmailProvider/StorageProvider ci-dessus).
    #
    # SMS_ENABLED : coupe-circuit dédié, séparé du choix de fournisseur ci-dessous — `false` par
    # défaut, y compris si SMS_PROVIDER="http" est configuré par ailleurs (ex. préparation d'une
    # future activation sans basculer immédiatement). Le job de rappels (fees/overdue_reminders.py)
    # ne considère JAMAIS le canal SMS tant que ce drapeau est faux, quelle que soit la validité
    # des numéros de téléphone en base.
    sms_enabled: bool = False
    # SMS_PROVIDER : "local" en dev/tests (rien n'est réellement envoyé, écrit sous
    # SMS_LOCAL_PATH, voir app/core/sms.py) ; "http" pour un envoi réel via un endpoint HTTP
    # générique (configurer SMS_HTTP_* ci-dessous) — jamais le SDK d'un fournisseur particulier,
    # pour ne verrouiller le code métier à aucun opérateur SMS précis.
    sms_provider: str = "local"
    sms_local_path: str = "./sms"
    sms_http_url: str = ""
    sms_http_auth_token: str = ""
    sms_http_timeout_seconds: int = 10
    # Identifiant d'expéditeur optionnel (beaucoup de fournisseurs SMS en exigent un, ex. un nom
    # court affiché comme expéditeur) — vide par défaut, jamais un secret.
    sms_sender_id: str = ""

    # Abonnements des écoles (Phase 29, lot A).
    # Validité d'une facture émise et non payée : l'effectif y est figé, une facture ancienne ne
    # doit donc pas rester payable indéfiniment (cadrage §5.2).
    subscription_invoice_validity_days: int = 30
    # Date de lancement de la facturation (AAAA-MM-JJ) : début du trimestre gratuit des écoles déjà
    # en service (cadrage §5.4 bis). Vide = aucune attribution de trimestre gratuit (la commande
    # `app.jobs.grant_free_quarters` ne fait alors rien). Réglage de production, jamais un secret.
    subscription_launch_date: date | None = None

    @field_validator("subscription_launch_date", mode="before")
    @classmethod
    def _empty_launch_date_is_none(cls, value: object) -> object:
        # Une variable d'environnement présente mais vide vaut « non définie », jamais une erreur
        # de démarrage.
        if isinstance(value, str) and not value.strip():
            return None
        return value

    # TVA des abonnements (2026-11-15) : taux en %, FIGÉ sur chaque facture à son émission
    # (`subscription_invoices.vat_rate`). Les montants de la grille sont TTC (ce que l'école paie) ;
    # le HT s'en déduit (`pricing.amount_excl_vat`), notamment pour la commission des partenaires.
    # Vide = aucune TVA enregistrée sur les nouvelles factures (comportement antérieur).
    subscription_vat_rate: Decimal | None = None

    @field_validator("subscription_vat_rate", mode="before")
    @classmethod
    def _empty_vat_rate_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    # Identité de l'entreprise qui encaisse les abonnements, imprimée sur les reçus (2026-11-15).
    # Réglages de production, jamais des secrets, mais propres à l'exploitant : ils restent dans
    # l'environnement du serveur, jamais dans le dépôt. Un champ vide n'est pas imprimé.
    billing_trade_name: str = "EduLinkage"
    billing_legal_name: str = ""
    billing_legal_form: str = ""
    billing_address: str = ""
    billing_nif: str = ""
    billing_rccm: str = ""
    # Régime fiscal (ex. « TPU ») : une entreprise à la TPU ne facture pas de TVA, et
    # `subscription_vat_rate` reste alors vide (décision du 2026-11-15).
    billing_tax_regime: str = ""
    billing_phone: str = ""
    billing_email: str = ""

    # 2026-12-02 — destinataire des messages du serveur (sauvegarde en échec, contrôle hebdomadaire, voir
    # app/jobs/ops_alert.py). Vide = billing_email.
    ops_alert_email: str = ""

    # Paiement en ligne des abonnements (Phase 29, lot B) — PayGate Global, méthode DIRECTE
    # (`POST /api/v1/pay`) : la redirection et le « Checkout » de PayGate placent la clé API dans
    # l'URL vue par le navigateur, critère éliminatoire du cadrage (§4.3). Voir
    # docs/phases/PHASE_29_LOT_B_IMPLEMENTATION.md.
    #
    # Coupe-circuit, sur le modèle de SMS_ENABLED : `false` par défaut. Inactif, aucun paiement en
    # ligne ne peut être lancé (seul le paiement manuel de la plateforme reste possible) et la
    # tâche de rapprochement ne fait rien.
    subscription_online_payment_enabled: bool = False
    # "fake" en développement et en tests (aucun appel réseau) ; "paygate" en production. Refusé
    # au démarrage en production si le coupe-circuit est actif avec "fake" (validate_production_config).
    payment_online_provider: str = "fake"
    # SECRET — clé API PayGate. Uniquement dans l'environnement du serveur de production : jamais
    # dans le dépôt, les journaux, les messages d'erreur ni une réponse au navigateur.
    paygate_auth_token: str = ""
    paygate_api_base_url: str = "https://paygateglobal.com"
    paygate_timeout_seconds: int = 15
    # Plafond par transaction en FCFA (non publié par PayGate ; 1 000 000 d'après les intégrations
    # existantes). Au-delà, seul le paiement manuel est proposé.
    paygate_max_amount: int = 1_000_000
    # Une tentative toujours « en cours » au-delà de ce délai est close localement (EXPIRED,
    # code TIMEOUT) pour que l'école puisse réessayer ; elle est revérifiée une dernière fois à J+1
    # pour détecter un succès tardif (cadrage §5.5, étape 9).
    paygate_pending_timeout_minutes: int = 15
    # Notification PayGate (endpoint public, non authentifié, non signé) : limite de débit large,
    # simple défense contre un envoi massif ; la notification ne fait jamais foi.
    paygate_callback_rate_limit_max_attempts: int = 120
    paygate_callback_rate_limit_window_seconds: int = 60
    # Tarifs publics de la page d'accueil (endpoint non authentifié, lecture seule). La page les lit
    # côté serveur au plus une fois toutes les 5 minutes : la limite ne vise qu'un appel massif.
    public_pricing_rate_limit_max_attempts: int = 120
    public_pricing_rate_limit_window_seconds: int = 60

    # URL de base utilisée pour construire les liens de vérification QR des bulletins (Phase 5).
    # Aucun hébergeur n'est encore choisi (règle Phase 0) — reste configurable via env var.
    public_base_url: str = "http://localhost:8000"

    # URL de base de l'app web (Next.js) — le QR des bulletins pointe vers sa page de
    # vérification publique (/verify/{code}), pas directement vers l'endpoint API JSON.
    public_web_base_url: str = "http://localhost:3000"

    # 2026-11-17 — notifications téléphone (Web Push) des annonces. Paire de clés VAPID propre au
    # serveur, générée une fois (`python -m app.jobs.generate_push_keys`), dans le .env seulement :
    # la clé PRIVÉE ne doit jamais être publiée. Sans les deux clés, aucune notification téléphone
    # n'est envoyée (l'application continue de fonctionner sans).
    web_push_vapid_public_key: str = ""
    web_push_vapid_private_key: str = ""
    # Contact transmis aux services de notification (exigé par le protocole) : adresse « mailto: »
    # ou site HTTPS. Vide : l'adresse publique du site (`public_web_base_url`).
    web_push_subject: str = ""

    @property
    def web_push_enabled(self) -> bool:
        return bool(self.web_push_vapid_public_key.strip() and self.web_push_vapid_private_key.strip())


class ProductionConfigError(RuntimeError):
    """Levée au démarrage si `environment=production` avec un secret par défaut de
    développement encore en place — voir `validate_production_config`."""


# Phase 22 — gap identifié en Discovery : rien n'empêchait jusqu'ici un déploiement "production"
# de démarrer avec ces identifiants de développement, publics (présents dans ce fichier
# versionné). Recherche par SOUS-CHAÎNE (le mot de passe connu), pas par égalité de l'URL
# complète : un déploiement peut légitimement changer l'hôte (ex. `db` au lieu de `localhost`
# sous docker-compose) tout en oubliant de changer le mot de passe — une égalité stricte sur
# l'URL entière manquerait exactement ce cas. Jamais la valeur réelle n'est journalisée ou
# incluse dans un message d'erreur, seule la présence/absence du marqueur est signalée.
_DANGEROUS_SECRET_MARKERS: dict[str, str] = {
    "jwt_secret_key": "replace_with_a_long_random_secret",
    "database_url": "changeme_local_only",
    "app_database_url": "changeme_app_role_local_only",
}

# Phase 23 — gap identifié en Discovery Phase 23 : `validate_production_config` ne couvrait que
# les 3 secrets ci-dessus. Une URL PUBLIQUE (celle qu'on donne à un navigateur/QR code/CORS) qui
# contiendrait encore une adresse locale en production serait un échec silencieux (pas de crash,
# juste une app inutilisable depuis un vrai domaine, ou des liens de bulletin cassés envoyés aux
# parents) — donc traitée avec la même sévérité (refus au démarrage), pas seulement un
# avertissement. Trois marqueurs, pas un seul : `localhost` et `127.0.0.1` sont des adresses de
# boucle locale, `0.0.0.0` est une adresse de écoute "toutes interfaces" jamais valide comme URL
# qu'on communique à un tiers — les trois sont donc concernés par cette même règle. Vérification
# par sous-chaîne, comme pour les secrets ci-dessus (`cors_allowed_origins` est une liste
# séparée par virgules, pas une URL unique — un `in` simple couvre les deux cas sans sur-analyser
# la valeur).
_LOCAL_URL_MARKERS: tuple[str, ...] = ("localhost", "127.0.0.1", "0.0.0.0")
_PUBLIC_URL_FIELDS: tuple[str, ...] = ("cors_allowed_origins", "public_base_url", "public_web_base_url")


def validate_production_config(config: "Settings") -> None:
    """Échoue vite et explicitement si `config.environment == "production"` et qu'un des champs
    ci-dessus contient encore son marqueur de développement (secret) ou une adresse locale (URL
    publique). Ne s'applique à aucun autre environnement (development/test), donc sans impact sur
    le développement local ni la CI.

    Vérifie aussi la configuration SMTP en production, mais avec une sévérité différente et
    volontairement documentée : `email_provider=smtp` avec des identifiants vides produit un
    `logger.critical` (l'envoi d'email échouera silencieusement sinon) sans jamais faire échouer
    le démarrage — contrairement aux deux vérifications ci-dessus. `email_provider=local` reste un
    choix de déploiement valide (ce projet n'impose aucun fournisseur SMTP) : seulement un
    `logger.warning` rappelant qu'aucun email réel ne sera envoyé, jamais un refus."""
    if config.environment != "production":
        return

    unsafe_fields = sorted(
        name for name, marker in _DANGEROUS_SECRET_MARKERS.items() if marker in getattr(config, name)
    )
    unsafe_fields += sorted(
        name for name in _PUBLIC_URL_FIELDS if any(marker in getattr(config, name) for marker in _LOCAL_URL_MARKERS)
    )
    if unsafe_fields:
        raise ProductionConfigError(
            "Configuration de production invalide : les variables suivantes utilisent encore leur "
            "valeur par défaut de développement ou une adresse locale, et doivent être définies "
            f"explicitement avant le démarrage : {', '.join(sorted(set(unsafe_fields)))}."
        )

    # Phase 29, lot B — paiement en ligne. Le fournisseur "fake" confirme des paiements sans
    # argent réel : jamais en production avec le coupe-circuit actif. Ni la valeur du jeton ni sa
    # longueur ne sont jamais mentionnées dans le message.
    if config.subscription_online_payment_enabled:
        if config.payment_online_provider != "paygate":
            raise ProductionConfigError(
                "Configuration de production invalide : SUBSCRIPTION_ONLINE_PAYMENT_ENABLED=true exige "
                "PAYMENT_ONLINE_PROVIDER=paygate."
            )
        if not config.paygate_auth_token.strip():
            raise ProductionConfigError(
                "Configuration de production invalide : SUBSCRIPTION_ONLINE_PAYMENT_ENABLED=true exige "
                "PAYGATE_AUTH_TOKEN."
            )

    logger = logging.getLogger(__name__)
    if config.email_provider == "smtp" and (not config.smtp_username or not config.smtp_password):
        logger.critical(
            "Configuration de production : EMAIL_PROVIDER=smtp mais SMTP_USERNAME/SMTP_PASSWORD "
            "sont vides — l'envoi d'email échouera silencieusement tant que ce n'est pas corrigé."
        )
    elif config.email_provider == "local":
        logger.warning(
            "Configuration de production : EMAIL_PROVIDER=local — aucun email réel ne sera envoyé "
            "(choix de déploiement valide, mais à confirmer intentionnellement)."
        )


settings = Settings()
validate_production_config(settings)
