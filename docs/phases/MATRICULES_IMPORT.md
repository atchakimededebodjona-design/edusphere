# Matricules des élèves à l'import — 2026-12-02

- **Demande** : chaque école a sa manière d'immatriculer ses élèves ; à l'import d'un fichier, les numéros doivent être pris en compte automatiquement.
- **Sans migration** : le matricule était déjà un texte libre (64 caractères), unique dans l'école.

## Revue : ce qui n'allait pas

| Fichier de l'école | Avant |
|---|---|
| En-têtes en français (« N° Matricule », « Nom », « Prénoms », « Né(e) le ») | 0 élève importé : seuls les en-têtes anglais exacts étaient acceptés |
| CSV d'Excel en français (points-virgules, accents Windows) | 0 élève importé |
| Dates JJ/MM/AAAA | Lignes refusées |
| Excel qui affiche « 0012 » | Numéro enregistré « 12 » |
| Deux élèves avec le même numéro | Le second disparaissait, compté comme un doublon |
| Élève déjà inscrit sous un autre numéro | Ignoré sans rien dire |
| Classeur abîmé, ou numéro de plus de 64 caractères | Erreur du serveur |
| Fiche élève : numéro déjà pris | Erreur du serveur |

## Règles

**Lecture du fichier** (`students/import_files.py`, sans accès à la base) :
- La ligne d'en-tête est cherchée dans les 20 premières lignes remplies : un titre peut la précéder.
- La colonne du matricule est reconnue par son en-tête : tout en-tête contenant « matricule », « Mle » ou « immatriculation », puis « Identifiant », « N° d'inscription », « Code élève »…
- « N° » seul n'est pris que si ses valeurs ne sont pas un numéro d'ordre (1, 2, 3…). Un numéro d'ordre recommence dans chaque classe : pris comme matricule, il mélangerait les élèves.
- Si la colonne n'est pas reconnue, l'utilisateur la choisit dans la liste des colonnes du fichier.
- Le numéro est gardé **tel que l'école le voit**, y compris les formats d'affichage Excel qui servent à numéroter (`0000`, `"EL-"000`, `00-0000`). Seuls les espaces en trop sont retirés.
- Un numéro qu'Excel a déjà abîmé (transformé en date, abrégé en `1,2E+10`, arrondi) est **signalé, jamais deviné**.
- Aucun numéro n'est inventé : une ligne sans matricule est refusée.

**Comparaison avec les élèves déjà enregistrés** (`students/service.py::import_students`). « Même élève » = même prénom, même nom, même date de naissance, sans tenir compte de la casse ni des accents.

| Cas | Résultat |
|---|---|
| Même élève, même numéro | Déjà présent, ignoré |
| Même élève, autre numéro | Numéro enregistré gardé, différence affichée. Remplacé seulement si l'utilisateur le demande |
| Numéro déjà attribué à un autre élève | Ligne refusée, avec le nom des deux élèves |

Le remplacement accepte un échange de numéros entre deux élèves, mais ne prend jamais le numéro d'un élève qui garde le sien. Il est tracé au journal (`students.matricules_replaced`, ancien et nouveau numéro de chaque élève).

## API

`POST /students/import` garde ses champs, tous les ajouts sont facultatifs :
- `?dry_run=true` : même rapport, rien n'est enregistré ;
- `matricule_column` : position de la colonne choisie ;
- `replace_matricules` : remplacer les numéros différents.

Le rapport ajoute `matricule_column`, `available_columns`, `sample` (premiers numéros lus), `matricule_differences` et `matricules_replaced`. Les anciens en-têtes anglais restent acceptés. Droits inchangés (`students.manage`).

`POST /students` et `PATCH /students/{id}` : espaces en trop retirés, numéro vide ou trop long refusé (422), numéro déjà pris refusé en français (409).

## Site

Élèves › Importer des élèves : le fichier est lu dès qu'il est choisi. L'aperçu montre le nombre d'élèves à ajouter, la colonne prise comme matricule (modifiable), les premiers numéros lus, les différences et les lignes à corriger. Rien n'est enregistré avant « Importer ».

## Non traité

- Nom et prénom dans une seule colonne : refusé avec une explication.
- Ancien format `.xls` : à enregistrer en `.xlsx`.
- Une seule feuille par classeur.
- La classe du fichier n'est pas lue : l'affectation se fait comme avant.

## Vérifications

- `tests/test_students_import.py`, en plus des tests d'import existants, inchangés.
- Scénario navigateur sur la vraie API locale, ordinateur et téléphone.
