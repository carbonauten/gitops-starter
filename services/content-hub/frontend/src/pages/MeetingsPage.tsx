import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  cancelMeeting,
  createMeeting,
  fetchMeetingHistory,
  fetchMeetings,
  fetchUpcomingMeetings,
  scheduleMeeting,
  setMeetingNotes,
  updateMeeting,
  type Meeting,
  type MeetingListFilters,
  type MeetingScope,
} from "../api/client";
import { MeetingRecurrenceScopeModal } from "../components/MeetingRecurrenceScopeModal";
import { MeetingScheduleModal, type MeetingScheduleFormValues } from "../components/MeetingScheduleModal";
import { MonthCalendarGrid } from "../components/MonthCalendarGrid";
import { useAuth } from "../hooks/useAuth";
import { localDateKey, meetingTimeLines } from "../utils/meetingTime";

const JITSI_SCRIPT_SRC = "https://meet.jit.si/external_api.js";
const PAGE_SIZE = 20;
// Matches the backend's MAX_LIST_LIMIT (meeting_service.py) - a month of
// meetings realistically never approaches this, so one capped request per
// list is enough without needing pagination in the calendar view.
const CALENDAR_LIST_LIMIT = 100;

declare global {
  interface Window {
    JitsiMeetExternalAPI?: new (domain: string, options: Record<string, unknown>) => {
      dispose: () => void;
    };
  }
}

let jitsiScriptPromise: Promise<void> | null = null;

function loadJitsiScript(): Promise<void> {
  if (window.JitsiMeetExternalAPI) return Promise.resolve();
  if (!jitsiScriptPromise) {
    jitsiScriptPromise = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = JITSI_SCRIPT_SRC;
      script.async = true;
      script.onload = () => resolve();
      script.onerror = () => reject(new Error("jitsi_script_failed"));
      document.body.appendChild(script);
    });
  }
  return jitsiScriptPromise;
}

type MeetingTab = "recent" | "upcoming" | "history" | "calendar";
type StatusFilter = "all" | "scheduled" | "cancelled";

/**
 * Collapsed by default, showing just an "add/edit notes" button; opens into
 * a small textarea + save/cancel pair. Defined at module scope (not nested
 * inside MeetingsPage) so its own `open`/`value` state survives whenever the
 * parent page re-renders (e.g. a background list reload) - a component
 * defined inside another component's body gets a fresh identity on every
 * parent render, which would otherwise remount this and silently discard
 * whatever the user had already typed.
 */
function MeetingNotesEditor({
  meeting,
  onSave,
}: {
  meeting: Meeting;
  onSave: (meeting: Meeting, notes: string) => Promise<void>;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState(meeting.notes || "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    setValue(meeting.notes || "");
  }, [meeting.notes]);

  if (!open) {
    return (
      <div className="meeting-notes">
        <button type="button" className="ghost-button" onClick={() => setOpen(true)}>
          {meeting.notes ? t("meetings.editNotes") : t("meetings.addNotes")}
        </button>
      </div>
    );
  }

  return (
    <div className="meeting-notes meeting-notes-editor">
      <textarea
        value={value}
        onChange={(event) => setValue(event.target.value)}
        placeholder={t("meetings.notesPlaceholder")}
        rows={3}
      />
      {error ? <p className="error-text">{error}</p> : null}
      <div className="row-actions">
        <button
          type="button"
          className="primary-button"
          disabled={saving}
          onClick={() => {
            setSaving(true);
            setError("");
            onSave(meeting, value)
              .then(() => setOpen(false))
              .catch((err) => setError(err instanceof Error ? err.message : t("common.error")))
              .finally(() => setSaving(false));
          }}
        >
          {saving ? t("common.loading") : t("meetings.saveNotes")}
        </button>
        <button type="button" className="ghost-button" onClick={() => setOpen(false)} disabled={saving}>
          {t("common.cancel")}
        </button>
      </div>
    </div>
  );
}

export function MeetingsPage() {
  const { t, i18n } = useTranslation();
  const { user } = useAuth();
  const [activeRoom, setActiveRoom] = useState<Meeting | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const containerRef = useRef<HTMLDivElement | null>(null);
  const apiRef = useRef<{ dispose: () => void } | null>(null);

  const [showScheduleModal, setShowScheduleModal] = useState(false);
  const [editingMeeting, setEditingMeeting] = useState<Meeting | null>(null);
  const [editingScope, setEditingScope] = useState<MeetingScope>("this");
  // Set whenever the user acts on a meeting that's part of a recurring
  // series (meeting.recurrence_id != null) - shows the "this" vs "this and
  // following" choice before proceeding with the edit/cancel.
  const [scopeAction, setScopeAction] = useState<{ type: "edit" | "cancel"; meeting: Meeting } | null>(null);

  const [activeTab, setActiveTab] = useState<MeetingTab>("recent");

  // Shared filter bar state, wired into all three lists below. historyStatus
  // only applies to the history list (recent/upcoming only ever show
  // non-cancelled meetings, by design).
  const [searchTitle, setSearchTitle] = useState("");
  const [searchAttendee, setSearchAttendee] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [historyStatus, setHistoryStatus] = useState<StatusFilter>("all");

  const [recent, setRecent] = useState<Meeting[]>([]);
  const [recentHasMore, setRecentHasMore] = useState(false);
  const [recentLoading, setRecentLoading] = useState(false);

  const [upcoming, setUpcoming] = useState<Meeting[]>([]);
  const [upcomingHasMore, setUpcomingHasMore] = useState(false);
  const [upcomingLoading, setUpcomingLoading] = useState(false);

  const [history, setHistory] = useState<Meeting[]>([]);
  const [historyHasMore, setHistoryHasMore] = useState(false);
  const [historyLoading, setHistoryLoading] = useState(false);

  // Calendar tab: independent of the filter bar / pagination above - it
  // always shows one whole month at a time, merged from the upcoming and
  // history endpoints (no single endpoint returns "everything in this
  // month" regardless of past/future).
  const [calendarCursor, setCalendarCursor] = useState(() => {
    const now = new Date();
    return { year: now.getFullYear(), month: now.getMonth() };
  });
  const [selectedDate, setSelectedDate] = useState<string>(() => localDateKey(new Date()));
  const [calendarMeetings, setCalendarMeetings] = useState<Meeting[]>([]);
  const [calendarLoading, setCalendarLoading] = useState(false);

  const sharedFilters = useCallback(
    (): MeetingListFilters => ({
      search: searchTitle.trim() || undefined,
      attendee: searchAttendee.trim() || undefined,
      date_from: dateFrom || undefined,
      date_to: dateTo ? `${dateTo}T23:59:59` : undefined,
    }),
    [searchTitle, searchAttendee, dateFrom, dateTo],
  );

  const loadRecent = useCallback(
    async (offset: number, append: boolean) => {
      setRecentLoading(true);
      setError("");
      try {
        const result = await fetchMeetings({ ...sharedFilters(), limit: PAGE_SIZE, offset });
        setRecent((prev) => (append ? [...prev, ...result.meetings] : result.meetings));
        setRecentHasMore(result.has_more);
      } catch (err) {
        setError(err instanceof Error ? err.message : t("common.error"));
      } finally {
        setRecentLoading(false);
      }
    },
    [sharedFilters, t],
  );

  const loadUpcoming = useCallback(
    async (offset: number, append: boolean) => {
      setUpcomingLoading(true);
      setError("");
      try {
        const result = await fetchUpcomingMeetings({ ...sharedFilters(), limit: PAGE_SIZE, offset });
        setUpcoming((prev) => (append ? [...prev, ...result.meetings] : result.meetings));
        setUpcomingHasMore(result.has_more);
      } catch (err) {
        setError(err instanceof Error ? err.message : t("common.error"));
      } finally {
        setUpcomingLoading(false);
      }
    },
    [sharedFilters, t],
  );

  const loadHistory = useCallback(
    async (offset: number, append: boolean) => {
      setHistoryLoading(true);
      setError("");
      try {
        const result = await fetchMeetingHistory({
          ...sharedFilters(),
          status: historyStatus,
          limit: PAGE_SIZE,
          offset,
        });
        setHistory((prev) => (append ? [...prev, ...result.meetings] : result.meetings));
        setHistoryHasMore(result.has_more);
      } catch (err) {
        setError(err instanceof Error ? err.message : t("common.error"));
      } finally {
        setHistoryLoading(false);
      }
    },
    [sharedFilters, historyStatus, t],
  );

  const loadCalendarMonth = useCallback(async () => {
    setCalendarLoading(true);
    setError("");
    try {
      const monthStart = new Date(calendarCursor.year, calendarCursor.month, 1);
      const monthEnd = new Date(calendarCursor.year, calendarCursor.month + 1, 0, 23, 59, 59);
      const range = { date_from: monthStart.toISOString(), date_to: monthEnd.toISOString() };
      const [upcomingResult, historyResult] = await Promise.all([
        fetchUpcomingMeetings({ ...range, limit: CALENDAR_LIST_LIMIT }),
        fetchMeetingHistory({ ...range, status: "all", limit: CALENDAR_LIST_LIMIT }),
      ]);
      const byId = new Map<string, Meeting>();
      for (const meeting of [...upcomingResult.meetings, ...historyResult.meetings]) {
        byId.set(meeting.id, meeting);
      }
      setCalendarMeetings(Array.from(byId.values()));
    } catch (err) {
      setError(err instanceof Error ? err.message : t("common.error"));
    } finally {
      setCalendarLoading(false);
    }
  }, [calendarCursor, t]);

  const calendarMeetingsByDate = useMemo(() => {
    const map: Record<string, Meeting[]> = {};
    for (const meeting of calendarMeetings) {
      if (!meeting.scheduled_at) continue;
      const key = localDateKey(new Date(meeting.scheduled_at));
      (map[key] ||= []).push(meeting);
    }
    for (const key of Object.keys(map)) {
      map[key].sort((a, b) => (a.scheduled_at || "").localeCompare(b.scheduled_at || ""));
    }
    return map;
  }, [calendarMeetings]);

  useEffect(() => {
    void loadRecent(0, false);
  }, [loadRecent]);

  useEffect(() => {
    void loadUpcoming(0, false);
  }, [loadUpcoming]);

  useEffect(() => {
    void loadHistory(0, false);
  }, [loadHistory]);

  useEffect(() => {
    void loadCalendarMonth();
  }, [loadCalendarMonth]);

  async function reloadAllLists() {
    await Promise.all([loadRecent(0, false), loadUpcoming(0, false), loadHistory(0, false), loadCalendarMonth()]);
  }

  function handleCalendarNavigate(direction: -1 | 1) {
    setCalendarCursor((prev) => {
      let month = prev.month + direction;
      let year = prev.year;
      if (month < 0) {
        month = 11;
        year -= 1;
      } else if (month > 11) {
        month = 0;
        year += 1;
      }
      return { year, month };
    });
  }

  function handleCalendarToday() {
    const now = new Date();
    setCalendarCursor({ year: now.getFullYear(), month: now.getMonth() });
    setSelectedDate(localDateKey(now));
  }

  const joinRoom = useCallback(
    async (meeting: Meeting) => {
      setError("");
      try {
        await loadJitsiScript();
      } catch {
        setError(t("meetings.scriptFailed"));
        return;
      }
      if (apiRef.current) {
        apiRef.current.dispose();
        apiRef.current = null;
      }
      if (!window.JitsiMeetExternalAPI || !containerRef.current) return;
      apiRef.current = new window.JitsiMeetExternalAPI(meeting.domain, {
        roomName: meeting.room_name,
        parentNode: containerRef.current,
        width: "100%",
        height: 560,
        userInfo: user ? { displayName: user.name } : undefined,
      });
      setActiveRoom(meeting);
    },
    [t, user],
  );

  useEffect(() => {
    return () => {
      apiRef.current?.dispose();
    };
  }, []);

  async function handleStart() {
    setBusy(true);
    setError("");
    try {
      const meeting = await createMeeting();
      await joinRoom(meeting);
      await loadRecent(0, false);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("common.error"));
    } finally {
      setBusy(false);
    }
  }

  function handleLeave() {
    apiRef.current?.dispose();
    apiRef.current = null;
    setActiveRoom(null);
  }

  async function handleCopyLink(url: string) {
    try {
      await navigator.clipboard.writeText(url);
    } catch {
      // clipboard may be unavailable; link is still shown in the list
    }
  }

  async function handleCreateSchedule(values: MeetingScheduleFormValues) {
    const result = await scheduleMeeting(values);
    const notices: string[] = [];
    if (result.meetings && result.meetings.length > 1) {
      notices.push(t("meetings.recurrenceSeriesCreated", { count: result.meetings.length }));
    }
    if (result.outlook_invited && result.mailbox_org_invited) {
      notices.push(t("meetings.scheduledWithOutlook"), t("meetings.scheduledWithMailboxOrg"));
    } else if (result.outlook_invited) {
      notices.push(t("meetings.scheduledWithOutlook"));
    } else if (result.mailbox_org_invited) {
      notices.push(t("meetings.scheduledWithMailboxOrg"));
    } else {
      notices.push(t("meetings.scheduled"));
    }
    setNotice(notices.join(" "));
    setError("");
    setShowScheduleModal(false);
    await reloadAllLists();
  }

  async function handleUpdateSchedule(values: MeetingScheduleFormValues) {
    if (!editingMeeting) return;
    await updateMeeting(editingMeeting.id, { ...values, scope: editingScope });
    setNotice(t("meetings.scheduled"));
    setError("");
    setEditingMeeting(null);
    setEditingScope("this");
    await reloadAllLists();
  }

  async function handleSaveNotes(meeting: Meeting, notes: string) {
    const updated = await setMeetingNotes(meeting.id, notes);
    const patch = (list: Meeting[]) => list.map((item) => (item.id === updated.id ? updated : item));
    setRecent(patch);
    setUpcoming(patch);
    setHistory(patch);
    setCalendarMeetings(patch);
  }

  async function handleCancel(meeting: Meeting, scope: MeetingScope = "this") {
    if (!meeting.recurrence_id && !window.confirm(t("meetings.cancelConfirm"))) return;
    setError("");
    setNotice("");
    try {
      await cancelMeeting(meeting.id, scope);
      setNotice(t("meetings.cancelSuccess"));
      await reloadAllLists();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("meetings.cancelFailed"));
    }
  }

  function requestEdit(meeting: Meeting) {
    if (meeting.recurrence_id) {
      setScopeAction({ type: "edit", meeting });
    } else {
      setEditingMeeting(meeting);
    }
  }

  function requestCancel(meeting: Meeting) {
    if (meeting.recurrence_id) {
      setScopeAction({ type: "cancel", meeting });
    } else {
      void handleCancel(meeting);
    }
  }

  async function handleScopeChoice(scope: MeetingScope) {
    if (!scopeAction) return;
    const { type, meeting } = scopeAction;
    setScopeAction(null);
    if (type === "edit") {
      setEditingScope(scope);
      setEditingMeeting(meeting);
    } else {
      await handleCancel(meeting, scope);
    }
  }

  function recurrenceBadge(meeting: Meeting) {
    if (!meeting.recurrence_id) return null;
    return (
      <span className="badge recurrence-badge" title={t("meetings.recurrenceBadgeHint")}>
        {t("meetings.recurrenceBadge")}
      </span>
    );
  }

  function attendeeStatusList(meeting: Meeting) {
    if (!meeting.attendees || meeting.attendees.length === 0) return null;
    return (
      <ul className="meeting-attendee-list">
        {meeting.attendees.map((attendee) => (
          <li key={attendee.email} className={`attendee-badge attendee-badge-${attendee.status}`}>
            <span className="attendee-badge-email">{attendee.email}</span>
            <span className="attendee-badge-status">{t(`meetings.rsvpStatus.${attendee.status}`)}</span>
          </li>
        ))}
      </ul>
    );
  }

  function renderUpcomingItem(meeting: Meeting) {
    const isPast = meeting.scheduled_at ? new Date(meeting.scheduled_at).getTime() <= Date.now() : false;
    const timeLines = meeting.scheduled_at ? meetingTimeLines(meeting.scheduled_at, meeting.timezone || "UTC", t) : null;
    return (
      <li key={meeting.id} className="meeting-list-item">
        <div>
          <strong>{meeting.title || meeting.room_name}</strong> {recurrenceBadge(meeting)}
          {timeLines ? (
            <div className="meeting-time-lines muted">
              <span>{timeLines.configuredLine}</span>
              <span>{timeLines.yourLine}</span>
            </div>
          ) : null}
          <p className="muted">{t("meetings.startedBy", { name: meeting.created_by_name })}</p>
          {meeting.agenda ? <p className="muted meeting-agenda">{meeting.agenda}</p> : null}
          {attendeeStatusList(meeting)}
        </div>
        <div className="row-actions">
          <a className="ghost-button link-button" href={meeting.ics_url} download>
            {t("meetings.downloadIcs")}
          </a>
          <button type="button" className="ghost-button" onClick={() => void handleCopyLink(meeting.url)}>
            {t("meetings.copyLink")}
          </button>
          {!isPast ? (
            <button type="button" className="ghost-button" onClick={() => requestEdit(meeting)}>
              {t("meetings.editButton")}
            </button>
          ) : null}
          {!isPast ? (
            <button type="button" className="ghost-button" onClick={() => requestCancel(meeting)}>
              {t("meetings.cancelButton")}
            </button>
          ) : null}
        </div>
        <MeetingNotesEditor meeting={meeting} onSave={handleSaveNotes} />
      </li>
    );
  }

  function renderHistoryItem(meeting: Meeting) {
    const timeLines = meeting.scheduled_at ? meetingTimeLines(meeting.scheduled_at, meeting.timezone || "UTC", t) : null;
    return (
      <li key={meeting.id} className="meeting-list-item">
        <div>
          <strong>{meeting.title || meeting.room_name}</strong> {recurrenceBadge(meeting)}
          {timeLines ? (
            <div className="meeting-time-lines muted">
              <span>{timeLines.configuredLine}</span>
            </div>
          ) : null}
          <p className="muted">
            {t("meetings.startedBy", { name: meeting.created_by_name })}
            {meeting.status === "cancelled" ? ` – ${t("meetings.cancelled")}` : ""}
          </p>
          {meeting.agenda ? <p className="muted meeting-agenda">{meeting.agenda}</p> : null}
          {attendeeStatusList(meeting)}
        </div>
        <div className="row-actions">
          <a className="ghost-button link-button" href={meeting.ics_url} download>
            {t("meetings.downloadIcs")}
          </a>
          <button type="button" className="ghost-button" onClick={() => void handleCopyLink(meeting.url)}>
            {t("meetings.copyLink")}
          </button>
        </div>
        <MeetingNotesEditor meeting={meeting} onSave={handleSaveNotes} />
      </li>
    );
  }

  return (
    <section className="page">
      <header className="page-header row-header">
        <div>
          <p className="eyebrow">{t("meetings.eyebrow")}</p>
          <h1>{t("meetings.pageTitle")}</h1>
          <p className="muted">{t("meetings.pageSubtitle")}</p>
        </div>
      </header>

      <div className="integration-connect-block">
        <div className="integration-connect-header">
          <strong>{t("meetings.title")}</strong>
          {!activeRoom ? (
            <button type="button" className="primary-button" disabled={busy} onClick={() => void handleStart()}>
              {t("meetings.start")}
            </button>
          ) : (
            <button type="button" className="ghost-button" onClick={handleLeave}>
              {t("meetings.leave")}
            </button>
          )}
        </div>
        {error ? <p className="error-text">{error}</p> : null}
        {notice ? <p className="success-text">{notice}</p> : null}
        <div ref={containerRef} className={activeRoom ? "meeting-call-frame" : "meeting-call-frame is-empty"} />
      </div>

      <div className="integration-connect-block">
        <div className="integration-connect-header">
          <strong>{t("meetings.scheduleTitle")}</strong>
          <button type="button" className="ghost-button" onClick={() => setShowScheduleModal(true)}>
            {t("meetings.scheduleButton")}
          </button>
        </div>
        <p className="muted">{t("meetings.scheduleHint")}</p>
      </div>

      <div className="integration-connect-block">
        <div className="row-actions meeting-filter-bar">
          <label>
            {t("meetings.filterSearchLabel")}
            <input
              value={searchTitle}
              onChange={(event) => setSearchTitle(event.target.value)}
              placeholder={t("meetings.filterSearchPlaceholder")}
            />
          </label>
          <label>
            {t("meetings.filterAttendeeLabel")}
            <input
              value={searchAttendee}
              onChange={(event) => setSearchAttendee(event.target.value)}
              placeholder={t("meetings.filterAttendeePlaceholder")}
            />
          </label>
          <label>
            {t("meetings.filterDateFromLabel")}
            <input type="date" value={dateFrom} onChange={(event) => setDateFrom(event.target.value)} />
          </label>
          <label>
            {t("meetings.filterDateToLabel")}
            <input type="date" value={dateTo} onChange={(event) => setDateTo(event.target.value)} />
          </label>
          {activeTab === "history" ? (
            <label>
              {t("meetings.filterStatusLabel")}
              <select value={historyStatus} onChange={(event) => setHistoryStatus(event.target.value as StatusFilter)}>
                <option value="all">{t("meetings.filterStatusAll")}</option>
                <option value="scheduled">{t("meetings.filterStatusScheduled")}</option>
                <option value="cancelled">{t("meetings.filterStatusCancelled")}</option>
              </select>
            </label>
          ) : null}
        </div>

        <div className="admin-tabs">
          <button
            type="button"
            className={activeTab === "recent" ? "admin-tab active" : "admin-tab"}
            onClick={() => setActiveTab("recent")}
          >
            {t("meetings.tabRecent")}
          </button>
          <button
            type="button"
            className={activeTab === "upcoming" ? "admin-tab active" : "admin-tab"}
            onClick={() => setActiveTab("upcoming")}
          >
            {t("meetings.tabUpcoming")}
          </button>
          <button
            type="button"
            className={activeTab === "history" ? "admin-tab active" : "admin-tab"}
            onClick={() => setActiveTab("history")}
          >
            {t("meetings.tabHistory")}
          </button>
          <button
            type="button"
            className={activeTab === "calendar" ? "admin-tab active" : "admin-tab"}
            onClick={() => setActiveTab("calendar")}
          >
            {t("meetings.tabCalendar")}
          </button>
        </div>

        {activeTab === "recent" ? (
          <>
            <div className="integration-connect-header">
              <strong>{t("meetings.recentTitle")}</strong>
              <button type="button" className="ghost-button" onClick={() => void loadRecent(0, false)}>
                {t("signal.refresh")}
              </button>
            </div>
            {recent.length === 0 ? (
              <p className="muted">{t("meetings.noMeetings")}</p>
            ) : (
              <ul className="meeting-list">
                {recent.map((meeting) => (
                  <li key={meeting.id} className="meeting-list-item">
                    <div>
                      <strong>{meeting.title || meeting.room_name}</strong> {recurrenceBadge(meeting)}
                      <p className="muted">{t("meetings.startedBy", { name: meeting.created_by_name })}</p>
                    </div>
                    <div className="row-actions">
                      <button type="button" className="ghost-button" onClick={() => void handleCopyLink(meeting.url)}>
                        {t("meetings.copyLink")}
                      </button>
                      <button type="button" className="primary-button" onClick={() => void joinRoom(meeting)}>
                        {t("meetings.join")}
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
            {recentHasMore ? (
              <button
                type="button"
                className="ghost-button"
                disabled={recentLoading}
                onClick={() => void loadRecent(recent.length, true)}
              >
                {recentLoading ? t("common.loading") : t("meetings.loadMore")}
              </button>
            ) : null}
          </>
        ) : null}

        {activeTab === "upcoming" ? (
          <>
            <div className="integration-connect-header">
              <strong>{t("meetings.upcomingTitle")}</strong>
              <button type="button" className="ghost-button" onClick={() => void loadUpcoming(0, false)}>
                {t("signal.refresh")}
              </button>
            </div>
            {upcoming.length === 0 ? (
              <p className="muted">{t("meetings.noMeetings")}</p>
            ) : (
              <ul className="meeting-list">{upcoming.map((meeting) => renderUpcomingItem(meeting))}</ul>
            )}
            {upcomingHasMore ? (
              <button
                type="button"
                className="ghost-button"
                disabled={upcomingLoading}
                onClick={() => void loadUpcoming(upcoming.length, true)}
              >
                {upcomingLoading ? t("common.loading") : t("meetings.loadMore")}
              </button>
            ) : null}
          </>
        ) : null}

        {activeTab === "history" ? (
          <>
            <div className="integration-connect-header">
              <strong>{t("meetings.historyTitle")}</strong>
              <button type="button" className="ghost-button" onClick={() => void loadHistory(0, false)}>
                {t("signal.refresh")}
              </button>
            </div>
            {history.length === 0 ? (
              <p className="muted">{t("meetings.noHistory")}</p>
            ) : (
              <ul className="meeting-list">{history.map((meeting) => renderHistoryItem(meeting))}</ul>
            )}
            {historyHasMore ? (
              <button
                type="button"
                className="ghost-button"
                disabled={historyLoading}
                onClick={() => void loadHistory(history.length, true)}
              >
                {historyLoading ? t("common.loading") : t("meetings.loadMore")}
              </button>
            ) : null}
          </>
        ) : null}

        {activeTab === "calendar" ? (
          <>
            <MonthCalendarGrid
              year={calendarCursor.year}
              month={calendarCursor.month}
              meetingsByDate={calendarMeetingsByDate}
              selectedDate={selectedDate}
              onSelectDate={setSelectedDate}
              onNavigate={handleCalendarNavigate}
              onToday={handleCalendarToday}
            />
            <div className="integration-connect-header">
              <strong>
                {new Intl.DateTimeFormat(i18n.language, { dateStyle: "full" }).format(new Date(`${selectedDate}T00:00:00`))}
              </strong>
              <button type="button" className="ghost-button" onClick={() => void loadCalendarMonth()}>
                {t("signal.refresh")}
              </button>
            </div>
            {calendarLoading ? (
              <p className="muted">{t("common.loading")}</p>
            ) : (calendarMeetingsByDate[selectedDate] || []).length === 0 ? (
              <p className="muted">{t("meetings.calendarNoMeetingsForDay")}</p>
            ) : (
              <ul className="meeting-list">
                {(calendarMeetingsByDate[selectedDate] || []).map((meeting) =>
                  meeting.status === "cancelled" ||
                  (meeting.scheduled_at && new Date(meeting.scheduled_at).getTime() <= Date.now())
                    ? renderHistoryItem(meeting)
                    : renderUpcomingItem(meeting),
                )}
              </ul>
            )}
          </>
        ) : null}
      </div>

      {showScheduleModal ? (
        <MeetingScheduleModal
          mode="create"
          onSubmit={handleCreateSchedule}
          onClose={() => setShowScheduleModal(false)}
        />
      ) : null}

      {editingMeeting ? (
        <MeetingScheduleModal
          mode="edit"
          meetingId={editingMeeting.id}
          initialValues={{
            title: editingMeeting.title,
            description: editingMeeting.description || "",
            agenda: editingMeeting.agenda || "",
            scheduled_at: editingMeeting.scheduled_at || new Date().toISOString(),
            duration_minutes: editingMeeting.duration_minutes || 30,
            timezone: editingMeeting.timezone || "UTC",
            attendees: (editingMeeting.attendees || []).map((attendee) => attendee.email),
          }}
          onSubmit={handleUpdateSchedule}
          onClose={() => {
            setEditingMeeting(null);
            setEditingScope("this");
          }}
        />
      ) : null}

      {scopeAction ? (
        <MeetingRecurrenceScopeModal
          title={scopeAction.meeting.title || scopeAction.meeting.room_name}
          onChoose={(scope) => void handleScopeChoice(scope)}
          onClose={() => setScopeAction(null)}
        />
      ) : null}
    </section>
  );
}
