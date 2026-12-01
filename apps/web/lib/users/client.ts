import { apiFetch } from "@/lib/api/client";

export type RoleCode =
  | "SCHOOL_ADMIN"
  | "DIRECTOR"
  | "ACCOUNTANT"
  | "CAISSIER"
  | "TEACHER"
  | "STAFF"
  | "PARENT"
  | "STUDENT";

export const ASSIGNABLE_ROLES: { value: RoleCode; label: string }[] = [
  { value: "SCHOOL_ADMIN", label: "Administrateur d'école" },
  { value: "DIRECTOR", label: "Directeur" },
  { value: "ACCOUNTANT", label: "Comptable" },
  // 2026-12-01 — rôle de la caisse scolaire (migration 0025) : l'API l'acceptait déjà, l'écran
  // « Utilisateurs » ne le proposait pas, si bien qu'aucune école ne pouvait créer de caissier.
  { value: "CAISSIER", label: "Caissier" },
  { value: "TEACHER", label: "Enseignant" },
  { value: "STAFF", label: "Personnel" },
  { value: "PARENT", label: "Parent" },
  { value: "STUDENT", label: "Élève" },
];

export type User = {
  id: string;
  email: string;
  full_name: string;
  phone: string | null;
  is_active: boolean;
  /** Lecture seule : décidé côté serveur, jamais envoyé dans les payloads de création/modification. */
  is_platform_admin: boolean;
  created_at: string;
  /** 2026-11-19 — photo d'identité présente (GET /api/v1/users/{id}/photo?school_id=…). */
  has_photo?: boolean;
};

export type RoleAssignment = {
  role_code: string;
  organization_id: string | null;
  school_id: string | null;
};

export type UserWithRoles = {
  user: User;
  roles: RoleAssignment[];
};

/**
 * 2026-11-24 — les comptes des parents et des élèves sont créés par l'administrateur de l'école
 * uniquement. L'API applique la règle (apps/api/app/modules/users/service.py::
 * _ensure_school_admin_for_family_role) ; l'interface s'en sert pour ne pas proposer un choix refusé.
 */
export const SCHOOL_ADMIN_ONLY_ROLES: ReadonlySet<RoleCode> = new Set<RoleCode>(["PARENT", "STUDENT"]);

/** Le compte est-il administrateur (SCHOOL_ADMIN) de cette école, ou de toute son organisation ? */
export function isSchoolAdminOf(
  roles: RoleAssignment[],
  organizationId: string | null,
  schoolId: string | null,
): boolean {
  if (!organizationId || !schoolId) return false;
  return roles.some(
    (r) =>
      r.role_code === "SCHOOL_ADMIN" &&
      r.organization_id === organizationId &&
      (r.school_id === null || r.school_id === schoolId),
  );
}

export type UserCreateRequest = {
  email: string;
  full_name: string;
  phone?: string | null;
  school_id: string;
  role_code: RoleCode;
};

export type UserCreateResponse = {
  user: User;
  roles: RoleAssignment[];
  dev_reset_token: string | null;
};

export type UserUpdateRequest = {
  school_id: string;
  role_code?: RoleCode;
  is_active?: boolean;
};

export const users = {
  list: (schoolId: string) => {
    return apiFetch(`/api/v1/users?school_id=${schoolId}`).then((r) => r.json() as Promise<UserWithRoles[]>);
  },
  create: (payload: UserCreateRequest) => {
    return apiFetch("/api/v1/users", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }).then((r) => r.json() as Promise<UserCreateResponse>);
  },
  update: (userId: string, payload: UserUpdateRequest) => {
    return apiFetch(`/api/v1/users/${userId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }).then((r) => r.json() as Promise<UserWithRoles>);
  },
};
