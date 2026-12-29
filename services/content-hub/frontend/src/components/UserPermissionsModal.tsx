import { useTranslation } from "react-i18next";

import type { PermissionFlagSlug, User } from "../api/client";

const FLAGS: { slug: PermissionFlagSlug; field: keyof User; labelKey: string }[] = [
  { slug: "shop-access", field: "can_manage_shop", labelKey: "users.permissions.shopAccess" },
  { slug: "cert-approval", field: "can_approve_certificates", labelKey: "users.permissions.certApproval" },
  { slug: "article-approval", field: "can_approve_articles", labelKey: "users.permissions.articleApproval" },
  { slug: "employee-management", field: "can_manage_employees", labelKey: "users.permissions.employeeManagement" },
  { slug: "m365-management", field: "can_manage_m365", labelKey: "users.permissions.m365Management" },
  {
    slug: "mail-server-management",
    field: "can_manage_mail_server",
    labelKey: "users.permissions.mailServerManagement",
  },
  { slug: "imap-management", field: "can_manage_imap", labelKey: "users.permissions.imapManagement" },
  { slug: "device-management", field: "can_manage_devices", labelKey: "users.permissions.deviceManagement" },
  { slug: "audit-log-access", field: "can_view_audit_log", labelKey: "users.permissions.auditLogAccess" },
];

/**
 * Per-user panel for the 9 delegable admin-permission flags. Follows the
 * office-panel modal pattern used by MeetingRecurrenceScopeModal.tsx rather
 * than cramming 9 more columns into UsersAdminPage's employee table.
 */
export function UserPermissionsModal({
  user,
  actor,
  busy,
  onToggle,
  onClose,
}: {
  user: User;
  actor: User | null;
  busy: boolean;
  onToggle: (flag: PermissionFlagSlug, enabled: boolean) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const locked = user.role === "it_master";
  const actorIsItMaster = actor?.role === "it_master";
  const editingSelf = Boolean(actor && actor.db_id === user.db_id && !actorIsItMaster);

  return (
    <div className="office-panel-backdrop" role="presentation" onClick={onClose}>
      <div
        className="office-panel user-permissions-panel"
        role="dialog"
        aria-modal="true"
        style={{ maxWidth: 480 }}
        onClick={(event) => event.stopPropagation()}
      >
        <div className="office-panel-header">
          <div>
            <h2>{t("users.permissions.title", { name: user.name })}</h2>
            {locked ? <p className="muted">{t("users.permissions.itMasterHint")}</p> : null}
            {editingSelf ? <p className="muted">{t("users.permissions.selfHint")}</p> : null}
          </div>
          <div className="office-panel-actions">
            <button type="button" className="ghost-button" onClick={onClose}>
              {t("common.close")}
            </button>
          </div>
        </div>

        <div className="user-permissions-list">
          {FLAGS.map(({ slug, field, labelKey }) => {
            const enabled = locked || Boolean(user[field]);
            const actorHasFlag = actorIsItMaster || Boolean(actor?.[field]);
            const cannotGrant = !enabled && !actorHasFlag;
            return (
              <label key={slug} className="access-toggle">
                <input
                  type="checkbox"
                  checked={enabled}
                  disabled={locked || busy || editingSelf || cannotGrant}
                  onChange={(event) => onToggle(slug, event.target.checked)}
                />
                <span>{t(labelKey)}</span>
              </label>
            );
          })}
        </div>
      </div>
    </div>
  );
}
