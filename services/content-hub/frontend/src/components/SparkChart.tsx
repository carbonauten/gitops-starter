export type SparkPoint = { date: string; value: number };

function formatSparkDate(date: string, locale: string): string {
  const parsed = new Date(date);
  if (Number.isNaN(parsed.getTime())) return date;
  return new Intl.DateTimeFormat(locale, { day: "2-digit", month: "2-digit" }).format(parsed);
}

/**
 * Daily bar chart with a date-label row underneath, so the day a bar belongs
 * to is visible at a glance instead of only on hover. Labels are thinned out
 * to roughly 6 across the chart (always including the last/"today" bar) to
 * avoid crowding when there are 30+ points.
 */
export function SparkChart({
  points,
  locale,
  todayLabel,
  ariaLabel,
}: {
  points: SparkPoint[];
  locale: string;
  todayLabel: string;
  ariaLabel?: string;
}) {
  const peak = Math.max(1, ...points.map((p) => p.value));
  const labelEvery = Math.max(1, Math.ceil(points.length / 6));
  const chartProps = ariaLabel ? { role: "img" as const, "aria-label": ariaLabel } : { "aria-hidden": true as const };

  return (
    <>
      <div className="analytics-spark" {...chartProps}>
        {points.map((point) => (
          <div key={point.date} className="analytics-spark-col" title={`${point.date}: ${point.value}`}>
            <div
              className="analytics-spark-bar"
              style={{ height: `${Math.max(4, Math.round((point.value / peak) * 100))}%` }}
            />
          </div>
        ))}
      </div>
      <div className="analytics-spark-labels" aria-hidden="true">
        {points.map((point, index) => {
          const isToday = index === points.length - 1;
          const show = isToday || index % labelEvery === 0;
          return (
            <div key={point.date} className="analytics-spark-label-col">
              {show ? (
                <span className={isToday ? "analytics-spark-label analytics-spark-label-today" : "analytics-spark-label"}>
                  {isToday ? todayLabel : formatSparkDate(point.date, locale)}
                </span>
              ) : null}
            </div>
          );
        })}
      </div>
    </>
  );
}
