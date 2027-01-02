// The component of the tab "Kalender" (0011). It lies inside the tracker
// component, which knows today and the selected exercise.

import * as api from './api.js';
import { addMonths, calendarMonth, germanDate } from './dates.js';
import { GONE } from './tracker.js';

/** @typedef {import('./api.js').DayWorkout} DayWorkout */
/** @typedef {import('./api.js').ApiError} ApiError */

/**
 * What is used of the tracker component.
 *
 * @typedef {object} Tracker
 * @property {string} tab
 * @property {number | null} selectedId
 * @property {string} today
 * @property {() => void} followDay
 * @property {boolean} storing A workout or an exercise is being changed.
 * @property {boolean} missing Something of the training tab is not loaded.
 * @property {() => void} retry
 * @property {(message: string, failed: boolean) => void} notify
 * @property {string} message
 * @property {boolean} loaded The history of the selected exercise.
 * @property {{ id: number }[]} workouts That history.
 * @property {() => Promise<void>} reload
 * @property {() => Promise<boolean>} mayDrop
 * @property {(id: number) => Promise<void>} show
 * @property {(tab: 'training') => void} showTab
 * @property {(action: () => Promise<void>) => Promise<void>} run
 * @property {(callback: () => void) => void} $nextTick
 */

export function createCalendar() {
  let turn = 0; // of loadCalendar(), so that only the latest one counts

  // Beware of the names: Alpine merges this component with the tracker, and a
  // name here silently replaces the tracker's.
  return {
    trainedDays: /** @type {string[] | null} */ (null), // null: not loaded
    chosenDay: '', // empty until the server has told today
    shownMonth: '', // YYYY-MM
    dayWorkouts: /** @type {DayWorkout[] | null} */ (null), // of chosenDay
    calendarError: '',

    // The component around this one. Alpine lets `this` reach into it.
    /** @returns {Tracker} */
    get tracker() {
      return /** @type {Tracker} */ (/** @type {unknown} */ (this));
    },

    get month() {
      return this.shownMonth ? calendarMonth(this.shownMonth) : { name: '', blanks: 0, days: [] };
    },

    /** @returns {boolean} There is no month to go forward to. */
    get newestMonth() {
      return this.shownMonth >= this.tracker.today.slice(0, 7);
    },

    /** @param {string} day */
    hasWorkout(day) {
      return Boolean(this.trainedDays?.includes(day));
    },

    /** @param {string} day For screen readers. */
    dayLabel(day) {
      return `${germanDate(day)}, ${this.hasWorkout(day) ? 'mit' : 'ohne'} Training`;
    },

    /**
     * Called by the page whenever one of these changes.
     *
     * @param {string} tab
     * @param {boolean} storing
     */
    followCalendar(tab, storing) {
      queueMicrotask(() => {
        if (tab === 'calendar') {
          this.loadCalendar(storing, this.trainedDays !== null);
        } else {
          // What is stored may change meanwhile: it is asked for again.
          turn += 1;
          this.dropCalendar();
        }
      });
    },

    // The page can come back, also on another day.
    wakeCalendar() {
      const { tab, storing } = this.tracker;
      if (document.visibilityState === 'visible' && tab === 'calendar') {
        this.loadCalendar(storing, this.trainedDays !== null);
      }
    },

    loadAgain() {
      const { storing, missing } = this.tracker;
      this.calendarError = ''; // "Lädt …" shows at once
      this.loadCalendar(storing, this.trainedDays !== null);
      // The other tabs may have lost the same connection.
      if (missing) this.tracker.retry();
    },

    dropCalendar() {
      this.trainedDays = null;
      this.dayWorkouts = null;
      this.calendarError = '';
    },

    /**
     * Fetches the days with a workout and the list of the selected day.
     *
     * @param {boolean} storing Wait: the answer could miss what is saved.
     * @param {boolean} refresh Keep what is shown while asking.
     */
    async loadCalendar(storing, refresh) {
      const mine = ++turn;
      if (!refresh) this.dropCalendar();
      if (storing) return;
      // Asked for at once with the days, so that a tap does not wait twice. The
      // first load has to wait: the days tell today.
      const asked = this.chosenDay;
      const early = asked ? api.listDayWorkouts(asked) : null;
      early?.catch(() => {}); // handled where it is awaited
      let answered = false; // the days have arrived
      try {
        const days = await api.listWorkoutDays();
        if (mine !== turn) return;
        answered = true;
        // The answer has told the time of the server.
        this.tracker.followDay();
        const { today } = this.tracker;
        // Also a day that the clock of the phone, ahead of the server, had taken
        // for today: the server refuses it.
        if (!this.chosenDay || this.chosenDay > today) {
          this.chosenDay = today;
          this.shownMonth = today.slice(0, 7);
          this.dayWorkouts = null;
        }
        this.trainedDays = days;
        const workouts = await (early && this.chosenDay === asked ? early : api.listDayWorkouts(this.chosenDay));
        if (mine !== turn) return;
        this.dayWorkouts = workouts;
        this.calendarError = '';
      } catch (thrown) {
        if (mine !== turn) return;
        const { status, message, offline } = /** @type {ApiError} */ (thrown);
        // Without a connection, what is shown stays.
        if (refresh && offline && this.dayWorkouts) return;
        // If only the list failed, the month stays: another day can be tapped.
        if (status === 401 || !(answered || (refresh && offline))) this.trainedDays = null;
        this.dayWorkouts = null;
        if (status === 401) return; // the page asks for the password
        this.calendarError = `Laden fehlgeschlagen. ${message}`;
      }
    },

    /** @param {string} day */
    pickDay(day) {
      if (day !== this.chosenDay) this.dayWorkouts = null;
      this.chosenDay = day;
      this.calendarError = '';
      this.loadCalendar(this.tracker.storing, true);
    },

    /** @param {1 | -1} step */
    turnMonth(step) {
      if (step > 0 && this.newestMonth) return;
      this.shownMonth = addMonths(this.shownMonth, step);
    },

    /**
     * Opens the tab "Training" at this workout.
     *
     * @param {DayWorkout} workout
     */
    async openWorkout({ id, exercise_id: exerciseId }) {
      const { tracker } = this;
      // The form of the selected exercise stays as it is.
      const another = exerciseId !== tracker.selectedId;
      if (another && !await tracker.mayDrop()) return;
      tracker.run(async () => {
        tracker.showTab('training');
        // reload() too: the workout or the exercise may be from another device.
        await (another ? tracker.show(exerciseId) : tracker.reload());
        // A failed load and a deleted exercise have their own message.
        if (!tracker.loaded) return;
        if (!tracker.workouts.some((workout) => workout.id === id)) {
          // reload() may have said it already, and that the input was kept.
          if (!tracker.message.startsWith(GONE)) tracker.notify(GONE, true);
          return;
        }
        // A frame later: the panel and the height of the note are there then.
        tracker.$nextTick(() => requestAnimationFrame(() => {
          document.getElementById(`workout-${id}`)?.scrollIntoView({ behavior: 'smooth' });
        }));
      });
    },
  };
}
