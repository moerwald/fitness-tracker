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

