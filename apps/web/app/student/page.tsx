"use client";

import Link from "next/link";
import { ErrorRetry } from "@/components/ui/ErrorRetry";
import { NO_STUDENT_MARKER, NoStudentRecord } from "@/components/student-shell/NoStudentRecord";
import { Card, PageHeader, StatCard } from "@/components/ui/Surface";
import { useAsyncData } from "@/lib/api/useAsyncData";
import { formatApiAmount } from "@/lib/fees/allocation";
import { formatAverage, studentSpace } from "@/lib/student/client";

async function loadDashboard() {
  const [me, grades, fees] = await Promise.all([studentSpace.me(), studentSpace.grades(), studentSpace.fees()]);
  return { me, grades, fees };
}

// 2026-12-01 — accueil de l'espace élève : sa classe, sa dernière moyenne générale, ce qui reste à
// payer, et l'accès à ses notes et à ses frais.
export default function StudentDashboardPage() {
  const { data, error, retry } = useAsyncData(loadDashboard, []);

  if (error) {
    return error.includes(NO_STUDENT_MARKER) ? <NoStudentRecord message={error} /> : <ErrorRetry message={error} onRetry={retry} />;
  }
  if (!data) {
    return (
      <div className="flex flex-col gap-4" aria-busy="true" aria-label="Chargement">
        <div className="h-16 animate-pulse rounded-xl bg-slate-200" />
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="h-28 animate-pulse rounded-xl bg-slate-200" />
          <div className="h-28 animate-pulse rounded-xl bg-slate-200" />
        </div>
      </div>
    );
  }

  const { me, grades, fees } = data;
  const latest = grades.terms[0] ?? null;
  const hasBalance = !/^0+(\.0+)?$/.test(fees.balance.trim());

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title={`Bonjour, ${me.first_name}`}
        description={[me.class_name ? `Classe ${me.class_name}` : null, me.school_name].filter(Boolean).join(" · ")}
      />
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <StatCard
          icon="chart"
          label={latest ? `Moyenne générale — ${latest.term_name}` : "Moyenne générale"}
          value={latest ? formatAverage(latest.average) : "—"}
          hint={latest ? (latest.rank ? `Rang ${latest.rank}` : undefined) : "Pas encore de moyenne"}
        />
        <StatCard
          icon="wallet"
          tone={hasBalance ? "warning" : "success"}
          label="Reste à payer"
          value={formatApiAmount(fees.balance, "")}
          hint={hasBalance ? undefined : "Tout est réglé"}
        />
      </div>
      <Card>
        <div className="flex flex-wrap gap-3 text-sm font-medium">
          <Link href="/student/grades" className="inline-flex min-h-11 items-center rounded-lg px-1 text-primary-700 hover:underline">
            Voir mes notes et moyennes
          </Link>
          <Link href="/student/fees" className="inline-flex min-h-11 items-center rounded-lg px-1 text-primary-700 hover:underline">
            Voir mes frais scolaires
          </Link>
        </div>
      </Card>
    </div>
  );
}
