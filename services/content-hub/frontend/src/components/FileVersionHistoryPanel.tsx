import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  fetchFileVersions,
  fileVersionDownloadUrl,
  restoreFileVersion,
  type FileVersion,
} from "../api/client";

type Props = {
  fileId: string;
  fileName: string;
  canRestore: boolean;
  onClose: () => void;
  onRestored: () => void;
};

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function FileVersionHistoryPanel({ fileId, fileName, canRestore, onClose, onRestored }: Props) {
  const { t } = useTranslation();
  const [versions, setVersions] = useState<FileVersion[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [restoring, setRestoring] = useState<string | null>(null);

  async function load() {
    setLoading(true);
    setError("");
    try {
      setVersions(await fetchFileVersions(fileId));
    } catch (err) {
      setError(err instanceof Error ? err.message : t("common.error"));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
  }, [fileId]);

  async function handleRestore(version: FileVersion) {
    if (!window.confirm(t("fileVersions.confirmRestore", { number: version.version_number }))) return;
    setRestoring(version.id);
    setError("");
    setNotice("");
    try {
      await restoreFileVersion(fileId, version.id);
      setNotice(t("fileVersions.restored", { number: version.version_number }));
      await load();
      onRestored();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("common.error"));
    } finally {
      setRestoring(null);
    }
  }

  return (
    <div className="office-panel-backdrop" role="dialog" aria-modal="true" aria-label={t("fileVersions.title")}>
      <div className="office-panel">
        <header className="office-panel-header">
          <div>
            <p className="eyebrow">{t("fileVersions.title")}</p>
            <h2>{fileName}</h2>
          </div>
          <div className="office-panel-actions">
            <button type="button" className="ghost-button" onClick={onClose}>
              {t("common.close")}
            </button>
          </div>
        </header>

        {loading ? <p className="muted">{t("common.loading")}</p> : null}
        {notice ? (
          <p className="success-text" role="status">
            {notice}
          </p>
        ) : null}
        {error ? <p className="error-text">{error}</p> : null}
        {!loading && versions.length === 0 ? <p className="muted">{t("fileVersions.empty")}</p> : null}

        {versions.length > 0 ? (
          <ul className="version-history-list">
            {versions.map((version) => (
              <li key={version.id} className="version-history-item">
                <div>
                  <strong>{t("fileVersions.versionNumber", { number: version.version_number })}</strong>
                  <div className="muted">
                    {version.changed_by_name || t("fileVersions.unknownUser")} ·{" "}
                    {new Date(version.created_at).toLocaleString()} · {formatSize(version.size_bytes)}
                  </div>
                </div>
                <div className="version-history-actions">
                  <a
                    className="ghost-button link-button"
                    href={fileVersionDownloadUrl(fileId, version.id)}
                  >
                    {t("fileVersions.download")}
                  </a>
                  {canRestore ? (
                    <button
                      type="button"
                      className="ghost-button"
                      disabled={restoring === version.id}
                      onClick={() => void handleRestore(version)}
                    >
                      {restoring === version.id ? t("common.loading") : t("fileVersions.restore")}
                    </button>
                  ) : null}
                </div>
              </li>
            ))}
          </ul>
        ) : null}
      </div>
    </div>
  );
}
