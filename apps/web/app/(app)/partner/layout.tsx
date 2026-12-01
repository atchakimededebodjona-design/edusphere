"use client";

import { useEffect, useState, type ReactNode } from "react";
import { Alert } from "@/components/ui/Surface";
import { ApiError } from "@/lib/api/client";
import { getPartnerDashboard } from "@/lib/partners/client";

// 2026-12-01 — partenaire suspendu par la plateforme : toutes ses pages sont remplacées par le motif
// (renvoyé par l'API, partners/service.py::SUSPENDED_PARTNER_DETAIL), plutôt que d'afficher un
// formulaire d'inscription qui serait refusé. Une seule vérification par visite de l'espace (le layout
// reste monté d'une page à l'autre). Toute autre erreur (réseau, hors connexion) laisse la page gérer
// son propre affichage, comme avant. NAVIGATION UNIQUEMENT : l'API refuse elle-même chaque requête.
const SUSPENDED_MARKER = "compte partenaire est suspendu";

export default function PartnerLayout({ children }: { children: ReactNode }) {
  const [suspendedMessage, setSuspendedMessage] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    getPartnerDashboard().catch((err: unknown) => {
      if (!cancelled && err instanceof ApiError && err.status === 403 && err.message.includes(SUSPENDED_MARKER)) {
        setSuspendedMessage(err.message);
      }
    });
    return () => {
      cancelled = true;
    };
  }, []);

  if (suspendedMessage) {
    return (
      <div className="mx-auto max-w-2xl py-4">
        <Alert tone="warning" title="Espace partenaire suspendu">
          {suspendedMessage}
        </Alert>
      </div>
    );
  }
  return <>{children}</>;
}
