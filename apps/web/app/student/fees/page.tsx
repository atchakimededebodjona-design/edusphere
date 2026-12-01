"use client";

import { NO_STUDENT_MARKER, NoStudentRecord } from "@/components/student-shell/NoStudentRecord";
import { ErrorRetry } from "@/components/ui/ErrorRetry";
import { Badge, Card, PageHeader, SectionTitle, StatCard, type Tone } from "@/components/ui/Surface";
import { useAsyncData } from "@/lib/api/useAsyncData";
import { formatApiAmount } from "@/lib/fees/allocation";
import type { StudentFeeStatus } from "@/lib/fees/client";
import { STUDENT_FEE_STATUS_LABELS } from "@/lib/fees/labels";
import { formatDateFR } from "@/lib/format/date";
import { studentSpace } from "@/lib/student/client";

const FEE_TONES: Record<StudentFeeStatus, Tone> = {
  PAID: "success",
  PARTIALLY_PAID: "warning",
  PENDING: "info",
  CANCELLED: "neutral",
};

const amount = (value: string) => formatApiAmount(value, "");

// 2026-12-01 — frais scolaires de l'élève (GET /student/fees), en lecture seule : mêmes montants
// que ceux que voit le parent, sans l'historique des paiements ni les reçus.
export default function StudentFeesPage() {
  const { data: summary, error, retry } = useAsyncData(studentSpace.fees, []);

  if (error) {
    return error.includes(NO_STUDENT_MARKER) ? <NoStudentRecord message={error} /> : <ErrorRetry message={error} onRetry={retry} />;
  }

  const hasBalance = summary ? !/^0+(\.0+)?$/.test(summary.balance.trim()) : false;

  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="Mes frais scolaires" description="Ce qui est dû, ce qui est payé et ce qui reste." />
      {!summary && <div className="h-40 animate-pulse rounded-xl bg-slate-200" aria-busy="true" aria-label="Chargement" />}
      {summary && (
        <>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <StatCard icon="wallet" label="Total dû" value={amount(summary.total_due)} />
            <StatCard icon="checkSquare" tone="success" label="Total payé" value={amount(summary.total_paid)} />
            <StatCard
              icon="chart"
              tone={hasBalance ? "warning" : "success"}
              label="Reste à payer"
              value={amount(summary.balance)}
              hint={hasBalance ? undefined : "Tout est réglé"}
            />
          </div>
          <section aria-labelledby="student-fees-title" className="flex flex-col gap-3">
            <SectionTitle id="student-fees-title" title="Détail des frais" />
            {summary.fees.length === 0 ? (
              <p className="text-sm text-slate-600">Aucun frais pour le moment.</p>
            ) : (
              <Card padded={false}>
                <ul className="divide-y divide-slate-100">
                  {summary.fees.map((fee) => (
                    <li key={fee.id} className="flex flex-col gap-2 px-4 py-3 text-sm">
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div className="min-w-0">
                          <p className="font-semibold text-slate-900">{fee.fee_schedule_name}</p>
                          <p className="text-xs text-slate-600">Échéance : {fee.due_date ? formatDateFR(fee.due_date) : "non définie"}</p>
                        </div>
                        <Badge tone={FEE_TONES[fee.status]}>{STUDENT_FEE_STATUS_LABELS[fee.status]}</Badge>
                      </div>
                      <dl className="grid grid-cols-3 gap-2 text-xs">
                        <div>
                          <dt className="text-slate-600">Dû</dt>
                          <dd className="font-medium tabular-nums text-slate-900">{amount(fee.amount_due)}</dd>
                        </div>
                        <div>
                          <dt className="text-slate-600">Payé</dt>
                          <dd className="font-medium tabular-nums text-slate-900">{amount(fee.amount_paid)}</dd>
                        </div>
                        <div>
                          <dt className="text-slate-600">Reste</dt>
                          <dd className="font-semibold tabular-nums text-slate-900">{amount(fee.balance)}</dd>
                        </div>
                      </dl>
                    </li>
                  ))}
                </ul>
              </Card>
            )}
          </section>
        </>
      )}
    </div>
  );
}
