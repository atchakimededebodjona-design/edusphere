# Partenaire « En attente » puis « Actif » — 2026-12-04

- **Demande** : un partenaire qui vient d'être créé était affiché « Actif » aussitôt. Il ne doit l'être qu'après avoir ouvert le lien reçu par e-mail **et** choisi son mot de passe.
- **Cause** : `partners.status` dit seulement « suspendu ou non ». Rien n'enregistrait le choix du mot de passe.
- **Migration** `0041`, additive.

## Données

`users.password_set_at` : date à laquelle le compte a eu un mot de passe connu de quelqu'un. Renseignée :
- quand le titulaire choisit son mot de passe par un lien (activation ou « Mot de passe oublié ») ;
- à la création, quand la plateforme ou un partenaire en donne un (administrateur d'une école).

NULL : le compte n'a que le mot de passe aléatoire de l'invitation, que personne ne connaît.

**Comptes existants**, classés par la migration selon la première preuve trouvée : dernier lien utilisé, dernière connexion, ou date de création si le compte n'a jamais reçu de lien (mot de passe donné). Sans preuve : en attente.

**Règle d'affichage** (`User.has_chosen_password`) : mot de passe choisi, **ou** connexion déjà faite.

`partners.status` ne change pas : l'accès à l'espace et les commissions en dépendent.

## Plateforme

| Affichage | Sens |
|---|---|
| **En attente** | Lien envoyé, mot de passe pas encore choisi |
| **Actif** | Mot de passe choisi |
| **Suspendu** | Suspendu par la plateforme, quel que soit le reste |

- **Page Partenaires** : le bouton « Renvoyer le lien » apparaît tant que le partenaire est en attente, car le lien ne vaut que 30 minutes.
- **Page Comptes** : même mention « En attente », pour tout compte créé par invitation (enseignant, parent, partenaire…).

## API

- `GET /platform/partners`, `GET /platform/accounts` : `has_chosen_password`.
- `POST /platform/partners/{id}/resend-activation` (`platform.partners.manage`) : nouveau lien de 30 minutes.
  - 409 si le mot de passe est déjà choisi, ou si le compte est suspendu ou désactivé ;
  - 502 si l'e-mail n'a pas pu partir : la plateforme doit le savoir.
- Un lien précédent encore valable le reste ; le premier utilisé annule les autres (`reset_password`).

## Vérifications

- `tests/test_partner_activation.py` (5 tests) : attente, mauvais lien et mot de passe refusé sans effet, passage à « Actif », « Mot de passe oublié », renvoi du lien, envoi en échec, partenaire suspendu, droits.
- Migration : cinq comptes témoins créés avant, classés comme prévu après ; retour en arrière puis nouvelle application.
- Navigateur, sur la vraie API locale : création, « En attente » dans les deux pages, lien renvoyé, mot de passe choisi sur téléphone, « Actif », entrée dans l'espace (13 contrôles). Non-régression : suspension (23), pages de la plateforme et des partenaires (100).
