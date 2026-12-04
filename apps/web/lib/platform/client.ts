import { apiFetch } from "@/lib/api/client";

export type PlatformDashboard = {
  organization_count: number;
  school_count: number;
  user_count: number;
  student_count: number;
  // PR #17
  partner_count: number;
  enrollment_count: number;
};

export async function getPlatformDashboard(): Promise<PlatformDashboard> {
  const response = await apiFetch("/api/v1/platform/dashboard");
  return response.json();
}

// Création d'organisation — réservée aux platform admins (contrôle côté backend :
// apps/api/app/modules/platform/router.py::create_platform_organization). Le School Admin créé
// n'est jamais connecté dans la session du platform admin.
export type PlatformOrganizationInput = {
  name: string;
  slug: string;
  country_code: string;
  timezone: string;
  currency: string;
};

export type PlatformSchoolInput = {
  name: string;
  slug: string;
  address: string | null;
  phone: string | null;
  email: string | null;
  timezone: string;
  currency: string;
};

export type PlatformAdminInput = {
  full_name: string;
  email: string;
  phone: string | null;
  password: string;
};

export type PlatformOrganizationCreate = {
  organization: PlatformOrganizationInput;
  school: PlatformSchoolInput;
  admin: PlatformAdminInput;
};

export type PlatformOrganizationCreated = {
  organization: { id: string; name: string; slug: string; country_code: string; timezone: string; currency: string };
  school: { id: string; organization_id: string; name: string; slug: string };
  admin: { id: string; email: string; full_name: string; is_platform_admin: boolean };
  admin_role_code: string;
};

export async function createPlatformOrganization(
  payload: PlatformOrganizationCreate,
): Promise<PlatformOrganizationCreated> {
  const response = await apiFetch("/api/v1/platform/organizations", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return response.json();
}

// --- PR #17 — lectures plateforme (métadonnées uniquement) et partenaires --------------------
// Chaque endpoint exige une permission `platform.*` vérifiée côté API (apps/api/app/modules/
// platform/router.py) — ce client ne fait que les appeler.

export type Page<T> = {
  items: T[];
  page: number;
  page_size: number;
  total: number;
  total_pages: number;
};

export type PlatformOrganization = {
  id: string;
  name: string;
  slug: string;
  country_code: string;
  created_at: string;
};

export type AcquisitionSource = "PLATFORM_OWNER" | "PARTNER";

export type PlatformSchool = {
  id: string;
  name: string;
  organization_id: string;
  slug: string;
  created_at: string;
  /** Désactivation par la plateforme (migration 0038) : null = école en service. */
  deactivated_at: string | null;
  acquisition_source: AcquisitionSource | null;
  // Agrégats uniquement (COUNT côté API) — jamais de donnée individuelle d'élève.
  student_count: number;
  active_student_count: number;
};

export type PlatformAccount = {
  id: string;
  email: string;
  full_name: string;
  is_active: boolean;
  created_at: string;
  role_codes: string[];
  /** Compte supprimé par la plateforme (données personnelles effacées) — migration 0035. */
  deleted_at: string | null;
  /** false : invitation envoyée, mot de passe pas encore choisi (« En attente ») — migration 0041. */
  has_chosen_password: boolean;
};

export type PlatformPartner = {
  id: string;
  user_id: string;
  display_name: string;
  phone: string | null;
  email: string | null;
  status: string;
  created_at: string;
  enrollment_count: number;
  // Commissions (migration 0031) : % du HT des abonnements payés par ses écoles.
  commission_rate: string;
  /** Suspension (migration 0037) : date du dernier changement de statut, null s'il n'a jamais changé. */
  status_updated_at: string | null;
  /** false : lien d'activation envoyé, mot de passe pas encore choisi (« En attente ») — migration 0041. */
  has_chosen_password: boolean;
};

export type PlatformPartnerCreate = {
  display_name: string;
  full_name: string;
  email: string;
  phone: string | null;
};

export type PlatformPartnerCreated = {
  partner: PlatformPartner;
  dev_reset_token: string | null;
};

function pageQuery(page: number, pageSize: number): string {
  return `?page=${encodeURIComponent(String(page))}&page_size=${encodeURIComponent(String(pageSize))}`;
}

export async function listPlatformOrganizations(
  page = 1,
  pageSize = 20,
  q?: string,
): Promise<Page<PlatformOrganization>> {
  // PR #19 — `q` optionnel : recherche nom/slug (sélection d'une organisation existante).
  const search = q && q.trim() ? `&q=${encodeURIComponent(q.trim())}` : "";
  const response = await apiFetch(`/api/v1/platform/organizations${pageQuery(page, pageSize)}${search}`);
  return response.json();
}

export async function listPlatformSchools(page = 1, pageSize = 20): Promise<Page<PlatformSchool>> {
  const response = await apiFetch(`/api/v1/platform/schools${pageQuery(page, pageSize)}`);
  return response.json();
}

/** 2026-12-01 — désactive ou réactive une école : ses comptes n'y ont plus accès, ses données restent. */
export async function setPlatformSchoolDeactivated(schoolId: string, deactivated: boolean): Promise<PlatformSchool> {
  const verb = deactivated ? "deactivate" : "reactivate";
  const response = await apiFetch(`/api/v1/platform/schools/${encodeURIComponent(schoolId)}/${verb}`, { method: "POST" });
  return (await response.json()) as PlatformSchool;
}

export async function listPlatformAccounts(page = 1, pageSize = 20, query = ""): Promise<Page<PlatformAccount>> {
  const search = query.trim() ? `&q=${encodeURIComponent(query.trim())}` : "";
  const response = await apiFetch(`/api/v1/platform/accounts${pageQuery(page, pageSize)}${search}`);
  return response.json();
}

// Retrait des comptes (2026-11-18) : `platform.accounts.manage`. Jamais son propre compte ni un compte
// plateforme ; un compte partenaire se désactive mais ne se supprime pas (contrôles réels côté API).
async function accountAction(id: string, action: string, body?: unknown): Promise<PlatformAccount> {
  const response = await apiFetch(`/api/v1/platform/accounts/${encodeURIComponent(id)}/${action}`, {
    method: "POST",
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  return response.json();
}

export function deactivatePlatformAccount(id: string): Promise<PlatformAccount> {
  return accountAction(id, "deactivate");
}

export function reactivatePlatformAccount(id: string): Promise<PlatformAccount> {
  return accountAction(id, "reactivate");
}

/** Définitif : nom, email, téléphone et mot de passe effacés ; l'historique reste (« Compte supprimé »). */
export function deletePlatformAccount(id: string, confirmEmail: string): Promise<PlatformAccount> {
  return accountAction(id, "delete", { confirm_email: confirmEmail });
}

export async function listPlatformPartners(page = 1, pageSize = 20): Promise<Page<PlatformPartner>> {
  const response = await apiFetch(`/api/v1/platform/partners${pageQuery(page, pageSize)}`);
  return response.json();
}

/** 2026-12-01 — suspension d'un partenaire : son espace est fermé et aucune commission n'est créée
 * pendant la suspension ; ses écoles ne sont pas touchées. Répéter l'action est sans effet. */
export async function setPlatformPartnerSuspended(partnerId: string, suspended: boolean): Promise<PlatformPartner> {
  const verb = suspended ? "suspend" : "reactivate";
  const response = await apiFetch(`/api/v1/platform/partners/${encodeURIComponent(partnerId)}/${verb}`, { method: "POST" });
  return (await response.json()) as PlatformPartner;
}

/** Nouveau lien d'activation (30 minutes) pour un partenaire qui n'a pas encore choisi son mot de passe. */
export async function resendPlatformPartnerActivation(partnerId: string): Promise<void> {
  await apiFetch(`/api/v1/platform/partners/${encodeURIComponent(partnerId)}/resend-activation`, { method: "POST" });
}

export async function createPlatformPartner(payload: PlatformPartnerCreate): Promise<PlatformPartnerCreated> {
  const response = await apiFetch("/api/v1/platform/partners", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return response.json();
}

// --- PR #19 — plusieurs établissements par organisation -----------------------------------------
// Ajout d'un établissement à une organisation EXISTANTE : l'organisation est désignée par l'URL,
// jamais recréée (l'API rejette tout champ `organization`/`organization_id`/`partner_id` du corps).
// PR #20 — administrateur de l'établissement ajouté. `email` seul suffit pour réutiliser un compte
// administrateur EXISTANT de la même organisation (SCHOOL_ADMIN ou DIRECTOR) : nom et mot de passe
// sont alors ignorés par l'API (le compte n'est jamais modifié). Nouveau compte : nom + mot de passe.
export type SchoolAdminInput = {
  email: string;
  full_name?: string | null;
  phone?: string | null;
  password?: string | null;
};

export type SchoolAddPayload = {
  school: PlatformSchoolInput;
  admin: SchoolAdminInput;
};

// "NEW_ACCOUNT" : compte créé ; "SCHOOL_ROLE_ADDED" : compte existant réutilisé, rôle ajouté pour
// cette école ; "ORGANIZATION_WIDE_ROLE" : compte existant qui administre déjà toute l'organisation.
export type AdminAccess = "NEW_ACCOUNT" | "SCHOOL_ROLE_ADDED" | "ORGANIZATION_WIDE_ROLE";

export type SchoolAdded = {
  organization: { id: string; name: string; slug: string };
  school: { id: string; organization_id: string; name: string; slug: string };
  admin: { id: string; email: string; full_name: string };
  admin_role_code: string;
  acquisition_source: AcquisitionSource;
  commission_eligible: boolean;
  admin_account_reused: boolean;
  admin_access: AdminAccess;
};

export type PlatformOrganizationSchools = {
  organization: PlatformOrganization;
  schools: PlatformSchool[];
};

export async function getPlatformOrganizationSchools(organizationId: string): Promise<PlatformOrganizationSchools> {
  const response = await apiFetch(`/api/v1/platform/organizations/${encodeURIComponent(organizationId)}/schools`);
  return response.json();
}

export async function addPlatformSchool(organizationId: string, payload: SchoolAddPayload): Promise<SchoolAdded> {
  const response = await apiFetch(`/api/v1/platform/organizations/${encodeURIComponent(organizationId)}/schools`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return response.json();
}
