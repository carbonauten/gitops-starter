import { FormEvent, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useTranslation } from "react-i18next";

import {
  createLibreOfficeDocument,
  fetchFiles,
  fetchLibreOfficeInfo,
  fetchOfficeSession,
  type FileAsset,
  type LibreOfficeInfo,
  type OfficeSession,
} from "../api/client";
import { EmptyState } from "../components/EmptyState";
import { LoadingState } from "../components/LoadingState";
import { OfficeOnlinePanel } from "../components/OfficeOnlinePanel";
import { usePermissions } from "../hooks/usePermissions";

const OFFICE_EXT = /\.(docx?|xlsx?|pptx?|odt|ods|odp)$/i;
const OFFICE_MIME = /officedocument|msword|ms-excel|ms-powerpoint|opendocument/i;

function isOfficeFile(file: FileAsset): boolean {
  if (OFFICE_EXT.test(file.original_name)) return true;
  return OFFICE_MIME.test(file.content_type || "");
}

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

type DocKind = "writer" | "calc" | "impress";

const KIND_OPTIONS: Array<{ id: DocKind; labelKey: string }> = [
  { id: "writer", labelKey: "libreoffice.newWriter" },
  { id: "calc", labelKey: "libreoffice.newCalc" },
  { id: "impress", labelKey: "libreoffice.newImpress" },
];

export function LibreOfficePage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const { canEdit } = usePermissions();
  const [info, setInfo] = useState<LibreOfficeInfo | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [creating, setCreating] = useState(false);
  const [title, setTitle] = useState("");
  const [kind, setKind] = useState<DocKind>("writer");
  const [template, setTemplate] = useState("blank");
  const [officeOpen, setOfficeOpen] = useState(false);
  const [officeSession, setOfficeSession] = useState<OfficeSession | null>(null);
  const [officeLoading, setOfficeLoading] = useState(false);
  const [officeError, setOfficeError] = useState("");

  const [existingFiles, setExistingFiles] = useState<FileAsset[]>([]);
  const [existingLoading, setExistingLoading] = useState(true);
  const [existingError, setExistingError] = useState("");
  const [existingQuery, setExistingQuery] = useState("");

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

  useEffect(() => {
    let cancelled = false;
    setExistingLoading(true);
    setExistingError("");
    const timer = window.setTimeout(() => {
      void (async () => {
        try {
          const payload = await fetchFiles(existingQuery.trim() || undefined);
          if (!cancelled) setExistingFiles(payload.files.filter(isOfficeFile));
        } catch (err) {
          if (!cancelled) setExistingError(err instanceof Error ? err.message : t("common.error"));
        } finally {
          if (!cancelled) setExistingLoading(false);
        }
      })();
    }, 300);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [existingQuery, t]);

  function handleKindChange(next: DocKind) {
    setKind(next);
    setTemplate("blank");
  }

  async function handleCreate() {
    if (!canEdit) return;
    setCreating(true);
    setError("");
    try {
      const result = await createLibreOfficeDocument({
        kind,
        template,
        title: title.trim() || undefined,
        open_editor: Boolean(info?.online_editing_available),
      });
      if (result.session?.embed_url) {
        setOfficeError("");
        setOfficeSession(result.session);
        setOfficeOpen(true);
      } else if (result.file?.id) {
        // Online editor not available — open Files so the user can download / preview.
        navigate(`/files?highlight=${encodeURIComponent(result.file.id)}`);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : t("common.error"));
    } finally {
      setCreating(false);
    }
  }

  async function handleOpenExisting(file: FileAsset) {
    setOfficeOpen(true);
    setOfficeLoading(true);
    setOfficeError("");
    setOfficeSession(null);
    try {
      const session = await fetchOfficeSession("platform", file.id);
      setOfficeSession(session);
    } catch (err) {
      setOfficeError(err instanceof Error ? err.message : t("common.error"));
    } finally {
      setOfficeLoading(false);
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
                    void handleCreate();
                  }}
                >
                  <div className="view-toggle">
                    {KIND_OPTIONS.map((option) => (
                      <button
                        key={option.id}
                        type="button"
                        className={kind === option.id ? "ghost-button active" : "ghost-button"}
                        onClick={() => handleKindChange(option.id)}
                      >
                        {t(option.labelKey)}
                      </button>
                    ))}
                  </div>
                  <label className="form-field">
                    <span>{t("libreoffice.docTitle")}</span>
                    <input
                      value={title}
                      onChange={(event) => setTitle(event.target.value)}
                      placeholder={t("libreoffice.docTitlePlaceholder")}
                    />
                  </label>
                  <label className="form-field">
                    <span>{t("libreoffice.templateLabel")}</span>
                    <select value={template} onChange={(event) => setTemplate(event.target.value)}>
                      {(info?.templates[kind] ?? ["blank"]).map((id) => (
                        <option key={id} value={id}>
                          {t(`libreoffice.templates.${id}`, id)}
                        </option>
                      ))}
                    </select>
                  </label>
                  <div className="libreoffice-create-actions">
                    <button type="submit" className="primary-button" disabled={creating}>
                      {creating ? t("common.loading") : t("libreoffice.createSubmit")}
                    </button>
                  </div>
                </form>
              ) : (
                <p className="muted">{t("libreoffice.createNeedsEditor")}</p>
              )}
              <form onSubmit={handleOpenFiles}>
                <button type="submit" className="ghost-button" style={{ marginTop: "0.75rem" }}>
                  {t("libreoffice.manageInFiles")}
                </button>
              </form>
            </article>
          </div>

          <section className="libreoffice-existing">
            <div className="libreoffice-downloads-head">
              <div>
                <p className="search-panel-label">{t("libreoffice.existingTitle")}</p>
                <h2>{t("libreoffice.existingHeading")}</h2>
                <p className="muted">{t("libreoffice.existingHint")}</p>
              </div>
              <input
                type="search"
                value={existingQuery}
                onChange={(event) => setExistingQuery(event.target.value)}
                placeholder={t("libreoffice.searchPlaceholder")}
              />
            </div>

            {existingError ? <p className="error-text">{existingError}</p> : null}
            {existingLoading ? (
              <LoadingState />
            ) : existingFiles.length === 0 ? (
              <EmptyState message={t("libreoffice.noExisting")} icon="▣" />
            ) : (
              <div className="libreoffice-existing-list">
                {existingFiles.map((file) => (
                  <article key={file.id} className="list-card">
                    <div>
                      <h2>{file.original_name}</h2>
                      <p className="muted">
                        {formatFileSize(file.size_bytes || 0)}
                        {file.uploaded_by_name ? ` · ${file.uploaded_by_name}` : ""}
                      </p>
                    </div>
                    <div className="list-card-actions">
                      <button
                        type="button"
                        className="primary-button"
                        onClick={() => void handleOpenExisting(file)}
                      >
                        {t("libreoffice.openDocument")}
                      </button>
                    </div>
                  </article>
                ))}
              </div>
            )}
          </section>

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
          loading={officeLoading}
          error={officeError}
          onClose={() => {
            setOfficeOpen(false);
            setOfficeSession(null);
            setOfficeError("");
            setOfficeLoading(false);
          }}
        />
      ) : null}
    </section>
  );
}
