import { useState, type KeyboardEvent } from "react";
import { useTranslation } from "react-i18next";

const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

/**
 * Free-text attendee entry as removable chips, reusing the license-chip /
 * license-chip-remove styling already used for M365 license assignment
 * (see M365AdminPage.tsx) rather than inventing a second chip look.
 *
 * Enter, comma or semicolon commits the current draft as a chip; an invalid
 * address is kept in the input and flagged (`is-invalid`) instead of being
 * silently dropped, so the user can fix a typo rather than wonder where
 * their entry went. Backspace on an empty draft removes the last chip.
 */
export function EmailChipInput({
  value,
  onChange,
  placeholder,
}: {
  value: string[];
  onChange: (value: string[]) => void;
  placeholder?: string;
}) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState("");
  const [invalid, setInvalid] = useState(false);

  function commit(raw: string): boolean {
    const email = raw.trim().replace(/[,;]+$/, "");
    if (!email) return true;
    if (!EMAIL_RE.test(email)) {
      setInvalid(true);
      return false;
    }
    if (!value.includes(email)) {
      onChange([...value, email]);
    }
    setDraft("");
    setInvalid(false);
    return true;
  }

  function handleKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Enter" || event.key === "," || event.key === ";") {
      event.preventDefault();
      commit(draft);
      return;
    }
    if (event.key === "Backspace" && draft === "" && value.length > 0) {
      onChange(value.slice(0, -1));
    }
  }

  function handleBlur() {
    if (draft.trim()) commit(draft);
  }

  function removeChip(email: string) {
    onChange(value.filter((entry) => entry !== email));
  }

  return (
    <div className="email-chip-input-wrapper">
      {value.length > 0 ? (
        <ul className="license-chip-list">
          {value.map((email) => (
            <li key={email} className="license-chip">
              {email}
              <button
                type="button"
                className="license-chip-remove"
                onClick={() => removeChip(email)}
                title={t("meetings.removeAttendee")}
              >
                ×
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      <input
        type="text"
        className={`email-chip-input${invalid ? " is-invalid" : ""}`}
        value={draft}
        onChange={(event) => {
          setDraft(event.target.value);
          setInvalid(false);
        }}
        onKeyDown={handleKeyDown}
        onBlur={handleBlur}
        placeholder={placeholder}
      />
      {invalid ? <span className="error-text">{t("meetings.attendeesInvalidEmail")}</span> : null}
    </div>
  );
}
