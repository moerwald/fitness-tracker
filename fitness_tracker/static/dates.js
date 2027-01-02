// "Today" and the German form of a date.

// Server time minus the phone's time, in milliseconds.
let clockSkew = 0;

/** @param {number} time The server's time, in milliseconds since 1970. */
export function setServerTime(time) {
  clockSkew = time - Date.now();
}

// "Today" is the day in Berlin, by the server's clock: see TRAINING-16 and 17.
export function berlinDay() {
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone: 'Europe/Berlin', year: 'numeric', month: '2-digit', day: '2-digit',
  }).formatToParts(Date.now() + clockSkew);
  /** @param {Intl.DateTimeFormatPartTypes} type */
  const part = (type) => parts.find((entry) => entry.type === type)?.value;
  return `${part('year')}-${part('month')}-${part('day')}`;
}

/**
 * The date of an untouched form for something new follows the current day
 * (TRAINING-17). The first input freezes it.
 *
 * @param {{ id: number | null, frozen: boolean, date: string, filledDate: string }} form
 * @param {string} today
 */
export function followDate(form, today) {
  if (!form.id && !form.frozen) form.date = form.filledDate = today;
}

/** @param {string} iso A date as YYYY-MM-DD. */
export function germanDate(iso) {
  return iso ? iso.split('-').reverse().join('.') : '';
}


// The months of the calendar, as YYYY-MM. Calculated in UTC from this text, so
// that the time zone of the phone has no part in it.

/** @param {string} month */
function firstDay(month) {
  const [year, number] = month.split('-').map(Number);
  return new Date(Date.UTC(year, number - 1, 1));
}

/**
 * @param {string} month
 * @param {number} step Months later, or earlier if negative.
 */
export function addMonths(month, step) {
  const date = firstDay(month);
  date.setUTCMonth(date.getUTCMonth() + step);
  return date.toISOString().slice(0, 7);
}

/**
 * @param {string} month
 * @returns {{ name: string, blanks: number, days: string[] }} `blanks`: the
 * places before the first day in a week that starts on Monday.
 */
export function calendarMonth(month) {
  const first = firstDay(month);
  const last = firstDay(addMonths(month, 1));
  last.setUTCDate(0);
  return {
    name: first.toLocaleDateString('de-DE', { month: 'long', year: 'numeric', timeZone: 'UTC' }),
    blanks: (first.getUTCDay() + 6) % 7,
    days: Array.from({ length: last.getUTCDate() }, (_, i) => `${month}-${String(i + 1).padStart(2, '0')}`),
  };
}
