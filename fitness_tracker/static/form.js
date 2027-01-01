// The form for one workout: what it holds and what it sends.

import { germanNumber, toNumber } from './numbers.js';

export const MAX_SETS = 50; // also in workouts.py

/** @typedef {import('./api.js').Template} Template */

/** @typedef {{ key: number, weight: string, reps: string }} FormSet */

/**
 * @typedef {object} Form
 * @property {number | null} id Of the workout that is being changed.
 * @property {string | null} formId Of a new form.
 * @property {string} date
 * @property {string} filledDate
 * @property {boolean} frozen Once true, the date no longer follows the current day.
 * @property {string} note
 * @property {FormSet[]} sets
 * @property {string} [filled] The content at the start, to detect unsaved input.
 * @property {Template | null} shown The workout that is being changed, as the
 * user has seen it. The server changes it only if it is still stored like this.
 */

let setKey = 0;

/**
 * A set of the form. The key tells them apart in the page.
 *
 * @param {string} weight
 * @param {string} reps
 * @returns {FormSet}
 */
export function newSet(weight, reps) {
  return { key: ++setKey, weight, reps };
}

// Not crypto.randomUUID: that one is missing over plain http.
function newFormId() {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
}

/** @param {Form} form */
export function toWorkout(form) {
  return {
    date: form.date,
    note: form.note,
    sets: form.sets.map((set) => ({
      weight: toNumber(set.weight, /^-?(\d+(\.\d*)?|\.\d+)$/),
      reps: toNumber(set.reps, /^-?\d+$/),
    })),
  };
}

/**
 * What the user can type, apart from the date, to detect unsaved input.
 *
 * @param {Form} form
 */
export function content(form) {
  const { note, sets } = toWorkout(form);
  return JSON.stringify([note, sets]);
}

/**
 * @param {Template} workout
 * @param {number | null} [id]
 * @returns {Form}
 */
export function toForm(workout, id = null) {
  /** @type {Form} */
  const form = {
    id,
    formId: id ? null : newFormId(),
    shown: id ? workout : null,
    date: workout.date,
    filledDate: workout.date,
    frozen: false,
    note: workout.note,
    sets: workout.sets.map((set) =>
      newSet(set.weight === null ? '' : germanNumber(set.weight), String(set.reps))),
  };
  form.filled = content(form);
  return form;
}

/**
 * The user has now been shown what is stored. The whole input stays, and it is
 * unsaved as far as it differs from that.
 *
 * @param {Form} form Of a stored workout.
 * @param {Template} current
 */
export function rebase(form, current) {
  form.shown = current;
  form.filled = content(toForm(current, form.id));
  form.filledDate = current.date;
}

/**
 * The workout of the form is gone. The input stays, for a new workout with this
 * date (DEVICE-3).
 *
 * @param {Form} form
 */
export function keepAsNew(form) {
  form.id = null;
  // Kept until it is stored, so that repeating a save stores nothing twice.
  form.formId = newFormId();
  form.shown = null;
  form.frozen = true; // the date does not follow midnight
  form.filled = ''; // all of it is unsaved input
}
