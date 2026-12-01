"use client";

import { DataTable, TableSkeleton } from "@/components/ui/DataTable";
import { Badge, EmptyState } from "@/components/ui/Surface";
import { useState } from "react";
import { ErrorRetry } from "@/components/ui/ErrorRetry";
import { PasswordInput } from "@/components/ui/PasswordInput";
import { toErrorMessage, useAsyncData } from "@/lib/api/useAsyncData";
import { PASSWORD_RULE_HINT, passwordLengthProblem, translatePasswordRefusal } from "@/lib/auth/passwordRule";
import { AFRICAN_COUNTRIES } from "@/lib/geo/africanCountries";
import { enrollPartnerSchool, listPartnerSchools } from "@/lib/partners/client";
import { ExistingOrganizationEnroll } from "./ExistingOrganizationEnroll";

const SLUG_PATTERN = /^[a-z0-9-]+$/;
const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

type FormState = {
  orgName: string;
  orgSlug: string;
  orgCountry: string;
  schoolName: string;
  adminFullName: string;
  adminEmail: string;
  adminPassword: string;
};

const initialState: FormState = {
  orgName: "",
  orgSlug: "",
  orgCountry: "TG",
  schoolName: "",
  adminFullName: "",
  adminEmail: "",
  adminPassword: "",
};

function validate(form: FormState): string | null {
  if (form.orgName.trim().length < 2 || form.schoolName.trim().length < 2) {
    return "Les noms de l'organisation et de l'école doivent comporter au moins 2 caractères.";
  }
  if (!SLUG_PATTERN.test(form.orgSlug) || form.orgSlug.length < 2) {
    return "Identifiant d'organisation : lettres minuscules, chiffres et tirets uniquement.";
  }
  if (!/^[A-Za-z]{2}$/.test(form.orgCountry)) return "Code pays sur 2 lettres (ex. TG).";
  if (form.adminFullName.trim().length < 2) return "Nom de l'administrateur requis.";
  if (!EMAIL_PATTERN.test(form.adminEmail.trim())) return "Email de l'administrateur invalide.";
  const passwordProblem = passwordLengthProblem(form.adminPassword);
  if (passwordProblem) return passwordProblem;
  return null;
}

// PR #17 — inscription minimale d'une école par le partenaire. Le partenaire n'est jamais
// transmis par le client : l'API le dérive du compte connecté.
function EnrollSchoolForm({ onEnrolled }: { onEnrolled: () => void }) {
  const [form, setForm] = useState<FormState>(initialState);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const set = (key: keyof FormState) => (event: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setForm((prev) => ({ ...prev, [key]: event.target.value }));

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    setSuccess(null);
    const problem = validate(form);
    if (problem) {
      setError(problem);
      return;
    }
    setSubmitting(true);
    try {
      const created = await enrollPartnerSchool({
        organization: {
          name: form.orgName.trim(),
          slug: form.orgSlug,
          country_code: form.orgCountry.toUpperCase(),
          timezone: "Africa/Lome",
          currency: "XOF",
        },
        school: {
          name: form.schoolName.trim(),
          slug: "principale",
          address: null,
          phone: null,
          email: null,
          timezone: "Africa/Lome",
          currency: "XOF",
        },
        admin: {
          full_name: form.adminFullName.trim(),
          email: form.adminEmail.trim(),
          phone: null,
          password: form.adminPassword,
        },
      });
      setSuccess(`École « ${created.school.name} » inscrite. L'administrateur peut maintenant se connecter.`);
      setForm(initialState);
      onEnrolled();
    } catch (err) {
      setError(translatePasswordRefusal(toErrorMessage(err)));
    } finally {
      setSubmitting(false);
    }
  }

  const input =
    "block w-full min-h-11 rounded-lg border border-slate-300 bg-white px-3 text-sm text-slate-900 sm:min-h-10 placeholder:text-slate-500 focus:border-primary-600 focus:outline-none focus:ring-2 focus:ring-primary-600/25 disabled:bg-slate-100 disabled:text-slate-500";
  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-3 rounded-xl border border-slate-200 bg-white p-4 sm:p-5">
      <h2 className="text-lg font-bold text-slate-900">Inscrire une nouvelle école</h2>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <label className="flex flex-col gap-1 text-sm font-medium text-slate-800">
          Organisation
          <input className={input} placeholder="Nom de l'organisation" value={form.orgName} onChange={set("orgName")} />
        </label>
        <label className="flex flex-col gap-1 text-sm font-medium text-slate-800">
          Identifiant de l&apos;organisation
          <input className={input} placeholder="Identifiant (ex. groupe-scolaire-x)" value={form.orgSlug} onChange={set("orgSlug")} />
        </label>
        <label className="flex flex-col gap-1 text-sm font-medium text-slate-800">
          Pays
          {/* 2026-11-24 — liste des pays d'Afrique au lieu d'un code à taper ; l'API reçoit le même code (TG…). */}
          <select className={input} value={form.orgCountry} onChange={set("orgCountry")}>
            {AFRICAN_COUNTRIES.map((country) => (
              <option key={country.code} value={country.code}>
                {country.name}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-sm font-medium text-slate-800">
          École
          <input className={input} placeholder="Nom de l'école" value={form.schoolName} onChange={set("schoolName")} />
        </label>
        <label className="flex flex-col gap-1 text-sm font-medium text-slate-800">
          Administrateur
          <input className={input} placeholder="Nom de l'administrateur" value={form.adminFullName} onChange={set("adminFullName")} />
        </label>
        <label className="flex flex-col gap-1 text-sm font-medium text-slate-800">
          Email de l&apos;administrateur
          <input className={input} type="email" placeholder="Email de l'administrateur" value={form.adminEmail} onChange={set("adminEmail")} />
        </label>
        <label className="flex flex-col gap-1 text-sm font-medium text-slate-800">
          Mot de passe initial
          <PasswordInput
            className={input}
            autoComplete="new-password"
            placeholder={`Mot de passe initial (${PASSWORD_RULE_HINT})`}
            value={form.adminPassword}
            onChange={set("adminPassword")}
          />
        </label>
      </div>
      {error && (
        <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">
          {error}
        </p>
      )}
      {success && (
        <p role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-900">
          {success}
        </p>
      )}
      <div>
        <button
          type="submit"
          disabled={submitting}
          className="inline-flex min-h-11 items-center justify-center gap-2 rounded-lg bg-primary-600 px-4 text-sm font-medium text-white hover:bg-primary-700 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary-600 disabled:cursor-not-allowed disabled:opacity-50 sm:min-h-10"
        >
          {submitting ? "Inscription..." : "Inscrire l'école"}
        </button>
      </div>
    </form>
  );
}

export default function PartnerSchoolsPage() {
  const { data, error, isLoading, retry } = useAsyncData(listPartnerSchools, []);
  // PR #19 — « Nouvelle organisation » (parcours historique) ou « Organisation existante » (ajout
  // d'un établissement dans une organisation de VOTRE périmètre, vérifié côté API).
  const [mode, setMode] = useState<"new" | "existing">("new");

  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Mes écoles</h1>
        <p className="text-sm text-slate-600">Écoles inscrites via votre compte partenaire.</p>
      </div>
      <fieldset className="flex flex-col gap-2">
        <legend className="text-sm font-medium text-slate-700">+ Inscrire une école</legend>
        <div className="flex flex-wrap gap-4 text-sm text-slate-700">
          <label className="flex items-center gap-2">
            <input type="radio" name="partner-enrollment-mode" checked={mode === "new"} onChange={() => setMode("new")} />
            Nouvelle organisation
          </label>
          <label className="flex items-center gap-2">
            <input
              type="radio"
              name="partner-enrollment-mode"
              checked={mode === "existing"}
              onChange={() => setMode("existing")}
            />
            Organisation existante
          </label>
        </div>
      </fieldset>
      {mode === "new" ? <EnrollSchoolForm onEnrolled={retry} /> : <ExistingOrganizationEnroll onEnrolled={retry} />}
      {error && <ErrorRetry message={error} onRetry={retry} />}
      {isLoading && !error && <TableSkeleton />}
      {data && (
        <DataTable
          caption="Mes écoles"
          rows={data}
          rowKey={(school) => school.school_id}
          empty={<EmptyState icon="school" title="Aucune école inscrite pour le moment." />}
          columns={[
            { key: "school", header: "École", mobile: "title", cell: (school) => school.school_name },
            { key: "org", header: "Organisation", cell: (school) => school.organization_name },
            { key: "students", header: "Élèves", align: "right", cell: (school) => String(school.student_count) },
            { key: "enrolled", header: "Inscrite le", cell: (school) => new Date(school.enrolled_at).toLocaleDateString("fr-FR") },
            {
              key: "status",
              header: "Statut",
              cell: (school) => (
                school.school_deactivated_at ? (
                  // 2026-12-01 — désactivée par la plateforme : plus aucun compte de l'école n'y accède.
                  <Badge tone="danger">Désactivée</Badge>
                ) : (
                  <Badge tone={school.status === "ACTIVE" ? "success" : "neutral"}>{school.status === "ACTIVE" ? "Active" : school.status}</Badge>
                )
              ),
            },
          ]}
        />
      )}
    </div>
  );
}
