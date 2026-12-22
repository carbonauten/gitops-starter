import { useMemo } from "react";

import {
  canApproveCertificates,
  canApproveContent,
  canEditContent,
  canManageShop,
  canManageUsers,
  canManageWordpress,
} from "../api/client";
import { useAuth } from "./useAuth";
import { useRolePreview } from "./useRolePreview";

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
  const effectiveShopAccess = previewRole
    ? previewRole === "it_master"
    : Boolean(user?.can_manage_shop);
  const effectiveCertApproval = previewRole
    ? previewRole === "it_master"
    : Boolean(user?.can_approve_certificates);

  return useMemo(
    () => ({
      user,
      canEdit: effectiveRole ? canEditContent(effectiveRole) : false,
      canManageUsers: effectiveRole ? canManageUsers(effectiveRole) : false,
      canManageShop: effectiveRole
        ? canManageShop({ role: effectiveRole, can_manage_shop: effectiveShopAccess })
        : false,
      canManageWordpress: effectiveRole ? canManageWordpress(effectiveRole) : false,
      canApprove: effectiveRole ? canApproveContent(effectiveRole) : false,
      canApproveCertificates: effectiveRole
        ? canApproveCertificates({ role: effectiveRole, can_approve_certificates: effectiveCertApproval })
        : false,
      isViewer: effectiveRole === "viewer",
      isItMaster: effectiveRole === "it_master",
    }),
    [user, effectiveRole, effectiveShopAccess, effectiveCertApproval],
  );
}
