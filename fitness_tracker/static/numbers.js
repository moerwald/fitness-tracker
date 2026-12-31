// Numbers as they are typed and shown.

/**
 * Comma and point are both the decimal sign. Anything that is not a number is
 * sent as typed, so that the server rejects it: the rules are checked there.
 *
 * @param {string} text
 * @param {RegExp} pattern What a number looks like.
 */
export function toNumber(text, pattern) {
  const value = String(text).trim().replace(',', '.');
  if (value === '') return null;
  return pattern.test(value) ? Number(value) : value;
}

/**
 * German, and never "1.000" or "1e-7": a point is a decimal sign when typed.
 *
 * @param {number} number
 */
export function germanNumber(number) {
  return number.toLocaleString('de-DE', { useGrouping: false, maximumSignificantDigits: 15 });
}
