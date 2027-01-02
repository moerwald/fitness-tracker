// Access to the server, and what it sends.

import { setServerTime } from './dates.js';
import { NO_CONNECTION } from './messages.js';

/** @typedef {{ id: number, name: string }} Exercise */
/** @typedef {{ weight: number | null, reps: number }} StoredSet */
/** @typedef {{ date: string, note: string, sets: StoredSet[] }} Template */
/** @typedef {Template & { id: number }} Workout */
/** @typedef {{ workouts: Workout[], older: number }} History */
/** @typedef {Workout & { exercise_id: number, exercise: string }} DayWorkout */
/**
 * The values of one day, and the time ranges that it belongs to.
 *
 * @typedef {object} ProgressPoint
 * @property {string} date
 * @property {number} top_weight
 * @property {number} volume
 * @property {number} max_reps
 * @property {boolean} in_3_months
 * @property {boolean} in_1_year
 */
/** @typedef {{ without_weight: boolean, points: ProgressPoint[] }} Progress */
/** @typedef {{ id: number, date: string, weight: number }} StoredWeight */
/** @typedef {StoredWeight & { in_3_months: boolean, in_1_year: boolean }} BodyWeight */
/**
 * A body weight as it is sent: the text as typed.
 *
 * @typedef {object} BodyWeightInput
 * @property {string} date
 * @property {string} weight
 * @property {number} [replaces] The stored value that may be replaced.
 */
/**
 * The value to change or delete, as the user has seen it.
 *
 * @typedef {{ shown_date: string, shown_weight: number }} ShownWeight
 */
/**
 * A workout as it is sent: unreadable input goes as typed, see numbers.js.
 *
 * @typedef {object} WorkoutInput
 * @property {string} date
 * @property {string} note
 * @property {{ weight: number | string | null, reps: number | string | null }[]} sets
 */

/**
 * What api() throws. An answer of the server has a status.
 *
 * @typedef {object} ApiError
 * @property {string} message
 * @property {number} [status]
 * @property {boolean} [password_missing] No password is set on the server yet.
 * @property {boolean} [offline] The request got no answer.
 * @property {boolean} [unreadable] The answer is not one of the app.
 * @property {Exercise} [existing] The exercise that already has the name.
 * @property {number} [id] The workout that the form has already created.
 * @property {Workout} [workout] What is stored now instead of the shown workout.
 * @property {StoredWeight} [stored] The other body weight of the day.
 * @property {StoredWeight} [current] What is stored now instead of the shown value.
 */

const LOGIN = '/api/login';

let onRefused = (/** @type {ApiError} */ _error, /** @type {boolean} */ _action) => {};
let logins = 0; // so far in this page

/**
 * Called when the server refuses a request because the login has ended. `action`:
 * the request would have changed something.
 *
 * @param {(error: ApiError, action: boolean) => void} callback
 */
export function onLoggedOut(callback) {
  onRefused = callback;
}

// The device has been logged in again: a request that was sent before this and
// is refused is sent once more.
export function noteLogin() {
  logins += 1;
}

/**
 * @param {'GET' | 'POST' | 'PUT' | 'DELETE'} method
 * @param {string} url
 * @param {object} [body]
 * @returns {Promise<any>} The answer as JSON, null if it has none.
 */
async function api(method, url, body) {
  const login = logins;
  let response;
  try {
    response = await fetch(url, {
      method,
      headers: body ? { 'Content-Type': 'application/json' } : {},
      body: body ? JSON.stringify(body) : undefined,
      // With it the server knows that a login came over HTTPS.
      referrerPolicy: 'same-origin',
      signal: AbortSignal.timeout?.(20000),
    });
  } catch {
    throw { message: NO_CONNECTION, offline: true };
  }
  const serverTime = response.headers.get('X-Server-Time');
  if (serverTime) setServerTime(Number(serverTime));
  if (response.status === 204) return null;
  let data;
  try {
    data = await response.json();
  } catch {
    throw { message: 'Unerwartete Antwort vom Server.', unreadable: true };
  }
  if (response.status === 401 && url !== LOGIN) {
    // Sent before the last login, and refused, so nothing is stored: once more.
    if (login !== logins) return api(method, url, body);
    onRefused(data, method !== 'GET');
  }
  if (!response.ok) throw { ...data, status: response.status };
  return data;
}

// One function for each request, so that the type check knows what is sent and
// what comes back.

/** @param {string} password */
export async function logIn(password) {
  await api('POST', LOGIN, { password });
  noteLogin();
}

/**
 * @param {string} oldPassword
 * @param {string} newPassword
 * @returns {Promise<null>}
 */
export const changePassword = (oldPassword, newPassword) =>
  api('POST', '/api/password', { old_password: oldPassword, new_password: newPassword });

/** @returns {Promise<null>} */
export const logOut = () => api('POST', '/api/logout');

/** @returns {Promise<null>} */
export const logOutEverywhere = () => api('POST', '/api/logout-all');

/** @returns {Promise<Exercise[]>} */
export const listExercises = () => api('GET', '/api/exercises');

/**
 * @param {string} name
 * @returns {Promise<Exercise>}
 */
export const addExercise = (name) => api('POST', '/api/exercises', { name });

/**
 * @param {number} id
 * @param {string} name
 * @returns {Promise<Exercise>}
 */
export const renameExercise = (id, name) => api('PUT', `/api/exercises/${id}`, { name });

/**
 * @param {number} id
 * @returns {Promise<null>}
 */
export const deleteExercise = (id) => api('DELETE', `/api/exercises/${id}`);

/**
 * @param {number} exerciseId
 * @returns {Promise<Template>}
 */
export const getTemplate = (exerciseId) => api('GET', `/api/exercises/${exerciseId}/template`);

/**
 * The newest workouts of an exercise. `older` counts those after the last one.
 *
 * @param {number} exerciseId
 * @param {object} [step]
 * @param {number} [step.limit] At least as many, if there are; else the server's 10.
 * @param {Workout} [step.before] Only those that come after this one.
 * @param {number[]} [step.downTo] Workouts that must be among them.
 * @returns {Promise<History>}
 */
export const listWorkouts = (exerciseId, { limit, before, downTo = [] } = {}) => {
  const query = new URLSearchParams();
  if (limit) query.set('limit', String(limit));
  if (before) {
    query.set('before_day', before.date);
    query.set('before_id', String(before.id));
  }
  for (const id of downTo) query.append('down_to', String(id));
  const search = String(query); // not query.size, which is newer in Safari
  return api('GET', `/api/exercises/${exerciseId}/workouts${search && `?${search}`}`);
};

/**
 * @param {number} exerciseId
 * @param {WorkoutInput & { form_id: string | null }} workout
 * @returns {Promise<{ id: number }>}
 */
export const addWorkout = (exerciseId, workout) =>
  api('POST', `/api/exercises/${exerciseId}/workouts`, workout);

/**
 * @param {number} id
 * @param {WorkoutInput & { shown: Template }} workout `shown`: as the user has
 * seen it before the change.
 * @returns {Promise<{ id: number }>}
 */
export const changeWorkout = (id, workout) => api('PUT', `/api/workouts/${id}`, workout);

/**
 * @param {number} id
 * @param {Template} shown The workout as the user has seen it.
 * @returns {Promise<null>}
 */
export const deleteWorkout = (id, shown) => api('DELETE', `/api/workouts/${id}`, { shown });

/**
 * @param {number} exerciseId
 * @returns {Promise<Progress>}
 */
export const getProgress = (exerciseId) => api('GET', `/api/exercises/${exerciseId}/progress`);

/** @returns {Promise<BodyWeight[]>} Newest day first. */
export const listBodyWeights = () => api('GET', '/api/body-weights');

/**
 * @param {BodyWeightInput} entry
 * @returns {Promise<{ id: number }>}
 */
export const addBodyWeight = (entry) => api('POST', '/api/body-weights', entry);

/**
 * @param {number} id
 * @param {BodyWeightInput & ShownWeight} entry
 * @returns {Promise<{ id: number }>}
 */
export const changeBodyWeight = (id, entry) => api('PUT', `/api/body-weights/${id}`, entry);

/**
 * @param {number} id
 * @param {ShownWeight} shown
 * @returns {Promise<null>}
 */
export const deleteBodyWeight = (id, shown) => api('DELETE', `/api/body-weights/${id}`, shown);

/** @returns {Promise<string[]>} All days with a workout, as YYYY-MM-DD. */
export const listWorkoutDays = () => api('GET', '/api/workout-days');

/**
 * @param {string} day
 * @returns {Promise<DayWorkout[]>} Logged first comes first.
 */
export const listDayWorkouts = (day) => api('GET', `/api/workout-days/${day}`);
