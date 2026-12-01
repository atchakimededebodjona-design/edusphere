# Désactivation d'une école par la plateforme — 2026-12-01

- **Origine** : lacune n° 3, relevée en rédigeant les guides d'utilisation (2026-12-01). La plateforme ne pouvait couper l'accès à une école qu'en désactivant ses comptes un par un.
- **Choix de l'exploitant** : « accès bloqué ».
  - Les comptes rattachés seulement à l'école ne se connectent plus.
  - Un compte qui a aussi un rôle dans une autre école garde l'accès à celle-ci, et à elle seule.
  - Les données restent, et l'école se réactive.
- **Migration** `0038`, additive :
  - `schools.deactivated_at` (NULL = en service) ;
  - `schools.deactivated_by` ;
  - permission `platform.schools.manage` (SUPER_ADMIN, PLATFORM_OWNER).

## Règles (`app/modules/schools/status.py`)

Le contrôle ne fait que RETIRER des accès. L'isolation par organisation (RLS) et la règle de portée des rôles (`_scope_conditions`) sont inchangées.

| Point | Effet pour une école désactivée |
|---|---|
| Droits (`core/permissions.py`) | Pour une ressource de cette école, aucun rôle d'école ni d'organisation ne s'applique, seulement les rôles globaux de la plateforme (`_usable_scope`). `get_all_permission_codes` ignore les rôles scopés à cette école. |
| Connexion (`auth/service.py::authenticate`) | Refusée, en 401, si **aucun** rôle du compte n'est encore utilisable (`has_usable_role`). Message : « L'accès à votre école est suspendu sur EduLinkage. Contactez l'administration de votre école ou EduLinkage. » Il n'est annoncé qu'avec le bon mot de passe, comme pour un compte désactivé. |
| Renouvellement de session (`refresh`) | Même règle, même message. |
| `/auth/me` | Les rôles de cette école ne sont plus renvoyés : le site ne la propose plus. |
| `GET /schools?organization_id=` | L'école n'est plus listée. |
| Espace parent (`parent/service.py`) | Les enfants de cette école disparaissent ; leurs pages répondent 404. |
| Espace enseignant (`teacher/service.py`) | L'école sort du périmètre ; sans autre école, le portail répond 403. |
| Relances automatiques | Frais en retard (`fees/overdue_reminders.py`) et abonnement (`subscriptions/reminders.py`) : école ignorée. |

**Rôle utilisable** (`has_usable_role`), au moins un des cas suivants :
- un rôle global (plateforme, partenaire) ;
- un rôle scopé à une école en service ;
- un rôle couvrant une organisation qui a encore une école en service.

Un compte sans aucun rôle garde le comportement d'avant.

**À la désactivation** (`platform/school_status.py`), les comptes qui n'ont plus aucun rôle utilisable sont traités comme un compte désactivé :
- leurs sessions sont révoquées ;
- leurs appareils de notification sont retirés.

Les autres comptes gardent leur session. La désactivation et la réactivation sont inscrites au journal d'audit de l'école (`school.deactivated`, `school.reactivated`). Répéter l'action est sans effet.

**Ce qui continue** :
- la page publique de vérification d'un bulletin (un bulletin émis reste authentique) ;
- la réception d'une notification de paiement PayGate (l'argent reçu est enregistré) ;
- la plateforme voit toujours l'école dans ses listes et ses abonnements.

**Limites connues** :
- **Connexion sans internet** : un compte qui s'était connecté sur un appareil peut s'y reconnecter sans internet pendant 7 jours et relire ce qui était déjà gardé. Rien ne s'envoie : chaque requête au serveur est refusée.
- **Ressources contrôlées sur l'organisation seule** : quelques écrans d'organisation contrôlent les droits sur l'organisation, sans école précise. Un administrateur de toute l'organisation y garde donc la main, comme avant.

## API et site

| Route | Droit |
|---|---|
| `POST /platform/schools/{id}/deactivate` | `platform.schools.manage` |
| `POST /platform/schools/{id}/reactivate` | `platform.schools.manage` |

- **Listes** : `GET /platform/schools` renvoie `deactivated_at` ; la liste des écoles d'un partenaire renvoie `school_deactivated_at`.
- **Plateforme › Établissements** :
  - colonne « Statut » : « En service », ou « Désactivée depuis le … » ;
  - « Désactiver » ouvre une fenêtre qui explique l'effet et exige de **ressaisir le nom de l'école** ;
  - « Réactiver » se confirme simplement.
- **Partenaire › Mes écoles** : badge « Désactivée ».
- **Connexion** : le message de l'API s'affiche tel quel.

## Vérifications (2026-12-01)

- **API** : `tests/test_school_deactivation.py`, 5 tests :
  - compte d'une seule école refusé, avec le motif seulement si le mot de passe est bon ;
  - renouvellement refusé ;
  - compte de deux écoles qui garde B et perd A ;
  - administrateur d'organisation réduit à B ;
  - `/auth/me` et la liste des écoles sans A ;
  - parent et enseignant ;
  - relances ignorées ;
  - droits de l'action ;
  - journal d'audit ;
  - réactivation.
- **Garde-fou mis à jour** : `test_partner_isolation.py` compte désormais `platform.schools.manage` dans les permissions attendues de la plateforme.
- **Garde-fous de la liste exacte des champs** : `test_platform_student_aggregates.py` admet `deactivated_at`, et `school_deactivated_at` côté partenaire. Ce sont des métadonnées de l'école, jamais une donnée d'élève ; la liste reste exacte.
- **Suite complète de l'API** : 1 208 réussis. Restaient 3 échecs des garde-fous ci-dessus, corrigés (9 réussis), et 1 échec connu propre à Windows (`test_local_storage_provider_windows_style_path_stays_contained_on_this_platform`).
- **Migration 0038** testée sur la base locale.
- **Scénario navigateur sur la vraie API locale**, 14 contrôles :
  - désactivation, avec la fenêtre qui exige le nom de l'école ;
  - enseignant (ordinateur) et parent (téléphone) refusés avec le motif ;
  - administrateur de l'organisation réduit à l'école B, l'école A n'apparaissant nulle part ;
  - réactivation, puis reconnexion de l'enseignant.
- **Non-régression** : plateforme et partenaire (phase 4 A, 100 contrôles, en-têtes mis à jour pour la colonne « Statut »), menus de tous les espaces (105), règles de connexion (52).
