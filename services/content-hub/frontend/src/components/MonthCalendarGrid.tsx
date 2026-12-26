import { useTranslation } from "react-i18next";

import type { Meeting } from "../api/client";
import { localDateKey } from "../utils/meetingTime";

/**
 * A classic 6x7 month grid (Monday-first), each cell showing up to 3 of its
 * day's meetings as a compact "time + title" line. Purely presentational -
 * MeetingsPage owns the data fetch (by month, via the existing
 * upcoming/history endpoints) and the selected-day state; clicking a day
 * just reports its `YYYY-MM-DD` key back via onSelectDate.
 */
export function MonthCalendarGrid({
  year,
  month,
  meetingsByDate,
  selectedDate,
  onSelectDate,
  onNavigate,
  onToday,
}: {
  /** 0-11 */
  year: number;
  month: number;
  meetingsByDate: Record<string, Meeting[]>;
  selectedDate: string | null;
  onSelectDate: (isoDate: string) => void;
  onNavigate: (direction: -1 | 1) => void;
  onToday: () => void;
}) {
  const { t, i18n } = useTranslation();
  const firstOfMonth = new Date(year, month, 1);
  const daysInMonth = new Date(year, month + 1, 0).getDate();
  // JS getDay() is Sunday-first (0-6); shift to Monday-first (0-6).
  const firstWeekday = (firstOfMonth.getDay() + 6) % 7;
  const todayKey = localDateKey(new Date());

  const cells: Array<{ day: number; key: string } | null> = [];
  for (let i = 0; i < firstWeekday; i += 1) cells.push(null);
  for (let day = 1; day <= daysInMonth; day += 1) cells.push({ day, key: localDateKey(new Date(year, month, day)) });
  while (cells.length % 7 !== 0) cells.push(null);

  const monthLabel = new Intl.DateTimeFormat(i18n.language, { month: "long", year: "numeric" }).format(firstOfMonth);
  const weekdayLabels = Array.from({ length: 7 }, (_, index) => {
    // 2024-01-01 is itself a Monday - an arbitrary known Monday to format
    // weekday names off of, independent of the month being displayed.
    const reference = new Date(2024, 0, 1 + index);
    return new Intl.DateTimeFormat(i18n.language, { weekday: "short" }).format(reference);
  });

  return (
    <div className="month-calendar">
      <div className="month-calendar-header">
        <button
          type="button"
          className="ghost-button"
          onClick={() => onNavigate(-1)}
          aria-label={t("meetings.calendarPrevMonth")}
        >
          ‹
        </button>
        <strong className="month-calendar-label">{monthLabel}</strong>
        <button
          type="button"
          className="ghost-button"
          onClick={() => onNavigate(1)}
          aria-label={t("meetings.calendarNextMonth")}
        >
          ›
        </button>
        <button type="button" className="ghost-button" onClick={onToday}>
          {t("meetings.calendarToday")}
        </button>
      </div>
      <div className="month-calendar-grid">
        {weekdayLabels.map((label) => (
          <div key={label} className="month-calendar-weekday">
            {label}
          </div>
        ))}
        {cells.map((cell, index) => {
          if (!cell) return <div key={`empty-${index}`} className="month-calendar-day month-calendar-day-empty" />;
          const dayMeetings = meetingsByDate[cell.key] || [];
          const extra = dayMeetings.length - 3;
          return (
            <button
              type="button"
              key={cell.key}
              className={
                "month-calendar-day" +
                (cell.key === todayKey ? " is-today" : "") +
                (cell.key === selectedDate ? " is-selected" : "")
              }
              onClick={() => onSelectDate(cell.key)}
            >
              <span className="month-calendar-day-number">{cell.day}</span>
              <span className="month-calendar-day-events">
                {dayMeetings.slice(0, 3).map((meeting) => (
                  <span key={meeting.id} className="month-calendar-event">
                    {meeting.scheduled_at
                      ? new Intl.DateTimeFormat(i18n.language, { timeStyle: "short" }).format(
                          new Date(meeting.scheduled_at),
                        )
                      : ""}{" "}
                    {meeting.title || meeting.room_name}
                  </span>
                ))}
                {extra > 0 ? (
                  <span className="month-calendar-event-more">{t("meetings.calendarMoreEvents", { count: extra })}</span>
                ) : null}
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
