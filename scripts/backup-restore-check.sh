#!/usr/bin/env bash
# Contrôle hebdomadaire : restaure la dernière copie Backblaze dans une base jetable (2026-12-02).
#
# Une copie qu'on n'a jamais restaurée n'est pas une garantie. Ce script reprend la DERNIÈRE copie sur
# Backblaze (pas celle du serveur), vérifie les empreintes, restaure la base dans un conteneur sans
# réseau, compare sa structure à la base en service, extrait l'archive des fichiers, puis efface tout.
# Il ne fait que LIRE la base en service et n'écrit ni n'efface jamais rien sur Backblaze.
#
# Toute anomalie arrête le script avec un code non nul (alerte systemd) ; un test qui n'a rien comparé
# n'est jamais présenté comme réussi.
#
# Usage : scripts/backup-restore-check.sh [--email]   (--email : envoie le compte rendu à l'exploitant)
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1
export RCLONE_CONFIG="${RCLONE_CONFIG:-/home/edusphere/.config/rclone/rclone.conf}"

REMOTE="${RCLONE_REMOTE:-backblaze-edulinkage}:${RCLONE_BACKUP_PATH:-edulinkage-backups}"
MAX_AGE_HOURS="${MAX_AGE_HOURS:-30}"
CONTAINER="edulinkage-restore-check"
IMAGE="postgres:16-alpine"
STORAGE_DIR="apps/api/storage"

WORK="$(mktemp -d /var/tmp/edulinkage-restore-check.XXXXXX)"
trap 'docker rm -f "$CONTAINER" > /dev/null 2>&1; rm -rf "$WORK"' EXIT

fail() {
  echo "ERREUR: $1" >&2
  exit 1
}
report() { echo "$1" | tee -a "$WORK/report.txt"; }

# --- 1. Dernière copie sur Backblaze ---------------------------------------------------------------
# --files-only : Backblaze contient aussi d'anciens DOSSIERS storage/ et postgres/.
remote_files() { rclone lsf "$REMOTE" --files-only --max-depth 1 --include "$1" | sort; }
DUMPS="$(remote_files 'edulinkage_*.dump')" || fail "Backblaze injoignable."
DUMP="$(tail -1 <<< "$DUMPS")"
ARCHIVE="$(remote_files 'storage_*.tar.gz' | tail -1)"
[ -n "$DUMP" ] && [ -n "$ARCHIVE" ] || fail "aucune copie trouvée sur Backblaze."

STAMP="${DUMP#edulinkage_}"
STAMP="${STAMP%.dump}"
TAKEN_AT="$(date -u -d "${STAMP:0:4}-${STAMP:4:2}-${STAMP:6:2} ${STAMP:9:2}:${STAMP:11:2}:${STAMP:13:2} UTC" +%s)" ||
  fail "date illisible dans le nom de la copie : $DUMP"
AGE_HOURS=$((($(date -u +%s) - TAKEN_AT) / 3600))
[ "$AGE_HOURS" -le "$MAX_AGE_HOURS" ] || fail "la dernière copie sur Backblaze date de ${AGE_HOURS} heures ($DUMP)."
report "Dernière copie sur Backblaze : $(date -u -d "@$TAKEN_AT" '+%d/%m/%Y à %H:%M') UTC."

NIGHTS=0
for day in 0 1 2 3 4 5 6; do
  grep -q "^edulinkage_$(date -u -d "-$day day" +%Y%m%d)T" <<< "$DUMPS" && NIGHTS=$((NIGHTS + 1))
done
report "Copies des 7 derniers jours : $NIGHTS sur 7."

# --- 2. Téléchargement et empreintes ---------------------------------------------------------------
for name in "$DUMP" "$ARCHIVE"; do
  rclone copyto "$REMOTE/$name" "$WORK/$name" && rclone copyto "$REMOTE/$name.sha256" "$WORK/$name.sha256" ||
    fail "téléchargement impossible : $name"
  [ -f "$WORK/$name" ] && [ -s "$WORK/$name" ] && [ -s "$WORK/$name.sha256" ] || fail "fichier absent ou vide : $name"
  expected="$(cut -d' ' -f1 "$WORK/$name.sha256")"
  actual="$(sha256sum < "$WORK/$name" | cut -d' ' -f1)"
  [ "${#expected}" -eq 64 ] && [ "$expected" = "$actual" ] || fail "empreinte SHA-256 différente : $name"
done
report "Fichiers téléchargés intacts (empreintes SHA-256 identiques)."

# --- 3. Restauration dans une base jetable, sans réseau --------------------------------------------
DB_USER="$(docker compose exec -T db printenv POSTGRES_USER | tr -d '\r')"
DB_NAME="$(docker compose exec -T db printenv POSTGRES_DB | tr -d '\r')"
[ -n "$DB_USER" ] && [ -n "$DB_NAME" ] || fail "base en service injoignable."

docker rm -f "$CONTAINER" > /dev/null 2>&1
docker run -d --name "$CONTAINER" --network none --tmpfs /var/lib/postgresql/data \
  -e POSTGRES_USER="$DB_USER" -e POSTGRES_DB="$DB_NAME" -e POSTGRES_HOST_AUTH_METHOD=trust "$IMAGE" > /dev/null ||
  fail "la base jetable n'a pas démarré."
# L'image démarre PostgreSQL deux fois (initialisation puis service) : on attend la seconde.
for _ in $(seq 1 60); do
  [ "$(docker logs "$CONTAINER" 2>&1 | grep -c 'ready to accept connections')" -ge 2 ] && break
  sleep 1
done
# pg_dump ne contient pas les rôles : celui de l'application doit exister avant la restauration.
docker exec "$CONTAINER" psql -U "$DB_USER" -d "$DB_NAME" -qc 'CREATE ROLE edusphere_app LOGIN' ||
  fail "la base jetable n'est pas prête."
if ! docker exec -i "$CONTAINER" pg_restore --exit-on-error -U "$DB_USER" -d "$DB_NAME" < "$WORK/$DUMP" 2> "$WORK/restore.log"; then
  head -5 "$WORK/restore.log" >&2
  fail "la copie de la base ne se restaure pas."
fi

live() { docker compose exec -T db psql -U "$DB_USER" -d "$DB_NAME" -Atc "$1" | tr -d '\r'; }
restored() { docker exec "$CONTAINER" psql -U "$DB_USER" -d "$DB_NAME" -Atc "$1" | tr -d '\r'; }
VERSION_SQL="SELECT version_num FROM alembic_version"
TABLES_SQL="SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
RLS_SQL="SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = 'public' AND c.relkind = 'r' AND c.relrowsecurity AND c.relforcerowsecurity"
CORE_SQL="SELECT least((SELECT count(*) FROM organizations), (SELECT count(*) FROM schools), (SELECT count(*) FROM users))"

VERSION="$(restored "$VERSION_SQL")"
TABLES="$(restored "$TABLES_SQL")"
RLS="$(restored "$RLS_SQL")"
[ -n "$VERSION" ] && [ "${TABLES:-0}" -gt 0 ] && [ "${RLS:-0}" -gt 0 ] || fail "la base restaurée est vide ou incomplète."
[ "$(restored "$CORE_SQL")" -gt 0 ] || fail "la base restaurée ne contient aucune école ou aucun compte."
LIVE_VERSION="$(live "$VERSION_SQL")"
[ -n "$LIVE_VERSION" ] || fail "la base en service ne répond pas : comparaison impossible."
if [ "$VERSION" = "$LIVE_VERSION" ]; then
  [ "$TABLES" = "$(live "$TABLES_SQL")" ] && [ "$RLS" = "$(live "$RLS_SQL")" ] ||
    fail "la base restaurée n'a pas les mêmes tables ou protections que la base en service."
  report "Base restaurée sans erreur : $TABLES tables, dont $RLS protégées par école, comme la base en service."
else
  report "Base restaurée sans erreur : $TABLES tables, dont $RLS protégées par école (copie antérieure à la dernière mise à jour)."
fi

# --- 4. Fichiers (photos, documents, logos, bulletins) ---------------------------------------------
mkdir "$WORK/files"
tar -xzf "$WORK/$ARCHIVE" -C "$WORK/files" || fail "l'archive des fichiers est illisible."
RESTORED_FILES="$(find "$WORK/files" -type f | wc -l | tr -d ' ')"
LIVE_FILES="$(find "$STORAGE_DIR" -type f | wc -l | tr -d ' ')"
[ "$RESTORED_FILES" -gt 0 ] || [ "$LIVE_FILES" -eq 0 ] || fail "l'archive des fichiers est vide."
report "Photos, documents, logos et bulletins : $RESTORED_FILES fichiers restaurés ($LIVE_FILES en service)."

USED="$(rclone size "$REMOTE" 2> /dev/null | sed -n 's/^Total size: \([^(]*[^( ]\) *(.*/\1/p')"
[ -n "$USED" ] && report "Espace occupé sur Backblaze : $USED."

# --- 5. Compte rendu -------------------------------------------------------------------------------
if [ "${1:-}" = "--email" ]; then
  if [ "$NIGHTS" -eq 7 ]; then
    SUBJECT="EduLinkage : sauvegardes vérifiées, tout va bien"
  else
    SUBJECT="EduLinkage : sauvegardes vérifiées, mais $((7 - NIGHTS)) nuit(s) manquante(s)"
  fi
  {
    echo "La dernière copie de sauvegarde a été reprise sur Backblaze et restaurée dans une base d'essai, effacée ensuite."
    echo
    sed 's/^/- /' "$WORK/report.txt"
    echo
    echo "Ce message part chaque lundi. S'il n'arrive pas, le serveur ou la sauvegarde a un problème."
  } | docker compose exec -T api python -m app.jobs.ops_alert --subject "$SUBJECT" || fail "compte rendu non envoyé."
fi
echo "=== Contrôle des sauvegardes réussi ==="
