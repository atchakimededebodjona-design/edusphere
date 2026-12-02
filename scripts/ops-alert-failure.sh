#!/usr/bin/env bash
# Prévient l'exploitant par e-mail qu'une tâche du serveur a échoué (2026-12-02).
#
# Lancé par systemd : `OnFailure=edusphere-alert@%n.service` (voir deploy/systemd/). L'e-mail contient
# les dernières lignes du journal de la tâche : les scripts de sauvegarde n'y écrivent aucun secret.
#
# Usage : scripts/ops-alert-failure.sh <unité systemd>
set -euo pipefail

UNIT="${1:?Usage: scripts/ops-alert-failure.sh <unité systemd>}"
cd "$(dirname "${BASH_SOURCE[0]}")/.."

case "$UNIT" in
  edusphere-backup.service)
    SUBJECT="EduLinkage : la sauvegarde de la nuit a échoué"
    ADVICE="Le site fonctionne normalement, mais la copie de cette nuit n'est peut-être pas partie sur Backblaze. Les copies des nuits précédentes y sont toujours."
    ;;
  edusphere-backup-check.service)
    SUBJECT="EduLinkage : le contrôle des sauvegardes a échoué"
    ADVICE="Le site fonctionne normalement, mais la dernière copie n'a pas pu être restaurée ou vérifiée. À regarder rapidement."
    ;;
  *)
    SUBJECT="EduLinkage : échec de la tâche $UNIT"
    ADVICE="Une tâche automatique du serveur a échoué."
    ;;
esac

# Seulement le passage en échec quand systemd l'indique (MONITOR_INVOCATION_ID), sinon la fin du journal.
journal() {
  if [ -n "${MONITOR_INVOCATION_ID:-}" ]; then
    journalctl "_SYSTEMD_INVOCATION_ID=$MONITOR_INVOCATION_ID" + "INVOCATION_ID=$MONITOR_INVOCATION_ID" \
      -n 30 --no-pager -o cat 2>&1
  else
    journalctl -u "$UNIT" -n 30 --no-pager -o cat 2>&1
  fi
}

{
  echo "$ADVICE"
  echo
  echo "Tâche : $UNIT"
  echo "Date : $(date -u '+%d/%m/%Y %H:%M') UTC"
  echo
  echo "Pour relancer, dans la console du serveur : systemctl start $UNIT"
  echo
  echo "Dernières lignes du journal :"
  echo "-----------------------------"
  journal | cut -c1-300 || true
} | docker compose exec -T api python -m app.jobs.ops_alert --subject "$SUBJECT"
