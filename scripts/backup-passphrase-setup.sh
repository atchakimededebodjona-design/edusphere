#!/usr/bin/env bash
# Enregistre sur le serveur la phrase secrète qui chiffre les copies de sauvegarde (2026-12-02).
#
# À lancer en root, À LA MAIN : la phrase est demandée deux fois, sans jamais s'afficher. La COLLER
# plutôt que la taper : la console de l'hébergeur lit un clavier AZERTY comme un QWERTY, et la phrase
# enregistrée ne serait alors pas celle qui a été notée.
#
# Usage : bash scripts/backup-passphrase-setup.sh [--remplacer]
#   --remplacer : change la phrase. Les copies déjà envoyées restent chiffrées avec l'ANCIENNE : la garder.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1
# shellcheck source=scripts/lib/backup-crypto.sh
source scripts/lib/backup-crypto.sh

OWNER="${BACKUP_USER:-edusphere}"
MIN_LENGTH=24

stop() {
  echo "ARRET : $1" >&2
  exit 1
}

command -v gpg > /dev/null 2>&1 || stop "gpg n'est pas installé (apt-get install gnupg)."
id "$OWNER" > /dev/null 2>&1 || stop "l'utilisateur $OWNER n'existe pas."
if [ -e "$BACKUP_PASSPHRASE_FILE" ] && [ "${1:-}" != "--remplacer" ]; then
  stop "une phrase est déjà enregistrée. Pour la changer : --remplacer (et gardez l'ancienne pour les copies déjà envoyées)."
fi

ask() {
  local value
  # `read` sans IFS vide retire les espaces du début et de la fin, invisibles sur un papier.
  IFS=$' \t' read -rsp "$1" value < /dev/tty || stop "saisie impossible."
  echo > /dev/tty
  printf '%s' "$value"
}

echo "Collez la phrase secrète, puis Entrée. Rien ne s'affiche : c'est normal."
FIRST="$(ask 'Phrase secrète : ')"
# Lettres simples, chiffres et ponctuation courante : les accents ne se codent pas pareil partout.
LC_ALL=C grep -qE '^[ -~]+$' <<< "$FIRST" || stop "phrase vide ou avec des accents : utilisez des lettres sans accent, des chiffres, des tirets."
[ "${#FIRST}" -ge "$MIN_LENGTH" ] || stop "phrase trop courte : $MIN_LENGTH caractères au minimum."
SECOND="$(ask 'Encore une fois : ')"
[ "$FIRST" = "$SECOND" ] || stop "les deux phrases sont différentes. Rien n'a été enregistré."

umask 077
DIR="$(dirname "$BACKUP_PASSPHRASE_FILE")"
mkdir -p "$DIR" && chown "$OWNER" "$DIR" && chmod 700 "$DIR" || stop "dossier $DIR impossible à préparer."
NEW="$(mktemp "$DIR/.nouvelle.XXXXXX")" || stop "écriture impossible."
printf '%s\n' "$FIRST" > "$NEW"
unset FIRST SECOND
chown "$OWNER" "$NEW" && chmod 600 "$NEW" && mv -f "$NEW" "$BACKUP_PASSPHRASE_FILE" || stop "enregistrement impossible."

# Preuve immédiate, avec l'utilisateur des sauvegardes : chiffrer puis rouvrir.
runuser -u "$OWNER" -- env BACKUP_PASSPHRASE_FILE="$BACKUP_PASSPHRASE_FILE" bash -c '
  source scripts/lib/backup-crypto.sh
  t="$(mktemp -d)" && trap "rm -rf \"$t\"" EXIT
  echo essai | backup_encrypt_to "$t/essai.gpg" && [ "$(backup_decrypt "$t/essai.gpg")" = essai ]
' || stop "la phrase est enregistrée, mais l'essai de chiffrement a échoué."
echo "Phrase enregistrée. Essai de chiffrement réussi."
echo "Vérifiez maintenant, depuis votre ordinateur, que la phrase que vous avez NOTÉE rouvre une copie."
