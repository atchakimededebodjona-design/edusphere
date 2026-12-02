"use client";

import { useRef, useState } from "react";
import { Button } from "@/components/ui/Button";
import { SelectField } from "@/components/ui/Field";
import { Icon } from "@/components/ui/Icon";
import { ApiError } from "@/lib/api/client";
import { students, type StudentImportOptions, type StudentImportReport } from "@/lib/students/client";

const plural = (count: number) => (count > 1 ? "s" : "");

/** 2026-12-02 — chaque école a ses numéros matricules : le fichier est lu dès qu'il est choisi (aperçu,
 * rien n'est enregistré), pour montrer quelle colonne est prise comme matricule et les premiers numéros. */
export function StudentImportForm({ schoolId, onImported }: { schoolId: string; onImported: () => void }) {
  const [open, setOpen] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [options, setOptions] = useState<StudentImportOptions>({});
  const [checking, setChecking] = useState(false);
  const [importing, setImporting] = useState(false);
  const [preview, setPreview] = useState<StudentImportReport | null>(null);
  const [report, setReport] = useState<StudentImportReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  // Seul le dernier aperçu demandé s'affiche (fichier ou colonne changés pendant une lecture).
  const lastCheck = useRef(0);

  async function check(nextFile: File, nextOptions: StudentImportOptions) {
    const current = ++lastCheck.current;
    setOptions(nextOptions);
    setChecking(true);
    setError(null);
    try {
      const result = await students.import(schoolId, nextFile, { ...nextOptions, dryRun: true });
      if (current === lastCheck.current) setPreview(result);
    } catch (err) {
      if (current !== lastCheck.current) return;
      setPreview(null);
      setError(err instanceof ApiError ? err.message : "Une erreur est survenue.");
    } finally {
      if (current === lastCheck.current) setChecking(false);
    }
  }

  function selectFile(nextFile: File | null) {
    lastCheck.current++;
    setChecking(false);
    setFile(nextFile);
    setPreview(null);
    setReport(null);
    setError(null);
    if (nextFile) void check(nextFile, {});
  }

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (!file) return;
    if (!preview) {
      await check(file, options); // aperçu en échec (réseau) : on relit avant d'importer
      return;
    }
    setImporting(true);
    setError(null);
    try {
      const result = await students.import(schoolId, file, options);
      setReport(result);
      setPreview(null);
      setFile(null);
      if (input.current) input.current.value = "";
      if (result.created > 0 || result.matricules_replaced > 0) onImported();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Une erreur est survenue.");
    } finally {
      setImporting(false);
    }
  }

  const nothingToDo = preview !== null && preview.created === 0 && preview.matricules_replaced === 0;
  const submitLabel = importing ? "Import..." : checking ? "Lecture..." : file && !preview ? "Relire le fichier" : "Importer";

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 sm:p-5">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        aria-expanded={open}
        className="flex min-h-11 w-full items-center gap-2 rounded-lg text-left text-base font-bold text-slate-900 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary-600 sm:min-h-10"
      >
        <Icon name={open ? "chevronDown" : "chevronRight"} className="h-5 w-5 shrink-0 text-slate-600" />
        Importer des élèves (CSV/Excel)
      </button>

      {open && (
        <div className="mt-3 flex flex-col gap-3">
          <p className="text-sm text-slate-600">
            Utilisez la liste de votre école, avec ces colonnes : <strong>Matricule</strong>, <strong>Nom</strong>,{" "}
            <strong>Prénoms</strong>, <strong>Date de naissance</strong> (JJ/MM/AAAA) et <strong>Sexe</strong> (M ou F). Le
            lieu de naissance et l&apos;adresse sont facultatifs. Les matricules sont repris tels quels, quel que soit leur
            format. Dans un classeur Excel, seule la feuille ouverte au dernier enregistrement est lue.
          </p>
          <form onSubmit={handleSubmit} className="flex flex-wrap items-end gap-3">
            <input
              ref={input}
              type="file"
              aria-label="Fichier des élèves"
              accept=".csv,.xlsx"
              // Vidé à l'ouverture : rechoisir le même fichier, corrigé dans Excel, doit le relire.
              onClick={(e) => {
                e.currentTarget.value = "";
                selectFile(null);
              }}
              onChange={(e) => selectFile(e.target.files?.[0] ?? null)}
              required
              disabled={importing}
              className="min-w-0 max-w-full text-sm text-slate-700 file:mr-3 file:min-h-10 file:cursor-pointer file:rounded-lg file:border-0 file:bg-primary-50 file:px-3 file:font-medium file:text-primary-800 hover:file:bg-primary-100"
            />
            <Button type="submit" disabled={importing || checking || !file || nothingToDo}>
              {submitLabel}
            </Button>
          </form>

          {error && (
            <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">
              {error}
            </p>
          )}

          {preview && file && (
            <ImportPreview
              preview={preview}
              options={options}
              disabled={checking || importing}
              onChange={(next) => void check(file, next)}
            />
          )}

          {report && <ImportResult report={report} />}
        </div>
      )}
    </div>
  );
}

function ImportPreview({
  preview,
  options,
  disabled,
  onChange,
}: {
  preview: StudentImportReport;
  options: StudentImportOptions;
  disabled: boolean;
  onChange: (options: StudentImportOptions) => void;
}) {
  const differences = preview.matricule_differences;
  const summary = [
    `${preview.created} élève${plural(preview.created)} à ajouter`,
    preview.matricules_replaced > 0 &&
      `${preview.matricules_replaced} matricule${plural(preview.matricules_replaced)} à remplacer`,
    preview.duplicates_skipped > 0 && `${preview.duplicates_skipped} déjà présent${plural(preview.duplicates_skipped)}`,
    preview.errors.length > 0 && `${preview.errors.length} à corriger`,
  ].filter(Boolean);
  return (
    <section
      aria-label="Aperçu du fichier"
      className="flex flex-col gap-3 rounded-lg border border-primary-200 bg-primary-50 p-3 text-sm text-slate-800"
    >
      <p role="status" className="font-semibold text-slate-900">
        {summary.join(", ")}. Rien n&apos;est encore enregistré.
      </p>

      {preview.available_columns.length > 0 && (
        <div className="max-w-sm">
          <SelectField
            label="Colonne du matricule"
            value={preview.matricule_column ?? ""}
            disabled={disabled}
            onChange={(e) => onChange({ ...options, matriculeColumn: Number(e.target.value) })}
          >
            {preview.matricule_column === null && (
              <option value="" disabled>
                Choisir la colonne
              </option>
            )}
            {preview.available_columns.map((column) => (
              <option key={column.index} value={column.index}>
                {column.label}
              </option>
            ))}
          </SelectField>
        </div>
      )}

      {preview.sample.length > 0 && (
        <div>
          <p className="text-xs text-slate-600">Premiers matricules lus :</p>
          <ul className="mt-1 flex flex-col gap-0.5">
            {preview.sample.map((student) => (
              <li key={student.row} className="break-words">
                <strong className="tabular-nums">{student.matricule}</strong> — {student.full_name}
              </li>
            ))}
          </ul>
        </div>
      )}

      {differences.length > 0 && (
        <div className="flex flex-col gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-amber-900">
          <p>
            {differences.length} élève{plural(differences.length)} déjà enregistré{plural(differences.length)} avec un autre
            matricule que celui du fichier :
          </p>
          <IssueList
            label="Matricules différents"
            items={differences.map(
              (d) => `Ligne ${d.row} : ${d.full_name}, ${d.current_matricule} dans EduLinkage, ${d.file_matricule} dans le fichier`,
            )}
          />
          <label className="flex min-h-11 items-center gap-2 font-medium sm:min-h-0">
            <input
              type="checkbox"
              className="h-5 w-5 shrink-0 rounded border-slate-400 accent-primary-600"
              checked={options.replaceMatricules ?? false}
              disabled={disabled}
              onChange={(e) => onChange({ ...options, replaceMatricules: e.target.checked })}
            />
            Remplacer leur matricule par celui du fichier
          </label>
        </div>
      )}

      <ImportErrors errors={preview.errors} />
    </section>
  );
}

function ImportResult({ report }: { report: StudentImportReport }) {
  return (
    <div className="flex flex-col gap-3 rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm">
      <p role="status">
        {report.total_rows} ligne(s) — <strong>{report.created} créé(s)</strong>,{" "}
        {report.matricules_replaced > 0 && `${report.matricules_replaced} matricule(s) remplacé(s), `}
        {report.duplicates_skipped} doublon(s) ignoré(s), {report.errors.length} erreur(s).
      </p>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <div className="rounded-lg border border-slate-200 bg-white p-2 text-center">
          <p className="text-lg font-bold text-slate-900">{report.total_rows}</p>
          <p className="text-xs text-slate-600">Total</p>
        </div>
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-2 text-center">
          <p className="text-lg font-bold text-emerald-700">{report.created}</p>
          <p className="text-xs text-emerald-700">Créés</p>
        </div>
        <div className="rounded-lg border border-amber-200 bg-amber-50 p-2 text-center">
          <p className="text-lg font-bold text-amber-800">{report.duplicates_skipped}</p>
          <p className="text-xs text-amber-800">Doublons</p>
        </div>
        <div className="rounded-lg border border-red-200 bg-red-50 p-2 text-center">
          <p className="text-lg font-bold text-red-700">{report.errors.length}</p>
          <p className="text-xs text-red-700">Erreurs</p>
        </div>
      </div>
      {report.created > 0 && (
        <p className="text-xs text-slate-600">
          Les élèves importés ne sont pas automatiquement inscrits dans une classe : utilisez « Inscriptions » sur la fiche de
          chaque élève, ou le module Académique.
        </p>
      )}
      <ImportErrors errors={report.errors} />
    </div>
  );
}

function ImportErrors({ errors }: { errors: StudentImportReport["errors"] }) {
  if (errors.length === 0) return null;
  return (
    <div className="text-red-800">
      <IssueList label="Lignes à corriger" items={errors.map((e) => (e.row === 0 ? e.reason : `Ligne ${e.row} : ${e.reason}`))} />
    </div>
  );
}

/** Liste longue : défile sur place (au clavier aussi), pour garder le résumé et le bouton à portée. */
function IssueList({ label, items }: { label: string; items: string[] }) {
  return (
    <ul
      aria-label={label}
      tabIndex={items.length > 8 ? 0 : undefined}
      className="flex max-h-48 flex-col gap-1 overflow-y-auto text-xs"
    >
      {items.map((text, index) => (
        <li key={index} className="break-words">
          {text}
        </li>
      ))}
    </ul>
  );
}
