import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { fetchFleetDevices, FleetApiRequestError, type FleetDevice } from "../api/client";
import { EmptyState } from "../components/EmptyState";
import { LoadingState } from "../components/LoadingState";

function statusBadgeClass(status: string): string {
  if (status === "online") return "workflow-badge workflow-badge-published";
  if (status === "offline" || status === "missing" || status === "mia") return "workflow-badge workflow-badge-rejected";
  return "workflow-badge workflow-badge-draft";
}

function complianceBadgeClass(failingPoliciesCount: number): string {
  return failingPoliciesCount > 0 ? "workflow-badge workflow-badge-rejected" : "workflow-badge workflow-badge-published";
}

function formatCheckIn(value: string | null, language: string): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat(language, { dateStyle: "medium", timeStyle: "short" }).format(date);
}

export function DeviceManagementPage() {
  const { t, i18n } = useTranslation();
  const [devices, setDevices] = useState<FleetDevice[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notConfigured, setNotConfigured] = useState(false);

  useEffect(() => {
    void (async () => {
      try {
        setDevices(await fetchFleetDevices());
      } catch (err) {
        if (err instanceof FleetApiRequestError && err.code === "fleet_not_configured") {
          setNotConfigured(true);
        } else {
          setError(err instanceof Error ? err.message : t("common.error"));
        }
      } finally {
        setLoading(false);
      }
    })();
  }, [t]);

  return (
    <section className="page">
      <header className="page-header row-header">
        <div>
          <h1>{t("deviceManagement.title")}</h1>
          <p className="muted">{t("deviceManagement.subtitle")}</p>
        </div>
        <div className="header-actions">
          <a href="https://devices.elphen.ag" className="ghost-button link-button" target="_blank" rel="noreferrer">
            {t("deviceManagement.openFleet")}
          </a>
        </div>
      </header>

      {notConfigured ? <p className="warning-text">{t("deviceManagement.notConfigured")}</p> : null}
      {error ? <p className="error-text">{error}</p> : null}

      {loading ? <LoadingState /> : null}
      {!loading && !notConfigured && !error && devices.length === 0 ? (
        <EmptyState message={t("deviceManagement.empty")} icon="▣" />
      ) : null}

      {!loading && devices.length > 0 ? (
        <>
          <div className="table-wrap audit-table-desktop">
            <table className="data-table">
              <thead>
                <tr>
                  <th>{t("deviceManagement.columns.name")}</th>
                  <th>{t("deviceManagement.columns.owner")}</th>
                  <th>{t("deviceManagement.columns.platform")}</th>
                  <th>{t("deviceManagement.columns.osVersion")}</th>
                  <th>{t("deviceManagement.columns.enrollment")}</th>
                  <th>{t("deviceManagement.columns.lastCheckIn")}</th>
                  <th>{t("deviceManagement.columns.compliance")}</th>
                </tr>
              </thead>
              <tbody>
                {devices.map((device) => (
                  <tr key={device.id}>
                    <td>
                      {device.name}
                      <br />
                      <span className={statusBadgeClass(device.status)}>
                        {t(`deviceManagement.status.${device.status}`, { defaultValue: device.status })}
                      </span>
                    </td>
                    <td>{device.owner || "—"}</td>
                    <td>{device.platform_label}</td>
                    <td>{device.os_version || "—"}</td>
                    <td>{device.enrollment_status}</td>
                    <td>{formatCheckIn(device.seen_time, i18n.language)}</td>
                    <td>
                      <span className={complianceBadgeClass(device.failing_policies_count)}>
                        {device.failing_policies_count > 0
                          ? t("deviceManagement.compliance.issues", { count: device.failing_policies_count })
                          : t("deviceManagement.compliance.ok")}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="audit-card-list">
            {devices.map((device) => (
              <article key={device.id} className="audit-card">
                <div className="list-card-title-row">
                  <strong>{device.name}</strong>
                  <span className={statusBadgeClass(device.status)}>
                    {t(`deviceManagement.status.${device.status}`, { defaultValue: device.status })}
                  </span>
                </div>
                <p className="muted">
                  {device.platform_label} · {device.os_version || "—"}
                </p>
                <p className="muted">
                  {t("deviceManagement.columns.owner")}: {device.owner || "—"}
                </p>
                <p className="muted">
                  {t("deviceManagement.columns.enrollment")}: {device.enrollment_status}
                </p>
                <p className="muted">
                  {t("deviceManagement.columns.lastCheckIn")}: {formatCheckIn(device.seen_time, i18n.language)}
                </p>
                <span className={complianceBadgeClass(device.failing_policies_count)}>
                  {device.failing_policies_count > 0
                    ? t("deviceManagement.compliance.issues", { count: device.failing_policies_count })
                    : t("deviceManagement.compliance.ok")}
                </span>
              </article>
            ))}
          </div>
        </>
      ) : null}
    </section>
  );
}
