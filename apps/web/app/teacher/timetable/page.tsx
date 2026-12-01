"use client";

import { WeekView } from "@/components/timetable/WeekView";
import { ErrorRetry } from "@/components/ui/ErrorRetry";
import { PageHeader } from "@/components/ui/Surface";
import { useAsyncData } from "@/lib/api/useAsyncData";
import { timetable } from "@/lib/timetable/client";

// 2026-12-01 — emploi du temps de l'enseignant : ses propres heures de cours (GET /teacher/timetable).
export default function TeacherTimetablePage() {
  const { data, error, retry } = useAsyncData(timetable.teacher, []);
  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="Mon emploi du temps" description="Vos heures de cours de la semaine, dans toutes vos classes." />
      {error && <ErrorRetry message={error} onRetry={retry} />}
      {!error && !data && <div className="h-64 animate-pulse rounded-xl bg-slate-200" aria-busy="true" aria-label="Chargement" />}
      {data && (
        <WeekView
          entries={data.entries}
          show={{ class: true, room: true }}
          emptyText="Aucun cours ne vous est encore attribué dans l'emploi du temps. L'administration de l'école le saisit."
        />
      )}
    </div>
  );
}
