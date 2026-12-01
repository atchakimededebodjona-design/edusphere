"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ApiError } from "@/lib/api/client";
import { ErrorRetry } from "@/components/ui/ErrorRetry";
import { controlClass } from "@/components/ui/Field";
import { Icon } from "@/components/ui/Icon";
import { Alert, Badge, type Tone } from "@/components/ui/Surface";
import { TableSkeleton } from "@/components/ui/DataTable";
import { useAuth } from "@/lib/auth/useAuth";
import { students, type Sex, type Student, type StudentStatus } from "@/lib/students/client";
import { isSchoolAdminOf } from "@/lib/users/client";

const STATUS_BADGE_LABELS: Record<StudentStatus, string> = {
  ACTIVE: "Actif",
  INACTIVE: "Inactif",
  GRADUATED: "Diplômé",
  WITHDRAWN: "Retiré",
  TRANSFERRED: "Transféré",
};

const STATUS_TONES: Record<StudentStatus, Tone> = {
  ACTIVE: "success",
  INACTIVE: "neutral",
  GRADUATED: "info",
  WITHDRAWN: "warning",
  TRANSFERRED: "neutral",
};

function Field({
  label,
  htmlFor,
  className,
  children,
}: {
  label: string;
  htmlFor: string;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <label htmlFor={htmlFor} className={`flex flex-col gap-1 text-sm font-medium text-slate-800 ${className ?? ""}`}>
      {label}
      {children}
    </label>
  );
}
import { StudentPhoto } from "@/app/(app)/students/[id]/StudentPhoto";
import { StudentGuardians } from "@/app/(app)/students/[id]/StudentGuardians";
import { StudentEnrollments } from "@/app/(app)/students/[id]/StudentEnrollments";
import { StudentDocuments } from "@/app/(app)/students/[id]/StudentDocuments";
import { StudentAccount } from "@/app/(app)/students/[id]/StudentAccount";
import { StudentFinancialSummary } from "@/app/(app)/students/[id]/StudentFinancialSummary";

const STATUS_OPTIONS: { value: StudentStatus; label: string }[] = [
  { value: "ACTIVE", label: "Actif" },
  { value: "INACTIVE", label: "Inactif" },
  { value: "GRADUATED", label: "Diplômé" },
  { value: "WITHDRAWN", label: "Retiré" },
  { value: "TRANSFERRED", label: "Transféré" },
];

export default function StudentDetailPage() {
  const params = useParams<{ id: string }>();
  const studentId = params.id;
  const { permissions, roles, currentOrganizationId, currentSchoolId } = useAuth();
  const canManage = permissions.includes("students.manage");
  const canManageFees = permissions.includes("payments.manage");
  // Sprint 1.11 hotfix — "Lier à un compte parent" appelle en plus GET /users (users.list), qui
  // exige `users.read` (ex. un STAFF a `students.manage` mais pas `users.read`) : sans cette
  // permission, l'action se solderait par un 403 dès l'ouverture du panneau. Les deux permissions
  // sont donc requises pour PROPOSER l'action, jamais une nouvelle permission inventée.
  const canLinkGuardianToParentAccount = canManage && permissions.includes("users.read");
  // Sprint 1.12 — création d'un nouveau compte parent (POST /users) depuis ce même panneau :
  // exige en plus `users.manage` (distinct de `users.read`, qui ne couvre que la liste des
  // comptes existants) — même raisonnement que le hotfix Sprint 1.11 ci-dessus.
  // 2026-11-24 — et seulement l'administrateur de l'école (SCHOOL_ADMIN de cette école ou de toute
  // l'organisation) : même règle que l'API (users/service.py::_ensure_school_admin_for_family_role).
  const canCreateParentAccount =
    canManage && permissions.includes("users.manage") && isSchoolAdminOf(roles, currentOrganizationId, currentSchoolId);

  const [student, setStudent] = useState<Student | null>(null);
  const [form, setForm] = useState({
    first_name: "",
    last_name: "",
    matricule: "",
    date_of_birth: "",
    sex: "F" as Sex,
    place_of_birth: "",
    address: "",
    status: "ACTIVE" as StudentStatus,
    status_change_reason: "",
  });
  const [saveStatus, setSaveStatus] = useState<"idle" | "saving" | "saved" | "error">("idle");
  const [error, setError] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  const loadStudent = useCallback(() => {
    setLoadError(null);
    students
      .get(studentId)
      .then((s) => {
        setStudent(s);
        setForm({
          first_name: s.first_name,
          last_name: s.last_name,
          matricule: s.matricule,
          date_of_birth: s.date_of_birth,
          sex: s.sex,
          place_of_birth: s.place_of_birth ?? "",
          address: s.address ?? "",
          status: s.status,
          status_change_reason: "",
        });
      })
      .catch((err) => setLoadError(err instanceof ApiError ? err.message : "Une erreur est survenue."));
  }, [studentId]);

  useEffect(() => {
    loadStudent();
  }, [loadStudent]);

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    setSaveStatus("saving");
    setError(null);
    try {
      const updated = await students.update(studentId, form);
      setStudent(updated);
      setForm((prev) => ({ ...prev, status_change_reason: "" }));
      setSaveStatus("saved");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Une erreur est survenue.");
      setSaveStatus("error");
    }
  }

  if (loadError) return <ErrorRetry message={loadError} onRetry={loadStudent} />;
  if (!student) return <TableSkeleton rows={6} />;

  const inputClass = controlClass;

  return (
    <div className="flex w-full min-w-0 max-w-6xl flex-col gap-6">
      <div className="flex flex-col gap-2">
        <Link
          href="/students"
          className="-ml-2 inline-flex min-h-11 w-fit items-center gap-1 rounded-lg px-2 text-sm font-medium text-primary-700 hover:bg-primary-50 sm:min-h-9"
        >
          <Icon name="chevronLeft" className="h-4 w-4" />
          Retour aux élèves
        </Link>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h1 className="text-2xl font-bold text-slate-900">
              {student.last_name} {student.first_name}
            </h1>
            <p className="text-sm text-slate-600">Matricule {student.matricule}</p>
          </div>
          <span className="w-fit" data-testid="student-status-badge">
            <Badge tone={STATUS_TONES[student.status]}>{STATUS_BADGE_LABELS[student.status]}</Badge>
          </span>
        </div>
      </div>

      <section className="flex flex-col gap-4 rounded-xl border border-slate-200 bg-white p-4 sm:p-5">
        <h2 className="text-lg font-bold text-slate-900">Carte d&apos;identité</h2>
        <StudentPhoto studentId={studentId} canManage={canManage} />

        <form onSubmit={handleSubmit} className="flex flex-col gap-4">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <Field label="Matricule" htmlFor="student-matricule">
              <input
                id="student-matricule"
                value={form.matricule}
                onChange={(e) => setForm((prev) => ({ ...prev, matricule: e.target.value }))}
                disabled={!canManage}
                className={inputClass}
              />
            </Field>
            <Field label="Prénom" htmlFor="student-first-name">
              <input
                id="student-first-name"
                value={form.first_name}
                onChange={(e) => setForm((prev) => ({ ...prev, first_name: e.target.value }))}
                disabled={!canManage}
                className={inputClass}
              />
            </Field>
            <Field label="Nom" htmlFor="student-last-name">
              <input
                id="student-last-name"
                value={form.last_name}
                onChange={(e) => setForm((prev) => ({ ...prev, last_name: e.target.value }))}
                disabled={!canManage}
                className={inputClass}
              />
            </Field>
            <Field label="Date de naissance" htmlFor="student-dob">
              <input
                id="student-dob"
                type="date"
                value={form.date_of_birth}
                onChange={(e) => setForm((prev) => ({ ...prev, date_of_birth: e.target.value }))}
                disabled={!canManage}
                className={inputClass}
              />
            </Field>
            <Field label="Sexe" htmlFor="student-sex">
              <select
                id="student-sex"
                value={form.sex}
                onChange={(e) => setForm((prev) => ({ ...prev, sex: e.target.value as Sex }))}
                disabled={!canManage}
                className={inputClass}
              >
                <option value="F">Féminin</option>
                <option value="M">Masculin</option>
              </select>
            </Field>
            <Field label="Lieu de naissance" htmlFor="student-pob">
              <input
                id="student-pob"
                value={form.place_of_birth}
                onChange={(e) => setForm((prev) => ({ ...prev, place_of_birth: e.target.value }))}
                disabled={!canManage}
                className={inputClass}
              />
            </Field>
            <Field label="Adresse" htmlFor="student-address" className="sm:col-span-2 lg:col-span-1">
              <input
                id="student-address"
                value={form.address}
                onChange={(e) => setForm((prev) => ({ ...prev, address: e.target.value }))}
                disabled={!canManage}
                className={inputClass}
              />
            </Field>
            <Field label="Statut" htmlFor="student-status">
              <select
                id="student-status"
                value={form.status}
                onChange={(e) => setForm((prev) => ({ ...prev, status: e.target.value as StudentStatus }))}
                disabled={!canManage}
                className={inputClass}
              >
                {STATUS_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </Field>
            <Field
              label="Motif du changement de statut (si applicable)"
              htmlFor="student-status-reason"
              className="sm:col-span-2 lg:col-span-1"
            >
              <input
                id="student-status-reason"
                value={form.status_change_reason}
                onChange={(e) => setForm((prev) => ({ ...prev, status_change_reason: e.target.value }))}
                disabled={!canManage}
                className={inputClass}
              />
            </Field>
          </div>

          {canManage && (
            <button
              type="submit"
              disabled={saveStatus === "saving"}
              className="inline-flex min-h-11 items-center justify-center gap-2 rounded-lg bg-primary-600 px-4 text-sm font-medium text-white hover:bg-primary-700 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary-600 disabled:cursor-not-allowed disabled:opacity-50 sm:min-h-10 w-fit"
              data-testid="student-save"
            >
              {saveStatus === "saving" ? "Enregistrement..." : "Enregistrer"}
            </button>
          )}
          {saveStatus === "saved" && (
            <div data-testid="student-save-success">
              <Alert tone="success">Modifications enregistrées.</Alert>
            </div>
          )}
          {error && (
            <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800" data-testid="student-save-error">
              {error}
            </p>
          )}
        </form>
      </section>

      <StudentGuardians
        studentId={studentId}
        schoolId={student.school_id}
        canManage={canManage}
        canLinkParentAccount={canLinkGuardianToParentAccount}
        canCreateParentAccount={canCreateParentAccount}
      />
      {/* 2026-12-01 — compte élève relié à la fiche (migration 0039) : même règle que le compte parent. */}
      <StudentAccount studentId={studentId} canManage={canCreateParentAccount} />
      <StudentEnrollments studentId={studentId} schoolId={student.school_id} canManage={canManage} />
      <StudentDocuments studentId={studentId} canManage={canManage} />
      {permissions.includes("fees.read") && (
        <StudentFinancialSummary studentId={studentId} schoolId={student.school_id} canManage={canManageFees} />
      )}
    </div>
  );
}
