// Pure Intl helpers for rendering/collecting a meeting's scheduled time in a
// specific IANA zone - no date library needed for what this needs ("what
// wall-clock time is this UTC instant in zone X" and the inverse).

function partsInZone(date: Date, timeZone: string): Record<string, string> {
  const formatter = new Intl.DateTimeFormat("en-US", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
  const map: Record<string, string> = {};
  for (const part of formatter.formatToParts(date)) {
    if (part.type !== "literal") map[part.type] = part.value;
  }
  return map;
}

/** Splits a UTC ISO instant into the `<input type="date">` / `<input
 * type="time">` strings a user in `timeZone` would see on their wall clock. */
export function isoToZonedDateTime(iso: string, timeZone: string): { date: string; time: string } {
  const parts = partsInZone(new Date(iso), timeZone);
  const hour = parts.hour === "24" ? "00" : parts.hour;
  return {
    date: `${parts.year}-${parts.month}-${parts.day}`,
    time: `${hour}:${parts.minute}`,
  };
}

function timezoneOffsetMs(date: Date, timeZone: string): number {
  const inZone = new Date(date.toLocaleString("en-US", { timeZone }));
  const inUtc = new Date(date.toLocaleString("en-US", { timeZone: "UTC" }));
  return inZone.getTime() - inUtc.getTime();
}

/** Inverse of isoToZonedDateTime: given a date+time the user entered while
 * thinking in `timeZone`, returns the matching UTC ISO instant. */
export function zonedDateTimeToIso(dateStr: string, timeStr: string, timeZone: string): string {
  const naiveUtc = new Date(`${dateStr}T${timeStr}:00Z`);
  // Two-pass offset lookup (same trick as date-fns-tz's zonedTimeToUtc): the
  // zone's offset read at `naiveUtc` is the offset at the WRONG instant, so
  // right around a DST transition it can land on the wrong side of it and
  // be off by exactly one hour. Re-reading the offset at a first-pass guess
  // and applying that instead converges on the correct instant.
  const offset1 = timezoneOffsetMs(naiveUtc, timeZone);
  const guess = new Date(naiveUtc.getTime() - offset1);
  const offset2 = timezoneOffsetMs(guess, timeZone);
  return new Date(naiveUtc.getTime() - offset2).toISOString();
}

/** `YYYY-MM-DD` key for `date` in the *browser's own local calendar day* -
 * used to bucket meetings onto calendar grid cells, which are naturally a
 * local-wall-clock concept (unlike the exact scheduled instant). */
export function localDateKey(date: Date): string {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
}

export function browserTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

/** The two display lines for a scheduled meeting: the time as configured in
 * the meeting's own timezone, and the same instant in the viewer's own
 * browser timezone (identical wording when they happen to match). */
export function meetingTimeLines(
  isoUtc: string,
  meetingTimeZone: string,
  t: (key: string, options?: Record<string, unknown>) => string,
): { configuredLine: string; yourLine: string } {
  const date = new Date(isoUtc);
  const viewerZone = browserTimezone();
  const formatOptions: Intl.DateTimeFormatOptions = { dateStyle: "medium", timeStyle: "short" };
  const configuredTime = new Intl.DateTimeFormat(undefined, { ...formatOptions, timeZone: meetingTimeZone }).format(
    date,
  );
  const yourTime = new Intl.DateTimeFormat(undefined, { ...formatOptions, timeZone: viewerZone }).format(date);
  return {
    configuredLine: t("meetings.configuredTimeLabel", { time: configuredTime, zone: meetingTimeZone }),
    yourLine: t("meetings.yourTimeLabel", { time: yourTime }),
  };
}
