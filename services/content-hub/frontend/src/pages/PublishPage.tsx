import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useTranslation } from "react-i18next";

import {
  disconnectIntegration,
  fetchArticles,
  fetchEntraConfigStatus,
  fetchIntegrationStatus,
  saveEntraConfig,
  fetchMicrosoftChannels,
  fetchMicrosoftTeams,
  fetchNotionDatabases,
  fetchPublishChannels,
  fetchPublishHistory,
  fetchPublishSettings,
  integrationConnectUrl,
  publishArticle,
  retryPublicationDelivery,
  runCertificateReminders,
  updatePublishSettings,
  type Article,
  type IntegrationPickerItem,
  type IntegrationStatus,
  type Publication,
  type PublishChannel,
  type PublishSettings,
} from "../api/client";
import { DeliveryStatusBadge } from "../components/DeliveryStatusBadge";
import { EmptyState } from "../components/EmptyState";
import { LoadingState } from "../components/LoadingState";
import { usePermissions } from "../hooks/usePermissions";

const CHANNELS: PublishChannel["channel"][] = ["teams", "outlook", "notion"];

export function PublishPage() {
  const { t } = useTranslation();
  const { isItMaster } = usePermissions();
  const [searchParams, setSearchParams] = useSearchParams();
  const [articles, setArticles] = useState<Article[]>([]);
  const [channels, setChannels] = useState<PublishChannel[]>([]);
  const [history, setHistory] = useState<Publication[]>([]);
  const [settings, setSettings] = useState<PublishSettings | null>(null);
  const [integrationStatus, setIntegrationStatus] = useState<IntegrationStatus | null>(null);
  const [teams, setTeams] = useState<IntegrationPickerItem[]>([]);
  const [teamChannels, setTeamChannels] = useState<IntegrationPickerItem[]>([]);
  const [notionDatabases, setNotionDatabases] = useState<IntegrationPickerItem[]>([]);
  const [selectedTeamId, setSelectedTeamId] = useState("");
  const [selectedArticleId, setSelectedArticleId] = useState("");
  const [selectedChannels, setSelectedChannels] = useState<PublishChannel["channel"][]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [entraTenantId, setEntraTenantId] = useState("");
  const [entraClientId, setEntraClientId] = useState("");
  const [entraClientSecret, setEntraClientSecret] = useState("");
  const [entraHasSecret, setEntraHasSecret] = useState(false);

  async function load() {
    setLoading(true);
    setError("");
    try {
      const [nextArticles, nextChannels, nextHistory] = await Promise.all([
        fetchArticles(undefined, "published"),
        fetchPublishChannels(),
        fetchPublishHistory(),
      ]);
      setArticles(nextArticles);
      setChannels(nextChannels);
      setHistory(nextHistory);

      let nextSettings: PublishSettings | null = null;
      let nextIntegrationStatus: IntegrationStatus | null = null;
      if (isItMaster) {
        [nextSettings, nextIntegrationStatus] = await Promise.all([
          fetchPublishSettings(),
          fetchIntegrationStatus(),
        ]);
        setSettings(nextSettings);
        setIntegrationStatus(nextIntegrationStatus);
        if (nextIntegrationStatus && !nextIntegrationStatus.microsoft.oauth_available) {
          try {
            const entra = await fetchEntraConfigStatus();
            setEntraTenantId(entra.tenant_id || "");
            setEntraClientId(entra.client_id || "");
            setEntraHasSecret(Boolean(entra.has_client_secret));
          } catch {
            setEntraHasSecret(false);
          }
        }
      }

      if (!selectedArticleId && nextArticles[0]) {
        setSelectedArticleId(nextArticles[0].id);
      }

      const readyChannels = nextChannels
        .filter((item) => item.configured)
        .map((item) => item.channel);
      setSelectedChannels((current) => {
        const kept = current.filter((item) => readyChannels.includes(item));
        return kept.length > 0 ? kept : readyChannels;
      });

      if (isItMaster && nextIntegrationStatus) {
        if (nextIntegrationStatus.microsoft.connected) {
          const nextTeams = await fetchMicrosoftTeams();
          setTeams(nextTeams);
          const teamId = nextSettings?.teams_team_id || nextTeams[0]?.id || "";
          setSelectedTeamId(teamId);
          if (teamId) {
            setTeamChannels(await fetchMicrosoftChannels(teamId));
          }
        }
        if (nextIntegrationStatus.notion.connected) {
          setNotionDatabases(await fetchNotionDatabases());
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : t("common.error"));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
  }, [isItMaster]);

  useEffect(() => {
    const provider = searchParams.get("integration");
    const status = searchParams.get("status");
    if (!provider || !status) {
      return;
    }
    if (status === "success") {
      const providerLabel =
        provider === "microsoft" ? t("publish.microsoftBlockTitle") : t("publish.notionBlockTitle");
      setNotice(t("publish.integrationConnected", { provider: providerLabel }));
    } else {
      const providerLabel =
        provider === "microsoft" ? t("publish.microsoftBlockTitle") : t("publish.notionBlockTitle");
      setError(t("publish.integrationFailed", { provider: providerLabel }));
    }
    setSearchParams({}, { replace: true });
    void load();
  }, [searchParams, setSearchParams, t]);

  function toggleChannel(channel: PublishChannel["channel"]) {
    setSelectedChannels((current) =>
      current.includes(channel) ? current.filter((item) => item !== channel) : [...current, channel],
    );
  }

  async function handlePublish() {
    if (!selectedArticleId || selectedChannels.length === 0) {
      return;
    }
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const publication = await publishArticle(selectedArticleId, selectedChannels);
      setNotice(t("publish.success", { title: publication.title }));
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("common.error"));
    } finally {
      setBusy(false);
    }
  }

  async function handleRetry(deliveryId: string) {
    setBusy(true);
    setError("");
    try {
      await retryPublicationDelivery(deliveryId);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("common.error"));
    } finally {
      setBusy(false);
    }
  }

  async function handleCertificateReminders() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await runCertificateReminders();
      setNotice(t("publish.remindersSent", { count: result.reminders_sent }));
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("common.error"));
    } finally {
      setBusy(false);
    }
  }

  async function handleTeamChange(teamId: string) {
    setSelectedTeamId(teamId);
    if (!settings) {
      return;
    }
    setSettings({ ...settings, teams_team_id: teamId, teams_channel_id: "" });
    if (teamId) {
      setTeamChannels(await fetchMicrosoftChannels(teamId));
    } else {
      setTeamChannels([]);
    }
  }

  async function persistSettings(next: PublishSettings) {
    setBusy(true);
    setError("");
    try {
      const updated = await updatePublishSettings({
        ...next,
        teams_enabled: Boolean(next.teams_team_id && next.teams_channel_id),
        outlook_enabled: Boolean(integrationStatus?.microsoft.connected || next.outlook_sender_id),
        notion_enabled: Boolean(integrationStatus?.notion.connected && next.notion_database_id),
      });
      setSettings(updated);
      const nextChannels = await fetchPublishChannels();
      setChannels(nextChannels);
      const readyChannels = nextChannels.filter((item) => item.configured).map((item) => item.channel);
      setSelectedChannels((current) => {
        const kept = current.filter((item) => readyChannels.includes(item));
        return kept.length > 0 ? kept : readyChannels;
      });
      setNotice(t("publish.settingsSaved"));
    } catch (err) {
      setError(err instanceof Error ? err.message : t("common.error"));
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveMicrosoftApp(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await saveEntraConfig({
        tenant_id: entraTenantId.trim(),
        client_id: entraClientId.trim(),
        client_secret: entraClientSecret,
      });
      setEntraClientSecret("");
      setEntraHasSecret(true);
      setIntegrationStatus(await fetchIntegrationStatus());
      setNotice(t("mail.entraSaved"));
    } catch (err) {
      setError(err instanceof Error ? err.message : t("common.error"));
    } finally {
      setBusy(false);
    }
  }

  async function handleDisconnect(provider: "microsoft" | "notion") {
    setBusy(true);
    setError("");
    try {
      await disconnectIntegration(provider);
      setNotice(t("publish.integrationDisconnected", {
        provider: provider === "microsoft" ? t("publish.microsoftBlockTitle") : t("publish.notionBlockTitle"),
      }));
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("common.error"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="page">
      <header className="page-header row-header">
        <div>
          <h1>{t("publish.title")}</h1>
          <p className="muted">{t("publish.subtitle")}</p>
        </div>
        <Link to="/calendar" className="ghost-button link-button">
          {t("calendar.openFull")}
        </Link>
      </header>

      {loading ? <LoadingState /> : null}
      {error ? <p className="error-text">{error}</p> : null}
      {notice ? <p className="invite-notice">{notice}</p> : null}

      {!loading ? (
        <>
          <div className="publish-grid">
            <article className="employee-create-form publish-compose">
              <h2>{t("publish.articleTitle")}</h2>
              <p className="muted">{t("publish.articleHint")}</p>
              <div className="employee-create-grid">
                <select
                  className="admin-select"
                  value={selectedArticleId}
                  onChange={(event) => setSelectedArticleId(event.target.value)}
                >
                  <option value="">{t("publish.selectArticle")}</option>
                  {articles.map((article) => (
                    <option key={article.id} value={article.id}>
                      {article.title}
                    </option>
                  ))}
                </select>
              </div>

              <h3>{t("publish.channelsTitle")}</h3>
              {isItMaster && integrationStatus && !integrationStatus.microsoft.oauth_available ? (
                <form className="publish-channel-card entra-setup-form" onSubmit={(event) => void handleSaveMicrosoftApp(event)}>
                  <strong>{t("publish.microsoftBlockTitle")}</strong>
                  <p className="muted">{t("publish.microsoftSetupHint")}</p>
                  <p className="muted">{t("publish.microsoftSetupPerms")}</p>
                  <label>
                    {t("mail.entraTenant")}
                    <input
                      value={entraTenantId}
                      onChange={(event) => setEntraTenantId(event.target.value)}
                      placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
                      required
                      autoComplete="off"
                    />
                  </label>
                  <label>
                    {t("mail.entraClientId")}
                    <input
                      value={entraClientId}
                      onChange={(event) => setEntraClientId(event.target.value)}
                      placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
                      required
                      autoComplete="off"
                    />
                  </label>
                  <label>
                    {t("mail.entraClientSecret")}
                    <input
                      type="password"
                      value={entraClientSecret}
                      onChange={(event) => setEntraClientSecret(event.target.value)}
                      placeholder={entraHasSecret ? t("mail.entraSecretKeep") : ""}
                      required={!entraHasSecret}
                      autoComplete="new-password"
                    />
                  </label>
                  <button type="submit" className="primary-button" disabled={busy}>
                    {t("mail.entraSave")}
                  </button>
                </form>
              ) : null}
              <div className="publish-channel-list">
                {CHANNELS.map((channel) => {
                  const meta = channels.find((item) => item.channel === channel);
                  const provider = channel === "notion" ? "notion" : "microsoft";
                  const providerStatus = integrationStatus?.[provider];
                  const connected = Boolean(providerStatus?.connected);
                  const ready = Boolean(meta?.configured);
                  const statusLabel = ready
                    ? t("publish.channelReady")
                    : connected
                      ? providerStatus?.account || t("publish.channelConnected")
                      : t("publish.notConnected");
                  const microsoftReady = Boolean(integrationStatus?.microsoft.oauth_available);
                  const hint = channel === "notion"
                    ? t("publish.notionConnectHint")
                    : channel === "teams" && connected
                      ? t("publish.teamsTargetHint")
                      : channel === "outlook" && connected
                        ? t("publish.outlookReadyHint")
                        : microsoftReady
                          ? t("publish.microsoftConnectHint")
                          : t("publish.microsoftSetupHint");
                  return (
                    <div
                      key={channel}
                      className={ready ? "publish-channel-card is-ready" : "publish-channel-card"}
                    >
                      <div className="publish-channel-top">
                        <strong>{t(`publish.channels.${channel}`)}</strong>
                        <span className={ready || connected ? "integration-badge integration-badge-connected" : "integration-badge"}>
                          {statusLabel}
                        </span>
                      </div>
                      <p className="muted">{hint}</p>
                      {ready ? (
                        <label className="publish-channel-option">
                          <input
                            type="checkbox"
                            checked={selectedChannels.includes(channel)}
                            onChange={() => toggleChannel(channel)}
                          />
                          <span>{t("publish.includeChannel")}</span>
                        </label>
                      ) : null}
                      {isItMaster && !connected && providerStatus?.oauth_available ? (
                        <a className="primary-button integration-connect-button" href={integrationConnectUrl(provider)}>
                          {provider === "notion" ? t("publish.connectNotion") : t("publish.connectMicrosoft")}
                        </a>
                      ) : null}
                      {isItMaster && !connected && provider === "notion" && !providerStatus?.oauth_available ? (
                        <p className="muted">{t("publish.notionEnvMissing")}</p>
                      ) : null}
                      {!isItMaster && !ready ? <p className="muted">{t("publish.adminConnectHint")}</p> : null}
                      {isItMaster && connected && channel === "teams" && settings ? (
                        <div className="publish-settings-grid">
                          <select
                            className="admin-select"
                            value={selectedTeamId}
                            onChange={(event) => void handleTeamChange(event.target.value)}
                          >
                            <option value="">{t("publish.selectTeam")}</option>
                            {teams.map((team) => (
                              <option key={team.id} value={team.id}>
                                {team.name}
                              </option>
                            ))}
                          </select>
                          <select
                            className="admin-select"
                            value={settings.teams_channel_id}
                            onChange={(event) =>
                              void persistSettings({
                                ...settings,
                                teams_team_id: selectedTeamId,
                                teams_channel_id: event.target.value,
                              })
                            }
                          >
                            <option value="">{t("publish.selectChannel")}</option>
                            {teamChannels.map((item) => (
                              <option key={item.id} value={item.id}>
                                {item.name}
                              </option>
                            ))}
                          </select>
                          <button
                            type="button"
                            className="ghost-button"
                            disabled={busy}
                            onClick={() => void handleDisconnect("microsoft")}
                          >
                            {t("publish.disconnect")}
                          </button>
                        </div>
                      ) : null}
                      {isItMaster && connected && channel === "notion" && settings ? (
                        <div className="publish-settings-grid">
                          <select
                            className="admin-select"
                            value={settings.notion_database_id}
                            onChange={(event) =>
                              void persistSettings({
                                ...settings,
                                notion_database_id: event.target.value,
                              })
                            }
                          >
                            <option value="">{t("publish.selectDatabase")}</option>
                            {notionDatabases.map((database) => (
                              <option key={database.id} value={database.id}>
                                {database.name}
                              </option>
                            ))}
                          </select>
                          <button
                            type="button"
                            className="ghost-button"
                            disabled={busy}
                            onClick={() => void handleDisconnect("notion")}
                          >
                            {t("publish.disconnect")}
                          </button>
                        </div>
                      ) : null}
                    </div>
                  );
                })}
              </div>

              {channels.every((item) => !item.configured) ? (
                <p className="muted">{t("publish.needConnection")}</p>
              ) : null}

              <div className="publish-channel-actions">
                <button
                  type="button"
                  className="primary-button"
                  disabled={busy || !selectedArticleId || selectedChannels.length === 0}
                  onClick={() => void handlePublish()}
                >
                  {t("publish.submit")}
                </button>
                {isItMaster ? (
                  <button
                    type="button"
                    className="ghost-button"
                    disabled={busy}
                    onClick={() => void handleCertificateReminders()}
                  >
                    {t("publish.runReminders")}
                  </button>
                ) : null}
              </div>
            </article>
          </div>

          <div className="admin-table-wrap">
            <h2>{t("publish.historyTitle")}</h2>
            {history.length === 0 ? (
              <EmptyState message={t("publish.empty")} icon="↗" />
            ) : (
              <table className="admin-table">
                <thead>
                  <tr>
                    <th>{t("publish.history.article")}</th>
                    <th>{t("publish.history.by")}</th>
                    <th>{t("publish.history.channels")}</th>
                    <th>{t("publish.history.when")}</th>
                    <th>{t("departments.columns.actions")}</th>
                  </tr>
                </thead>
                <tbody>
                  {history.map((publication) => (
                    <tr key={publication.id}>
                      <td>
                        <strong>{publication.title}</strong>
                        <div className="muted">{publication.resource_type}</div>
                      </td>
                      <td>{publication.published_by_name}</td>
                      <td>
                        <div className="publish-delivery-list">
                          {publication.deliveries.map((delivery) => (
                            <div key={delivery.id} className="publish-delivery-item">
                              <span>{t(`publish.channels.${delivery.channel}`)}</span>
                              <DeliveryStatusBadge status={delivery.status} />
                              {delivery.external_url ? (
                                <a href={delivery.external_url} target="_blank" rel="noreferrer">
                                  {t("publish.openLink")}
                                </a>
                              ) : null}
                            </div>
                          ))}
                        </div>
                      </td>
                      <td className="muted">{new Date(publication.created_at).toLocaleString()}</td>
                      <td>
                        {publication.deliveries
                          .filter((delivery) => delivery.status === "failed")
                          .map((delivery) => (
                            <button
                              key={delivery.id}
                              type="button"
                              className="ghost-button"
                              disabled={busy}
                              onClick={() => void handleRetry(delivery.id)}
                            >
                              {t("publish.retry")}
                            </button>
                          ))}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </>
      ) : null}
    </section>
  );
}
