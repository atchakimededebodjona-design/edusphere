"use client";

import { NO_STUDENT_MARKER, NoStudentRecord } from "@/components/student-shell/NoStudentRecord";
import { ErrorRetry } from "@/components/ui/ErrorRetry";
import { Card, EmptyState, PageHeader, SectionTitle } from "@/components/ui/Surface";
import { useAsyncData } from "@/lib/api/useAsyncData";
import { formatAverage, studentSpace, type StudentGrades } from "@/lib/student/client";

/** Une section par période (la plus récente d'abord) : moyenne générale, puis chaque matière. */
function byTerm(grades: StudentGrades) {
  const order: string[] = [];
  const names: Record<string, string> = {};
  for (const row of [...grades.terms, ...grades.subjects]) {
    if (!(row.academic_term_id in names)) {
      order.push(row.academic_term_id);
      names[row.academic_term_id] = row.term_name;
    }
  }
  return order.map((termId) => ({
    termId,
    termName: names[termId],
    overall: grades.terms.find((t) => t.academic_term_id === termId) ?? null,
    subjects: grades.subjects.filter((s) => s.academic_term_id === termId),
  }));
}

// 2026-12-01 — notes et moyennes de l'élève (GET /student/grades), avec le nom des matières.
export default function StudentGradesPage() {
  const { data, error, retry } = useAsyncData(studentSpace.grades, []);

  if (error) {
    return error.includes(NO_STUDENT_MARKER) ? <NoStudentRecord message={error} /> : <ErrorRetry message={error} onRetry={retry} />;
  }

  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="Mes notes et moyennes" description="Moyennes calculées par l'école, période par période." />
      {!data && <div className="h-40 animate-pulse rounded-xl bg-slate-200" aria-busy="true" aria-label="Chargement" />}
      {data && data.terms.length === 0 && data.subjects.length === 0 && (
        <EmptyState icon="chart" title="Pas encore de notes" description="Vos moyennes apparaîtront ici dès que l'école les aura calculées." />
      )}
      {data &&
        byTerm(data).map((term) => (
          <section key={term.termId} aria-labelledby={`term-${term.termId}`} className="flex flex-col gap-3">
            <SectionTitle id={`term-${term.termId}`} title={term.termName} />
            <Card>
              <p className="text-sm text-slate-600">Moyenne générale</p>
              <p className="font-display text-3xl font-bold tabular-nums text-slate-900">{formatAverage(term.overall?.average ?? null)}</p>
              {term.overall?.rank ? <p className="text-sm text-slate-600">Rang {term.overall.rank}</p> : null}
            </Card>
            {term.subjects.length > 0 && (
              <Card padded={false}>
                <ul className="divide-y divide-slate-100">
                  {term.subjects.map((subject) => (
                    <li key={`${term.termId}-${subject.subject_name}`} className="flex flex-col gap-1 px-4 py-3 text-sm">
                      <div className="flex flex-wrap items-baseline justify-between gap-2">
                        <span className="font-semibold text-slate-900">{subject.subject_name}</span>
                        <span className="font-display text-lg font-bold tabular-nums text-slate-900">{formatAverage(subject.average)}</span>
                      </div>
                      <div className="flex flex-wrap justify-between gap-2 text-slate-600">
                        <span>{subject.rank ? `Rang ${subject.rank}` : "Rang —"}</span>
                        {subject.appreciation && <span className="text-slate-700">{subject.appreciation}</span>}
                      </div>
                    </li>
                  ))}
                </ul>
              </Card>
            )}
          </section>
        ))}
    </div>
  );
}
