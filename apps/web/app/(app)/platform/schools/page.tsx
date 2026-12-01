"use client";

import { useState } from "react";
import { Button } from "@/components/ui/Button";
import { ConfirmDialog, Modal } from "@/components/ui/Dialog";
import { controlClass } from "@/components/ui/Field";
import { Badge } from "@/components/ui/Surface";
import { toErrorMessage } from "@/lib/api/useAsyncData";
import { useAuth } from "@/lib/auth/useAuth";
import {
  listPlatformSchools,
  setPlatformSchoolDeactivated,
  type AcquisitionSource,
  type PlatformSchool,
} from "@/lib/platform/client";
import { formatDate, PlatformListPage } from "../PlatformListPage";

const SOURCE_LABELS: Record<AcquisitionSource, string> = {
  PLATFORM_OWNER: "Inscription directe",
  PARTNER: "Via un partenaire",
};

/** 2026-12-01 — état de l'école, et désactivation / réactivation par la plateforme (migration 0038).
 * Désactiver coupe l'accès de tous ses comptes : le nom de l'école est ressaisi pour confirmer. */
function SchoolStatusCell({ school, canManage, onSaved }: { school: PlatformSchool; canManage: boolean; onSaved: () => void }) {
  const active = school.deactivated_at === null;
  const [deactivating, setDeactivating] = useState(false);
  const [reactivating, setReactivating] = useState(false);
  const [typedName, setTypedName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const nameMatches = typedName.trim().toLowerCase() === school.name.trim().toLowerCase();

  async function apply(deactivate: boolean) {
    setBusy(true);
    setError(null);
    try {
      await setPlatformSchoolDeactivated(school.id, deactivate);
      setDeactivating(false);
      setReactivating(false);
      onSaved();
    } catch (err) {
      setError(toErrorMessage(err));
      setDeactivating(false);
      setReactivating(false);
    } finally {
      setBusy(false);
    }
  }

  return (
    <span className="flex flex-wrap items-center gap-2">
      <Badge tone={active ? "success" : "danger"}>{active ? "En service" : "Désactivée"}</Badge>
      {!active && school.deactivated_at && <span className="text-xs text-slate-600">depuis le {formatDate(school.deactivated_at)}</span>}
      {canManage && (
        <Button
          type="button"
          size="sm"
          variant={active ? "quietDanger" : "quiet"}
          onClick={() => {
            setError(null);
            setTypedName("");
            if (active) setDeactivating(true);
            else setReactivating(true);
          }}
        >
          {active ? "Désactiver" : "Réactiver"}
        </Button>
      )}
      {error && (
        <span role="alert" className="w-full text-xs font-medium text-red-700">
          {error}
        </span>
      )}
      <Modal open={deactivating} onClose={() => setDeactivating(false)} title={`Désactiver ${school.name} ?`}>
        <div className="flex flex-col gap-3 text-sm text-slate-700">
          <ul className="list-disc space-y-1 pl-5">
            <li>Les comptes rattachés seulement à cette école ne pourront plus se connecter, et sont déconnectés tout de suite.</li>
            <li>Un compte qui a aussi un rôle dans une autre école garde l&apos;accès à celle-ci, et à elle seule.</li>
            <li>Les données de l&apos;école sont gardées. Elle se réactive à tout moment.</li>
          </ul>
          <label className="flex flex-col gap-1 font-medium text-slate-800">
            Pour confirmer, saisissez le nom de l&apos;école :
            <input
              data-autofocus
              value={typedName}
              onChange={(event) => setTypedName(event.target.value)}
              autoComplete="off"
              spellCheck={false}
              className={controlClass}
            />
          </label>
          <div className="flex flex-wrap justify-end gap-2">
            <Button type="button" variant="secondary" onClick={() => setDeactivating(false)}>
              Annuler
            </Button>
            <Button type="button" variant="danger" disabled={busy || !nameMatches} onClick={() => apply(true)}>
              {busy ? "Désactivation..." : "Désactiver l'école"}
            </Button>
          </div>
        </div>
      </Modal>
      <ConfirmDialog
        open={reactivating}
        title={`Réactiver ${school.name} ?`}
        message="Ses comptes retrouvent leur accès dès leur prochaine connexion."
        confirmLabel="Réactiver"
        busy={busy}
        onConfirm={() => apply(false)}
        onCancel={() => setReactivating(false)}
      />
    </span>
  );
}

export default function PlatformSchoolsPage() {
  const { permissions } = useAuth();
  const canManage = permissions.includes("platform.schools.manage");
  const [reloadKey, setReloadKey] = useState(0);
  return (
    <PlatformListPage<PlatformSchool>
      title="Écoles"
      description="Toutes les écoles de la plateforme, leur source d'inscription et leur nombre d'élèves (agrégats uniquement)."
      fetchPage={listPlatformSchools}
      rowKey={(school) => school.id}
      reloadKey={reloadKey}
      columns={[
        { header: "Nom", render: (school) => school.name },
        {
          header: "Source",
          render: (school) => (school.acquisition_source ? SOURCE_LABELS[school.acquisition_source] : "—"),
        },
        {
          header: "Statut",
          render: (school) => <SchoolStatusCell school={school} canManage={canManage} onSaved={() => setReloadKey((k) => k + 1)} />,
        },
        { header: "Élèves", align: "right", render: (school) => String(school.student_count) },
        { header: "Élèves actifs", align: "right", render: (school) => String(school.active_student_count) },
        { header: "Créée le", render: (school) => formatDate(school.created_at) },
      ]}
    />
  );
}
