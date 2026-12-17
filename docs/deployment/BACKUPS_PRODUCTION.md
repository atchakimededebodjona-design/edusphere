# Sauvegardes de production — état et surveillance

État vérifié sur le serveur le 2026-12-02. Anciennes copies en clair effacées de Backblaze le 2026-12-17.

## Ce qui est sauvegardé, et quand

| Quoi | Sur Backblaze (`edulinkage-backups`) | Sur le serveur |
|---|---|---|
| Base `edusphere` (toutes les écoles) | `edulinkage_<date>.dump.gpg` | `/opt/edusphere/backups`, 7 jours |
| Photos, documents, logos, bulletins | `storage_<date>.tar.gz.gpg` | Idem |
| Réglages du serveur : `.env`, sites nginx `*edulinkage*`, unités systemd `edusphere-*` | `reglages_<date>.tar.gz.gpg` | Aucune copie en clair |

- **Chaque nuit à 02:30 UTC** (plus 15 minutes au hasard) : `edusphere-backup.timer` lance `scripts/backup-all.sh` avec l'utilisateur `edusphere`. Ces deux unités sont sur le serveur, pas dans ce dépôt.
- **Accès à Backblaze** : `rclone`, configuration dans `/home/edusphere/.config/rclone/rclone.conf`, jamais dans le dépôt.
- **Sur Backblaze, rien n'est jamais effacé** par ces scripts. Le seul effacement, celui des copies d'avant le chiffrement, a été fait à la main : voir [plus bas](#effacement-des-copies-davant-le-chiffrement-2026-12-17).

## Chiffrement (2026-12-02)

Décision de l'exploitant : rien ne part plus en clair sur Backblaze.

- **Outil** : GnuPG symétrique, AES-256. Une copie se rouvre sur n'importe quel ordinateur avec la **phrase secrète seule**.
- **Phrase** : choisie par l'exploitant, notée à deux endroits sûrs **hors du serveur**. Elle n'est connue de personne d'autre, jamais affichée, jamais dans le dépôt. **Perdue, les copies chiffrées sont illisibles pour toujours.**
- **Sur le serveur** : `/home/edusphere/.config/edulinkage/phrase-sauvegarde`, lisible par le seul utilisateur `edusphere`. Le chiffrement protège d'un accès au compte Backblaze, pas d'un accès au serveur, qui détient déjà les données.
- **Avant chaque envoi**, la copie chiffrée est rouverte et comparée à l'original.
- **Sans phrase enregistrée**, rien n'est envoyé et l'alerte part : jamais de repli silencieux vers un envoi en clair.

**Enregistrer la phrase** (console du serveur, en root) : `bash scripts/backup-passphrase-setup.sh`. La **coller**, ne pas la taper : la console de l'hébergeur lit un clavier AZERTY comme un QWERTY.

**Vérifier la phrase notée**, depuis l'ordinateur de l'exploitant : `scripts/windows/phrase-sauvegarde.ps1 -Verifier`. Il prend la dernière copie des réglages sur Backblaze et la rouvre avec la phrase tapée d'après le papier, sans rien écrire de son contenu. À refaire de temps en temps.

**Changer la phrase** : `--remplacer`. Les copies déjà envoyées gardent l'ancienne : ne pas la jeter.

## Tout remettre en route sur un serveur neuf

Il faut : l'accès au compte Backblaze, la phrase secrète, le dépôt GitHub.

1. Télécharger la dernière série (`edulinkage_…`, `storage_…`, `reglages_…`, même date) et vérifier chaque `.sha256`.
2. Ouvrir chaque copie. `gpg` demande la phrase :
   ```bash
   gpg --output reglages.tar.gz --decrypt reglages_<date>.tar.gz.gpg
   gpg --output base.dump --decrypt edulinkage_<date>.dump.gpg
   gpg --output fichiers.tar.gz --decrypt storage_<date>.tar.gz.gpg
   ```
3. Cloner le dépôt dans `/opt/edusphere`, puis y remettre `.env` (dans `reglages.tar.gz`, sous `opt/edusphere/`). Les sites nginx et les unités systemd sont dans la même archive ; les certificats se refont avec `certbot`.
4. `docker compose up -d db redis`, créer le rôle `edusphere_app`, restaurer `base.dump`, puis extraire `fichiers.tar.gz` dans `apps/api` : détails dans [`DISASTER_RECOVERY.md`](DISASTER_RECOVERY.md), scénarios 2 et 3.
5. `docker compose up -d --build api web`, puis les vérifications finales du même document.
6. Refaire la configuration de `rclone` (nouvelle clé Backblaze) et enregistrer la phrase secrète.

## Essai de restauration

Le 2026-12-02, la copie de la nuit a été reprise **sur Backblaze** et restaurée sur le serveur dans une base jetable, sans réseau :
- 0 erreur, 62 tables, 55 tables protégées par école (RLS), même version de schéma que la base en service ;
- 22 fichiers sur 22, identiques.

## Surveillance (2026-12-02)

| Unité (`deploy/systemd/`) | Rôle |
|---|---|
| `edusphere-backup.service.d/alerte.conf` | Si la sauvegarde de la nuit échoue, déclenche l'alerte. Ne change ni sa commande ni son horaire |
| `edusphere-alert@.service` | Envoie un e-mail avec le journal du passage en échec. Si l'API ou la messagerie ne répond pas, réessaie toutes les 10 minutes, 12 fois au plus |
| `edusphere-backup-check.service` et `.timer` | Chaque lundi à 04:00 UTC, refait l'essai de restauration et envoie un compte rendu. En cas d'échec, alerte |

- **Destinataire** : `OPS_ALERT_EMAIL` dans `.env`, sinon `BILLING_EMAIL`.
- **Envoi** : `python -m app.jobs.ops_alert`, avec la messagerie déjà configurée pour l'API.
- **Serveur en panne complète** : aucune alerte ne peut partir. C'est l'absence du message du lundi qui le signale.

Le contrôle hebdomadaire (`scripts/backup-restore-check.sh`) échoue si :
- Backblaze est injoignable, ou la dernière copie a plus de 30 heures ;
- une empreinte SHA-256 ne correspond pas ;
- une copie ne se déchiffre pas avec la phrase du serveur, ou les réglages (`.env`) y manquent ;
- la base ne se restaure pas, est vide, ou n'a pas les mêmes tables et protections que la base en service ;
- l'archive des fichiers est illisible ou vide.

Il ne fait que lire la base en service et n'écrit ni n'efface rien sur Backblaze.

## Installation sur le serveur (console, en root)

```bash
cd /opt/edusphere
install -m 644 deploy/systemd/edusphere-alert@.service deploy/systemd/edusphere-backup-check.service \
  deploy/systemd/edusphere-backup-check.timer /etc/systemd/system/
install -D -m 644 deploy/systemd/edusphere-backup.service.d/alerte.conf \
  /etc/systemd/system/edusphere-backup.service.d/alerte.conf
systemctl daemon-reload
systemctl enable --now edusphere-backup-check.timer
```

L'API doit d'abord être reconstruite (`app/jobs/ops_alert.py`).

**Essais** :
```bash
# Alerte : une tâche volontairement en échec
systemd-run --wait --unit=essai-alerte -p OnFailure=edusphere-alert@essai-alerte.service.service /bin/false
# Contrôle complet, avec son compte rendu
systemctl start edusphere-backup-check.service
```

**Retour en arrière** :
```bash
systemctl disable --now edusphere-backup-check.timer
rm -r /etc/systemd/system/edusphere-backup.service.d /etc/systemd/system/edusphere-backup-check.* /etc/systemd/system/edusphere-alert@.service
systemctl daemon-reload
```

## Effacement des copies d'avant le chiffrement (2026-12-17)

Fait avec l'accord de l'exploitant, après 15 nuits de copies chiffrées.

- **Avant** : essai de restauration complet (`edusphere-backup-check.service`) réussi sur la copie chiffrée du 2026-12-17 à 02:32 UTC, 7 nuits sur 7.
- **Effacé**, à la racine de `edulinkage-backups` seulement : 261 fichiers en clair, du 2026-09-09 au 2026-12-02, soit 415 Mo :
  - 66 copies de la base (`edulinkage_<date>.dump`, dont 4 sous l'ancien nom `edusphere_<date>.dump`) ;
  - 65 archives des fichiers (`storage_<date>.tar.gz`) ;
  - 130 empreintes `.sha256`.
- **Effacement définitif** (`--b2-hard-delete`) : Backblaze n'en garde pas de version masquée. Contrôle fait avec `--b2-versions` : plus aucune copie en clair à la racine.
- **Gardé** : toutes les copies chiffrées (16 nuits de base, de fichiers et de réglages), et les dossiers `checksums/`, `manifests/`, `postgres/`, `storage/`, `recuperation-2026-11-08/`, `s7-c-2026-11-12/` et `s7-priorite1-2026-11-12/`. Ces dossiers sont des copies de l'ordinateur de développement d'avant la mise en production, qui n'existent nulle part ailleurs.
- **Après** : 134 objets, 1,086 Gio.

Méthode, en deux temps (console du serveur, en root) : la liste exacte est écrite d'abord, puis seule cette liste est effacée.

```bash
B2=backblaze-edulinkage:edulinkage-backups
# 1. Liste des copies en clair de la racine : jamais un nom contenant « gpg », jamais un dossier
runuser -u edusphere -- rclone lsf "$B2" --files-only --max-depth 1 | grep -v gpg \
  | grep -E '^((edulinkage|edusphere)_[0-9]{8}T[0-9]{6}Z?\.dump|storage_[0-9]{8}T[0-9]{6}Z?\.tar\.gz)(\.sha256)?$' \
  > /var/tmp/b2-en-clair.txt
# 2. Effacement définitif de cette liste seulement, puis contrôle (versions masquées comprises)
runuser -u edusphere -- rclone delete "$B2" --files-from /var/tmp/b2-en-clair.txt --b2-hard-delete
runuser -u edusphere -- rclone lsf "$B2" --files-only --max-depth 1 --b2-versions | grep -v gpg
```

**Coller dans la console de l'hébergeur** : le collage ajoute des caractères invisibles devant la première ligne et un `~` après la dernière. La première commande échoue alors, et un `fi` final devient `fi~`, ce qui laisse le bloc ouvert (invite `>`). Commencer chaque bloc par une ligne `)` seule : l'erreur de syntaxe est voulue et annule aussi un bloc resté ouvert, sans rien exécuter. Le finir par `echo fin`.

## Ce qui n'est pas encore couvert

- **Anciens dossiers sur Backblaze** (voir ci-dessus) : pas chiffrés, gardés volontairement. Les chiffrer sur place ou les effacer demande l'accord de l'exploitant.
- **Statistiques du site** (base `umami`) : pas sauvegardées.
- **Effacement des vieilles copies sur Backblaze** : aucun effacement automatique. Environ 18 Mo par nuit ; le message du lundi donne l'espace occupé (1,086 Gio le 2026-12-17). Si une copie de la base en clair réapparaissait à la racine, ce message en donnerait le nombre.
