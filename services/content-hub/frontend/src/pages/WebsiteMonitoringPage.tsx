import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { fetchWebsiteAnalytics, type WebsiteAnalytics } from "../api/client";
import { EmptyState } from "../components/EmptyState";
import { LoadingState } from "../components/LoadingState";

const RANGE_OPTIONS = [7, 30, 90] as const;

function maxCount(items: Array<{ count: number }>): number {
  return Math.max(1, ...items.map((item) => item.count));
}

export function WebsiteMonitoringPage() {
  const { t } = useTranslation();
  const [days, setDays] = useState<number>(30);
  const [data, setData] = useState<WebsiteAnalytics | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      setLoading(true);
      setError("");
      try {
        const payload = await fetchWebsiteAnalytics(days);
        if (!cancelled) setData(payload);
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : t("common.error"));
          setData(null);
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [days, t]);

  const sparkDays = useMemo(() => data?.by_day.slice(-30) ?? [], [data]);
  const sparkPeak = Math.max(1, ...sparkDays.map((d) => d.views));
  const last7 = useMemo(() => data?.by_day.slice(-7) ?? [], [data]);
  const viewsToday = data && data.by_day.length > 0 ? data.by_day[data.by_day.length - 1].views : 0;
  const views7d = last7.reduce((sum, d) => sum + d.views, 0);
  const pagePeak = maxCount(data?.top_pages ?? [{ count: 1 }]);
  const referrerPeak = maxCount(data?.top_referrers ?? [{ count: 1 }]);
  const langPeak = maxCount(data?.by_lang ?? [{ count: 1 }]);

  return (
    <section className="page">
      <header className="page-header analytics-header">
        <div>
          <p className="eyebrow">elphen.ag</p>
          <h1>{t("websiteMonitoring.title")}</h1>
          <p className="muted">{t("websiteMonitoring.subtitle")}</p>
        </div>
        <div className="analytics-range" role="group" aria-label={t("websiteMonitoring.rangeLabel")}>
          {RANGE_OPTIONS.map((option) => (
            <button
              key={option}
              type="button"
              className={days === option ? "primary-button" : "ghost-button"}
              onClick={() => setDays(option)}
            >
              {t("websiteMonitoring.rangeDays", { days: option })}
            </button>
          ))}
        </div>
      </header>

      {loading ? <LoadingState /> : null}
      {error ? <p className="error-text">{error}</p> : null}

      {!loading && data ? (
        <>
          <div className="card-grid">
            <article className="stat-card">
              <p className="stat-value">{viewsToday}</p>
              <p className="stat-label">{t("websiteMonitoring.viewsToday")}</p>
            </article>
            <article className="stat-card">
              <p className="stat-value">{views7d}</p>
              <p className="stat-label">{t("websiteMonitoring.views7d")}</p>
            </article>
            <article className="stat-card">
              <p className="stat-value">{data.views}</p>
              <p className="stat-label">{t("websiteMonitoring.viewsPeriod")}</p>
            </article>
            <article className="stat-card">
              <p className="stat-value">{data.visitors}</p>
              <p className="stat-label">{t("websiteMonitoring.uniquePeriod")}</p>
            </article>
          </div>

          <div className="home-grid analytics-grid" style={{ marginTop: "1.5rem" }}>
            <section className="home-panel analytics-span-2">
              <div className="home-panel-head">
                <h2>{t("websiteMonitoring.trafficTitle")}</h2>
              </div>
              <p className="muted">{t("websiteMonitoring.trafficSubtitle")}</p>
              {sparkDays.every((d) => d.views === 0) ? (
                <EmptyState message={t("websiteMonitoring.empty")} icon="▥" />
              ) : (
                <div className="analytics-spark" aria-hidden="true">
                  {sparkDays.map((day) => (
                    <div key={day.date} className="analytics-spark-col" title={`${day.date}: ${day.views}`}>
                      <div
                        className="analytics-spark-bar"
                        style={{ height: `${Math.max(4, Math.round((day.views / sparkPeak) * 100))}%` }}
                      />
                    </div>
                  ))}
                </div>
              )}
            </section>

            <section className="home-panel">
              <div className="home-panel-head">
                <h2>{t("websiteMonitoring.topPages")}</h2>
              </div>
              {(data.top_pages || []).length === 0 ? (
                <p className="muted">{t("websiteMonitoring.empty")}</p>
              ) : (
                <ul className="analytics-bar-list">
                  {data.top_pages.map((item) => (
                    <li key={item.key}>
                      <div className="analytics-bar-meta">
                        <span>{item.key}</span>
                        <strong>{item.count}</strong>
                      </div>
                      <div className="analytics-bar-track" aria-hidden="true">
                        <div
                          className="analytics-bar-fill"
                          style={{ width: `${Math.round((item.count / pagePeak) * 100)}%` }}
                        />
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="home-panel">
              <div className="home-panel-head">
                <h2>{t("websiteMonitoring.referrers")}</h2>
              </div>
              {(data.top_referrers || []).length === 0 ? (
                <p className="muted">{t("websiteMonitoring.empty")}</p>
              ) : (
                <ul className="analytics-bar-list">
                  {data.top_referrers.map((item) => (
                    <li key={item.key}>
                      <div className="analytics-bar-meta">
                        <span>{item.key === "direct" ? t("websiteMonitoring.direct") : item.key}</span>
                        <strong>{item.count}</strong>
                      </div>
                      <div className="analytics-bar-track" aria-hidden="true">
                        <div
                          className="analytics-bar-fill"
                          style={{ width: `${Math.round((item.count / referrerPeak) * 100)}%` }}
                        />
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="home-panel">
              <div className="home-panel-head">
                <h2>{t("websiteMonitoring.languages")}</h2>
              </div>
              {(data.by_lang || []).length === 0 ? (
                <p className="muted">{t("websiteMonitoring.empty")}</p>
              ) : (
                <ul className="analytics-bar-list">
                  {data.by_lang.map((item) => (
                    <li key={item.key}>
                      <div className="analytics-bar-meta">
                        <span>{item.key === "unknown" ? t("websiteMonitoring.unknown") : item.key.toUpperCase()}</span>
                        <strong>{item.count}</strong>
                      </div>
                      <div className="analytics-bar-track" aria-hidden="true">
                        <div
                          className="analytics-bar-fill"
                          style={{ width: `${Math.round((item.count / langPeak) * 100)}%` }}
                        />
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        </>
      ) : null}
    </section>
  );
}
