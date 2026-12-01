"use client";

import { EmptyState } from "@/components/ui/Surface";
import { DAY_LABELS, type TimetableEntry } from "@/lib/timetable/client";

/** Jour ISO de la semaine (1 = lundi … 7 = dimanche) d'aujourd'hui, à l'heure de l'appareil. */
function todayIso(): number {
  const day = new Date().getDay();
  return day === 0 ? 7 : day;
}

type Show = { class?: boolean; teacher?: boolean; room?: boolean };

function EntryCard({ entry, show, onSelect }: { entry: TimetableEntry; show: Show; onSelect?: (entry: TimetableEntry) => void }) {
  const details = [
    show.class ? `Classe ${entry.class_name}` : null,
    show.teacher && entry.teacher_name ? entry.teacher_name : null,
    show.room && entry.room_name ? (/^salle\b/i.test(entry.room_name) ? entry.room_name : `Salle ${entry.room_name}`) : null,
  ].filter(Boolean);
  const body = (
    <>
      <span className="text-xs font-semibold tabular-nums text-primary-700">
        {entry.start_time} – {entry.end_time}
      </span>
      <span className="font-semibold text-slate-900">{entry.subject_name}</span>
      {details.length > 0 && <span className="text-xs text-slate-600">{details.join(" · ")}</span>}
    </>
  );
  const className = "flex w-full flex-col gap-0.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-left text-sm";
  if (!onSelect) return <li className={className}>{body}</li>;
  return (
    <li>
      <button
        type="button"
        onClick={() => onSelect(entry)}
        aria-label={`Modifier ${entry.subject_name}, ${DAY_LABELS[entry.day_of_week]} ${entry.start_time}`}
        className={`${className} min-h-11 hover:border-primary-300 hover:bg-primary-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary-600`}
      >
        {body}
      </button>
    </li>
  );
}

/** 2026-12-01 — semaine type : une colonne par jour sur grand écran, une liste par jour sur téléphone.
 * Le samedi n'apparaît que s'il a des cours. `onSelect` : rend chaque cours cliquable (saisie). */
export function WeekView({
  entries,
  show = {},
  onSelect,
  emptyText = "Aucun cours dans l'emploi du temps pour le moment.",
}: {
  entries: TimetableEntry[];
  show?: Show;
  onSelect?: (entry: TimetableEntry) => void;
  emptyText?: string;
}) {
  if (entries.length === 0) return <EmptyState icon="clock" title="Emploi du temps vide" description={emptyText} />;
  const hasSaturday = entries.some((entry) => entry.day_of_week === 6);
  const days = hasSaturday ? [1, 2, 3, 4, 5, 6] : [1, 2, 3, 4, 5];
  const today = todayIso();

  return (
    <div className={`grid grid-cols-1 gap-4 ${hasSaturday ? "lg:grid-cols-6" : "lg:grid-cols-5"}`}>
      {days.map((day) => {
        const dayEntries = entries.filter((entry) => entry.day_of_week === day);
        const isToday = day === today;
        return (
          <section
            key={day}
            aria-labelledby={`day-${day}`}
            className={`flex min-w-0 flex-col gap-2 rounded-xl p-2 ${isToday ? "bg-primary-50 ring-1 ring-primary-200" : "bg-slate-50"}`}
          >
            <h3 id={`day-${day}`} className="flex items-center justify-between px-1 text-sm font-bold text-slate-900">
              {DAY_LABELS[day]}
              {isToday && <span className="text-xs font-semibold text-primary-700">Aujourd&apos;hui</span>}
            </h3>
            {dayEntries.length === 0 ? (
              <p className="px-1 text-xs text-slate-500">Pas de cours</p>
            ) : (
              <ul className="flex flex-col gap-2">
                {dayEntries.map((entry) => (
                  <EntryCard key={entry.id} entry={entry} show={show} onSelect={onSelect} />
                ))}
              </ul>
            )}
          </section>
        );
      })}
    </div>
  );
}
