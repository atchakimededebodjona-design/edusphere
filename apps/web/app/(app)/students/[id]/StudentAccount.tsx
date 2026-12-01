"use client";

import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/Button";
import { ConfirmDialog } from "@/components/ui/Dialog";
import { ErrorRetry } from "@/components/ui/ErrorRetry";
import { TextField } from "@/components/ui/Field";
import { Alert, Badge } from "@/components/ui/Surface";
import { toErrorMessage } from "@/lib/api/useAsyncData";
import { studentAccounts, type StudentAccount as Account } from "@/lib/student/client";

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

// 2026-12-01 — compte « Élève » relié à la fiche (migration 0039). L'élève voit ses notes et moyennes
// et ses frais dans son propre espace. Créer ou retirer le compte : administrateur de l'école
// seulement, comme pour un compte parent (même règle que l'API, users/service.py).
export function StudentAccount({ studentId, canManage }: { studentId: string; canManage: boolean }) {
  const [account, setAccount] = useState<Account | null | undefined>(undefined);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [devLink, setDevLink] = useState<string | null>(null);
  const [confirmingUnlink, setConfirmingUnlink] = useState(false);

  const load = useCallback(() => {
    setLoadError(null);
    studentAccounts
      .get(studentId)
      .then(setAccount)
      .catch((err) => setLoadError(toErrorMessage(err)));
  }, [studentId]);

  useEffect(() => {
    load();
  }, [load]);

  async function create(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    setNotice(null);
    setDevLink(null);
    if (!EMAIL_PATTERN.test(email.trim())) {
      setError("Saisissez une adresse e-mail valide.");
      return;
    }
    setBusy(true);
    try {
      const created = await studentAccounts.create(studentId, email.trim());
      setAccount(created.account);
      setEmail("");
      setNotice(`Compte créé. Un e-mail d'invitation a été envoyé à ${created.account.email} pour choisir le mot de passe.`);
      if (created.dev_reset_token) setDevLink(created.dev_reset_token);
    } catch (err) {
      setError(toErrorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function unlink() {
    setBusy(true);
    setError(null);
    try {
      await studentAccounts.unlink(studentId);
      setAccount(null);
      setNotice("Le compte n'est plus relié à cette fiche. Il existe toujours : désactivez-le dans « Utilisateurs » si besoin.");
    } catch (err) {
      setError(toErrorMessage(err));
    } finally {
      setBusy(false);
      setConfirmingUnlink(false);
    }
  }

  return (
    <section className="flex min-w-0 flex-col gap-3 rounded-xl border border-slate-200 bg-white p-4 sm:p-5" aria-labelledby="student-account-title">
      <h2 id="student-account-title" className="text-lg font-bold text-slate-900">
        Compte élève
      </h2>
      <p className="text-sm text-slate-600">
        Avec son compte, l&apos;élève consulte ses notes et moyennes et ses frais scolaires, et reçoit les annonces qui lui sont
        destinées.
      </p>
      {loadError && <ErrorRetry message={loadError} onRetry={load} />}
      {account === undefined && !loadError && <div className="h-10 animate-pulse rounded-lg bg-slate-200" aria-busy="true" />}
      {notice && <Alert tone="success">{notice}</Alert>}
      {devLink && (
        <Alert tone="warning" title="Environnement de développement">
          Lien de définition du mot de passe : <code className="break-all">{devLink}</code>
        </Alert>
      )}
      {error && <Alert tone="danger">{error}</Alert>}

      {account && (
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <span className="break-all font-medium text-slate-900">{account.email}</span>
          <Badge tone={account.is_active ? "success" : "neutral"}>{account.is_active ? "Actif" : "Désactivé"}</Badge>
          {canManage && (
            <Button type="button" size="sm" variant="quietDanger" onClick={() => setConfirmingUnlink(true)}>
              Retirer le compte
            </Button>
          )}
        </div>
      )}

      {account === null && !canManage && <p className="text-sm text-slate-600">Aucun compte élève.</p>}
      {account === null && canManage && (
        <form onSubmit={create} className="flex flex-wrap items-end gap-3">
          <TextField
            label="E-mail de l'élève"
            type="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            autoComplete="off"
            className="min-w-[16rem] flex-1"
          />
          <Button type="submit" icon="plus" disabled={busy}>
            {busy ? "Création..." : "Créer le compte élève"}
          </Button>
        </form>
      )}

      <ConfirmDialog
        open={confirmingUnlink}
        title="Retirer le compte de cette fiche ?"
        message="L'élève n'aura plus accès à son espace. Son compte existe toujours et pourra être relié de nouveau."
        confirmLabel="Retirer"
        tone="danger"
        busy={busy}
        onConfirm={unlink}
        onCancel={() => setConfirmingUnlink(false)}
      />
    </section>
  );
}
