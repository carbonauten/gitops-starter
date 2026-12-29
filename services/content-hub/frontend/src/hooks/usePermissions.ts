import {
  canApproveCertificates,
  canApproveContent,
  canEditContent,
  canManageDevices,
  canManageEmployees,
  canManageImap,
  canManageM365,
  canManageMailServer,
  canManageShop,
  canManageUsers,
  canManageWordpress,
  canViewAuditLog,
  type User,
} from "../api/client";
import { useAuth } from "./useAuth";
import { useRolePreview } from "./useRolePreview";

const DELEGABLE_FLAGS = [
  "can_manage_shop",
  "can_approve_certificates",
  "can_approve_articles",
  "can_manage_employees",
  "can_manage_m365",
  "can_manage_mail_server",
  "can_manage_imap",
  "can_manage_devices",
  "can_view_audit_log",
] as const satisfies readonly (keyof User)[];

// When an it_master is previewing another role, every flag below is derived
// from the previewed role instead of the real one, so the whole app (nav,
// route guards, buttons) renders exactly as that role would see it. Backend
// requests still run with the real account's actual permissions — this is a
// read-only UI preview, not impersonation — so it can only ever hide
// features, never unlock ones the real account couldn't already reach.
export function usePermissions() {
  const { user } = useAuth();
  const { previewRole } = useRolePreview();

  const effectiveRole = previewRole ?? user?.role;
  const effectiveFlags: Pick<User, (typeof DELEGABLE_FLAGS)[number]> = Object.fromEntries(
    DELEGABLE_FLAGS.map((flag) => [
      flag,
      previewRole ? previewRole === "it_master" : Boolean(user?.[flag]),
    ]),
  ) as Pick<User, (typeof DELEGABLE_FLAGS)[number]>;
  const previewUser = effectiveRole ? { role: effectiveRole, ...effectiveFlags } : null;

  return {
    user,
    canEdit: effectiveRole ? canEditContent(effectiveRole) : false,
    canManageUsers: effectiveRole ? canManageUsers(effectiveRole) : false,
    canManageShop: canManageShop(previewUser),
    canManageWordpress: effectiveRole ? canManageWordpress(effectiveRole) : false,
    canApprove: canApproveContent(previewUser),
    canApproveCertificates: canApproveCertificates(previewUser),
    canManageEmployees: canManageEmployees(previewUser),
    canManageM365: canManageM365(previewUser),
    canManageMailServer: canManageMailServer(previewUser),
    canManageImap: canManageImap(previewUser),
    canManageDevices: canManageDevices(previewUser),
    canViewAuditLog: canViewAuditLog(previewUser),
    isViewer: effectiveRole === "viewer",
    isItMaster: effectiveRole === "it_master",
  };
}
