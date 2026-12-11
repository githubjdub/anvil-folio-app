// Scheduled sessions using the browser's IANA America/New_York time zone.
// Keep the holiday/session rules in parity with server_code/market_status.py;
// tests/test_market_clock.py checks both engines at session and DST boundaries.
const DAY = 86400000;
const HOUR = 3600000;
const eastern = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/New_York', year: 'numeric', month: 'numeric', day: 'numeric',
  hour: 'numeric', minute: 'numeric', second: 'numeric', hourCycle: 'h23', timeZoneName: 'short'
});
const months = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
const weekdays = ['Sun','Mon','Tue','Wed','Thu','Fri','Sat'];
const specialClosures = new Set([
  '2001-09-11','2001-09-12','2001-09-13','2001-09-14','2004-06-11','2007-01-02',
  '2012-10-29','2012-10-30','2018-12-05','2025-01-09'
].map(day => Date.parse(day + 'T00:00:00Z')));
const holidayCache = new Map();
let cachedDay, cachedSessions;

function parts(timestamp) {
  const result = {};
  for (const part of eastern.formatToParts(timestamp)) {
    if (part.type !== 'literal') result[part.type] = part.type === 'timeZoneName' ? part.value : Number(part.value);
  }
  return result;
}
function dayAt(timestamp) {
  const p = parts(timestamp);
  return Date.UTC(p.year, p.month - 1, p.day);
}
function atEastern(day, hour, minute = 0) {
  const local = day + hour * HOUR + minute * 60000;
  let utc = local + 5 * HOUR;
  // Session boundaries are after 04:00, outside DST's ambiguous/skipped hour.
  for (let i = 0; i < 2; i++) {
    const p = parts(utc);
    utc += local - Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second);
  }
  return utc;
}
function nthWeekday(year, month, weekday, occurrence) {
  const first = Date.UTC(year, month - 1, 1);
  return first + ((weekday - new Date(first).getUTCDay() + 7) % 7 + 7 * (occurrence - 1)) * DAY;
}
function lastWeekday(year, month, weekday) {
  const last = Date.UTC(year, month, 0);
  return last - ((new Date(last).getUTCDay() - weekday + 7) % 7) * DAY;
}
function easter(year) {
  const a = year % 19, b = Math.floor(year / 100), c = year % 100;
  const d = Math.floor(b / 4), e = b % 4, f = Math.floor((b + 8) / 25);
  const g = Math.floor((b - f + 1) / 3), h = (19 * a + b - d - g + 15) % 30;
  const i = Math.floor(c / 4), k = c % 4, l = (32 + 2 * e + 2 * i - h - k) % 7;
  const m = Math.floor((a + 11 * h + 22 * l) / 451), value = h + l - 7 * m + 114;
  return Date.UTC(year, Math.floor(value / 31) - 1, value % 31 + 1);
}
function observed(day) {
  const weekday = new Date(day).getUTCDay();
  return day + (weekday === 6 ? -DAY : weekday === 0 ? DAY : 0);
}
function holidays(year) {
  if (holidayCache.has(year)) return holidayCache.get(year);
  const result = new Set([
    nthWeekday(year, 2, 1, 3), easter(year) - 2 * DAY, lastWeekday(year, 5, 1),
    observed(Date.UTC(year, 6, 4)), nthWeekday(year, 9, 1, 1),
    nthWeekday(year, 11, 4, 4), observed(Date.UTC(year, 11, 25))
  ]);
  const newYear = Date.UTC(year, 0, 1);
  if (new Date(newYear).getUTCDay() !== 6) result.add(observed(newYear));
  if (year >= 1998) result.add(nthWeekday(year, 1, 1, 3));
  if (year >= 2022) result.add(observed(Date.UTC(year, 5, 19)));
  for (const day of specialClosures) if (new Date(day).getUTCFullYear() === year) result.add(day);
  if (holidayCache.size >= 4) holidayCache.delete(holidayCache.keys().next().value);
  holidayCache.set(year, result);
  return result;
}
function sessions(day) {
  if (day === cachedDay) return cachedSessions;
  const result = [];
  for (let offset = 0; offset < 33; offset++) {
    const next = day + offset * DAY, date = new Date(next);
    const weekday = date.getUTCDay(), year = date.getUTCFullYear();
    if (weekday === 0 || weekday === 6 || holidays(year).has(next)) continue;
    const month = date.getUTCMonth() + 1, dom = date.getUTCDate();
    const early = next === nthWeekday(year, 11, 4, 4) + DAY ||
      (month === 7 && dom === 3) || (month === 12 && dom === 24);
    result.push({day: next, open: atEastern(next, 9, 30), close: atEastern(next, early ? 13 : 16),
      pre: atEastern(next, 4), early});
  }
  cachedDay = day;
  cachedSessions = result;
  return result;
}
function duration(seconds) {
  if (seconds < 60) return 'less than 1m';
  let minutes = Math.ceil(seconds / 60);
  const days = Math.floor(minutes / 1440);
  minutes %= 1440;
  const hours = Math.floor(minutes / 60);
  minutes %= 60;
  return [days ? `${days}d` : '', hours ? `${hours}h` : '', minutes ? `${minutes}m` : ''].filter(Boolean).join(' ');
}
function displayTime(timestamp) {
  const p = parts(timestamp), day = Date.UTC(p.year, p.month - 1, p.day);
  return `${weekdays[new Date(day).getUTCDay()]}, ${months[p.month - 1]} ${p.day}, ${p.year} at ` +
    `${p.hour % 12 || 12}:${String(p.minute).padStart(2, '0')} ${p.hour >= 12 ? 'PM' : 'AM'} ${p.timeZoneName}`;
}
const iso = timestamp => new Date(timestamp).toISOString();

export function statusAt(now = Date.now()) {
  if (!Number.isFinite(now)) throw new RangeError('A valid clock timestamp is required.');
  const day = dayAt(now), schedule = sessions(day);
  const next = schedule.find(session => session.open > now);
  const seconds = timestamp => Math.max(0, Math.ceil((timestamp - now) / 1000));
  const result = {
    state: 'unavailable', label: 'US market status unavailable',
    detail: 'The trading calendar is unavailable for the current date.', checked_at: iso(now),
    next_change: null, next_regular_open: null, session_end: null, countdown_seconds: null,
    countdown_label: '', is_early_close: false,
    schedule_source: 'NYSE published holiday rules and scheduled early closes',
    source_url: 'https://www.nyse.com/trade/hours-calendars',
    extended_source_url: 'https://www.nasdaq.com/market-activity/stock-market-holiday-schedule',
    scope: 'Scheduled US equity regular session and Nasdaq/NYSE Arca pre-market and after-hours. ' +
      'Broker hours and overnight trading vary; unscheduled trading halts are not included. Uses your device clock.'
  };
  if (!next) return result;
  const opensIn = seconds(next.open);
  Object.assign(result, {state: 'closed', label: 'US markets closed',
    detail: `Regular session opens in ${duration(opensIn)} · ${displayTime(next.open)}.`,
    next_regular_open: iso(next.open), next_change: iso(next.pre), countdown_seconds: opensIn,
    countdown_label: `Regular session opens in ${duration(opensIn)}`});
  const current = schedule.find(session => session.day === day);
  if (!current) return result;
  const end = current.close + 4 * HOUR;
  result.is_early_close = current.early;
  if (current.open <= now && now < current.close) {
    const closesIn = seconds(current.close), label = current.early ? 'Early close' : 'Regular session closes';
    Object.assign(result, {state: 'open', label: 'US markets live · Regular session',
      detail: `${label} in ${duration(closesIn)} · ${displayTime(current.close)}.`,
      next_change: iso(current.close), session_end: iso(current.close), countdown_seconds: closesIn,
      countdown_label: `${label} in ${duration(closesIn)}`});
  } else if (current.pre <= now && now < current.open) {
    Object.assign(result, {state: 'pre_market', label: 'US markets · Pre-market trading',
      next_change: iso(current.open), session_end: iso(current.open)});
  } else if (current.close <= now && now < end) {
    Object.assign(result, {state: 'after_hours', label: 'US markets · After-hours trading',
      detail: `After-hours ends in ${duration(seconds(end))} · ${displayTime(end)}. ` +
        `Regular session reopens in ${duration(opensIn)} · ${displayTime(next.open)}.`,
      next_change: iso(end), session_end: iso(end)});
  }
  return result;
}
