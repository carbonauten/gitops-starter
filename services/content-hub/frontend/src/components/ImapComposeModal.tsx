import { FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";

/**
 * Compose-new / reply modal for the generic IMAP mailbox viewer
 * (ImapMailPage.tsx) - lets a user actually send mail (new or a threaded
 * reply) instead of only reading it. Pure UI, same backdrop/dialog markup
 * and "office-panel" styling as StratoCaptchaModal.tsx, just with mail
 * fields instead of a CAPTCHA image.
 */
function parseAddressList(raw: string): string[] {
  return raw
    .split(/[,;]+/)
    .map((value) => value.trim())
    .filter(Boolean);
}

type Props = {
  mode: "compose" | "reply";
  fromAddress?: string;
  initialTo?: string;
  initialCc?: string;
  initialSubject?: string;
  initialBody?: string;
  onSend: (payload: { to: string[]; cc: string[]; subject: string; body: string }) => Promise<void>;
  onClose: () => void;
};

export function ImapComposeModal({
  mode,
  fromAddress = "",
  initialTo = "",
  initialCc = "",
  initialSubject = "",
  initialBody = "",
  onSend,
  onClose,
}: Props) {
  const { t } = useTranslation();
  const [to, setTo] = useState(initialTo);
  const [cc, setCc] = useState(initialCc);
  const [subject, setSubject] = useState(initialSubject);
  const [body, setBody] = useState(initialBody);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [sent, setSent] = useState(false);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const toList = parseAddressList(to);
    if (toList.length === 0) {
      setError(t("imapMail.composeToRequired"));
      return;
    }
    setBusy(true);
    setError("");
    try {
      await onSend({ to: toList, cc: parseAddressList(cc), subject, body });
      setSent(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("common.error"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="office-panel-backdrop" role="presentation" onClick={() => !busy && onClose()}>
      <div
        className="office-panel imap-compose-panel"
        role="dialog"
        aria-modal="true"
        style={{ maxWidth: 560 }}
        onClick={(event) => event.stopPropagation()}
      >
        <div className="office-panel-header">
          <div>
            <p className="eyebrow">{t("imapMail.composeEyebrow")}</p>
            <h2>{mode === "reply" ? t("imapMail.replyTitle") : t("imapMail.composeTitle")}</h2>
          </div>
          <div className="office-panel-actions">
            <button type="button" className="ghost-button" onClick={onClose} disabled={busy}>
              {t("common.cancel")}
            </button>
          </div>
        </div>

        {sent ? (
          <p className="success-text" role="status">
            {t("imapMail.composeSent")}
          </p>
        ) : null}

        <form className="entra-setup-form" onSubmit={(event) => void handleSubmit(event)}>
          {fromAddress ? (
            <label>
              {t("imapMail.composeFrom")}
              <input value={fromAddress} readOnly disabled />
            </label>
          ) : null}
          <label>
            {t("imapMail.composeTo")}
            <input
              value={to}
              onChange={(event) => setTo(event.target.value)}
              placeholder="name@example.com"
              required
              autoComplete="off"
              disabled={sent}
            />
          </label>
          <label>
            {t("imapMail.composeCc")}
            <input
              value={cc}
              onChange={(event) => setCc(event.target.value)}
              placeholder="name@example.com, name2@example.com"
              autoComplete="off"
              disabled={sent}
            />
          </label>
          <label>
            {t("imapMail.composeSubject")}
            <input value={subject} onChange={(event) => setSubject(event.target.value)} required disabled={sent} />
          </label>
          <label>
            {t("imapMail.composeBody")}
            <textarea
              value={body}
              onChange={(event) => setBody(event.target.value)}
              rows={10}
              required
              disabled={sent}
            />
          </label>
          {error ? <p className="error-text">{error}</p> : null}
          {!sent ? (
            <button type="submit" className="primary-button" disabled={busy}>
              {busy ? t("common.loading") : t("imapMail.composeSend")}
            </button>
          ) : (
            <button type="button" className="ghost-button" onClick={onClose}>
              {t("common.close")}
            </button>
          )}
        </form>
      </div>
    </div>
  );
}
