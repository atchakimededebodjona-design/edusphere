import { EmptyState } from "@/components/ui/Surface";

// 2026-12-01 — l'API répond 404 avec ce motif quand aucune fiche n'est reliée au compte
// (apps/api/app/modules/student_portal/service.py::NO_STUDENT_DETAIL).
export const NO_STUDENT_MARKER = "Aucune fiche d'élève";

export function NoStudentRecord({ message }: { message: string }) {
  return <EmptyState icon="student" title="Aucune fiche reliée" description={message} />;
}
