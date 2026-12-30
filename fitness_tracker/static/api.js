// Access to the server, and what it sends.

import { setServerTime } from './dates.js';

/** @typedef {{ id: number, name: string }} Exercise */
/** @typedef {{ weight: number | null, reps: number }} StoredSet */
/** @typedef {{ date: string, note: string, sets: StoredSet[] }} Template */
/** @typedef {Template & { id: number }} Workout */

/**
 * What api() throws. An answer of the server has a status.
 *
 * @typedef {object} ApiError
 * @property {string} message
 * @property {number} [status]
 * @property {Exercise} [existing] The exercise that already has the name.
 * @property {number} [id] The workout that the form has already created.
 */

/**
 * @param {'GET' | 'POST' | 'PUT' | 'DELETE'} method
 * @param {string} url
 * @param {object} [body]
 * @returns {Promise<any>} The answer as JSON, null if it has none.
 */
export async function api(method, url, body) {
  let response;
  try {
    response = await fetch(url, {
      method,
      headers: body ? { 'Content-Type': 'application/json' } : {},
      body: body ? JSON.stringify(body) : undefined,
      signal: AbortSignal.timeout?.(20000),
    });
  } catch {
    throw { message: 'Keine Verbindung zum Server.' };
  }
  const serverTime = response.headers.get('X-Server-Time');
  if (serverTime) setServerTime(Number(serverTime));
  if (response.status === 204) return null;
  let data;
  try {
    data = await response.json();
  } catch {
    throw { message: 'Unerwartete Antwort vom Server.' };
  }
  if (!response.ok) throw { ...data, status: response.status };
  return data;
}
