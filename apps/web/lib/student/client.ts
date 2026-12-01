import { apiFetch } from "@/lib/api/client";
import type { FinancialSummary } from "@/lib/fees/client";

// 2026-12-01 — espace élève (migration 0039) : l'élève voit ses notes et moyennes et ses frais, rien
// d'autre (choix de l'exploitant). Le compte est relié à sa fiche par l'administrateur de l'école.

export type StudentProfile = {
  student_id: string;
  first_name: string;
  last_name: string;
  matricule: string;
  school_name: string;
  class_name: string | null;
};

export type StudentTermGrade = {
  academic_term_id: string;
  term_name: string;
  average: number | null;
  rank: number | null;
};

export type StudentSubjectGrade = StudentTermGrade & {
  subject_name: string;
  appreciation: string | null;
};

/** Période la plus récente en premier, avec le nom des matières et des périodes. */
export type StudentGrades = { terms: StudentTermGrade[]; subjects: StudentSubjectGrade[] };

export type StudentAccount = { user_id: string; email: string; full_name: string; is_active: boolean };
export type StudentAccountCreated = { account: StudentAccount; dev_reset_token: string | null };

async function getJson<T>(path: string): Promise<T> {
  const response = await apiFetch(path);
  return (await response.json()) as T;
}

/** Espace élève : uniquement la fiche reliée au compte connecté. */
export const studentSpace = {
  me: () => getJson<StudentProfile>("/api/v1/student/me"),
  grades: () => getJson<StudentGrades>("/api/v1/student/grades"),
  fees: () => getJson<FinancialSummary>("/api/v1/student/fees"),
};

/** Administration : compte de l'élève, depuis sa fiche (administrateur de l'école). */
export const studentAccounts = {
  get: (studentId: string) => getJson<StudentAccount | null>(`/api/v1/students/${encodeURIComponent(studentId)}/account`),
  create: async (studentId: string, email: string): Promise<StudentAccountCreated> => {
    const response = await apiFetch(`/api/v1/students/${encodeURIComponent(studentId)}/account`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email }),
    });
    return (await response.json()) as StudentAccountCreated;
  },
  unlink: async (studentId: string): Promise<void> => {
    await apiFetch(`/api/v1/students/${encodeURIComponent(studentId)}/account`, { method: "DELETE" });
  },
};

export function formatAverage(value: number | null): string {
  return value === null ? "—" : value.toFixed(2);
}
