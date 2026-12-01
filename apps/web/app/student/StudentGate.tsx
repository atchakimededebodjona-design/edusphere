"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { hasAnyStudentRole } from "@/lib/auth/roles";
import { useAuth } from "@/lib/auth/useAuth";

// 2026-12-01 — espace élève : même principe que app/parent/ParentGate.tsx. Seul le statut de
// connexion et la présence d'un rôle Élève comptent ici ; l'API (student_portal) reste seule juge
// de la fiche servie.
export function StudentGate({ children }: { children: React.ReactNode }) {
  const { status, roles } = useAuth();
  const router = useRouter();

  const isAnonymous = status === "anonymous";
  const isWrongAudience = status === "authenticated" && !hasAnyStudentRole(roles);

  useEffect(() => {
    if (isAnonymous) router.replace("/login");
    else if (isWrongAudience) router.replace("/");
  }, [isAnonymous, isWrongAudience, router]);

  if (status === "loading" || isAnonymous || isWrongAudience) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-4 bg-slate-50 p-8 text-center">
        <p className="text-sm text-slate-500">Chargement...</p>
      </div>
    );
  }

  return <>{children}</>;
}
