import { FormEvent, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useTranslation } from "react-i18next";

import {
  createLibreOfficeDocument,
  fetchLibreOfficeInfo,
  type LibreOfficeInfo,
  type OfficeSession,
} from "../api/client";
import { EmptyState } from "../components/EmptyState";
import { LoadingState } from "../components/LoadingState";
import { OfficeOnlinePanel } from "../components/OfficeOnlinePanel";
import { usePermissions } from "../hooks/usePermissions";

export function LibreOfficePage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const { canEdit } = usePermissions();
  const [info, setInfo] = useState<LibreOfficeInfo | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [creating, setCreating] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  const [officeOpen, setOfficeOpen] = useState(false);
  const [officeSession, setOfficeSession] = useState<OfficeSession | null>(null);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      setLoading(true);
      setError("");
      try {
        const payload = await fetchLibreOfficeInfo();
        if (!cancelled) setInfo(payload);
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : t("common.error"));
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [t]);

  async function handleCreate(kind: "writer" | "calc" | "impress") {
    if (!canEdit) return;
    setCreating(kind);
    setError("");
    try {
      const result = await createLibreOfficeDocument({
        kind,
        title: title.trim() || undefined,
        open_editor: Boolean(info?.online_editing_available),
      });
      if (result.session?.embed_url) {
        setOfficeSession(result.session);
        setOfficeOpen(true);
      } else if (result.file?.id) {
        // Online editor not available — open Files so the user can download / preview.
        navigate(`/files?highlight=${encodeURIComponent(result.file.id)}`);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : t("common.error"));
    } finally {
      setCreating(null);
    }
  }

  function handleOpenFiles(event: FormEvent) {
    event.preventDefault();
    navigate("/files");
  }

  return (
    <section className="page libreoffice-page">
      <header className="page-header">
        <div>
          <p className="eyebrow">{t("libreoffice.eyebrow")}</p>
          <h1>{t("libreoffice.title")}</h1>
          <p className="muted">{t("libreoffice.subtitle")}</p>
        </div>
        <Link to="/files" className="ghost-button link-button">
          {t("libreoffice.openFiles")}
        </Link>
      </header>

      {loading ? <LoadingState /> : null}
      {error ? <p className="error-text">{error}</p> : null}

      {info ? (
        <>
          <div className="libreoffice-status-grid">
            <article className={`libreoffice-status-card${info.online_editing_available ? " is-ready" : ""}`}>
              <p className="search-panel-label">{t("libreoffice.onlineTitle")}</p>
              <h2>
                {info.online_editing_available
                  ? t("libreoffice.onlineReady")
                  : t("libreoffice.onlineMissing")}
              </h2>
              <p className="muted">
                {info.online_editing_available
                  ? t("libreoffice.onlineReadyHint")
                  : t("libreoffice.onlineMissingHint")}
              </p>
              {info.online_editing_available ? (
                <ol className="libreoffice-steps">
                  <li>{t("libreoffice.step1")}</li>
                  <li>{t("libreoffice.step2")}</li>
                  <li>{t("libreoffice.step3")}</li>
                </ol>
              ) : null}
            </article>

            <article className="libreoffice-status-card">
              <p className="search-panel-label">{t("libreoffice.createTitle")}</p>
              <h2>{t("libreoffice.createHeading")}</h2>
              <p className="muted">{t("libreoffice.createHint")}</p>
              {canEdit ? (
                <form
                  className="libreoffice-create-form"
                  onSubmit={(event) => {
                    event.preventDefault();
                    void handleCreate("writer");
                  }}
                >
                  <label className="form-field">
                    <span>{t("libreoffice.docTitle")}</span>
                    <input
                      value={title}
                      onChange={(event) => setTitle(event.target.value)}
                      placeholder={t("libreoffice.docTitlePlaceholder")}
                    />
                  </label>
                  <div className="libreoffice-create-actions">
                    <button
                      type="button"
                      className="primary-button"
                      disabled={Boolean(creating)}
                      onClick={() => void handleCreate("writer")}
                    >
                      {creating === "writer" ? t("common.loading") : t("libreoffice.newWriter")}
                    </button>
                    <button
                      type="button"
                      className="ghost-button"
                      disabled={Boolean(creating)}
                      onClick={() => void handleCreate("calc")}
                    >
                      {creating === "calc" ? t("common.loading") : t("libreoffice.newCalc")}
                    </button>
                    <button
                      type="button"
                      className="ghost-button"
                      disabled={Boolean(creating)}
                      onClick={() => void handleCreate("impress")}
                    >
                      {creating === "impress" ? t("common.loading") : t("libreoffice.newImpress")}
                    </button>
                  </div>
                </form>
              ) : (
                <p className="muted">{t("libreoffice.createNeedsEditor")}</p>
              )}
              <form onSubmit={handleOpenFiles}>
                <button type="submit" className="ghost-button" style={{ marginTop: "0.75rem" }}>
                  {t("libreoffice.openExisting")}
                </button>
              </form>
            </article>
          </div>

          <section className="libreoffice-downloads">
            <div className="libreoffice-downloads-head">
              <div>
                <p className="search-panel-label">{t("libreoffice.desktopTitle")}</p>
                <h2>{t("libreoffice.desktopHeading", { version: info.download_version })}</h2>
                <p className="muted">{t("libreoffice.desktopHint")}</p>
              </div>
            </div>

            {info.downloads.length === 0 ? (
              <EmptyState message={t("libreoffice.noDownloads")} icon="⬇" />
            ) : (
              <div className="libreoffice-download-grid">
                {info.downloads.map((item) => (
                  <a
                    key={item.id}
                    className="libreoffice-download-card"
                    href={item.url}
                    target="_blank"
                    rel="noreferrer noopener"
                  >
                    <strong>{item.label}</strong>
                    <span className="muted">
                      {item.platform}
                      {item.arch ? ` · ${item.arch}` : ""}
                    </span>
                    {item.filename ? <span className="libreoffice-filename">{item.filename}</span> : null}
                    <span className="libreoffice-download-cta">
                      {item.kind === "portal" ? t("libreoffice.openPortal") : t("libreoffice.download")}
                    </span>
                  </a>
                ))}
              </div>
            )}
          </section>
        </>
      ) : null}

      {officeOpen ? (
        <OfficeOnlinePanel
          session={officeSession}
          loading={false}
          error=""
          onClose={() => {
            setOfficeOpen(false);
            setOfficeSession(null);
          }}
        />
      ) : null}
    </section>
  );
}
