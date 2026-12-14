import { useTranslation } from "react-i18next";

/**
 * "This occurrence" vs "this and all following" choice shown before editing
 * or cancelling a meeting that's part of a recurring series (recurrence_id
 * set). Closing the dialog (backdrop click or the Cancel button) is the
 * implicit third "never mind" option. No generic 3-option confirm component
 * exists in this codebase, so this follows the same office-panel modal
 * pattern as MeetingScheduleModal.tsx / StratoCaptchaModal.tsx rather than
 * introducing a new look.
 */
export function MeetingRecurrenceScopeModal({
  title,
  onChoose,
  onClose,
}: {
  title: string;
  onChoose: (scope: "this" | "following") => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();

  return (
    <div className="office-panel-backdrop" role="presentation" onClick={onClose}>
      <div
        className="office-panel meeting-recurrence-scope-panel"
        role="dialog"
        aria-modal="true"
        style={{ maxWidth: 420 }}
        onClick={(event) => event.stopPropagation()}
      >
        <div className="office-panel-header">
          <div>
            <h2>{t("meetings.recurrenceScopeTitle")}</h2>
            <p className="muted">{title}</p>
          </div>
          <div className="office-panel-actions">
            <button type="button" className="ghost-button" onClick={onClose}>
              {t("common.cancel")}
            </button>
          </div>
        </div>

        <div className="recurrence-scope-choices">
          <button type="button" className="primary-button" onClick={() => onChoose("this")}>
            {t("meetings.recurrenceScopeThis")}
          </button>
          <button type="button" className="ghost-button" onClick={() => onChoose("following")}>
            {t("meetings.recurrenceScopeFollowing")}
          </button>
        </div>
      </div>
    </div>
  );
}
