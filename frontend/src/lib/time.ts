// Sport5 sends local timestamps without a time zone ("2026-11-24T19:45:00"). They are Israel time:
// Champions League kickoffs at 18:45/21:00 CET appear as 19:45/22:00. They are converted to exact
// instants here so countdowns are correct in any browser time zone, including across DST changes.

export const SPORT5_TIME_ZONE = "Asia/Jerusalem";

const NAIVE = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?/;

function zoneOffsetMs(utcMs: number, timeZone: string): number {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone,
    hourCycle: "h23",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).formatToParts(new Date(utcMs));
  const get = (type: string) => Number(parts.find((p) => p.type === type)?.value);
  const asUtc = Date.UTC(get("year"), get("month") - 1, get("day"), get("hour"), get("minute"), get("second"));
  return asUtc - Math.floor(utcMs / 1000) * 1000;
}

/** Converts a Sport5 wall-clock timestamp to epoch milliseconds, or null if absent/unparseable. */
export function sport5TimeToMs(value: string | null | undefined, timeZone = SPORT5_TIME_ZONE): number | null {
  if (!value) return null;
  if (/[zZ]|[+-]\d{2}:?\d{2}$/.test(value)) {
    const ms = Date.parse(value);
    return Number.isNaN(ms) ? null : ms;
  }
  const m = NAIVE.exec(value);
  if (!m) return null;
  const wall = Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], m[6] ? +m[6] : 0);
  // Two passes settle the offset correctly around daylight-saving transitions.
  let utc = wall - zoneOffsetMs(wall, timeZone);
  utc = wall - zoneOffsetMs(utc, timeZone);
  return utc;
}

const dateTimeFormat = new Intl.DateTimeFormat("he-IL", {
  timeZone: SPORT5_TIME_ZONE,
  weekday: "short",
  day: "numeric",
  month: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});

/** "יום ג׳, 24.11, 19:45" in Israel time. */
export function formatDateTime(ms: number): string {
  return dateTimeFormat.format(new Date(ms));
}

function plural(n: number, one: string, two: string, many: string): string {
  if (n === 1) return one;
  if (n === 2 && two) return two;
  return `${n} ${many}`;
}

/** Hebrew duration with days, hours and minutes: "2 ימים, 4 שעות ו־15 דקות". */
export function formatDurationHe(ms: number): string {
  const totalMinutes = Math.max(0, Math.floor(ms / 60_000));
  const days = Math.floor(totalMinutes / 1440);
  const hours = Math.floor((totalMinutes % 1440) / 60);
  const minutes = totalMinutes % 60;
  const parts = [
    plural(days, "יום אחד", "יומיים", "ימים"),
    plural(hours, "שעה אחת", "שעתיים", "שעות"),
    plural(minutes, "דקה אחת", "", "דקות"),
  ];
  return `${parts[0]}, ${parts[1]} ו־${parts[2]}`;
}
