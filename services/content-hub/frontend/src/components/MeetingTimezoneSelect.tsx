import { useMemo } from "react";

// Small hardcoded fallback for browsers without Intl.supportedValuesOf
// (notably Safari before 17) - covers carbonauten's main timezones plus UTC.
const FALLBACK_TIMEZONES = [
  "Europe/Berlin",
  "Europe/London",
  "UTC",
  "America/New_York",
  "America/Los_Angeles",
  "Asia/Singapore",
];

function listTimezones(): string[] {
  const intlWithSupportedValues = Intl as unknown as {
    supportedValuesOf?: (key: string) => string[];
  };
  try {
    if (typeof intlWithSupportedValues.supportedValuesOf === "function") {
      return intlWithSupportedValues.supportedValuesOf("timeZone");
    }
  } catch {
    // fall through to the hardcoded list
  }
  return FALLBACK_TIMEZONES;
}

export function MeetingTimezoneSelect({
  value,
  onChange,
  id,
}: {
  value: string;
  onChange: (value: string) => void;
  id?: string;
}) {
  const timezones = useMemo(listTimezones, []);
  const options = useMemo(() => {
    if (value && !timezones.includes(value)) {
      return [value, ...timezones];
    }
    return timezones;
  }, [timezones, value]);

  return (
    <select id={id} value={value} onChange={(event) => onChange(event.target.value)}>
      {options.map((zone) => (
        <option key={zone} value={zone}>
          {zone}
        </option>
      ))}
    </select>
  );
}
