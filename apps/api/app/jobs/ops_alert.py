"""Message du serveur à l'exploitant (sauvegarde en échec, contrôle hebdomadaire).

Usage :
    echo "texte" | docker compose exec -T api python -m app.jobs.ops_alert --subject "Objet"

Destinataire : `OPS_ALERT_EMAIL`, sinon `BILLING_EMAIL`. Réutilise l'envoi déjà configuré
(app/core/email.py), donc aucun identifiant de plus sur le serveur.

Code de sortie non nul si rien n'a pu partir, contrairement à `send_email_best_effort` : une alerte
perdue en silence ne sert à rien. Le timer systemd réessaie (deploy/systemd/edusphere-alert@.service).
"""

import argparse
import asyncio
import logging
import sys

from app.core import email as email_module
from app.core.config import settings
from app.core.logging_config import configure_logging

logger = logging.getLogger(__name__)

MAX_BODY_CHARS = 10_000


async def send_ops_alert(subject: str, body: str) -> int:
    recipient = settings.ops_alert_email or settings.billing_email
    if not recipient:
        logger.error("ops_alert: ni OPS_ALERT_EMAIL ni BILLING_EMAIL n'est renseigné ; alerte non envoyée.")
        return 2
    try:
        await email_module.email_provider.send(recipient, " ".join(subject.split()), body[:MAX_BODY_CHARS])
    except Exception:
        logger.exception("ops_alert: échec de l'envoi de l'alerte.")
        return 1
    logger.info("ops_alert: alerte envoyée.")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Envoie un message du serveur à l'exploitant.")
    parser.add_argument("--subject", required=True)
    args = parser.parse_args()
    configure_logging()
    body = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    sys.exit(asyncio.run(send_ops_alert(args.subject, body)))


if __name__ == "__main__":
    main()
