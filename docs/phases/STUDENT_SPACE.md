# Espace élève — 2026-12-01

- **Origine** : lacune n° 4, relevée en rédigeant les guides d'utilisation (2026-12-01). Le rôle « Élève » existait depuis la Phase 1, sans aucune permission. Aucun compte n'était relié à une fiche d'élève, donc un compte « Élève » n'ouvrait rien.
- **Choix de l'exploitant** :
  - l'élève voit ses **notes et moyennes** et ses **frais scolaires**, pas ses présences ni ses bulletins ;
  - « **Les élèves** » s'ajoutent aux destinataires des annonces.
- **Fichiers protégés** : accord explicite de l'exploitant (2026-12-01) pour modifier `app/(app)/AuthGate.tsx` et `lib/auth/roles.ts`, **seulement** pour ajouter « compte élève seul → `/student` », sur le modèle exact du parent. Le diff de ces deux fichiers se limite à cela.
- **Migration** `0039`, additive :
  - `students.user_id` (ON DELETE SET NULL) ;
  - index unique partiel `uq_students_user_id` : un compte = une fiche.

## Relier un compte à une fiche (administration de l'école)

| Route | Droit | Effet |
|---|---|---|
| `GET /students/{id}/account` | `students.read` | Compte relié (e-mail, nom, actif), ou `null`. |
| `POST /students/{id}/account` `{email}` | `users.manage` + administrateur de l'école | Crée le compte « Élève », ou rattache l'adresse si elle a déjà un compte dans l'organisation. Mêmes règles que l'écran « Utilisateurs » (`users/service.py::create_or_attach_user`) : e-mail d'invitation et lien de définition du mot de passe. Le compte prend le nom de la fiche. 409 si la fiche a déjà un compte, ou si l'adresse est reliée à une autre fiche. |
| `DELETE /students/{id}/account` | `users.manage` + administrateur de l'école | Retire le lien. Le compte existe toujours ; on le désactive dans « Utilisateurs ». |

**Suppression d'un compte par la plateforme** : la fiche reste, sans compte (`platform/accounts.py`), comme pour la fiche d'un tuteur.

**Site** : sur la fiche de l'élève, un bloc « Compte élève ».
- **Administrateur de l'école** :
  - formulaire « E-mail de l'élève » et bouton « Créer le compte élève » ;
  - puis l'adresse du compte, son statut et « Retirer le compte », avec confirmation.
- **Autres rôles** : lecture seule.

## Espace élève

| Route | Contenu |
|---|---|
| `GET /student/me` | Prénom, nom, matricule, école, classe en cours |
| `GET /student/grades` | Moyennes générales par période et moyennes par matière, **avec le nom des matières et des périodes**, la plus récente d'abord. Mêmes moyennes que la vue parent, sans aucun recalcul. |
| `GET /student/fees` | Situation financière : total dû, payé, reste, détail des frais. Même calcul que la vue parent. |

**Seul contrôle d'accès** : `student_portal/service.py::get_own_student`, c'est-à-dire LA fiche reliée au compte connecté.
- La lecture se fait dans le contexte tenant normal du compte : son rôle STUDENT lui donne l'organisation, et le RLS reste appliqué.
- Une école désactivée (`schools/status.py`) ne sert plus rien.
- **Sans fiche reliée** : 404 avec « Aucune fiche d'élève n'est reliée à ce compte. Contactez l'administration de votre école. »

L'élève n'a toujours **aucune** permission scolaire : les écrans de l'école lui répondent 403, l'espace parent est vide, et il n'existe aucune route de présences ni de bulletins pour lui.

**Site** (`app/student/*`), même cadre que l'espace parent (`components/student-shell/StudentShell.tsx`) :
- **pages** : accueil, « Mes notes », « Mes frais », « Notifications » (le centre de notifications commun) ;
- **redirections** :
  - un compte élève seul est envoyé vers `/student` à la connexion, depuis l'espace de l'école (`AuthGate`) et depuis une notification téléphone (`/open-notifications`) ;
  - `StudentGate` renvoie un compte sans rôle Élève hors de l'espace.

## Annonces

- **Nouveau destinataire `STUDENTS`** :
  - pour l'école entière, les comptes Élève de l'école ;
  - pour des classes, les élèves qui ont un compte et y sont inscrits.
- **« Tout le monde » pour des classes** : inclut désormais aussi ces élèves.
- **Écran Annonces** : option « Les élèves », avec ses explications ; les explications de « Tout le monde » sont mises à jour.

## Vérifications (2026-12-01)

**API.**
- `tests/test_student_space.py`, 6 tests :
  - création et lien, contenu de l'espace (noms de matière et de période, frais) ;
  - rien d'autre n'est accessible ;
  - chaque élève voit seulement sa fiche ;
  - une adresse déjà reliée est refusée ;
  - administrateur de l'école seulement ;
  - retrait du lien ;
  - annonces ;
  - suppression par la plateforme.
- `test_announcement_audiences.py` : l'exemple de destinataire inconnu passe de `STUDENTS`, devenu valide, à `VISITORS` ; le refus d'une valeur inconnue reste vérifié.
- **Lot des fichiers voisins** (annonces, notifications, utilisateurs, parents, élèves, retrait de comptes) : 274 réussis, plus le test ci-dessus corrigé.
- **Garde-fous d'isolation** (tenant, partenaires, plateforme, PR #17, désactivation d'école) : 89 réussis.
- **Migration 0039** testée dans les deux sens.

**Site** : vérification des types, analyse du code, build de production.

**Scénario navigateur sur la vraie API locale**, 16 contrôles :
- l'administrateur crée un compte élève depuis la fiche ;
- l'élève (téléphone) arrive dans son espace et voit :
  - sa moyenne et son reste à payer ;
  - ses notes avec le nom de la matière ;
  - ses frais ;
- l'espace de l'école le renvoie vers le sien ;
- une annonce « Les élèves » lui parvient ;
- le retrait du compte ferme l'espace.

**Non-régression** : menus de tous les espaces (105), règles de connexion (52), et les 8 scénarios hors connexion (124).
