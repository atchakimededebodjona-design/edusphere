# shellcheck shell=bash
# Chiffrement des copies de sauvegarde (2026-12-02) — à inclure avec `source`, ne s'exécute pas seul.
#
# GnuPG symétrique, AES-256 : une copie se rouvre sur n'importe quel ordinateur avec la phrase secrète
# seule, sans le serveur ni aucun fichier de clé. La phrase est choisie par l'exploitant, notée HORS du
# serveur, et déposée ici dans un fichier lisible par le seul utilisateur des sauvegardes
# (scripts/backup-passphrase-setup.sh). Elle n'est jamais affichée ni passée en argument.
#
# Ce que cela protège : un accès au compte Backblaze. Le serveur, lui, détient déjà les données.

BACKUP_PASSPHRASE_FILE="${BACKUP_PASSPHRASE_FILE:-/home/edusphere/.config/edulinkage/phrase-sauvegarde}"

# gpg avec un dossier personnel jetable : ni trousseau, ni phrase gardée en mémoire par un agent.
_backup_gpg() {
  local home status
  home="$(mktemp -d /tmp/edulinkage-gpg.XXXXXX)" || return 1
  gpg --homedir "$home" --batch --yes --quiet --no-tty --pinentry-mode loopback "$@"
  status=$?
  gpgconf --homedir "$home" --kill gpg-agent > /dev/null 2>&1
  rm -rf "$home"
  return "$status"
}

backup_passphrase_ready() {
  command -v gpg > /dev/null 2>&1 && [ -f "$BACKUP_PASSPHRASE_FILE" ] && [ -s "$BACKUP_PASSPHRASE_FILE" ] &&
    [ -r "$BACKUP_PASSPHRASE_FILE" ]
}

# Chiffre l'entrée standard vers le fichier $1.
# s2k : dérivation lente au maximum, pour freiner un essai de phrases au hasard sur une copie volée.
backup_encrypt_to() {
  _backup_gpg --passphrase-file "$BACKUP_PASSPHRASE_FILE" --symmetric --cipher-algo AES256 \
    --s2k-mode 3 --s2k-digest-algo SHA512 --s2k-count 65011712 --compress-algo none --output "$1"
}

# Déchiffre le fichier $1 vers la sortie standard.
backup_decrypt() {
  _backup_gpg --passphrase-file "$BACKUP_PASSPHRASE_FILE" --decrypt "$1"
}
