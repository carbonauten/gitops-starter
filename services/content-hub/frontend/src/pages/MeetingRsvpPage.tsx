import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { useTranslation } from "react-i18next";

import { fetchMeetingRsvp, submitMeetingRsvp, type MeetingRsvpInfo } from "../api/client";
import { BrandLogo } from "../components/BrandLogo";
import { LanguageSwitch } from "../components/LanguageSwitch";

type RsvpChoice = "accepted" | "declined" | "tentative";

export function MeetingRsvpPage() {
  const { t, i18n } = useTranslation();
  const { token = "" } = useParams();
  const [info, setInfo] = useState<MeetingRsvpInfo | null>(null);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState<RsvpChoice | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!token) {
      setLoading(false);
      setError(t("meetingRsvp.invalid"));
      return;
    }
    void (async () => {
      try {
        setInfo(await fetchMeetingRsvp(token));
      } catch (err) {
        setError(err instanceof Error ? err.message : t("meetingRsvp.invalid"));
      } finally {
        setLoading(false);
      }
    })();
  }, [token, t]);

  async function handleRespond(status: RsvpChoice) {
    if (!token || submitting) return;
    setSubmitting(status);
    setError("");
    try {
      setInfo(await submitMeetingRsvp(token, status));
    } catch (err) {
      setError(err instanceof Error ? err.message : t("common.error"));
    } finally {
      setSubmitting(null);
    }
  }

  const formattedTime =
    info?.scheduled_at &&
    new Intl.DateTimeFormat(i18n.language, {
      dateStyle: "medium",
      timeStyle: "short",
      timeZone: info.timezone || "UTC",
    }).format(new Date(info.scheduled_at));

  return (
    <div className="login-screen">
      <div className="login-card">
        <div className="login-card-header">
          <BrandLogo size="lg" />
          <LanguageSwitch />
        </div>
        <h1 className="login-title">{t("meetingRsvp.title")}</h1>

        {loading ? <p className="muted">{t("common.loading")}</p> : null}
        {error ? <p className="error-text">{error}</p> : null}

        {info ? (
          <>
            <p className="muted login-description">
              {t("meetingRsvp.description", { name: info.organizer_name })}
            </p>
            <p className="invite-email">
              <strong>{info.title}</strong>
              {formattedTime ? <span className="muted"> · {formattedTime}</span> : null}
            </p>

            {info.meeting_status === "cancelled" ? (
              <p className="error-text">{t("meetingRsvp.meetingCancelled")}</p>
            ) : (
              <>
                <p className="muted">
                  {t("meetingRsvp.currentStatus", { status: t(`meetings.rsvpStatus.${info.your_status}`) })}
                </p>
                <div className="rsvp-choice-row">
                  <button
                    type="button"
                    className="primary-button"
                    disabled={submitting !== null}
                    onClick={() => void handleRespond("accepted")}
                  >
                    {submitting === "accepted" ? t("common.loading") : t("meetingRsvp.accept")}
                  </button>
                  <button
                    type="button"
                    className="ghost-button"
                    disabled={submitting !== null}
                    onClick={() => void handleRespond("tentative")}
                  >
                    {submitting === "tentative" ? t("common.loading") : t("meetingRsvp.tentative")}
                  </button>
                  <button
                    type="button"
                    className="ghost-button"
                    disabled={submitting !== null}
                    onClick={() => void handleRespond("declined")}
                  >
                    {submitting === "declined" ? t("common.loading") : t("meetingRsvp.decline")}
                  </button>
                </div>
              </>
            )}
          </>
        ) : null}
      </div>
    </div>
  );
}
