import { FormEvent, KeyboardEvent, useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate, useSearchParams } from "react-router-dom";

import {
  reindexSearch,
  type AskModel,
  type ReindexCounts,
  type SearchAskResponse,
  type SearchResult,
  type SearchResultType,
} from "../api/client";
import { EmptyState } from "../components/EmptyState";
import { GlobalSearch } from "../components/GlobalSearch";
import { LoadingState } from "../components/LoadingState";
import { SearchResultList } from "../components/SearchResultList";
import { navigateToSearchResult, useDebouncedSearch, useSearchSuggestions } from "../hooks/useSearch";
import { usePermissions } from "../hooks/usePermissions";

const FILTERS: Array<SearchResultType | ""> = ["", "article", "file", "certificate"];
const ASK_MODEL_STORAGE_KEY = "elphen.ask.model";
const ASK_SOURCES_PREVIEW = 4;

function readStoredAskModel(): AskModel | null {
  try {
    const value = window.localStorage.getItem(ASK_MODEL_STORAGE_KEY);
    return value === "gpt" || value === "grok" ? value : null;
  } catch {
    return null;
  }
}

function formatAskAnswer(answer: string): string[] {
  return answer
    .split(/\n+/)
    .map((part) => part.trim())
    .filter(Boolean);
}

export function SearchPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const initialQuery = searchParams.get("q") || "";
  const initialMode = searchParams.get("mode") === "ask" ? "ask" : "search";

  const { query, setQuery, type, setType, data, loading, error, ask } = useDebouncedSearch();
  const {
    suggestions,
    aiAvailable,
    embeddingsAvailable,
    availableModels,
    defaultModel,
    webSearchEnabled,
    aiCreditAlerts,
    setAiCreditAlerts,
  } = useSearchSuggestions();
  const { isItMaster } = usePermissions();
  const [mode, setMode] = useState<"search" | "ask">(initialMode);
  const [askInput, setAskInput] = useState(initialQuery);
  const [askModel, setAskModel] = useState<AskModel>(() => readStoredAskModel() || "gpt");
  const [askLoading, setAskLoading] = useState(false);
  const [askError, setAskError] = useState("");
  const [askResponse, setAskResponse] = useState<SearchAskResponse | null>(null);
  const [showAllSources, setShowAllSources] = useState(false);
  const [creditAlertDismissed, setCreditAlertDismissed] = useState(false);
  const [reindexBusy, setReindexBusy] = useState(false);
  const [reindexResult, setReindexResult] = useState<ReindexCounts | null>(null);
  const [reindexError, setReindexError] = useState("");
  const askResultRef = useRef<HTMLDivElement | null>(null);
  const didAutoAskRef = useRef(false);
  const landingAskQueryRef = useRef(
    initialMode === "ask" && initialQuery.trim().length >= 2 ? initialQuery.trim() : "",
  );
  const askModelRef = useRef(askModel);
  const askFnRef = useRef(ask);

  useEffect(() => {
    askModelRef.current = askModel;
  }, [askModel]);

  useEffect(() => {
    askFnRef.current = ask;
  }, [ask]);

  useEffect(() => {
    setQuery(initialQuery);
    setAskInput(initialQuery);
    setMode(initialMode);
  }, [initialQuery, initialMode, setQuery]);

  useEffect(() => {
    if (!availableModels.length) return;
    const preferred = readStoredAskModel();
    if (preferred && availableModels.includes(preferred)) {
      setAskModel(preferred);
      return;
    }
    if (defaultModel && availableModels.includes(defaultModel)) {
      setAskModel(defaultModel);
      return;
    }
    if (!availableModels.includes(askModel)) {
      setAskModel(availableModels[0]);
    }
  }, [availableModels, defaultModel]);

  useEffect(() => {
    const params = new URLSearchParams();
    const activeQuery = mode === "ask" ? askInput.trim() : query.trim();
    if (activeQuery) params.set("q", activeQuery);
    if (mode === "ask") params.set("mode", "ask");
    setSearchParams(params, { replace: true });
  }, [askInput, mode, query, setSearchParams]);

  const askAnswerParagraphs = useMemo(
    () => (askResponse?.answer ? formatAskAnswer(askResponse.answer) : []),
    [askResponse?.answer],
  );

  const visibleAskSources = useMemo(() => {
    if (!askResponse?.results?.length) return [];
    if (showAllSources || askResponse.results.length <= ASK_SOURCES_PREVIEW) {
      return askResponse.results;
    }
    return askResponse.results.slice(0, ASK_SOURCES_PREVIEW);
  }, [askResponse?.results, showAllSources]);

  function handleSelect(result: SearchResult) {
    navigateToSearchResult(result, navigate);
  }

  function handleAskModelChange(next: AskModel) {
    setAskModel(next);
    try {
      window.localStorage.setItem(ASK_MODEL_STORAGE_KEY, next);
    } catch {
      /* ignore quota / private mode */
    }
  }

  async function runAsk(question: string) {
    setAskLoading(true);
    setAskError("");
    setShowAllSources(false);
    try {
      const response = await askFnRef.current(question, askModelRef.current);
      setAskResponse(response);
      if (response.ai_credit_alerts?.length) {
        setAiCreditAlerts(response.ai_credit_alerts);
        setCreditAlertDismissed(false);
      }
      window.requestAnimationFrame(() => {
        askResultRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
      });
    } catch (err) {
      setAskError(err instanceof Error ? err.message : t("common.error"));
      setAskResponse(null);
    } finally {
      setAskLoading(false);
    }
  }

  const visibleCreditAlerts = !creditAlertDismissed && isItMaster ? aiCreditAlerts : [];
  const askModeBadge =
    askResponse?.mode === "web"
      ? t("search.webBadge")
      : askResponse?.mode === "ai"
        ? t("search.aiBadge")
        : t("search.keywordBadge");

  async function handleAskSubmit(event: FormEvent) {
    event.preventDefault();
    const question = askInput.trim();
    if (question.length < 2) return;
    await runAsk(question);
  }

  function handleAskKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key !== "Enter" || event.shiftKey) return;
    event.preventDefault();
    const question = askInput.trim();
    if (question.length < 2 || askLoading) return;
    void runAsk(question);
  }

  // Deep links with mode=ask&q=… should actually ask, not only fill the textarea.
  useEffect(() => {
    if (didAutoAskRef.current) return;
    if (mode !== "ask") return;
    const question = landingAskQueryRef.current;
    if (question.length < 2) return;
    if (aiAvailable && availableModels.length === 0) return;
    didAutoAskRef.current = true;
    void runAsk(question);
  }, [mode, aiAvailable, availableModels]);

  async function handleReindex() {
    setReindexBusy(true);
    setReindexError("");
    setReindexResult(null);
    try {
      const response = await reindexSearch();
      setReindexResult(response.counts);
    } catch (err) {
      setReindexError(err instanceof Error ? err.message : t("common.error"));
    } finally {
      setReindexBusy(false);
    }
  }

  const results = data?.results ?? [];
  const showStarterSuggestions = suggestions.length > 0 && !(mode === "ask" && (askResponse || askLoading));

  return (
    <section className="page search-page">
      {visibleCreditAlerts.map((alert) => (
        <div
          key={`${alert.provider}-${alert.code || alert.message}`}
          className={`search-credit-alert search-credit-alert-${alert.level === "critical" ? "critical" : "warning"}`}
          role="alert"
        >
          <div>
            <p className="search-panel-label">{t("search.creditAlertTitle")}</p>
            <p>{alert.message}</p>
            {alert.provider === "gpt" ? (
              <p className="muted">{t("search.creditAlertHintGpt")}</p>
            ) : null}
          </div>
          <button type="button" className="ghost-button" onClick={() => setCreditAlertDismissed(true)}>
            {t("common.dismiss", { defaultValue: "OK" })}
          </button>
        </div>
      ))}

      <header className={`search-page-hero${mode === "ask" && (askResponse || askLoading) ? " search-page-hero-compact" : ""}`}>
        <p className="eyebrow">{t("search.eyebrow")}</p>
        <h1>{t("search.title")}</h1>
        <p className="muted">
          {webSearchEnabled ? t("search.subtitleWithWeb") : t("search.subtitle")}
        </p>
        <div className="search-mode-tabs" role="tablist" aria-label={t("search.modeLabel")}>
          <button
            type="button"
            role="tab"
            aria-selected={mode === "search"}
            className={mode === "search" ? "admin-tab active" : "admin-tab"}
            onClick={() => setMode("search")}
          >
            {t("search.modeSearch")}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === "ask"}
            className={mode === "ask" ? "admin-tab active" : "admin-tab"}
            onClick={() => setMode("ask")}
          >
            {aiAvailable ? t("search.modeAskAi") : t("search.modeAsk")}
          </button>
        </div>

        {mode === "search" ? (
          <GlobalSearch variant="hero" autoFocus initialQuery={query} />
        ) : (
          <form className="search-ask-form" onSubmit={(event) => void handleAskSubmit(event)}>
            <textarea
              value={askInput}
              onChange={(event) => setAskInput(event.target.value)}
              onKeyDown={handleAskKeyDown}
              placeholder={t("search.askPlaceholder")}
              rows={3}
              aria-describedby="search-ask-enter-hint"
            />
            <p id="search-ask-enter-hint" className="muted search-ask-enter-hint">
              {t("search.askEnterHint")}
            </p>
            <div className="search-ask-actions">
              <button type="submit" className="primary-button" disabled={askLoading || askInput.trim().length < 2}>
                {askLoading ? t("common.loading") : t("search.askSubmit")}
              </button>
              {availableModels.length > 1 ? (
                <label className="search-ask-model">
                  <span className="muted">{t("search.modelLabel")}</span>
                  <select
                    value={askModel}
                    onChange={(event) => handleAskModelChange(event.target.value as AskModel)}
                    aria-label={t("search.modelLabel")}
                    disabled={askLoading}
                  >
                    {availableModels.map((item) => (
                      <option key={item} value={item}>
                        {t(`search.models.${item}`)}
                      </option>
                    ))}
                  </select>
                </label>
              ) : null}
              {!aiAvailable ? <p className="muted">{t("search.aiUnavailable")}</p> : null}
            </div>
            {askLoading ? (
              <div className="search-ask-inline-status" role="status" aria-live="polite">
                <LoadingState label={t("search.askLoading")} />
              </div>
            ) : null}
            {askError ? <p className="error-text search-ask-inline-error">{askError}</p> : null}
          </form>
        )}
      </header>

      {showStarterSuggestions ? (
        <div className="search-suggestions-block search-page-suggestions">
          <p className="search-panel-label">{t("search.suggestions")}</p>
          <div className="search-chip-row">
            {suggestions.map((item) => (
              <button
                key={item}
                type="button"
                className="search-chip"
                onClick={() => {
                  setQuery(item);
                  setAskInput(item);
                  if (mode === "ask") {
                    void runAsk(item);
                  }
                }}
              >
                {item}
              </button>
            ))}
          </div>
        </div>
      ) : null}

      {mode === "search" ? (
        <>
          <div className="search-filter-row">
            {FILTERS.map((filter) => (
              <button
                key={filter || "all"}
                type="button"
                className={type === filter ? "search-filter active" : "search-filter"}
                onClick={() => setType(filter)}
              >
                {filter ? t(`search.types.${filter}`) : t("search.types.all")}
                {data?.counts && filter ? ` (${data.counts[filter] ?? 0})` : null}
                {data?.counts && !filter
                  ? ` (${(data.counts.article ?? 0) + (data.counts.file ?? 0) + (data.counts.certificate ?? 0)})`
                  : null}
              </button>
            ))}
          </div>

          {loading ? <LoadingState /> : null}
          {error ? <p className="error-text">{error}</p> : null}
          {!loading && query.trim().length < 2 ? (
            <EmptyState message={t("search.startTyping")} icon="⌕" />
          ) : null}
          {!loading && query.trim().length >= 2 && results.length === 0 ? (
            <EmptyState message={t("search.noResults")} icon="⌕" />
          ) : null}
          {!loading && results.length > 0 ? <SearchResultList results={results} onSelect={handleSelect} /> : null}
        </>
      ) : (
        <div className="search-ask-workspace" ref={askResultRef}>
          {!askLoading && !askResponse && !askError ? (
            <EmptyState message={t("search.askEmptyHint")} icon="✦" />
          ) : null}

          {askResponse?.answer ? (
            <article className="search-ai-answer">
              <div className="search-ai-answer-head">
                <h2>{t("search.answerTitle")}</h2>
                <div className="search-ai-answer-meta">
                  <span className={`search-ai-mode search-ai-mode-${askResponse.mode}`}>{askModeBadge}</span>
                  {askResponse.model ? (
                    <span className="muted search-ask-model-used">{t(`search.models.${askResponse.model}`)}</span>
                  ) : null}
                </div>
              </div>
              <div className="search-ai-answer-body">
                {askAnswerParagraphs.map((paragraph, index) => (
                  <p key={`ask-answer-${index}`}>{paragraph}</p>
                ))}
              </div>
              {askResponse.web_citations?.length ? (
                <div className="search-web-citations">
                  <p className="search-panel-label">{t("search.webSourcesTitle")}</p>
                  <ul>
                    {askResponse.web_citations.slice(0, 6).map((citation) => (
                      <li key={citation.url}>
                        <a href={citation.url} target="_blank" rel="noreferrer noopener">
                          {citation.title || citation.url}
                        </a>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </article>
          ) : null}

          {!askLoading && askResponse && askResponse.results.length === 0 && !askResponse.answer ? (
            <EmptyState message={t("search.noResults")} icon="⌕" />
          ) : null}

          {askResponse?.results.length ? (
            <section className="search-ask-sources" aria-labelledby="search-ask-sources-title">
              <div className="search-ask-sources-head">
                <h2 id="search-ask-sources-title" className="search-sources-title">
                  {t("search.sourcesTitle")}
                </h2>
                <p className="muted search-ask-sources-count">
                  {t("search.sourcesCount", { count: askResponse.results.length })}
                </p>
              </div>
              <SearchResultList results={visibleAskSources} onSelect={handleSelect} compact />
              {!showAllSources && askResponse.results.length > ASK_SOURCES_PREVIEW ? (
                <button type="button" className="ghost-button search-ask-sources-more" onClick={() => setShowAllSources(true)}>
                  {t("search.showMoreSources", { count: askResponse.results.length - ASK_SOURCES_PREVIEW })}
                </button>
              ) : null}
            </section>
          ) : null}

          {askResponse?.suggested_queries?.length ? (
            <div className="search-suggestions-block search-ask-followups">
              <p className="search-panel-label">{t("search.followUp")}</p>
              <div className="search-chip-row">
                {askResponse.suggested_queries.map((item) => (
                  <button
                    key={item}
                    type="button"
                    className="search-chip"
                    onClick={() => {
                      setAskInput(item);
                      void runAsk(item);
                    }}
                  >
                    {item}
                  </button>
                ))}
              </div>
            </div>
          ) : null}
        </div>
      )}

      {mode === "search" && data?.counts ? (
        <div className="search-counts card-grid compact-grid">
          <article className="stat-card">
            <p className="stat-label">{t("nav.articles")}</p>
            <p className="stat-value">{data.counts.article ?? 0}</p>
          </article>
          <article className="stat-card">
            <p className="stat-label">{t("nav.files")}</p>
            <p className="stat-value">{data.counts.file ?? 0}</p>
          </article>
          <article className="stat-card">
            <p className="stat-label">{t("nav.certificates")}</p>
            <p className="stat-value">{data.counts.certificate ?? 0}</p>
          </article>
        </div>
      ) : null}

      {mode === "search" && isItMaster && embeddingsAvailable ? (
        <details className="search-reindex-panel">
          <summary>
            <span className="search-panel-label">{t("search.reindex.title")}</span>
            <span className="muted">{t("search.reindex.summary")}</span>
          </summary>
          <p className="muted">{t("search.reindex.hint")}</p>
          <button type="button" className="ghost-button" disabled={reindexBusy} onClick={() => void handleReindex()}>
            {reindexBusy ? t("common.loading") : t("search.reindex.action")}
          </button>
          {reindexResult ? (
            <p className="muted">
              {t("search.reindex.result", {
                article: reindexResult.article,
                certificate: reindexResult.certificate,
                file: reindexResult.file,
                failed: reindexResult.failed,
              })}
            </p>
          ) : null}
          {reindexError ? <p className="error-text">{reindexError}</p> : null}
        </details>
      ) : null}
    </section>
  );
}
