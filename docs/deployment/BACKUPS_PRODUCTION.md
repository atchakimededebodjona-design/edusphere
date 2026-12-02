# Sauvegardes de production — état et surveillance

État vérifié sur le serveur le 2026-12-02.

## Ce qui est sauvegardé, et quand

| Quoi | Comment | Où |
|---|---|---|
| Base `edusphere` (toutes les écoles) | `scripts/db-backup.sh`, format `pg_dump -Fc` | Serveur (`/opt/edusphere/backups`, 7 jours) et Backblaze (`edulinkage-backups`) |
| Photos, documents, logos, bulletins | `scripts/storage-backup.sh`, archive `tar.gz` | Idem |

- **Chaque nuit à 02:30 UTC** (plus 15 minutes au hasard) : `edusphere-backup.timer` lance `scripts/backup-all.sh` avec l'utilisateur `edusphere`. Ces deux unités sont sur le serveur, pas dans ce dépôt.
- **Accès à Backblaze** : `rclone`, configuration dans `/home/edusphere/.config/rclone/rclone.conf`, jamais dans le dépôt.
- **Sur Backblaze, rien n'est jamais effacé** par ces scripts.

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

## Ce qui n'est pas encore couvert

- **Chiffrement** : les copies ne sont pas chiffrées avant l'envoi. Décision à prendre avec l'exploitant (phrase secrète gardée hors du serveur).
- **Réglages du serveur** (`.env`) : pas sauvegardés. Ils ne doivent partir que dans une copie chiffrée.
- **Statistiques du site** (base `umami`) : pas sauvegardées.
- **Effacement des vieilles copies sur Backblaze** : aucun. Environ 18 Mo par nuit le 2026-12-02 ; le message du lundi donne l'espace occupé.
