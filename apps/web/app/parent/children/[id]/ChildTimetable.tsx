"use client";

import { WeekView } from "@/components/timetable/WeekView";
import { ErrorRetry } from "@/components/ui/ErrorRetry";
import { useAsyncData } from "@/lib/api/useAsyncData";
import { timetable } from "@/lib/timetable/client";

// 2026-12-01 — emploi du temps de l'enfant : le même que celui que l'élève voit dans son espace
// (GET /parent/children/{id}/timetable, même contrôle d'accès que les autres onglets).
export function ChildTimetable({ studentId }: { studentId: string }) {
  const { data, error, retry } = useAsyncData(() => timetable.child(studentId), [studentId]);
  if (error) return <ErrorRetry message={error} onRetry={retry} />;
  if (!data) return <div className="h-64 animate-pulse rounded-xl bg-slate-200" aria-busy="true" aria-label="Chargement" />;
  return <WeekView entries={data.entries} show={{ teacher: true, room: true }} />;
}
