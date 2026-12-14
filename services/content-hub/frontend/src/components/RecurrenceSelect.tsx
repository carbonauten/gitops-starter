import { useTranslation } from "react-i18next";

export type RecurrenceFreq = "none" | "daily" | "weekly" | "biweekly" | "monthly";

export type RecurrenceValue = {
  freq: RecurrenceFreq;
  endMode: "count" | "until";
  count: number;
  /** yyyy-mm-dd, only meaningful when endMode === "until". */
  until: string;
};

// Mirrors the backend's hard cap (MAX_RECURRENCE_OCCURRENCES in
// meeting_service.py) - enforced for real server-side, this is only for
// immediate client-side feedback before the user even submits the form.
export const MAX_RECURRENCE_OCCURRENCES = 52;

const INTERVAL_DAYS: Record<Exclude<RecurrenceFreq, "none">, number> = {
  daily: 1,
  weekly: 7,
  biweekly: 14,
  // Rough estimate only (actual backend math is calendar-month aware, see
  // generate_occurrence_datetimes) - good enough to flag "that's clearly
  // too many" before the request round-trips.
  monthly: 30,
};

export function defaultRecurrenceValue(): RecurrenceValue {
  return { freq: "none", endMode: "count", count: 10, until: "" };
}

/** Rough client-side estimate of how many occurrences `value` would
 * generate starting on `scheduledDate` (yyyy-mm-dd) - used only to show an
 * early warning; the backend is the real source of truth. */
export function estimateOccurrenceCount(value: RecurrenceValue, scheduledDate: string): number | null {
  if (value.freq === "none") return null;
  if (value.endMode === "count") return Math.max(1, value.count || 1);
  if (!value.until || !scheduledDate) return null;
  const start = new Date(`${scheduledDate}T00:00:00Z`);
  const until = new Date(`${value.until}T00:00:00Z`);
  const daysBetween = Math.round((until.getTime() - start.getTime()) / (24 * 60 * 60 * 1000));
  if (daysBetween < 0) return 0;
  return Math.floor(daysBetween / INTERVAL_DAYS[value.freq]) + 1;
}

/** Converts a form value into the `{freq, until, count}` shape the backend
 * expects (or null for "no recurrence") - exactly one of until/count, never
 * both or neither. */
export function toRecurrencePayload(
  value: RecurrenceValue,
): { freq: Exclude<RecurrenceFreq, "none">; until?: string; count?: number } | null {
  if (value.freq === "none") return null;
  if (value.endMode === "until") {
    return value.until ? { freq: value.freq, until: value.until } : null;
  }
  return { freq: value.freq, count: Math.max(1, Math.min(MAX_RECURRENCE_OCCURRENCES, value.count || 1)) };
}

/**
 * Frequency + end-condition picker for a new recurring meeting series.
 * Recurrence only applies when creating a meeting (see
 * MeetingScheduleModal.tsx), never when editing a single existing
 * occurrence.
 */
export function RecurrenceSelect({
  value,
  onChange,
  scheduledDate,
}: {
  value: RecurrenceValue;
  onChange: (value: RecurrenceValue) => void;
  /** The form's currently selected date (yyyy-mm-dd), used only to compute
   * the client-side occurrence-count estimate below. */
  scheduledDate: string;
}) {
  const { t } = useTranslation();
  const estimate = estimateOccurrenceCount(value, scheduledDate);
  const overCap = estimate !== null && estimate > MAX_RECURRENCE_OCCURRENCES;

  return (
    <div className="recurrence-select">
      <label>
        {t("meetings.recurrenceFreqLabel")}
        <select
          value={value.freq}
          onChange={(event) => onChange({ ...value, freq: event.target.value as RecurrenceFreq })}
        >
          <option value="none">{t("meetings.recurrenceNone")}</option>
          <option value="daily">{t("meetings.recurrenceDaily")}</option>
          <option value="weekly">{t("meetings.recurrenceWeekly")}</option>
          <option value="biweekly">{t("meetings.recurrenceBiweekly")}</option>
          <option value="monthly">{t("meetings.recurrenceMonthly")}</option>
        </select>
      </label>

      {value.freq !== "none" ? (
        <div className="recurrence-end-options">
          <label className="recurrence-end-mode">
            <input
              type="radio"
              name="recurrence-end-mode"
              checked={value.endMode === "count"}
              onChange={() => onChange({ ...value, endMode: "count" })}
            />
            {t("meetings.recurrenceEndsAfter")}
            <input
              type="number"
              min={1}
              max={MAX_RECURRENCE_OCCURRENCES}
              value={value.count}
              disabled={value.endMode !== "count"}
              onChange={(event) =>
                onChange({
                  ...value,
                  count: Math.max(1, Math.min(MAX_RECURRENCE_OCCURRENCES, Number(event.target.value) || 1)),
                })
              }
            />
            {t("meetings.recurrenceOccurrencesSuffix")}
          </label>
          <label className="recurrence-end-mode">
            <input
              type="radio"
              name="recurrence-end-mode"
              checked={value.endMode === "until"}
              onChange={() => onChange({ ...value, endMode: "until" })}
            />
            {t("meetings.recurrenceEndsOn")}
            <input
              type="date"
              disabled={value.endMode !== "until"}
              value={value.until}
              onChange={(event) => onChange({ ...value, until: event.target.value })}
            />
          </label>
          {overCap ? (
            <p className="warning-text">
              {t("meetings.recurrenceTooManyOccurrences", { count: estimate, max: MAX_RECURRENCE_OCCURRENCES })}
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
