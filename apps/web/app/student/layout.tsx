import type { Metadata } from "next";
import { StudentShell } from "@/components/student-shell/StudentShell";
import { StudentGate } from "@/app/student/StudentGate";

// 2026-12-01 — espace connecté : jamais indexé par les moteurs de recherche (voir aussi app/robots.ts).
export const metadata: Metadata = { robots: { index: false, follow: false } };

export default function StudentLayout({ children }: { children: React.ReactNode }) {
  return (
    <StudentGate>
      <StudentShell>{children}</StudentShell>
    </StudentGate>
  );
}
