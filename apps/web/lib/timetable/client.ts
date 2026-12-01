import { apiFetch } from "@/lib/api/client";

// 2026-12-01 — emploi du temps (migration 0040) : semaine type par classe, répétée toute l'année.
// Saisie : administration et direction. Lecture : l'élève (sa classe), le parent (chaque enfant),
// l'enseignant (ses cours), l'administration (vue d'ensemble).

export type TimetableEntry = {
  id: string;
  day_of_week: number; // 1 = lundi … 6 = samedi
  start_time: string; // HH:MM
  end_time: string; // HH:MM
  academic_year_id: string;
  class_id: string;
  class_name: string;
  class_subject_id: string;
  subject_name: string;
  teacher_user_id: string | null;
  teacher_name: string | null;
  room_id: string | null;
  room_name: string | null;
};

export type Timetable = { academic_year_id: string | null; entries: TimetableEntry[] };

export type TimetableEntryWrite = {
  class_subject_id: string;
  teacher_user_id: string | null;
  room_id: string | null;
  day_of_week: number;
  start_time: string;
  end_time: string;
};

export const DAY_LABELS = ["", "Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi"] as const;

async function getJson<T>(path: string): Promise<T> {
  const response = await apiFetch(path);
  return (await response.json()) as T;
}

async function sendJson<T>(path: string, method: "POST" | "PATCH", body: unknown): Promise<T> {
  const response = await apiFetch(path, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  return (await response.json()) as T;
}

export const timetable = {
  /** Vue d'ensemble de l'école (année en cours), filtrable par classe, enseignant ou salle. */
  school: (schoolId: string, filter: { class_id?: string; teacher_user_id?: string; room_id?: string } = {}) => {
    const query = new URLSearchParams({ school_id: schoolId });
    for (const [key, value] of Object.entries(filter)) if (value) query.set(key, value);
    return getJson<Timetable>(`/api/v1/timetable?${query.toString()}`);
  },
  create: (payload: TimetableEntryWrite) => sendJson<TimetableEntry>("/api/v1/timetable-entries", "POST", payload),
  update: (id: string, payload: TimetableEntryWrite) =>
    sendJson<TimetableEntry>(`/api/v1/timetable-entries/${encodeURIComponent(id)}`, "PATCH", payload),
  remove: async (id: string): Promise<void> => {
    await apiFetch(`/api/v1/timetable-entries/${encodeURIComponent(id)}`, { method: "DELETE" });
  },
  teacher: () => getJson<Timetable>("/api/v1/teacher/timetable"),
  child: (studentId: string) => getJson<Timetable>(`/api/v1/parent/children/${encodeURIComponent(studentId)}/timetable`),
  student: () => getJson<Timetable>("/api/v1/student/timetable"),
};
