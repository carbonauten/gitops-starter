import { useTranslation } from "react-i18next";

import type { Article, Certificate, SearchResult } from "../api/client";
import { ArticleStatusBadge } from "./ArticleStatusBadge";
import { CertificateStatusBadge } from "./CertificateStatusBadge";

function typeLabel(type: SearchResult["type"], t: (key: string) => string): string {
  if (type === "article") return t("nav.articles");
  if (type === "certificate") return t("nav.certificates");
  return t("nav.files");
}

function typeIcon(type: SearchResult["type"]): string {
  if (type === "article") return "✎";
  if (type === "certificate") return "◎";
  return "▣";
}

/** Keep result previews short and free of mail-header noise. */
export function cleanSearchSnippet(snippet: string, maxLen = 140): string {
  const withoutHeaders = (snippet || "")
    .replace(
      /(?:^|\s)(?:Von|From|An|To|Cc|Bcc|Datum|Date|Sent|Betreff|Subject|Reply-To)\s*:\s*[^\n|•]+/gi,
      " ",
    )
    .replace(/\s+/g, " ")
    .trim();
  if (withoutHeaders.length <= maxLen) return withoutHeaders;
  return `${withoutHeaders.slice(0, maxLen).trim()}…`;
}

export function SearchResultCard({
  result,
  onSelect,
  compact = false,
}: {
  result: SearchResult;
  onSelect: (result: SearchResult) => void;
  compact?: boolean;
}) {
  const { t } = useTranslation();
  const snippet = result.snippet ? cleanSearchSnippet(result.snippet, compact ? 110 : 160) : "";

  return (
    <button
      type="button"
      className={compact ? "search-result-card search-result-card-compact" : "search-result-card"}
      onClick={() => onSelect(result)}
    >
      <div className="search-result-card-head">
        <span className="search-result-type-icon" aria-hidden="true">
          {typeIcon(result.type)}
        </span>
        <div className="search-result-card-copy">
          <strong>{result.title}</strong>
          <span className="muted">{typeLabel(result.type, t)}</span>
        </div>
        {!compact ? (
          <div className="search-result-badges">
            {result.type === "article" && result.status ? (
              <ArticleStatusBadge status={result.status as Article["status"]} />
            ) : null}
            {result.type === "certificate" && result.status ? (
              <CertificateStatusBadge status={result.status as Certificate["status"]} />
            ) : null}
          </div>
        ) : null}
      </div>
      {snippet ? <p className="muted search-result-snippet">{snippet}</p> : null}
    </button>
  );
}

export function SearchResultList({
  results,
  onSelect,
  emptyMessage,
  compact = false,
}: {
  results: SearchResult[];
  onSelect: (result: SearchResult) => void;
  emptyMessage?: string;
  compact?: boolean;
}) {
  const { t } = useTranslation();

  if (results.length === 0) {
    return <p className="muted search-empty-inline">{emptyMessage ?? t("search.noResults")}</p>;
  }

  return (
    <div className={compact ? "search-result-list search-result-list-compact" : "search-result-list"}>
      {results.map((result) => (
        <SearchResultCard
          key={`${result.type}-${result.id}`}
          result={result}
          onSelect={onSelect}
          compact={compact}
        />
      ))}
    </div>
  );
}
