import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  clearStratoAutomationConfig,
  createImapAccount,
  createStratoMailboxAutomated,
  deleteImapAccount,
  deleteStratoMailboxAutomated,
  draftImapMailReply,
  fetchAiStatus,
  fetchImapAccounts,
  fetchImapFolders,
  fetchImapMessage,
  fetchImapMessages,
  fetchStratoAutomationStatus,
  fetchStratoMailboxes,
  imapAttachmentDownloadUrl,
  replyImapMail,
  resumeStratoMailboxCaptcha,
  resumeStratoMailboxDeleteCaptcha,
  resumeStratoMailboxesCaptcha,
  saveStratoAutomationConfig,
  saveStratoKnownDomains,
  sendImapMail,
  testImapAccount,
  StratoAutomationApiError,
  summarizeImapMessage,
  translateImapMailMessage,
  updateImapAccount,
  type ImapAccount,
  type ImapFolder,
  type ImapMailMessage,
  type ImapMailSummary,
  type ImapMailTranslation,
  type StratoAutomationResult,
  type StratoAutomationStatus,
  type StratoMailboxListing,
} from "../api/client";
import { EmailBodyFrame } from "../components/EmailBodyFrame";
import { EmptyState } from "../components/EmptyState";
import { ImapComposeModal } from "../components/ImapComposeModal";
import { LoadingState } from "../components/LoadingState";
import { StratoCaptchaModal } from "../components/StratoCaptchaModal";
import { useAuth } from "../hooks/useAuth";
import { usePermissions } from "../hooks/usePermissions";

function replySubjectPrefill(subject: string): string {
  return /^\s*re\s*:/i.test(subject) ? subject : `Re: ${subject}`;
}

function formatDateTime(iso: string | null | undefined, locale: string): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat(locale, {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

// Strato is the provider this page is built for, so its settings are the
// form's defaults: connecting a mailbox only needs address + password.
const STRATO_IMAP_HOST = "imap.strato.de";
const STRATO_IMAP_PORT = "993";
const DEFAULT_FOLDER = "INBOX";
const SELECTED_ACCOUNT_KEY = "imapMail.selectedAccountId";

type AccountStatus = { state: "checking" | "ok" | "failed"; reason?: string; message?: string };

// Reason codes from POST /accounts/{id}/test, mapped to page-specific texts.
const STATUS_REASON_KEYS: Record<string, string> = {
  imap_login_failed: "imapMail.statusLoginFailed",
  imap_connect_failed: "imapMail.statusConnectFailed",
  imap_folder_not_found: "imapMail.statusFolderMissing",
};

function selectedAccountStorageKey(userEmail: string): string {
  return `${SELECTED_ACCOUNT_KEY}:${userEmail.trim().toLowerCase()}`;
}

function readStoredAccountId(userEmail: string): string {
  try {
    return window.localStorage.getItem(selectedAccountStorageKey(userEmail)) || "";
  } catch {
    return "";
  }
}

function mailboxLocalPart(address: string): string {
  return address.trim().toLowerCase().split("@")[0] || "";
}

function canSeeInfoMailboxes(userEmail: string): boolean {
  const local = mailboxLocalPart(userEmail);
  return local === "christoph.hiemer" || local === "torsten.becker";
}

function mailboxKind(account: ImapAccount, userEmail: string): "own" | "info" | "other" {
  // Always classify from the signed-in address. Role preview still talks to
  // the backend as the real IT-Master, so a server-side "kind" or an
  // unfiltered account list must not decide what a previewed role can see.
  const local = mailboxLocalPart(account.username);
  if (local && local === mailboxLocalPart(userEmail)) return "own";
  if (local === "info" && canSeeInfoMailboxes(userEmail)) return "info";
  return "other";
}

function scrollToAccountForm(focusField?: "password" | "username") {
  // After the panel re-renders, bring the connect form into view so a click
  // on "Connect mailbox" / "Update password" never leaves the user hunting
  // for the form further down the page.
  window.setTimeout(() => {
    document.getElementById("imap-account-form")?.scrollIntoView({ behavior: "smooth", block: "start" });
    if (focusField) document.getElementById(`imap-account-${focusField}`)?.focus({ preventScroll: true });
  }, 50);
}

function generatePassword(length = 16): string {
  const chars = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789!@#%^*";
  const bytes = new Uint8Array(length);
  window.crypto.getRandomValues(bytes);
  return Array.from(bytes, (value) => chars[value % chars.length]).join("");
}

export function ImapMailPage() {
  const { t, i18n } = useTranslation();
  const { user } = useAuth();
  const { isItMaster } = usePermissions();
  const [accounts, setAccounts] = useState<ImapAccount[]>([]);
  const [loadingAccounts, setLoadingAccounts] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [showAccountPanel, setShowAccountPanel] = useState(false);
  const [showAllMailboxes, setShowAllMailboxes] = useState(false);
  const [editingAccountId, setEditingAccountId] = useState<string | null>(null);
  const [setupGuideAccountId, setSetupGuideAccountId] = useState<string | null>(null);

  const [stratoStatus, setStratoStatus] = useState<StratoAutomationStatus | null>(null);

  const knownDomains = useMemo(() => {
    const fromAccounts = accounts
      .map((account) => account.username.split("@")[1]?.toLowerCase())
      .filter((domain): domain is string => Boolean(domain));
    const fromConfig = stratoStatus?.domains ?? [];
    return Array.from(new Set([...fromAccounts, ...fromConfig])).sort();
  }, [accounts, stratoStatus]);

  const [label, setLabel] = useState("");
  const [host, setHost] = useState(STRATO_IMAP_HOST);
  const [port, setPort] = useState(STRATO_IMAP_PORT);
  const [useSsl, setUseSsl] = useState(true);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [folder, setFolder] = useState("INBOX");
  const [showSmtpAdvanced, setShowSmtpAdvanced] = useState(false);
  const [showServerSettings, setShowServerSettings] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [accountStatus, setAccountStatus] = useState<Record<string, AccountStatus>>({});
  const [smtpHost, setSmtpHost] = useState("");
  const [smtpPort, setSmtpPort] = useState("");
  const [smtpUseSsl, setSmtpUseSsl] = useState<"" | "true" | "false">("");

  const [selectedAccountId, setSelectedAccountId] = useState("");
  const [folders, setFolders] = useState<ImapFolder[]>([]);
  const [selectedFolder, setSelectedFolder] = useState("");
  const [messages, setMessages] = useState<ImapMailSummary[]>([]);
  const [loadingMessages, setLoadingMessages] = useState(false);
  const [query, setQuery] = useState("");
  const [searchBody, setSearchBody] = useState(false);
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [allFolders, setAllFolders] = useState(false);
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [selectedMessageId, setSelectedMessageId] = useState("");
  const [selectedMessageFolder, setSelectedMessageFolder] = useState("");
  const [detail, setDetail] = useState<ImapMailMessage | null>(null);
  const [mailError, setMailError] = useState("");
  const [composeMode, setComposeMode] = useState<"compose" | "reply" | null>(null);

  const [aiAvailable, setAiAvailable] = useState(false);
  const [summarizing, setSummarizing] = useState(false);
  const [summary, setSummary] = useState("");
  const [summaryError, setSummaryError] = useState("");

  const [replyInstructions, setReplyInstructions] = useState("");
  const [drafting, setDrafting] = useState(false);
  const [replyDraft, setReplyDraft] = useState("");
  const [replyError, setReplyError] = useState("");
  const [replyCopied, setReplyCopied] = useState(false);

  const [translateLanguage, setTranslateLanguage] = useState<"de" | "en" | "zh-CN">("en");
  const [translating, setTranslating] = useState(false);
  const [translation, setTranslation] = useState<ImapMailTranslation | null>(null);
  const [translateError, setTranslateError] = useState("");

  const [stratoBusy, setStratoBusy] = useState(false);
  const [stratoCustomerNumber, setStratoCustomerNumber] = useState("");
  const [stratoPassword, setStratoPassword] = useState("");
  const [editingDomains, setEditingDomains] = useState(false);
  const [domainsInput, setDomainsInput] = useState("");
  const [domainsBusy, setDomainsBusy] = useState(false);
  const [domainsError, setDomainsError] = useState("");
  const [autoLocalPart, setAutoLocalPart] = useState("");
  const [autoDomain, setAutoDomain] = useState("");
  const [autoPassword, setAutoPassword] = useState("");
  const [autoCreating, setAutoCreating] = useState(false);
  const [autoError, setAutoError] = useState("");
  const [autoScreenshot, setAutoScreenshot] = useState<string | null>(null);
  const [autoNotice, setAutoNotice] = useState("");
  const [autoCaptcha, setAutoCaptcha] = useState<{ sessionId: string; imageBase64: string | null } | null>(null);

  // "Postfächer" list (Task 2/3) - the listing scrape itself is unverified
  // against a live account (see _scrape_mailbox_rows() in
  // strato_automation_service.py), and delete is destructive/unverified
  // (see _delete_mailbox() there) - this page's own type-to-confirm field
  // below is a frontend-only safety net on top of the backend's required
  // confirm:true.
  const [mailboxList, setMailboxList] = useState<StratoMailboxListing[] | null>(null);
  const [mailboxListLoading, setMailboxListLoading] = useState(false);
  const [mailboxListError, setMailboxListError] = useState("");
  const [mailboxListCaptcha, setMailboxListCaptcha] = useState<{ sessionId: string; imageBase64: string | null } | null>(
    null,
  );
  const [deletingEmail, setDeletingEmail] = useState<string | null>(null);
  const [deleteConfirmInput, setDeleteConfirmInput] = useState("");
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [deleteError, setDeleteError] = useState("");
  const [deleteNotice, setDeleteNotice] = useState("");
  const [deleteCaptcha, setDeleteCaptcha] = useState<{ sessionId: string; imageBase64: string | null } | null>(null);

  async function reloadAccounts() {
    setLoadingAccounts(true);
    setError("");
    try {
      const list = await fetchImapAccounts();
      setAccounts(list);
      if (list.length === 0 && isItMaster) {
        setShowAccountPanel(true);
      }
      if (!selectedAccountId && list.length > 0) {
        const email = user?.email || "";
        const stored = readStoredAccountId(email);
        const own = list.filter((entry) => mailboxKind(entry, email) === "own");
        const info = list.filter((entry) => mailboxKind(entry, email) === "info");
        const daily = [...own, ...info];
        const storedVisible = daily.some((entry) => entry.id === stored);
        if (daily.length > 0) {
          setSelectedAccountId(storedVisible ? stored : daily[0].id);
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : t("common.error"));
    } finally {
      setLoadingAccounts(false);
    }
  }

  async function reloadStratoStatus() {
    try {
      setStratoStatus(await fetchStratoAutomationStatus());
    } catch {
      setStratoStatus(null);
    }
  }

  useEffect(() => {
    void reloadAccounts();
    if (isItMaster) void reloadStratoStatus();
    void (async () => {
      try {
        setAiAvailable((await fetchAiStatus()).available);
      } catch {
        setAiAvailable(false);
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isItMaster]);

  useEffect(() => {
    if (!isItMaster) {
      setShowAllMailboxes(false);
      setShowAccountPanel(false);
    }
  }, [isItMaster]);

  useEffect(() => {
    if (stratoStatus?.configured && mailboxList === null && !mailboxListLoading) {
      void reloadMailboxList();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stratoStatus?.configured]);

  // Filters are an explicit parameter object (not read from closure) so this
  // stays a stable callback (deps=[t]) while still always using the filter
  // values current at the moment each call site invokes it - the same
  // "only applied when the caller passes it" convention the pre-existing
  // `search` param already uses (toggling a filter checkbox alone doesn't
  // reload; submitting the search form or switching folder/account does).
  const loadMessages = useCallback(
    async (
      accountId: string,
      search = "",
      folderOverride = "",
      filters?: {
        searchBody?: boolean;
        dateFrom?: string;
        dateTo?: string;
        unreadOnly?: boolean;
        allFolders?: boolean;
      },
    ) => {
      if (!accountId) {
        setMessages([]);
        return;
      }
      setLoadingMessages(true);
      setMailError("");
      try {
        setMessages(
          await fetchImapMessages(accountId, {
            top: 30,
            q: search,
            folder: folderOverride,
            searchBody: filters?.searchBody,
            dateFrom: filters?.dateFrom || undefined,
            dateTo: filters?.dateTo || undefined,
            unreadOnly: filters?.unreadOnly,
            allFolders: filters?.allFolders,
          }),
        );
      } catch (err) {
        setMailError(err instanceof Error ? err.message : t("common.error"));
        setMessages([]);
      } finally {
        setLoadingMessages(false);
      }
    },
    [t],
  );

  const currentFilters = useCallback(
    () => ({ searchBody, dateFrom, dateTo, unreadOnly, allFolders }),
    [searchBody, dateFrom, dateTo, unreadOnly, allFolders],
  );

  useEffect(() => {
    setSelectedFolder("");
    setFolders([]);
    if (!selectedAccountId) return;
    try {
      window.localStorage.setItem(selectedAccountStorageKey(user?.email || ""), selectedAccountId);
    } catch {
      // Private mode / blocked storage: just don't remember the choice.
    }
    // Pre-select the account's configured default folder once the list
    // loads, so the dropdown doesn't silently show "whatever the server
    // listed first" while selectedFolder (sent to the API) stays "".
    const account = accounts.find((entry) => entry.id === selectedAccountId);
    void fetchImapFolders(selectedAccountId)
      .then((list) => {
        setFolders(list);
        setSelectedFolder(account?.folder || "INBOX");
      })
      .catch(() => setFolders([]));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedAccountId]);

  useEffect(() => {
    setSelectedMessageId("");
    setSelectedMessageFolder("");
    setDetail(null);
    setSummary("");
    setSummaryError("");
    setQuery("");
    void loadMessages(selectedAccountId, "", selectedFolder, currentFilters());
    // currentFilters() is intentionally not in the dep list - same
    // suppressed-exhaustive-deps convention as elsewhere in this effect
    // (see `query`, also reset above): switching account/folder re-applies
    // whatever filters are currently set, but toggling a filter checkbox by
    // itself doesn't re-trigger this effect.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedAccountId, selectedFolder, loadMessages]);

  // Opening the management panel re-checks every saved mailbox once, so a
  // password changed in Strato webmail shows up as "failed" right here
  // instead of as a vague error the next time someone opens the inbox.
  useEffect(() => {
    if (!showAccountPanel || accounts.length === 0) return;
    for (const account of accounts) {
      if (!accountStatus[account.id]) void handleTestAccount(account.id);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [showAccountPanel, accounts]);

  async function handleCreateAccount(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const smtpPayload = {
        smtp_host: smtpHost.trim() || null,
        smtp_port: smtpPort.trim() ? Number(smtpPort) : null,
        smtp_use_ssl: smtpUseSsl === "" ? null : smtpUseSsl === "true",
      };
      // Label is optional in the form: the address itself is the most
      // recognisable name for a mailbox, so fall back to it.
      const cleanUsername = username.trim();
      const effectiveLabel = label.trim() || cleanUsername;
      const account = editingAccountId
        ? await updateImapAccount(editingAccountId, {
            label: effectiveLabel,
            host: host.trim(),
            port: Number(port) || 993,
            use_ssl: useSsl,
            username: cleanUsername,
            password,
            folder,
            ...smtpPayload,
          })
        : await createImapAccount({
            label: effectiveLabel,
            host: host.trim(),
            port: Number(port) || 993,
            use_ssl: useSsl,
            username: cleanUsername,
            password,
            folder,
            ...smtpPayload,
          });
      setNotice(
        editingAccountId
          ? t("imapMail.accountUpdated", { label: account.label })
          : t("imapMail.accountCreated", { label: account.label }),
      );
      resetAccountForm();
      setAccountStatus((current) => ({ ...current, [account.id]: { state: "ok" } }));
      await reloadAccounts();
      setSelectedAccountId(account.id);
      setShowAccountPanel(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("common.error"));
    } finally {
      setBusy(false);
    }
  }

  function handleEditAccount(account: ImapAccount, focusPassword = false) {
    setEditingAccountId(account.id);
    setLabel(account.label);
    setHost(account.host);
    setPort(String(account.port));
    setUseSsl(account.use_ssl);
    setUsername(account.username);
    setPassword("");
    setFolder(account.folder);
    setSmtpHost(account.smtp_host || "");
    setSmtpPort(account.smtp_port ? String(account.smtp_port) : "");
    setSmtpUseSsl(account.smtp_use_ssl === null ? "" : account.smtp_use_ssl ? "true" : "false");
    const hasSmtpOverride = Boolean(account.smtp_host || account.smtp_port || account.smtp_use_ssl !== null);
    setShowSmtpAdvanced(hasSmtpOverride);
    setShowServerSettings(
      hasSmtpOverride ||
        account.host !== STRATO_IMAP_HOST ||
        String(account.port) !== STRATO_IMAP_PORT ||
        !account.use_ssl ||
        (account.folder || DEFAULT_FOLDER) !== DEFAULT_FOLDER,
    );
    setShowPassword(false);
    setError("");
    setNotice("");
    setShowAccountPanel(true);
    scrollToAccountForm(focusPassword ? "password" : undefined);
  }

  function resetAccountForm() {
    setEditingAccountId(null);
    setLabel("");
    setHost(STRATO_IMAP_HOST);
    setPort(STRATO_IMAP_PORT);
    setUseSsl(true);
    setUsername("");
    setPassword("");
    setShowPassword(false);
    setFolder(DEFAULT_FOLDER);
    setSmtpHost("");
    setSmtpPort("");
    setSmtpUseSsl("");
    setShowSmtpAdvanced(false);
    setShowServerSettings(false);
  }

  function handleCancelEdit() {
    resetAccountForm();
  }

  function openConnectForm() {
    if (editingAccountId) resetAccountForm();
    setShowAccountPanel(true);
    scrollToAccountForm("username");
  }

  async function handleTestAccount(accountId: string) {
    setAccountStatus((current) => ({ ...current, [accountId]: { state: "checking" } }));
    try {
      const result = await testImapAccount(accountId);
      setAccountStatus((current) => ({
        ...current,
        [accountId]: result.ok
          ? { state: "ok" }
          : {
              state: "failed",
              reason: result.error || "",
              message: t(STATUS_REASON_KEYS[result.error || ""] || "imapMail.statusFailed"),
            },
      }));
    } catch (err) {
      setAccountStatus((current) => ({
        ...current,
        [accountId]: { state: "failed", message: err instanceof Error ? err.message : t("common.error") },
      }));
    }
  }

  async function handleDeleteAccount(accountId: string, accountLabel: string) {
    if (!window.confirm(t("imapMail.confirmDeleteAccount", { label: accountLabel }))) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await deleteImapAccount(accountId);
      setNotice(t("imapMail.accountDeleted", { label: accountLabel }));
      if (selectedAccountId === accountId) {
        setSelectedAccountId("");
        setMessages([]);
        setDetail(null);
      }
      if (editingAccountId === accountId) {
        handleCancelEdit();
      }
      await reloadAccounts();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("common.error"));
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveStratoConfig(event: FormEvent) {
    event.preventDefault();
    setStratoBusy(true);
    setError("");
    setNotice("");
    try {
      await saveStratoAutomationConfig({ customer_number: stratoCustomerNumber, password: stratoPassword });
      setStratoPassword("");
      setNotice(t("imapMail.autoConfigSaved"));
      await reloadStratoStatus();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("common.error"));
    } finally {
      setStratoBusy(false);
    }
  }

  async function handleClearStratoConfig() {
    if (!window.confirm(t("imapMail.autoConfirmClearConfig"))) return;
    setStratoBusy(true);
    setError("");
    setNotice("");
    try {
      await clearStratoAutomationConfig();
      setStratoCustomerNumber("");
      setNotice(t("imapMail.autoConfigCleared"));
      await reloadStratoStatus();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("common.error"));
    } finally {
      setStratoBusy(false);
    }
  }

  async function handleSaveDomains(event: FormEvent) {
    event.preventDefault();
    setDomainsBusy(true);
    setDomainsError("");
    try {
      const status = await saveStratoKnownDomains(domainsInput);
      setStratoStatus(status);
      setDomainsInput(status.domains_raw);
      setEditingDomains(false);
    } catch (err) {
      setDomainsError(err instanceof Error ? err.message : t("common.error"));
    } finally {
      setDomainsBusy(false);
    }
  }

  // Automation only creates the mailbox at Strato - immediately connect it
  // here too with the same credentials so it's usable right away. This
  // second step can fail independently of the first (e.g. a brand-new
  // mailbox not yet reachable over IMAP for a minute or two), so it gets
  // its own try/catch: a failure here must say the mailbox already exists
  // at Strato, not look like the whole thing failed - otherwise the
  // obvious next move (retrying "Automatisch anlegen") would hit Strato
  // with an address that's already taken. Shared by the direct-success
  // path and the CAPTCHA-resume path below, since both end up with the
  // same just-created mailbox to connect.
  async function finishAutomatedMailbox(result: StratoAutomationResult) {
    try {
      await createImapAccount({
        label: result.email,
        host: "imap.strato.de",
        port: 993,
        use_ssl: true,
        username: result.email,
        password: autoPassword,
        folder: "INBOX",
      });
      setAutoNotice(t("imapMail.autoCreateSuccess", { email: result.email }));
      setAutoLocalPart("");
      setAutoDomain("");
      setAutoPassword("");
      await reloadAccounts();
    } catch (connectErr) {
      setAutoError(
        t("imapMail.autoCreatedButConnectFailed", {
          email: result.email,
          error: connectErr instanceof Error ? connectErr.message : t("common.error"),
        }),
      );
      setLabel(result.email);
      setUsername(result.email);
      setPassword(autoPassword);
    }
  }

  async function handleAutomatedCreate(event: FormEvent) {
    event.preventDefault();
    setAutoCreating(true);
    setAutoError("");
    setAutoScreenshot(null);
    setAutoNotice("");
    try {
      const outcome = await createStratoMailboxAutomated({
        local_part: autoLocalPart,
        domain: autoDomain,
        password: autoPassword,
      });
      if (outcome.status === "captcha_required") {
        setAutoCaptcha({ sessionId: outcome.session_id, imageBase64: outcome.captcha_image_base64 });
        return;
      }
      await finishAutomatedMailbox(outcome);
    } catch (err) {
      if (err instanceof StratoAutomationApiError) {
        setAutoError(err.message);
        setAutoScreenshot(err.screenshotBase64);
      } else {
        setAutoError(err instanceof Error ? err.message : t("common.error"));
      }
    } finally {
      setAutoCreating(false);
    }
  }

  async function handleAutoCaptchaSubmit(code: string) {
    if (!autoCaptcha) return;
    try {
      const result = await resumeStratoMailboxCaptcha(autoCaptcha.sessionId, code);
      setAutoCaptcha(null);
      await finishAutomatedMailbox(result);
    } catch (err) {
      // resume_login() always consumes the pending browser session server-side,
      // success or failure (see strato_login_session.py) - a rejected CAPTCHA
      // is therefore just as terminal as any other failure here, there is no
      // live session left to retry into. Close the dialog and surface every
      // failure the same way handleAutomatedCreate does, with the debug
      // screenshot, instead of leaving it trapped as unreadable text (and an
      // unusable "retry") inside the modal.
      setAutoCaptcha(null);
      if (err instanceof StratoAutomationApiError) {
        setAutoError(err.message);
        setAutoScreenshot(err.screenshotBase64);
      } else {
        setAutoError(err instanceof Error ? err.message : t("common.error"));
      }
    } finally {
      setAutoCreating(false);
    }
  }

  function handleAutoCaptchaCancel() {
    setAutoCaptcha(null);
    setAutoCreating(false);
  }

  // "Postfächer" list (Task 2) - loads the mailbox list scraped from the
  // Strato panel. See the StratoMailboxListing comment in api/client.ts:
  // this scrape is unverified against a live account, so an empty or
  // odd-looking result here is expected until someone checks it against
  // the real DOM.
  async function reloadMailboxList() {
    setMailboxListLoading(true);
    setMailboxListError("");
    try {
      const outcome = await fetchStratoMailboxes();
      if (outcome.status === "captcha_required") {
        setMailboxListCaptcha({ sessionId: outcome.session_id, imageBase64: outcome.captcha_image_base64 });
        return;
      }
      setMailboxList(outcome.mailboxes);
    } catch (err) {
      if (err instanceof StratoAutomationApiError) {
        setMailboxListError(err.message);
      } else {
        setMailboxListError(err instanceof Error ? err.message : t("common.error"));
      }
    } finally {
      setMailboxListLoading(false);
    }
  }

  async function handleMailboxListCaptchaSubmit(code: string) {
    if (!mailboxListCaptcha) return;
    try {
      const mailboxes = await resumeStratoMailboxesCaptcha(mailboxListCaptcha.sessionId, code);
      setMailboxListCaptcha(null);
      setMailboxList(mailboxes);
    } catch (err) {
      setMailboxListCaptcha(null);
      if (err instanceof StratoAutomationApiError) {
        setMailboxListError(err.message);
      } else {
        setMailboxListError(err instanceof Error ? err.message : t("common.error"));
      }
    } finally {
      setMailboxListLoading(false);
    }
  }

  function handleMailboxListCaptchaCancel() {
    setMailboxListCaptcha(null);
    setMailboxListLoading(false);
  }

  // Delete (Task 3) - destructive and irreversible in reality; the backend
  // requires confirm:true (see deleteStratoMailboxAutomated() in
  // api/client.ts) and this page additionally only enables the delete
  // button once the user has typed the exact address into
  // deleteConfirmInput - a standard "type to confirm" pattern, purely a
  // frontend safety net on top of the backend's own enforcement.
  function startDeleteMailbox(email: string) {
    setDeletingEmail(email);
    setDeleteConfirmInput("");
    setDeleteError("");
    setDeleteNotice("");
  }

  function cancelDeleteMailbox() {
    setDeletingEmail(null);
    setDeleteConfirmInput("");
    setDeleteError("");
  }

  async function finishMailboxDelete(email: string) {
    setDeleteNotice(t("imapMail.mailboxListDeleteSuccess", { email }));
    setDeletingEmail(null);
    setDeleteConfirmInput("");
    await reloadMailboxList();
  }

  async function handleConfirmDeleteMailbox() {
    if (!deletingEmail || deleteConfirmInput.trim() !== deletingEmail) return;
    setDeleteBusy(true);
    setDeleteError("");
    try {
      const outcome = await deleteStratoMailboxAutomated(deletingEmail);
      if (outcome.status === "captcha_required") {
        setDeleteCaptcha({ sessionId: outcome.session_id, imageBase64: outcome.captcha_image_base64 });
        return;
      }
      await finishMailboxDelete(outcome.email_address);
    } catch (err) {
      if (err instanceof StratoAutomationApiError) {
        setDeleteError(err.message);
      } else {
        setDeleteError(err instanceof Error ? err.message : t("common.error"));
      }
    } finally {
      setDeleteBusy(false);
    }
  }

  async function handleDeleteCaptchaSubmit(code: string) {
    if (!deleteCaptcha) return;
    try {
      const result = await resumeStratoMailboxDeleteCaptcha(deleteCaptcha.sessionId, code);
      setDeleteCaptcha(null);
      await finishMailboxDelete(result.email_address);
    } catch (err) {
      setDeleteCaptcha(null);
      if (err instanceof StratoAutomationApiError) {
        setDeleteError(err.message);
      } else {
        setDeleteError(err instanceof Error ? err.message : t("common.error"));
      }
    } finally {
      setDeleteBusy(false);
    }
  }

  function handleDeleteCaptchaCancel() {
    setDeleteCaptcha(null);
    setDeleteBusy(false);
  }

  async function handleSelectMessage(messageId: string) {
    // A result's own `folder` (set when all_folders search was used) is the
    // folder that actually contains it - a UID is only unique within one
    // folder, so the toolbar's selectedFolder can't be trusted here once
    // results are merged from several folders.
    const folderForMessage = messages.find((item) => item.id === messageId)?.folder || selectedFolder;
    setSelectedMessageId(messageId);
    setSelectedMessageFolder(folderForMessage);
    setDetail(null);
    setMailError("");
    setSummary("");
    setSummaryError("");
    setReplyDraft("");
    setReplyError("");
    setReplyInstructions("");
    setReplyCopied(false);
    setTranslation(null);
    setTranslateError("");
    try {
      setDetail(await fetchImapMessage(selectedAccountId, messageId, folderForMessage));
    } catch (err) {
      setMailError(err instanceof Error ? err.message : t("common.error"));
    }
  }

  function currentUiLanguage(): "de" | "en" | "zh-CN" {
    return (["de", "en", "zh-CN"].includes(i18n.language) ? i18n.language : "de") as "de" | "en" | "zh-CN";
  }

  async function handleSummarize() {
    if (!selectedAccountId || !selectedMessageId) return;
    setSummarizing(true);
    setSummaryError("");
    try {
      setSummary(
        await summarizeImapMessage(selectedAccountId, selectedMessageId, currentUiLanguage(), selectedMessageFolder),
      );
    } catch (err) {
      setSummaryError(err instanceof Error ? err.message : t("common.error"));
    } finally {
      setSummarizing(false);
    }
  }

  async function handleDraftReply() {
    if (!selectedAccountId || !selectedMessageId) return;
    setDrafting(true);
    setReplyError("");
    setReplyCopied(false);
    try {
      setReplyDraft(
        await draftImapMailReply(selectedAccountId, selectedMessageId, {
          instructions: replyInstructions,
          language: currentUiLanguage(),
          folder: selectedMessageFolder,
        }),
      );
    } catch (err) {
      setReplyError(err instanceof Error ? err.message : t("common.error"));
    } finally {
      setDrafting(false);
    }
  }

  async function handleCopyReply() {
    try {
      await navigator.clipboard.writeText(replyDraft);
      setReplyCopied(true);
    } catch {
      // Clipboard access can be blocked by the browser - the draft is still
      // visible to select/copy manually, so this is a silent no-op.
    }
  }

  async function handleTranslate() {
    if (!selectedAccountId || !selectedMessageId) return;
    setTranslating(true);
    setTranslateError("");
    try {
      setTranslation(
        await translateImapMailMessage(selectedAccountId, selectedMessageId, translateLanguage, selectedMessageFolder),
      );
    } catch (err) {
      setTranslateError(err instanceof Error ? err.message : t("common.error"));
    } finally {
      setTranslating(false);
    }
  }

  async function handleSendCompose(payload: { to: string[]; cc: string[]; subject: string; body: string }) {
    if (!selectedAccountId) throw new Error(t("common.error"));
    await sendImapMail(selectedAccountId, {
      to: payload.to,
      cc: payload.cc,
      subject: payload.subject,
      bodyText: payload.body,
    });
    setNotice(t("imapMail.composeSentNotice"));
  }

  async function handleSendReply(payload: { to: string[]; cc: string[]; subject: string; body: string }) {
    if (!selectedAccountId || !selectedMessageId) throw new Error(t("common.error"));
    await replyImapMail(selectedAccountId, selectedMessageId, {
      bodyText: payload.body,
      to: payload.to,
      cc: payload.cc,
      subject: payload.subject,
      folder: selectedMessageFolder,
    });
    setNotice(t("imapMail.composeSentNotice"));
  }

  const unreadCount = messages.filter((message) => !message.is_read).length;
  const userEmail = user?.email || "";
  const ownAccounts = accounts.filter((account) => mailboxKind(account, userEmail) === "own");
  const infoAccounts = accounts.filter((account) => mailboxKind(account, userEmail) === "info");
  const otherAccounts = accounts.filter((account) => mailboxKind(account, userEmail) === "other");
  // Default inbox is own mailboxes, plus info@ only for Christoph and Torsten.
  // Other mailboxes stay behind the explicit IT-Master control, including when
  // the real session is IT-Master but the UI is previewing another role.
  const visibleAccounts =
    isItMaster && showAllMailboxes ? accounts : [...ownAccounts, ...infoAccounts];
  const visibleAccountIds = visibleAccounts.map((account) => account.id).join(",");
  const selectedAccount = accounts.find((account) => account.id === selectedAccountId) || null;

  useEffect(() => {
    const ids = visibleAccountIds ? visibleAccountIds.split(",") : [];
    if (ids.length === 0) {
      if (selectedAccountId) setSelectedAccountId("");
      return;
    }
    if (!ids.includes(selectedAccountId)) {
      setSelectedAccountId(ids[0]);
    }
  }, [visibleAccountIds, selectedAccountId]);

  function renderMailboxGroup(title: string, group: ImapAccount[]) {
    if (group.length === 0) return null;
    return (
      <div className="imap-mailbox-group">
        <p className="imap-mailbox-group-label">{title}</p>
        <div className="imap-mailbox-chips">
          {group.map((account) => (
            <button
              key={account.id}
              type="button"
              className={account.id === selectedAccountId ? "imap-mailbox-chip is-selected" : "imap-mailbox-chip"}
              onClick={() => setSelectedAccountId(account.id)}
            >
              {account.username}
            </button>
          ))}
        </div>
      </div>
    );
  }

  return (
    <section className="page">
      {autoCaptcha ? (
        <StratoCaptchaModal
          imageBase64={autoCaptcha.imageBase64}
          onSubmit={handleAutoCaptchaSubmit}
          onCancel={handleAutoCaptchaCancel}
        />
      ) : null}

      {composeMode === "compose" ? (
        <ImapComposeModal
          mode="compose"
          fromAddress={selectedAccount?.username || ""}
          onSend={handleSendCompose}
          onClose={() => setComposeMode(null)}
        />
      ) : null}
      {composeMode === "reply" && detail ? (
        <ImapComposeModal
          mode="reply"
          fromAddress={selectedAccount?.username || ""}
          initialTo={detail.from.email}
          initialSubject={replySubjectPrefill(detail.subject)}
          initialBody={replyDraft}
          onSend={handleSendReply}
          onClose={() => setComposeMode(null)}
        />
      ) : null}

      <header className="page-header row-header">
        <div>
          <h1>{t("imapMail.title")}</h1>
          <p className="muted">{t("imapMail.subtitle")}</p>
        </div>
        <div className="row-actions">
          <button
            type="button"
            className="primary-button"
            disabled={!selectedAccountId}
            onClick={() => setComposeMode("compose")}
          >
            {t("imapMail.composeButton")}
          </button>
          {isItMaster ? (
            <>
              <button type="button" className="ghost-button" onClick={openConnectForm}>
                {t("imapMail.connectButton")}
              </button>
              <button type="button" className="ghost-button" onClick={() => setShowAccountPanel((value) => !value)}>
                {showAccountPanel ? t("imapMail.hideAccounts") : t("imapMail.manageAccounts")}
              </button>
            </>
          ) : null}
        </div>
      </header>

      {error ? <p className="error-text">{error}</p> : null}
      {notice ? (
        <p className="success-text" role="status">
          {notice}
        </p>
      ) : null}

      {loadingAccounts ? <LoadingState /> : null}

      {!loadingAccounts && isItMaster && showAccountPanel ? (
        <>
          {accounts.length > 0 ? (
            <div className="integration-connect-block">
              <div className="integration-connect-header">
                <strong>{t("imapMail.connectedAccounts")}</strong>
              </div>
              <div className="list-stack">
                {accounts.map((account) => (
                  <article key={account.id} className="list-card">
                    <div>
                      <h2>
                        {account.label}{" "}
                        {accountStatus[account.id] ? (
                          <span
                            className={
                              accountStatus[account.id].state === "ok"
                                ? "integration-badge integration-badge-connected"
                                : accountStatus[account.id].state === "failed"
                                  ? "integration-badge integration-badge-error"
                                  : "integration-badge"
                            }
                          >
                            {accountStatus[account.id].state === "ok"
                              ? t("imapMail.statusOk")
                              : accountStatus[account.id].state === "failed"
                                ? t("imapMail.statusFailed")
                                : t("imapMail.statusChecking")}
                          </span>
                        ) : null}
                      </h2>
                      <p className="muted">
                        {account.label !== account.username ? `${account.username} · ` : ""}
                        {account.host}:{account.port} · {account.folder}
                      </p>
                      {accountStatus[account.id]?.state === "failed" ? (
                        <div className="imap-account-problem" role="alert">
                          <p className="error-text">{accountStatus[account.id].message}</p>
                          {accountStatus[account.id].reason === "imap_login_failed" ? (
                            <>
                              <p className="muted">{t("imapMail.passwordChangedHint")}</p>
                              <button
                                type="button"
                                className="primary-button"
                                onClick={() => handleEditAccount(account, true)}
                              >
                                {t("imapMail.updatePassword")}
                              </button>
                            </>
                          ) : null}
                        </div>
                      ) : null}
                      {setupGuideAccountId === account.id ? (
                        <div className="setup-guide">
                          <h3>{t("imapMail.setupGuideTitle", { email: account.username })}</h3>
                          <p className="muted">{t("imapMail.setupGuideIntro")}</p>
                          <p>
                            <strong>{t("imapMail.setupGuideServerTitle")}:</strong>
                            <br />
                            {t("imapMail.setupGuideImapLabel")}: {account.host}:{account.port} (SSL/TLS)
                            <br />
                            {t("imapMail.setupGuideSmtpLabel")}: {t("imapMail.setupGuideSmtpValue")}
                            <br />
                            {t("imapMail.setupGuideCredentialsNote", { username: account.username })}
                          </p>
                          <p>
                            <strong>{t("imapMail.setupGuideAppleMailTitle")}:</strong>{" "}
                            {t("imapMail.setupGuideAppleMailSteps", { email: account.username })}
                          </p>
                          <p>
                            <strong>{t("imapMail.setupGuideIphoneTitle")}:</strong>{" "}
                            {t("imapMail.setupGuideIphoneSteps")}
                          </p>
                          <p>
                            <strong>{t("imapMail.setupGuideOutlookTitle")}:</strong>{" "}
                            {t("imapMail.setupGuideOutlookSteps")}
                          </p>
                        </div>
                      ) : null}
                    </div>
                    <div className="list-card-actions">
                      <button
                        type="button"
                        className="ghost-button"
                        disabled={accountStatus[account.id]?.state === "checking"}
                        onClick={() => void handleTestAccount(account.id)}
                      >
                        {t("imapMail.testAccount")}
                      </button>
                      <button
                        type="button"
                        className="ghost-button"
                        onClick={() => setSetupGuideAccountId(setupGuideAccountId === account.id ? null : account.id)}
                      >
                        {t("imapMail.setupGuideToggle")}
                      </button>
                      <button type="button" className="ghost-button" disabled={busy} onClick={() => handleEditAccount(account)}>
                        {t("imapMail.editAccount")}
                      </button>
                      <button
                        type="button"
                        className="ghost-button danger"
                        disabled={busy}
                        onClick={() => void handleDeleteAccount(account.id, account.label)}
                      >
                        {t("imapMail.deleteAccount")}
                      </button>
                    </div>
                  </article>
                ))}
              </div>
            </div>
          ) : null}

          <div className="integration-connect-block" id="imap-account-form">
            <div className="integration-connect-header">
              <strong>{editingAccountId ? t("imapMail.editTitle") : t("imapMail.createTitle")}</strong>
            </div>
            <p className="muted">{editingAccountId ? t("imapMail.editHint") : t("imapMail.createHint")}</p>
            <form className="entra-setup-form" onSubmit={(event) => void handleCreateAccount(event)}>
              <label>
                {t("imapMail.emailAddress")}
                <input
                  id="imap-account-username"
                  type="email"
                  value={username}
                  onChange={(event) => setUsername(event.target.value)}
                  placeholder="vorname.nachname@elphen.ag"
                  required
                  autoComplete="off"
                  spellCheck={false}
                />
              </label>
              <label>
                {t("imapMail.password")}
                <div className="row-actions imap-password-row">
                  <input
                    id="imap-account-password"
                    type={showPassword ? "text" : "password"}
                    value={password}
                    onChange={(event) => setPassword(event.target.value)}
                    placeholder={editingAccountId ? t("imapMail.passwordKeep") : t("imapMail.passwordPlaceholder")}
                    required={!editingAccountId}
                    autoComplete="new-password"
                  />
                  <button
                    type="button"
                    className="ghost-button"
                    aria-pressed={showPassword}
                    onClick={() => setShowPassword((value) => !value)}
                  >
                    {showPassword ? t("imapMail.hidePassword") : t("imapMail.showPassword")}
                  </button>
                </div>
              </label>
              <label>
                {t("imapMail.labelOptional")}
                <input
                  value={label}
                  onChange={(event) => setLabel(event.target.value)}
                  placeholder={username.trim() || t("imapMail.labelPlaceholder")}
                  autoComplete="off"
                />
              </label>

              {!showServerSettings ? (
                <p className="muted">{t("imapMail.stratoDefaultsNote")}</p>
              ) : null}
              <button
                type="button"
                className="ghost-button"
                aria-expanded={showServerSettings}
                onClick={() => setShowServerSettings((value) => !value)}
              >
                {showServerSettings ? t("imapMail.serverSettingsHide") : t("imapMail.serverSettingsShow")}
              </button>

              {showServerSettings ? (
                <>
              <div className="row-actions">
                <label>
                  {t("imapMail.host")}
                  <input
                    value={host}
                    onChange={(event) => setHost(event.target.value)}
                    placeholder="imap.strato.de"
                    required
                    autoComplete="off"
                  />
                </label>
                <label>
                  {t("imapMail.port")}
                  <input
                    type="number"
                    value={port}
                    onChange={(event) => setPort(event.target.value)}
                    min={1}
                    max={65535}
                    required
                  />
                </label>
              </div>
              <label className="checkbox-row">
                <input type="checkbox" checked={useSsl} onChange={(event) => setUseSsl(event.target.checked)} />
                {t("imapMail.useSsl")}
              </label>
              <label>
                {t("imapMail.folder")}
                <input value={folder} onChange={(event) => setFolder(event.target.value)} placeholder="INBOX" />
              </label>

              <button
                type="button"
                className="ghost-button"
                onClick={() => setShowSmtpAdvanced((value) => !value)}
              >
                {showSmtpAdvanced ? t("imapMail.smtpAdvancedHide") : t("imapMail.smtpAdvancedShow")}
              </button>
              {showSmtpAdvanced ? (
                <>
                  <p className="muted">{t("imapMail.smtpAdvancedHint")}</p>
                  <div className="row-actions">
                    <label>
                      {t("imapMail.smtpHost")}
                      <input
                        value={smtpHost}
                        onChange={(event) => setSmtpHost(event.target.value)}
                        placeholder="smtp.strato.de"
                        autoComplete="off"
                      />
                    </label>
                    <label>
                      {t("imapMail.smtpPort")}
                      <input
                        type="number"
                        value={smtpPort}
                        onChange={(event) => setSmtpPort(event.target.value)}
                        min={1}
                        max={65535}
                        placeholder="465"
                      />
                    </label>
                  </div>
                  <label>
                    {t("imapMail.smtpUseSsl")}
                    <select
                      value={smtpUseSsl}
                      onChange={(event) => setSmtpUseSsl(event.target.value as "" | "true" | "false")}
                    >
                      <option value="">{t("imapMail.smtpUseSslAuto")}</option>
                      <option value="true">{t("imapMail.smtpUseSslYes")}</option>
                      <option value="false">{t("imapMail.smtpUseSslNo")}</option>
                    </select>
                  </label>
                </>
              ) : null}
                </>
              ) : null}

              <p className="muted">{t("imapMail.testHint")}</p>
              <div className="row-actions">
                <button type="submit" className="primary-button" disabled={busy}>
                  {busy
                    ? t("imapMail.testing")
                    : editingAccountId
                      ? t("imapMail.saveAccount")
                      : t("imapMail.createAccount")}
                </button>
                {editingAccountId ? (
                  <button type="button" className="ghost-button" disabled={busy} onClick={handleCancelEdit}>
                    {t("imapMail.cancelEdit")}
                  </button>
                ) : null}
              </div>
            </form>
          </div>

          {isItMaster ? (
          <details className="integration-connect-block imap-create-section">
            <summary>
              <strong>{t("imapMail.createSectionTitle")}</strong>
              <span className="muted"> — {t("imapMail.createSectionHint")}</span>
            </summary>
          <div className="integration-connect-block">
            <div className="integration-connect-header">
              <strong>{t("imapMail.newMailboxTitle")}</strong>
            </div>
            <p className="muted">{t("imapMail.newMailboxHint")}</p>
            <a
              className="ghost-button link-button"
              href="https://www.strato.de/login"
              target="_blank"
              rel="noreferrer"
            >
              {t("imapMail.openStrato")}
            </a>
          </div>

          <div className="integration-connect-block">
            <div className="integration-connect-header">
              <strong>{t("imapMail.autoTitle")}</strong>
              {stratoStatus ? (
                <span
                  className={
                    stratoStatus.configured ? "integration-badge integration-badge-connected" : "integration-badge"
                  }
                >
                  {stratoStatus.configured ? t("imapMail.autoConfigured") : t("imapMail.autoNotConfigured")}
                </span>
              ) : null}
            </div>
            <p className="warning-text">{t("imapMail.autoWarning")}</p>
            <p className="muted">{t("imapMail.autoHint")}</p>

            {!stratoStatus?.configured ? (
              <form className="entra-setup-form" onSubmit={(event) => void handleSaveStratoConfig(event)}>
                <label>
                  {t("imapMail.autoCustomerNumber")}
                  <input
                    value={stratoCustomerNumber}
                    onChange={(event) => setStratoCustomerNumber(event.target.value)}
                    required
                    autoComplete="off"
                  />
                </label>
                <label>
                  {t("imapMail.autoCustomerPassword")}
                  <input
                    type="password"
                    value={stratoPassword}
                    onChange={(event) => setStratoPassword(event.target.value)}
                    required
                    autoComplete="new-password"
                  />
                </label>
                <button type="submit" className="primary-button" disabled={stratoBusy}>
                  {stratoBusy ? t("common.loading") : t("imapMail.autoSaveConfig")}
                </button>
              </form>
            ) : (
              <>
                <div className="row-actions">
                  <span className="muted">
                    {t("imapMail.autoConfiguredAs", { number: stratoStatus.customer_number })}
                  </span>
                  <button
                    type="button"
                    className="ghost-button danger"
                    disabled={stratoBusy}
                    onClick={() => void handleClearStratoConfig()}
                  >
                    {t("imapMail.autoClearConfig")}
                  </button>
                </div>

                {editingDomains ? (
                  <form className="entra-setup-form" onSubmit={(event) => void handleSaveDomains(event)}>
                    <label>
                      {t("imapMail.autoKnownDomains")}
                      <input
                        value={domainsInput}
                        onChange={(event) => setDomainsInput(event.target.value)}
                        placeholder="elphen.ag, fuckco2.shop"
                        autoComplete="off"
                      />
                    </label>
                    <p className="muted">{t("imapMail.autoKnownDomainsHint")}</p>
                    <p className="muted">
                      {t("imapMail.autoDomainRegistrationNote")}{" "}
                      <a href="https://www.strato.de/login" target="_blank" rel="noreferrer">
                        {t("imapMail.openStrato")}
                      </a>
                    </p>
                    {domainsError ? <p className="error-text">{domainsError}</p> : null}
                    <div className="row-actions">
                      <button type="submit" className="primary-button" disabled={domainsBusy}>
                        {domainsBusy ? t("common.loading") : t("imapMail.autoSaveConfig")}
                      </button>
                      <button
                        type="button"
                        className="ghost-button"
                        disabled={domainsBusy}
                        onClick={() => setEditingDomains(false)}
                      >
                        {t("common.cancel")}
                      </button>
                    </div>
                  </form>
                ) : (
                  <>
                    <div className="row-actions">
                      <span className="muted">
                        {stratoStatus.domains.length > 0
                          ? t("imapMail.autoKnownDomainsList", { domains: stratoStatus.domains.join(", ") })
                          : t("imapMail.autoKnownDomainsNone")}
                      </span>
                      <button
                        type="button"
                        className="ghost-button"
                        onClick={() => {
                          setDomainsInput(stratoStatus.domains_raw);
                          setDomainsError("");
                          setEditingDomains(true);
                        }}
                      >
                        {t("imapMail.autoKnownDomainsEdit")}
                      </button>
                    </div>
                    <p className="muted">
                      {t("imapMail.autoDomainRegistrationNote")}{" "}
                      <a href="https://www.strato.de/login" target="_blank" rel="noreferrer">
                        {t("imapMail.openStrato")}
                      </a>
                    </p>
                  </>
                )}
              </>
            )}
          </div>

          {stratoStatus?.configured ? (
            <div className="integration-connect-block">
              <div className="integration-connect-header">
                <strong>{t("imapMail.autoCreateFormTitle")}</strong>
              </div>
              <p className="muted">{t("imapMail.autoCreateFormHint")}</p>
              <form className="entra-setup-form" onSubmit={(event) => void handleAutomatedCreate(event)}>
                <div className="row-actions">
                  <label>
                    {t("imapMail.autoLocalPartLabel")}
                    <input
                      value={autoLocalPart}
                      onChange={(event) => setAutoLocalPart(event.target.value)}
                      placeholder="sales"
                      required
                      autoComplete="off"
                    />
                  </label>
                  <label>
                    {t("imapMail.domain")}
                    <input
                      value={autoDomain}
                      onChange={(event) => setAutoDomain(event.target.value)}
                      placeholder="elphen.ag"
                      required
                      autoComplete="off"
                      list={knownDomains.length > 0 ? "strato-known-domains" : undefined}
                    />
                    {knownDomains.length > 0 ? (
                      <datalist id="strato-known-domains">
                        {knownDomains.map((domain) => (
                          <option key={domain} value={domain} />
                        ))}
                      </datalist>
                    ) : null}
                  </label>
                </div>
                {autoLocalPart && autoDomain ? (
                  <p className="muted">{t("imapMail.autoCreatePreview", { email: `${autoLocalPart}@${autoDomain}` })}</p>
                ) : null}
                <label>
                  {t("imapMail.password")}
                  <div className="row-actions">
                    <input
                      type="text"
                      value={autoPassword}
                      onChange={(event) => setAutoPassword(event.target.value)}
                      minLength={8}
                      required
                      autoComplete="off"
                    />
                    <button type="button" className="ghost-button" onClick={() => setAutoPassword(generatePassword())}>
                      {t("imapMail.autoGeneratePassword")}
                    </button>
                  </div>
                </label>
                <button type="submit" className="primary-button" disabled={autoCreating}>
                  {autoCreating ? t("imapMail.autoCreating") : t("imapMail.autoCreateButton")}
                </button>
              </form>

              {autoNotice ? <p className="success-text">{autoNotice}</p> : null}
              {autoError ? (
                <div>
                  <p className="error-text">{autoError}</p>
                  {autoScreenshot ? (
                    <details>
                      <summary>{t("imapMail.autoScreenshotLabel")}</summary>
                      <img
                        src={`data:image/png;base64,${autoScreenshot}`}
                        alt=""
                        style={{ maxWidth: "100%", border: "1px solid var(--border, #e4e7ec)", borderRadius: 8 }}
                      />
                    </details>
                  ) : null}
                </div>
              ) : null}
            </div>
          ) : null}

          {stratoStatus?.configured ? (
            <div className="integration-connect-block">
              {mailboxListCaptcha ? (
                <StratoCaptchaModal
                  imageBase64={mailboxListCaptcha.imageBase64}
                  onSubmit={handleMailboxListCaptchaSubmit}
                  onCancel={handleMailboxListCaptchaCancel}
                />
              ) : null}
              {deleteCaptcha ? (
                <StratoCaptchaModal
                  imageBase64={deleteCaptcha.imageBase64}
                  onSubmit={handleDeleteCaptchaSubmit}
                  onCancel={handleDeleteCaptchaCancel}
                />
              ) : null}

              <div className="integration-connect-header">
                <strong>{t("imapMail.mailboxListTitle")}</strong>
                <button
                  type="button"
                  className="ghost-button"
                  disabled={mailboxListLoading}
                  onClick={() => void reloadMailboxList()}
                >
                  {t("imapMail.mailboxListRefresh")}
                </button>
              </div>
              <p className="muted">{t("imapMail.mailboxListHint")}</p>

              {mailboxListError ? <p className="error-text">{mailboxListError}</p> : null}
              {deleteNotice ? <p className="success-text">{deleteNotice}</p> : null}
              {mailboxListLoading ? <p className="muted">{t("imapMail.mailboxListLoading")}</p> : null}

              {!mailboxListLoading && mailboxList && mailboxList.length === 0 ? (
                <p className="muted">{t("imapMail.mailboxListEmpty")}</p>
              ) : null}

              {mailboxList && mailboxList.length > 0 ? (
                <div className="list-stack">
                  {mailboxList.map((mailbox) => (
                    <article key={mailbox.email} className="list-card">
                      <div>
                        <h2>{mailbox.email}</h2>
                      </div>
                      <div className="list-card-actions">
                        {deletingEmail === mailbox.email ? (
                          <div className="row-actions">
                            <label>
                              {t("imapMail.mailboxListDeleteConfirmLabel", { email: mailbox.email })}
                              <input
                                value={deleteConfirmInput}
                                onChange={(event) => setDeleteConfirmInput(event.target.value)}
                                placeholder={t("imapMail.mailboxListDeleteConfirmPlaceholder")}
                                autoComplete="off"
                                autoFocus
                              />
                            </label>
                            <button
                              type="button"
                              className="ghost-button danger"
                              disabled={deleteBusy || deleteConfirmInput.trim() !== mailbox.email}
                              onClick={() => void handleConfirmDeleteMailbox()}
                            >
                              {deleteBusy ? t("imapMail.mailboxListDeleting") : t("imapMail.mailboxListDeleteButton")}
                            </button>
                            <button
                              type="button"
                              className="ghost-button"
                              disabled={deleteBusy}
                              onClick={cancelDeleteMailbox}
                            >
                              {t("imapMail.mailboxListDeleteCancel")}
                            </button>
                          </div>
                        ) : (
                          <button
                            type="button"
                            className="ghost-button danger"
                            title={t("imapMail.mailboxListDeleteWarning")}
                            onClick={() => startDeleteMailbox(mailbox.email)}
                          >
                            {t("imapMail.mailboxListDeleteButton")}
                          </button>
                        )}
                      </div>
                      {deletingEmail === mailbox.email && deleteError ? (
                        <p className="error-text">{deleteError}</p>
                      ) : null}
                    </article>
                  ))}
                </div>
              ) : null}
            </div>
          ) : null}

          </details>
          ) : null}
        </>
      ) : null}

      {!loadingAccounts && visibleAccounts.length === 0 && !showAccountPanel ? (
        <EmptyState message={isItMaster ? t("imapMail.empty") : t("imapMail.emptyForUser")} icon="✉" />
      ) : null}

      {!loadingAccounts && isItMaster && otherAccounts.length > 0 && visibleAccounts.length === 0 ? (
        <p>
          <button type="button" className="ghost-button" onClick={() => setShowAllMailboxes(true)}>
            {t("imapMail.showOtherMailboxes")}
          </button>
        </p>
      ) : null}

      {!loadingAccounts && visibleAccounts.length > 0 ? (
        <section className="outlook-mail-panel">
          <div className="imap-mailbox-switcher">
            {renderMailboxGroup(t("imapMail.ownMailboxes"), ownAccounts)}
            {renderMailboxGroup(t("imapMail.infoMailboxes"), infoAccounts)}
            {isItMaster && showAllMailboxes ? renderMailboxGroup(t("imapMail.otherMailboxes"), otherAccounts) : null}
            {isItMaster && otherAccounts.length > 0 ? (
              <button
                type="button"
                className="ghost-button"
                onClick={() => setShowAllMailboxes((value) => !value)}
              >
                {showAllMailboxes ? t("imapMail.hideOtherMailboxes") : t("imapMail.showOtherMailboxes")}
              </button>
            ) : null}
          </div>
          <header className="outlook-mail-header">
            <div>
              <h2>
                {t("imapMail.inboxTitle")}
                {selectedAccount ? ` · ${selectedAccount.username}` : ""}
                {unreadCount > 0 ? (
                  <span className="integration-badge" style={{ marginLeft: "0.5rem" }}>
                    {t("imapMail.unreadCount", { count: unreadCount })}
                  </span>
                ) : null}
              </h2>
              {folders.length > 0 ? (
                <label style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
                  {t("imapMail.selectFolder")}
                  <select
                    value={selectedFolder}
                    onChange={(event) => setSelectedFolder(event.target.value)}
                    disabled={allFolders}
                  >
                    {folders.map((item) => (
                      <option key={item.name} value={item.name} disabled={!item.selectable}>
                        {item.name}
                      </option>
                    ))}
                  </select>
                </label>
              ) : null}
              <button
                type="button"
                className="primary-button"
                disabled={!selectedAccountId}
                onClick={() => setComposeMode("compose")}
              >
                {t("imapMail.composeButton")}
              </button>
            </div>
            <form
              className="outlook-mail-search"
              onSubmit={(event) => {
                event.preventDefault();
                void loadMessages(selectedAccountId, query, selectedFolder, currentFilters());
              }}
            >
              <input
                type="search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder={t("imapMail.searchPlaceholder")}
                aria-label={t("imapMail.searchPlaceholder")}
              />
              <button type="submit" className="ghost-button" disabled={loadingMessages}>
                {t("mail.search")}
              </button>
              <button
                type="button"
                className="ghost-button"
                disabled={loadingMessages}
                title={t("imapMail.refresh")}
                onClick={() => void loadMessages(selectedAccountId, query, selectedFolder, currentFilters())}
              >
                ⟳
              </button>
            </form>
          </header>

          <div className="row-actions imap-mail-filters">
            <label className="checkbox-row">
              <input type="checkbox" checked={searchBody} onChange={(event) => setSearchBody(event.target.checked)} />
              {t("imapMail.filterSearchBody")}
            </label>
            <label className="checkbox-row">
              <input type="checkbox" checked={unreadOnly} onChange={(event) => setUnreadOnly(event.target.checked)} />
              {t("imapMail.filterUnreadOnly")}
            </label>
            <label className="checkbox-row">
              <input
                type="checkbox"
                checked={allFolders}
                onChange={(event) => setAllFolders(event.target.checked)}
              />
              {t("imapMail.filterAllFolders")}
            </label>
            <label style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
              {t("imapMail.filterDateFrom")}
              <input type="date" value={dateFrom} onChange={(event) => setDateFrom(event.target.value)} />
            </label>
            <label style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
              {t("imapMail.filterDateTo")}
              <input type="date" value={dateTo} onChange={(event) => setDateTo(event.target.value)} />
            </label>
          </div>

          {mailError ? (
            <div className="row-actions" role="alert">
              <p className="error-text">{mailError}</p>
              {isItMaster && accounts.find((entry) => entry.id === selectedAccountId) ? (
                <button
                  type="button"
                  className="ghost-button"
                  onClick={() => {
                    const account = accounts.find((entry) => entry.id === selectedAccountId);
                    if (account) handleEditAccount(account, true);
                  }}
                >
                  {t("imapMail.mailErrorFix")}
                </button>
              ) : null}
            </div>
          ) : null}
          <div className="outlook-mail-layout">
            <div className="outlook-mail-list-pane">
              {loadingMessages ? <p className="muted">{t("common.loading")}</p> : null}
              {!loadingMessages && messages.length === 0 ? (
                <p className="muted">{t("imapMail.noMessages")}</p>
              ) : null}
              <ul className="outlook-mail-list">
                {messages.map((message) => (
                  <li key={message.id}>
                    <button
                      type="button"
                      className={`outlook-mail-item${selectedMessageId === message.id ? " is-selected" : ""}${
                        message.is_read ? "" : " is-unread"
                      }`}
                      onClick={() => void handleSelectMessage(message.id)}
                    >
                      <span className="outlook-mail-item-subject">
                        {message.subject}
                        {message.has_attachments ? (
                          <span className="imap-attachment-icon" title={t("imapMail.hasAttachments")}>
                            📎
                          </span>
                        ) : null}
                      </span>
                      <span className="outlook-mail-item-from">
                        {message.from.name || message.from.email || "—"}
                        {message.received_at ? ` · ${formatDateTime(message.received_at, i18n.language)}` : ""}
                      </span>
                      {message.preview ? (
                        <span className="outlook-mail-item-preview muted">{message.preview}</span>
                      ) : null}
                    </button>
                  </li>
                ))}
              </ul>
            </div>

            <div className="outlook-mail-detail-pane">
              {!detail ? (
                <p className="muted">{t("imapMail.selectHint")}</p>
              ) : (
                <>
                  <div className="outlook-mail-detail-actions">
                    <button
                      type="button"
                      className="primary-button"
                      disabled={!detail.from.email}
                      onClick={() => setComposeMode("reply")}
                    >
                      {t("imapMail.replyButton")}
                    </button>
                    {aiAvailable ? (
                      <button
                        type="button"
                        className="ghost-button"
                        disabled={summarizing}
                        onClick={() => void handleSummarize()}
                      >
                        {summarizing ? t("common.loading") : t("mail.aiSummarize")}
                      </button>
                    ) : null}
                  </div>
                  <h3>{detail.subject}</h3>
                  <p className="muted">
                    {t("mail.from")}: {detail.from.name || detail.from.email || "—"}
                    {detail.from.name && detail.from.email ? ` <${detail.from.email}>` : ""}
                  </p>
                  <p className="muted">
                    {t("mail.received")}: {formatDateTime(detail.received_at, i18n.language)}
                  </p>
                  {summaryError ? <p className="error-text">{summaryError}</p> : null}
                  {summary ? (
                    <div className="ai-summary-box">
                      <strong>{t("mail.aiSummaryTitle")}</strong>
                      <pre>{summary}</pre>
                    </div>
                  ) : null}

                  {aiAvailable ? (
                    <div className="row-actions imap-ai-actions">
                      <input
                        type="text"
                        value={replyInstructions}
                        onChange={(event) => setReplyInstructions(event.target.value)}
                        placeholder={t("mail.replyInstructionsPlaceholder")}
                      />
                      <button type="button" className="ghost-button" disabled={drafting} onClick={() => void handleDraftReply()}>
                        {drafting ? t("common.loading") : t("mail.aiDraftReply")}
                      </button>
                      <select
                        value={translateLanguage}
                        onChange={(event) => setTranslateLanguage(event.target.value as "de" | "en" | "zh-CN")}
                      >
                        <option value="de">DE</option>
                        <option value="en">EN</option>
                        <option value="zh-CN">中文</option>
                      </select>
                      <button type="button" className="ghost-button" disabled={translating} onClick={() => void handleTranslate()}>
                        {translating ? t("common.loading") : t("mail.aiTranslate")}
                      </button>
                    </div>
                  ) : null}

                  {replyError ? <p className="error-text">{replyError}</p> : null}
                  {replyDraft ? (
                    <div className="ai-summary-box">
                      <div className="row-actions" style={{ justifyContent: "space-between" }}>
                        <strong>{t("mail.aiReplyTitle")}</strong>
                        <button type="button" className="ghost-button" onClick={() => void handleCopyReply()}>
                          {replyCopied ? t("mail.copied") : t("mail.copy")}
                        </button>
                      </div>
                      <pre>{replyDraft}</pre>
                    </div>
                  ) : null}

                  {translateError ? <p className="error-text">{translateError}</p> : null}
                  {translation ? (
                    <div className="ai-summary-box">
                      <strong>{t("mail.aiTranslationTitle", { language: translateLanguage.toUpperCase() })}</strong>
                      <EmailBodyFrame body={translation.body} bodyType={translation.body_type} />
                    </div>
                  ) : null}

                  {detail.attachments.length > 0 ? (
                    <div className="imap-attachment-list">
                      {detail.attachments.map((attachment) => (
                        <a
                          key={attachment.index}
                          className="ghost-button link-button imap-attachment-chip"
                          href={imapAttachmentDownloadUrl(
                            selectedAccountId,
                            selectedMessageId,
                            attachment.index,
                            selectedFolder,
                          )}
                          target="_blank"
                          rel="noreferrer"
                        >
                          📎 {attachment.filename}
                          {attachment.size > 0 ? ` (${Math.max(1, Math.round(attachment.size / 1024))} KB)` : ""}
                        </a>
                      ))}
                    </div>
                  ) : null}

                  <EmailBodyFrame body={detail.body} bodyType={detail.body_type} />
                </>
              )}
            </div>
          </div>
        </section>
      ) : null}
    </section>
  );
}
