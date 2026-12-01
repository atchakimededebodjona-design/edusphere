"use client";

import { NO_STUDENT_MARKER, NoStudentRecord } from "@/components/student-shell/NoStudentRecord";
import { WeekView } from "@/components/timetable/WeekView";
import { ErrorRetry } from "@/components/ui/ErrorRetry";
import { PageHeader } from "@/components/ui/Surface";
import { useAsyncData } from "@/lib/api/useAsyncData";
import { timetable } from "@/lib/timetable/client";

// 2026-12-01 — emploi du temps de l'élève : la semaine type de sa classe (GET /student/timetable).
export default function StudentTimetablePage() {
  const { data, error, retry } = useAsyncData(timetable.student, []);
  if (error) {
    return error.includes(NO_STUDENT_MARKER) ? <NoStudentRecord message={error} /> : <ErrorRetry message={error} onRetry={retry} />;
  }
  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="Mon emploi du temps" description="Les cours de votre classe, chaque semaine." />
      {!data && <div className="h-64 animate-pulse rounded-xl bg-slate-200" aria-busy="true" aria-label="Chargement" />}
      {data && <WeekView entries={data.entries} show={{ teacher: true, room: true }} />}
    </div>
  );
}
