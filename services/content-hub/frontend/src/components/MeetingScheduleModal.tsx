import { useEffect, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";

import { checkMeetingConflicts, type MeetingConflict, type MeetingRecurrenceInput } from "../api/client";
import { EmailChipInput } from "./EmailChipInput";
import { MeetingTimezoneSelect } from "./MeetingTimezoneSelect";
import { defaultRecurrenceValue, RecurrenceSelect, toRecurrencePayload, type RecurrenceValue } from "./RecurrenceSelect";
import { browserTimezone, isoToZonedDateTime, zonedDateTimeToIso } from "../utils/meetingTime";

export type MeetingScheduleFormValues = {
  title: string;
  description: string;
  agenda: string;
  scheduled_at: string;
  duration_minutes: number;
  timezone: string;
  attendees: string[];
  /** Only ever set when creating a brand-new meeting (mode === "create") -
   * recurrence doesn't apply to editing a single existing occurrence. */
  recurrence?: MeetingRecurrenceInput | null;
};

function defaultDateTime(timeZone: string): { date: string; time: string } {
  const soon = new Date(Date.now() + 30 * 60 * 1000);
  return isoToZonedDateTime(soon.toISOString(), timeZone);
}

/**
 * Create/edit form for a scheduled meeting, replacing the old inline form in
 * MeetingsPage.tsx. Follows the office-panel modal pattern used by
 * StratoCaptchaModal.tsx (office-panel-backdrop / office-panel, role=dialog,
 * entra-setup-form for the field layout, primary-button/ghost-button for
 * actions) rather than introducing a new modal look.
 */
export function MeetingScheduleModal({
  mode,
  initialValues,
  meetingId,
  onSubmit,
  onClose,
}: {
  mode: "create" | "edit";
  initialValues?: MeetingScheduleFormValues;
  /** The meeting being edited (mode === "edit") - excluded from the
   * double-booking check so editing a meeting never flags itself. */
  meetingId?: string;
  onSubmit: (values: MeetingScheduleFormValues) => Promise<void>;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const [timezone, setTimezone] = useState(initialValues?.timezone || browserTimezone());
  const [title, setTitle] = useState(initialValues?.title || "");
  const [description, setDescription] = useState(initialValues?.description || "");
  const [agenda, setAgenda] = useState(initialValues?.agenda || "");
  const initialDateTime = initialValues
    ? isoToZonedDateTime(initialValues.scheduled_at, initialValues.timezone || timezone)
    : defaultDateTime(timezone);
  const [date, setDate] = useState(initialDateTime.date);
  const [time, setTime] = useState(initialDateTime.time);
  const [duration, setDuration] = useState(initialValues?.duration_minutes || 30);
  const [attendees, setAttendees] = useState<string[]>(initialValues?.attendees || []);
  const [recurrence, setRecurrence] = useState<RecurrenceValue>(defaultRecurrenceValue());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [conflicts, setConflicts] = useState<MeetingConflict[]>([]);

  // Non-blocking double-booking check: re-runs (debounced) whenever the
  // date/time/duration/timezone change, independently of submit - the user
  // can always still save regardless of what this finds.
  useEffect(() => {
    if (!date || !time) {
      setConflicts([]);
      return;
    }
    let stale = false;
    const timer = setTimeout(() => {
      let scheduledAt: string;
      try {
        scheduledAt = zonedDateTimeToIso(date, time, timezone);
      } catch {
        return;
      }
      checkMeetingConflicts({
        scheduled_at: scheduledAt,
        duration_minutes: duration,
        exclude_meeting_id: meetingId,
      })
        .then((result) => {
          if (!stale) setConflicts(result);
        })
        .catch(() => {
          if (!stale) setConflicts([]);
        });
    }, 400);
    return () => {
      stale = true;
      clearTimeout(timer);
    };
  }, [date, time, duration, timezone, meetingId]);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const scheduledAt = zonedDateTimeToIso(date, time, timezone);
      await onSubmit({
        title,
        description,
        agenda,
        scheduled_at: scheduledAt,
        duration_minutes: duration,
        timezone,
        attendees,
        recurrence: mode === "create" ? toRecurrencePayload(recurrence) : undefined,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : t("common.error"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="office-panel-backdrop" role="presentation" onClick={() => !busy && onClose()}>
      <div
        className="office-panel meeting-schedule-panel"
        role="dialog"
        aria-modal="true"
        style={{ maxWidth: 560 }}
        onClick={(event) => event.stopPropagation()}
      >
        <div className="office-panel-header">
          <div>
            <h2>{mode === "edit" ? t("meetings.editTitle") : t("meetings.scheduleTitle")}</h2>
          </div>
          <div className="office-panel-actions">
            <button type="button" className="ghost-button" onClick={onClose} disabled={busy}>
              {t("common.cancel")}
            </button>
          </div>
        </div>

        <form className="entra-setup-form" onSubmit={(event) => void handleSubmit(event)}>
          <label>
            {t("meetings.scheduleTitleLabel")}
            <input value={title} onChange={(event) => setTitle(event.target.value)} required />
          </label>
          <label>
            {t("meetings.scheduleDescriptionLabel")}
            <textarea
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              placeholder={t("meetings.scheduleDescriptionPlaceholder")}
              rows={3}
            />
          </label>
          <label>
            {t("meetings.scheduleAgendaLabel")}
            <textarea
              value={agenda}
              onChange={(event) => setAgenda(event.target.value)}
              placeholder={t("meetings.scheduleAgendaPlaceholder")}
              rows={3}
            />
          </label>
          <div className="row-actions">
            <label>
              {t("meetings.scheduleDateLabel")}
              <input type="date" value={date} onChange={(event) => setDate(event.target.value)} required />
            </label>
            <label>
              {t("meetings.scheduleTimeLabel")}
              <input type="time" value={time} onChange={(event) => setTime(event.target.value)} required />
            </label>
            <label>
              {t("meetings.scheduleDurationLabel")}
              <input
                type="number"
                min={5}
                max={480}
                value={duration}
                onChange={(event) => setDuration(Number(event.target.value) || 30)}
              />
            </label>
          </div>
          <label>
            {t("meetings.timezoneLabel")}
            <MeetingTimezoneSelect value={timezone} onChange={setTimezone} />
            <span className="muted">{t("meetings.timezoneHint")}</span>
          </label>
          <label>
            {t("meetings.scheduleAttendeesLabel")}
            <EmailChipInput
              value={attendees}
              onChange={setAttendees}
              placeholder={t("meetings.attendeesChipPlaceholder")}
            />
            <span className="muted">{t("meetings.attendeesHint")}</span>
          </label>
          {mode === "create" ? (
            <RecurrenceSelect value={recurrence} onChange={setRecurrence} scheduledDate={date} />
          ) : null}
          {conflicts.length > 0 ? (
            <div className="meeting-conflict-warning" role="status">
              {conflicts.map((conflict) => (
                <p key={conflict.id} className="warning-text">
                  {t("meetings.conflictWarning", {
                    time: new Intl.DateTimeFormat(undefined, {
                      dateStyle: "medium",
                      timeStyle: "short",
                      timeZone: timezone,
                    }).format(new Date(conflict.scheduled_at)),
                    title: conflict.title,
                  })}
                </p>
              ))}
            </div>
          ) : null}
          {error ? <p className="error-text">{error}</p> : null}
          <button type="submit" className="primary-button" disabled={busy}>
            {busy ? t("common.loading") : mode === "edit" ? t("meetings.editSubmit") : t("meetings.scheduleSubmit")}
          </button>
        </form>
      </div>
    </div>
  );
}
