// Who may do what. The database policies enforce the same split.

export type MemberRole = "owner" | "staff" | "technician";

export function canEditClients(role: MemberRole | null): boolean {
  return role === "owner" || role === "staff";
}

export function canDeleteClients(role: MemberRole | null): boolean {
  return role === "owner";
}

export function canMakeAccessCode(role: MemberRole | null): boolean {
  return role === "owner";
}

export function canBill(role: MemberRole | null): boolean {
  return role === "owner";
}

export function canShip(role: MemberRole | null): boolean {
  return role === "owner" || role === "staff";
}

export function canManageTeam(role: MemberRole | null): boolean {
  return role === "owner";
}
