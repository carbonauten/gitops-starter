import { useTranslation } from "react-i18next";

import type { User } from "../api/client";
import { useRolePreview } from "../hooks/useRolePreview";

const PREVIEW_ROLES: User["role"][] = ["it_master", "editor", "certificate_manager", "designer", "viewer"];

export function RolePreviewSwitcher() {
  const { t } = useTranslation();
  const { isAvailable, previewRole, setPreviewRole } = useRolePreview();

  if (!isAvailable) return null;

  return (
    <div className="role-preview-switcher">
      <label htmlFor="role-preview-select">{t("rolePreview.label")}</label>
      <select
        id="role-preview-select"
        className="admin-select"
        value={previewRole ?? ""}
        onChange={(event) => setPreviewRole((event.target.value || null) as User["role"] | null)}
      >
        <option value="">{t("rolePreview.ownRole")}</option>
        {PREVIEW_ROLES.map((role) => (
          <option key={role} value={role}>
            {t(`users.roles.${role}`)}
          </option>
        ))}
      </select>
    </div>
  );
}

export function RolePreviewBanner() {
  const { t } = useTranslation();
  const { previewRole, setPreviewRole } = useRolePreview();

  if (!previewRole) return null;

  return (
    <div className="role-preview-banner" role="status">
      <span>
        {t("rolePreview.bannerText", { role: t(`users.roles.${previewRole}`) })}
      </span>
      <button type="button" className="ghost-button" onClick={() => setPreviewRole(null)}>
        {t("rolePreview.exit")}
      </button>
    </div>
  );
}
