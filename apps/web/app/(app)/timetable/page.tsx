"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { EntryDialog } from "@/components/timetable/EntryDialog";
import { WeekView } from "@/components/timetable/WeekView";
import { Button } from "@/components/ui/Button";
import { ErrorRetry } from "@/components/ui/ErrorRetry";
import { SelectField } from "@/components/ui/Field";
import { PageHeader } from "@/components/ui/Surface";
import { toErrorMessage } from "@/lib/api/useAsyncData";
import { rooms as roomsClient, schoolClasses, subjects as subjectsClient, type Room, type SchoolClass } from "@/lib/academics/client";
import { useAuth } from "@/lib/auth/useAuth";
import { timetable, type Timetable, type TimetableEntry } from "@/lib/timetable/client";
import { users as usersClient } from "@/lib/users/client";

type View = "school" | "class" | "teacher" | "room";

const VIEW_LABELS: Record<View, string> = {
  school: "Toute l'école",
  class: "Par classe",
  teacher: "Par enseignant",
  room: "Par salle",
};

type Data = { week: Timetable; classes: SchoolClass[]; rooms: Room[]; subjectNames: Record<string, string>; userNames: Record<string, string> };

// 2026-12-01 — emploi du temps de l'école (migration 0040) : vue d'ensemble, ou par classe, par
// enseignant, par salle. Administration et direction ajoutent, modifient et suppriment les cours
// (`timetable.manage`) ; le personnel consulte (`timetable.read`).
export default function TimetablePage() {
  const { currentSchoolId, permissions } = useAuth();
  const canManage = permissions.includes("timetable.manage");
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [view, setView] = useState<View>("school");
  const [selected, setSelected] = useState("");
  const [dialog, setDialog] = useState<{ entry: TimetableEntry | null } | null>(null);

  const load = useCallback(async () => {
    if (!currentSchoolId) return;
    setError(null);
    try {
      const [week, classRows, roomRows, subjectRows, userRows] = await Promise.all([
        timetable.school(currentSchoolId),
        schoolClasses.list(currentSchoolId),
        roomsClient.list(currentSchoolId),
        subjectsClient.list(currentSchoolId),
        // Noms des enseignants pour la saisie (administration et direction ont `users.read`).
        canManage ? usersClient.list(currentSchoolId).catch(() => []) : Promise.resolve([]),
      ]);
      setData({
        week,
        classes: classRows
          .filter((schoolClass) => !week.academic_year_id || schoolClass.academic_year_id === week.academic_year_id)
          .sort((a, b) => a.name.localeCompare(b.name, "fr")),
        rooms: roomRows,
        subjectNames: Object.fromEntries(subjectRows.map((subject) => [subject.id, subject.name])),
        userNames: Object.fromEntries(userRows.map((row) => [row.user.id, row.user.full_name])),
      });
    } catch (err) {
      setError(toErrorMessage(err));
    }
  }, [currentSchoolId, canManage]);

  useEffect(() => {
    void load();
  }, [load]);

  const teachers = useMemo(() => {
    const names = new Map<string, string>();
    for (const entry of data?.week.entries ?? []) if (entry.teacher_user_id && entry.teacher_name) names.set(entry.teacher_user_id, entry.teacher_name);
    return [...names.entries()].sort((a, b) => a[1].localeCompare(b[1], "fr"));
  }, [data]);

  const options: [string, string][] = useMemo(() => {
    if (!data) return [];
    if (view === "class") return data.classes.map((schoolClass) => [schoolClass.id, schoolClass.name]);
    if (view === "teacher") return teachers;
    if (view === "room") return data.rooms.map((room) => [room.id, room.name]);
    return [];
  }, [data, view, teachers]);

  useEffect(() => {
    setSelected(options[0]?.[0] ?? "");
  }, [options]);

  const shown = useMemo(() => {
    const entries = data?.week.entries ?? [];
    if (view === "class") return entries.filter((entry) => entry.class_id === selected);
    if (view === "teacher") return entries.filter((entry) => entry.teacher_user_id === selected);
    if (view === "room") return entries.filter((entry) => entry.room_id === selected);
    return entries;
  }, [data, view, selected]);

  if (error) return <ErrorRetry message={error} onRetry={() => void load()} />;

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Emploi du temps"
        description="Semaine type de chaque classe, répétée toute l'année scolaire."
        actions={
          canManage && data && data.classes.length > 0 ? (
            <Button type="button" icon="plus" onClick={() => setDialog({ entry: null })}>
              Ajouter un cours
            </Button>
          ) : undefined
        }
      />
      {!data && <div className="h-64 animate-pulse rounded-xl bg-slate-200" aria-busy="true" aria-label="Chargement" />}
      {data && (
        <>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:max-w-2xl">
            <SelectField label="Affichage" value={view} onChange={(event) => setView(event.target.value as View)}>
              {(Object.keys(VIEW_LABELS) as View[]).map((value) => (
                <option key={value} value={value}>
                  {VIEW_LABELS[value]}
                </option>
              ))}
            </SelectField>
            {view !== "school" && (
              <SelectField
                label={view === "class" ? "Classe" : view === "teacher" ? "Enseignant" : "Salle"}
                value={selected}
                onChange={(event) => setSelected(event.target.value)}
              >
                {options.length === 0 && <option value="">Aucun choix</option>}
                {options.map(([id, name]) => (
                  <option key={id} value={id}>
                    {name}
                  </option>
                ))}
              </SelectField>
            )}
          </div>
          {data.classes.length === 0 && (
            <p className="text-sm text-slate-600">
              Créez d&apos;abord l&apos;année scolaire, les classes et leurs matières (Établissement › Mise en place).
            </p>
          )}
          <WeekView
            entries={shown}
            show={{ class: view !== "class", teacher: view !== "teacher", room: view !== "room" }}
            onSelect={canManage ? (entry) => setDialog({ entry }) : undefined}
            emptyText={
              canManage ? "Aucun cours pour le moment : utilisez « Ajouter un cours »." : "Aucun cours dans l'emploi du temps pour le moment."
            }
          />
          {canManage && (
            <EntryDialog
              open={dialog !== null}
              onClose={() => setDialog(null)}
              onSaved={() => {
                setDialog(null);
                void load();
              }}
              classes={data.classes}
              rooms={data.rooms}
              subjectNames={data.subjectNames}
              userNames={data.userNames}
              entry={dialog?.entry ?? null}
              defaultClassId={view === "class" ? selected : ""}
            />
          )}
        </>
      )}
    </div>
  );
}
