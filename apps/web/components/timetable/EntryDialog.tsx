"use client";

import { useEffect, useMemo, useState } from "react";
import { Button } from "@/components/ui/Button";
import { Modal } from "@/components/ui/Dialog";
import { SelectField, TextField } from "@/components/ui/Field";
import { Alert } from "@/components/ui/Surface";
import { toErrorMessage } from "@/lib/api/useAsyncData";
import { classSubjects, teacherAssignments, type ClassSubject, type Room, type SchoolClass, type TeacherAssignment } from "@/lib/academics/client";
import { DAY_LABELS, timetable, type TimetableEntry } from "@/lib/timetable/client";

// 2026-12-01 — ajout ou modification d'un cours de la semaine type (administration et direction).
// Classe → matière de la classe → enseignant affecté à cette matière (Mise en place) → salle
// (facultative) → jour et heures. Les conflits sont refusés par l'API, qui dit lequel.
export function EntryDialog({
  open,
  onClose,
  onSaved,
  classes,
  rooms,
  subjectNames,
  userNames,
  entry,
  defaultClassId,
}: {
  open: boolean;
  onClose: () => void;
  onSaved: () => void;
  classes: SchoolClass[];
  rooms: Room[];
  subjectNames: Record<string, string>;
  userNames: Record<string, string>;
  entry: TimetableEntry | null;
  defaultClassId: string;
}) {
  const [classId, setClassId] = useState("");
  const [classSubjectId, setClassSubjectId] = useState("");
  const [teacherId, setTeacherId] = useState("");
  const [roomId, setRoomId] = useState("");
  const [day, setDay] = useState("1");
  const [start, setStart] = useState("07:30");
  const [end, setEnd] = useState("08:30");
  const [subjectsOfClass, setSubjectsOfClass] = useState<ClassSubject[]>([]);
  const [assignments, setAssignments] = useState<TeacherAssignment[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmingDelete, setConfirmingDelete] = useState(false);

  useEffect(() => {
    if (!open) return;
    setError(null);
    setConfirmingDelete(false);
    setClassId(entry?.class_id ?? defaultClassId ?? classes[0]?.id ?? "");
    setClassSubjectId(entry?.class_subject_id ?? "");
    setTeacherId(entry?.teacher_user_id ?? "");
    setRoomId(entry?.room_id ?? "");
    setDay(String(entry?.day_of_week ?? 1));
    setStart(entry?.start_time ?? "07:30");
    setEnd(entry?.end_time ?? "08:30");
  }, [open, entry, defaultClassId, classes]);

  useEffect(() => {
    if (!open || !classId) return;
    let cancelled = false;
    Promise.all([classSubjects.list(classId), teacherAssignments.list(classId)])
      .then(([subjectRows, assignmentRows]) => {
        if (cancelled) return;
        setSubjectsOfClass(subjectRows);
        setAssignments(assignmentRows);
      })
      .catch((err) => !cancelled && setError(toErrorMessage(err)));
    return () => {
      cancelled = true;
    };
  }, [open, classId]);

  const teachersOfSubject = useMemo(
    () => assignments.filter((assignment) => assignment.class_subject_id === classSubjectId),
    [assignments, classSubjectId],
  );

  // Un seul enseignant affecté à la matière, et aucun choisi : il est proposé d'office. Le choix n'est
  // remis à zéro que si l'on change de matière (jamais pendant le chargement d'un cours existant).
  useEffect(() => {
    if (teacherId === "" && teachersOfSubject.length === 1) setTeacherId(teachersOfSubject[0].user_id);
  }, [teachersOfSubject, teacherId]);

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (!classSubjectId) {
      setError("Choisissez la matière.");
      return;
    }
    setBusy(true);
    setError(null);
    const payload = {
      class_subject_id: classSubjectId,
      teacher_user_id: teacherId || null,
      room_id: roomId || null,
      day_of_week: Number(day),
      start_time: start,
      end_time: end,
    };
    try {
      if (entry) await timetable.update(entry.id, payload);
      else await timetable.create(payload);
      onSaved();
    } catch (err) {
      setError(toErrorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    if (!entry) return;
    setBusy(true);
    setError(null);
    try {
      await timetable.remove(entry.id);
      onSaved();
    } catch (err) {
      setError(toErrorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open={open} onClose={onClose} title={entry ? "Modifier le cours" : "Ajouter un cours"}>
      <form onSubmit={save} className="flex flex-col gap-3">
        <SelectField
          label="Classe"
          value={classId}
          onChange={(event) => {
            setClassId(event.target.value);
            setClassSubjectId("");
            setTeacherId("");
          }}
          required
        >
          {classes.map((schoolClass) => (
            <option key={schoolClass.id} value={schoolClass.id}>
              {schoolClass.name}
            </option>
          ))}
        </SelectField>
        <SelectField
          label="Matière"
          value={classSubjectId}
          onChange={(event) => {
            setClassSubjectId(event.target.value);
            setTeacherId("");
          }}
          required
        >
          <option value="">Choisir…</option>
          {subjectsOfClass.map((classSubject) => (
            <option key={classSubject.id} value={classSubject.id}>
              {subjectNames[classSubject.subject_id] ?? "Matière"}
            </option>
          ))}
        </SelectField>
        <SelectField
          label="Enseignant"
          value={teacherId}
          onChange={(event) => setTeacherId(event.target.value)}
          hint={classSubjectId && teachersOfSubject.length === 0 ? "Aucun enseignant affecté à cette matière (Mise en place)." : undefined}
        >
          <option value="">— Aucun —</option>
          {teachersOfSubject.map((assignment) => (
            <option key={assignment.id} value={assignment.user_id}>
              {userNames[assignment.user_id] ?? "Enseignant"}
            </option>
          ))}
        </SelectField>
        <SelectField label="Salle" value={roomId} onChange={(event) => setRoomId(event.target.value)} hint="Facultatif">
          <option value="">— Aucune —</option>
          {rooms.map((room) => (
            <option key={room.id} value={room.id}>
              {room.name}
            </option>
          ))}
        </SelectField>
        <SelectField label="Jour" value={day} onChange={(event) => setDay(event.target.value)}>
          {[1, 2, 3, 4, 5, 6].map((value) => (
            <option key={value} value={value}>
              {DAY_LABELS[value]}
            </option>
          ))}
        </SelectField>
        <div className="grid grid-cols-2 gap-3">
          <TextField label="Début" type="time" value={start} onChange={(event) => setStart(event.target.value)} required />
          <TextField label="Fin" type="time" value={end} onChange={(event) => setEnd(event.target.value)} required />
        </div>
        {error && <Alert tone="danger">{error}</Alert>}
        <div className="flex flex-wrap justify-between gap-2">
          {entry ? (
            confirmingDelete ? (
              <span className="flex flex-wrap items-center gap-2 text-sm">
                Supprimer ce cours ?
                <Button type="button" variant="danger" size="sm" disabled={busy} onClick={remove}>
                  Oui, supprimer
                </Button>
                <Button type="button" variant="secondary" size="sm" onClick={() => setConfirmingDelete(false)}>
                  Non
                </Button>
              </span>
            ) : (
              <Button type="button" variant="quietDanger" onClick={() => setConfirmingDelete(true)}>
                Supprimer
              </Button>
            )
          ) : (
            <span />
          )}
          <span className="flex gap-2">
            <Button type="button" variant="secondary" onClick={onClose}>
              Annuler
            </Button>
            <Button type="submit" disabled={busy}>
              {busy ? "Enregistrement..." : "Enregistrer"}
            </Button>
          </span>
        </div>
      </form>
    </Modal>
  );
}
