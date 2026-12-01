# Suspension d'un partenaire par la plateforme — 2026-12-01

- **Origine** : lacune n° 2, relevée en rédigeant les guides d'utilisation (2026-12-01). Le statut `SUSPENDED` existait (migration 0023), avec sa règle, mais aucun écran ni aucune route ne permettait de l'appliquer.
- **Choix de l'exploitant** : « Espace fermé ». Le partenaire peut toujours se connecter, mais il ne voit qu'un message l'invitant à contacter EduLinkage. Aucune commission n'est créée pendant la suspension, et ses écoles continuent normalement.
- **Migration** `0037`, additive.

## Règle (inchangée)

- **Espace fermé** : `partners/service.py::get_own_partner` refuse toutes les routes `/partner/*` en 403 pour une fiche suspendue.
  - Le message est désormais en français : « Votre compte partenaire est suspendu. Contactez EduLinkage : +228 70 95 03 43 ou bigtechcorpdigital@gmail.com. » (`SUSPENDED_PARTNER_DETAIL`).
- **Commissions** : aucune pour un paiement confirmé pendant la suspension (`commissions/service.py`).
- **Commissions déjà dues** : elles restent « À verser » ; la plateforme décide de les verser ou de les annuler.

## Ce qui est ajouté

**API.**

| Route | Droit | Effet |
|---|---|---|
| `POST /platform/partners/{id}/suspend` | `platform.partners.manage` | Statut `SUSPENDED`. Répéter l'action est sans effet. |
| `POST /platform/partners/{id}/reactivate` | `platform.partners.manage` | Statut `ACTIVE`. Répéter l'action est sans effet. |

- **Traçabilité** : la fiche d'un partenaire n'a pas d'école, donc pas d'entrée possible dans `audit_logs`. Le changement est tracé sur la fiche, comme le taux de commission :
  - `partners.status_updated_at` ;
  - `partners.status_updated_by` (migration 0037) ;
  - plus une ligne dans le journal du serveur.
- **Verrou** : la fiche est verrouillée pendant l'action (`SELECT … FOR UPDATE`).
- **Liste des partenaires** : renvoie aussi `status_updated_at`.

**Site.**

- **Plateforme › Partenaires** : la colonne « Statut » affiche « Actif », ou « Suspendu depuis le … ». Elle porte le bouton « Suspendre » ou « Réactiver ». Une confirmation explique l'effet avant d'agir.
- **Espace partenaire** (`app/(app)/partner/layout.tsx`) :
  - un partenaire suspendu voit seulement l'encadré « Espace partenaire suspendu », avec le message de l'API, sur toutes ses pages ;
  - le formulaire d'inscription d'une école n'est plus affiché ;
  - pour toute autre erreur (réseau, hors connexion), chaque page garde son affichage habituel.

**Arrêter complètement un partenaire** : le désactiver en plus dans Plateforme › Comptes. La connexion est alors refusée. Un compte partenaire ne se supprime pas.

## Vérifications (2026-12-01)

- **API** : `tests/test_partner_suspension.py` (2 tests), avec les tests partenaires, commissions, isolation, propriétaire de la plateforme et garde-fous PR #17 : 96 réussis. Migration 0037 testée dans les deux sens.
- **Site** : vérification des types, analyse du code, build de production.
- **Scénario navigateur sur la vraie API locale** (ordinateur et téléphone), 23 contrôles :
  - suspension avec confirmation, puis statut daté ;
  - le partenaire se connecte et ne voit que le message, sur l'accueil, « Mes écoles » (formulaire masqué) et « Mes commissions » ;
  - réactivation, puis retour de ses écoles.
- **Non-régression** : écrans plateforme et partenaire de la refonte (phase 4 A), 100 contrôles.
