# Emploi du temps — 2026-12-01

- **Demande** (2026-12-01) : l'emploi du temps sur le compte de l'élève, le même pour son parent, celui de l'enseignant selon ses heures d'intervention, et une vue d'ensemble pour l'administration de l'école.
- **Choix de l'exploitant** :
  - **semaine type** par classe, répétée toute l'année scolaire ;
  - saisie par l'**administration et la direction** ;
  - **heures libres** (début et fin de chaque cours) ;
  - du **lundi au samedi** (le samedi ne s'affiche que s'il a des cours).
- **Par défaut** :
  - **conflits refusés** : une classe, un enseignant ou une salle déjà occupés sur un créneau qui chevauche ;
  - **salle facultative**.
- **Migration** `0040`, additive. Aucun emploi du temps n'existait (Phases 10, 19 et 20 l'avaient reporté). Seule la table `rooms` existait, sans usage.

## Données et droits

**Table `timetable_entries`** : un cours = une matière d'une classe (`class_subject_id`), un jour (1 à 6), une heure de début et de fin, l'enseignant et la salle, tous deux facultatifs.
- L'année et la classe viennent de la matière choisie.
- **Contraintes** : jour entre 1 et 6, début avant la fin.
- **Sécurité** : RLS `timetable_entries_tenant_isolation`, identique à toutes les tables tenant.

**Permissions** (migration 0040) :

| Permission | Rôles |
|---|---|
| `timetable.read` | SCHOOL_ADMIN, DIRECTOR, STAFF, SUPER_ADMIN |
| `timetable.manage` | SCHOOL_ADMIN, DIRECTOR, SUPER_ADMIN |

Enseignant, parent et élève n'en reçoivent aucune : ils lisent par leurs propres contrôles d'accès. `timetable.` est ajouté aux préfixes scolaires qu'un partenaire ne doit jamais détenir (`tests/pr17_helpers.py`).

## API (`app/modules/timetable`)

| Route | Accès | Contenu |
|---|---|---|
| `GET /timetable?school_id=` (+ `class_id`, `teacher_user_id`, `room_id`, `academic_year_id`) | `timetable.read` | Vue d'ensemble de l'école, année en cours par défaut (année marquée « en cours », sinon la plus récente) |
| `POST /timetable-entries` | `timetable.manage` | Ajoute un cours |
| `PATCH /timetable-entries/{id}` | `timetable.manage` | Modifie un cours |
| `DELETE /timetable-entries/{id}` | `timetable.manage` | Supprime un cours |
| `GET /teacher/timetable` | Portail enseignant (`teacher/service.py::ensure_teacher`) | Ses propres cours, dans ses écoles, année en cours |
| `GET /parent/children/{id}/timetable` | Contrôle parent (`parent/service.py::get_child`, 404 sinon) | Semaine type de la classe de l'enfant |
| `GET /student/timetable` | Contrôle élève (`student_portal/service.py::get_own_student`) | Semaine type de sa classe |

**Règles d'écriture** :
- l'enseignant choisi doit être affecté à cette matière dans cette classe (Mise en place) ; s'il n'y en a qu'un, il est pris par défaut ;
- la salle doit appartenir à l'école.

**Conflits** : refusés en 409, avec un message qui nomme le cours déjà en place, par exemple « La classe A a déjà Maths le lundi de 07:30 à 09:30. ».
- Deux cours qui se suivent (09:30 puis 09:30) ne sont pas en conflit.
- La vérification se fait sous un verrou par école (`pg_advisory_xact_lock`), pour que deux saisies simultanées ne créent pas de chevauchement.

## Site

- **École, Scolarité › Emploi du temps** (`/timetable`) :
  - affichage « Toute l'école », « Par classe », « Par enseignant » ou « Par salle » ;
  - l'administration et la direction ont « Ajouter un cours », et ouvrent un cours pour le modifier ou le supprimer ;
  - le personnel consulte.
- **Enseignant** : menu « Emploi du temps » (`/teacher/timetable`), « Horaires » dans la barre du bas sur téléphone. « Mes élèves » passe dans « Plus ».
- **Élève** : menu « Emploi du temps » (`/student/timetable`), « Horaires » dans la barre du bas.
- **Parent** : onglet « Emploi du temps » sur la page de chaque enfant.
- **Affichage commun** (`components/timetable/WeekView.tsx`) :
  - une colonne par jour sur grand écran, une liste par jour sur téléphone ;
  - le jour courant est signalé « Aujourd'hui » ;
  - chaque cours montre l'heure, la matière, et selon le cas la classe, l'enseignant et la salle.

## Vérifications (2026-12-01)

**API**
- `tests/test_timetable.py`, 3 tests :
  - construction de la semaine ;
  - conflits de classe, d'enseignant et de salle refusés ;
  - cours qui se suivent acceptés ;
  - heures et jour invalides refusés ;
  - enseignant non affecté refusé ;
  - vues filtrées, modification, suppression ;
  - lecture par l'élève, le parent (même semaine que l'élève) et chaque enseignant (seulement ses cours) ;
  - autre parent refusé ;
  - droits : direction oui, personnel en lecture, enseignant et élève refusés, autre école refusée.
- Garde-fous (isolation, partenaires, plateforme, PR #17, désactivation d'école, espace élève, parent) : 132 réussis.
- Migration 0040 testée sur la base locale.

**Site** : vérification des types, analyse du code, build de production.

**Scénario navigateur sur la vraie API locale**, 21 contrôles :
- l'administration saisit par l'écran, avec conflit de classe puis d'enseignant refusés avec leur motif, et correction ;
- vues par enseignant et par classe ;
- modification et suppression ;
- enseignant, élève et parent sur téléphone, chacun sa semaine, sans défilement horizontal.

**Non-régression** :
- espace élève (16) ;
- menus de tous les espaces (105, après mise à jour de la barre du bas de l'enseignant) ;
- règles de connexion (52) ;
- 8 scénarios hors connexion (124).
