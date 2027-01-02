// The component of the tab "Fortschritt". It lies inside the tracker component,
// which knows the selected exercise. It draws the chart of that exercise, or of
// the body weight, whose form and history are in weight.js.

import * as api from './api.js';
import { germanDate } from './dates.js';
import { drawPlot, loadLibrary } from './plot.js';

/** @typedef {import('./api.js').ProgressPoint} ProgressPoint */
/** @typedef {import('./api.js').BodyWeight} BodyWeight */
/** @typedef {import('./api.js').ApiError} ApiError */
/** @typedef {import('./plot.js').PlotPoint} PlotPoint */
/** @typedef {'top_weight' | 'volume' | 'max_reps'} ValueKey */
/** @typedef {number | 'weight' | null} Subject An exercise or the body weight. */
/** @typedef {'in_3_months' | 'in_1_year' | 'all'} RangeKey */

/**
 * What is used of the tracker component.
 *
 * @typedef {object} Tracker
 * @property {string} tab
 * @property {number | null} selectedId
 * @property {{ name: string } | undefined} selected
 * @property {boolean} weightShown "Körpergewicht" is chosen.
 * @property {string} today
 * @property {() => void} followDay
 * @property {boolean} storing A workout is being saved or deleted, or an exercise changed.
 * @property {boolean} missing Something of the training tab is not loaded.
 * @property {() => void} retry
 * @property {(message: string, failed: boolean) => void} notify
 * @property {() => Promise<void>} reload
 */

/** @type {{ key: ValueKey, label: string, unit: string }[]} */
const VALUES = [
  { key: 'top_weight', label: 'Höchstgewicht', unit: 'kg' },
  { key: 'volume', label: 'Volumen', unit: 'kg' },
  { key: 'max_reps', label: 'Meiste Wiederholungen', unit: 'Wdh.' },
];

const WEIGHT = { key: /** @type {const} */ ('weight'), label: 'Körpergewicht', unit: 'kg' };

/** @type {{ key: RangeKey, label: string }[]} */
const RANGES = [
  { key: 'in_3_months', label: '3 Monate' },
  { key: 'in_1_year', label: '1 Jahr' },
  { key: 'all', label: 'Alles' },
];

export function createProgress() {
  // Not part of the state: Alpine would wrap the chart, and follow() would
  // react to its own changes.
  let turn = 0; // of load(), so that only the latest one counts
  let plot = /** @type {{ destroy(): void } | null} */ (null);
  // The last exercise with workouts, or with a value chosen by the user.
  let shownId = /** @type {number | null} */ (null);

  // Beware of the names: Alpine merges this component with the tracker, and a
  // name here silently replaces the tracker's. A `form` or `dirty` here would
  // switch off the protection of unsaved input. A form in this tab needs its own
  // component with its own names.
  return {
    // Only for the type check: it adds nothing, Alpine provides these itself.
    .../** @type {AlpineMagics} */ ({}),
    values: VALUES,
    ranges: RANGES,
    // Of an exercise or of the body weight, oldest first. null: not loaded.
    points: /** @type {(ProgressPoint | BodyWeight)[] | null} */ (null),
    pointsOf: /** @type {Subject} */ (null),
    // Something was saved or deleted since the points were loaded.
    outdated: false,
    choice: /** @type {ValueKey} */ ('top_weight'), // by the user
    // Replaces the choice for an exercise without weight, until the user chooses.
    override: /** @type {ValueKey | null} */ (null),
    range: /** @type {RangeKey} */ ('all'),
    loading: false,
    error: '',
    picked: '', // date and value of the tapped point
    title: '', // the value that the chart shows
    summary: '', // of its points, empty without a chart

    init() {
      // The colors of the chart do not follow the mode by themselves.
      matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => this.draw());
      // The time ranges count back from today, also while the chart is open.
      this.$watch('today', (_, before) => {
        if (before) this.refresh(); // not when the day is set for the first time
      });
    },

    // The component around this one. Alpine lets `this` reach into it.
    /** @returns {Tracker} */
    get tracker() {
      return /** @type {Tracker} */ (/** @type {unknown} */ (this));
    },

    /** @returns {Subject} What the tab shows. */
    get subject() {
      return this.tracker.weightShown ? 'weight' : this.tracker.selectedId;
    },

    /** @returns {ValueKey | 'weight'} */
    get value() {
      return this.tracker.weightShown ? 'weight' : this.override ?? this.choice;
    },

    /** @returns {BodyWeight[]} Newest day first. */
    get weightHistory() {
      return this.pointsOf === 'weight' ? [.../** @type {BodyWeight[]} */ (this.points ?? [])].reverse() : [];
    },

    /** @returns {(ProgressPoint | BodyWeight)[]} */
    get inRange() {
      const { points, range } = this;
      return (points ?? []).filter((point) => range === 'all' || point[range]);
    },

    /** @returns {string} Of the chart, for screen readers. */
    get description() {
      // A getter: the exercise can get a new name while the chart stays.
      const name = this.tracker.weightShown ? '' : `, ${this.tracker.selected?.name}`;
      return this.summary && `Diagramm ${this.title}${name}. ${this.summary}`;
    },

    /** @returns {string} Why there is no chart. */
    get status() {
      if (this.loading) return 'Lädt …';
      if (!this.points) return '';
      const what = this.tracker.weightShown ? 'Körpergewicht' : 'Training';
      if (!this.points.length) return `Noch kein ${what}.`;
      return this.inRange.length ? '' : `Kein ${what} in diesem Zeitraum.`;
    },

    /**
     * Called by the page whenever one of these changes.
     *
     * @param {string} tab
     * @param {Subject} subject
     * @param {boolean} storing
     */
    follow(tab, subject, storing) {
      queueMicrotask(() => {
        const next = tab === 'progress' ? subject : null;
        // The same again, as after saving a body weight: it stays meanwhile.
        this.load(next, { storing, refresh: next !== null && next === this.pointsOf });
      });
    },

    // The page can come back, also on another day.
    onVisibility() {
      if (document.visibilityState === 'visible') this.refresh();
    },

    // Asks again. A chart that is shown stays meanwhile.
    refresh() {
      const { tab, storing } = this.tracker;
      if (tab === 'progress') this.load(this.subject, { storing, refresh: this.points !== null });
    },

    again() {
      const { storing, missing } = this.tracker;
      // The history stays if only the drawing has failed.
      this.load(this.subject, { storing, refresh: this.points !== null });
      // The other tab may have lost the same connection.
      if (missing) this.tracker.retry();
    },

    /**
     * Fetches the values and draws them.
     *
     * @param {Subject} id null: the chart is not shown.
     * @param {object} options
     * @param {boolean} options.storing Wait: the answer could miss what is saved.
     * @param {boolean} [options.refresh] Keep the chart while asking.
     */
    async load(id, { storing, refresh = false }) {
      const mine = ++turn;
      if (!refresh) this.discard();
      this.loading = !refresh && id !== null;
      if (id === null || storing) return;
      try {
        // The form and history of the body weight do not wait for the library.
        const [answer] = await Promise.all(
          id === 'weight' ? [api.listBodyWeights()] : [api.getProgress(id), loadLibrary()],
        );
        if (mine !== turn) return;
        this.loading = false;
        this.error = '';
        this.outdated = false;
        // The answer has told the time of the server.
        if (id === 'weight') this.tracker.followDay();
        const progress = Array.isArray(answer) ? null : answer;
        const points = Array.isArray(answer) ? [...answer].reverse() : answer.points;
        // Redraw only for news: it removes the date and value that are shown.
        const same = JSON.stringify(points) === JSON.stringify(this.points);
        if (same && (plot || id !== 'weight')) return;
        if (progress && typeof id === 'number') {
          if (id !== shownId || !progress.without_weight) {
            this.override = progress.without_weight ? 'max_reps' : null;
          }
          shownId = points.length ? id : null;
        }
        if (!same) {
          this.points = points;
          this.pointsOf = id;
        }
        if (id === 'weight' && points.length && !await this.loadDrawing(() => mine === turn)) return;
        this.draw();
      } catch (thrown) {
        const error = /** @type {ApiError} */ (thrown);
        // Without a connection, a chart that is shown stays, if it is not outdated.
        if (mine !== turn || (refresh && error.offline && !this.outdated)) return;
        this.discard();
        this.loading = false;
        if (error.status === 401) return; // the page asks for the password
        if (error.status === 404) {
          // Deleted elsewhere: show what is really there.
          this.tracker.notify(error.message, true);
          await this.tracker.reload();
        } else {
          this.error = `Laden fehlgeschlagen. ${error.message}`;
        }
      }
    },

    /**
     * Loads the library for a list that is already shown.
     *
     * @param {() => boolean} current No newer load has started.
     * @returns {Promise<boolean>} It can be drawn now.
     */
    async loadDrawing(current) {
      this.loading = !window.Chart;
      let failure = '';
      try {
        await loadLibrary();
      } catch (thrown) {
        failure = `Laden fehlgeschlagen. ${/** @type {ApiError} */ (thrown).message}`;
      }
      if (!current()) return false;
      this.loading = false;
      this.error = failure;
      return !failure;
    },

    discard() {
      this.points = null;
      this.pointsOf = null;
      this.error = '';
      this.draw();
    },

    draw() {
      plot?.destroy();
      plot = null;
      this.picked = '';
      this.summary = '';
      const { value, inRange } = this;
      if (!inRange.length || !window.Chart) return;

      const { label, unit } = [...VALUES, WEIGHT].find((v) => v.key === value) ?? WEIGHT;
      // Unlike in the form, "1.800" cannot be taken for input here.
      const format = (/** @type {number} */ number) =>
        `${number.toLocaleString('de-DE', { maximumSignificantDigits: 12 })} ${unit}`;
      // While the subject changes, the old points can lack the value.
      if (!inRange.every((point) => value in point)) return;
      const points = inRange.map((point) => ({
        date: point.date,
        value: /** @type {Record<string, number>} */ (/** @type {unknown} */ (point))[value] ?? 0,
      }));
      const [day, days] = value === 'weight' ? ['Tag', 'Tage'] : ['Trainingstag', 'Trainingstage'];
      const oneDay = (/** @type {PlotPoint} */ point) => `${germanDate(point.date)}: ${format(point.value)}`;

      const numbers = points.map((point) => point.value);
      const [start] = /** @type {[PlotPoint]} */ (points);
      const end = /** @type {PlotPoint} */ (points.at(-1));
      const summary = points.length === 1
        ? `Ein ${day}, ${oneDay(start)}.`
        : `${points.length} ${days}. Erster ${oneDay(start)}, letzter ${oneDay(end)}. `
          + `Niedrigster Wert ${format(Math.min(...numbers))}, höchster ${format(Math.max(...numbers))}.`;
      this.title = label;
      this.summary = summary.replaceAll('..', '.'); // no second point after "Wdh."

      // Not $refs: the canvas belongs to the component of weight.js.
      const canvas = /** @type {HTMLCanvasElement} */ (document.querySelector('#panel-progress canvas'));
      plot = drawPlot(canvas, {
        points,
        format,
        whole: value === 'max_reps',
        onPick: (point) => { this.picked = oneDay(point); },
      });
    },

    /** @param {ValueKey} key */
    choose(key) {
      this.choice = key;
      this.override = null;
      // Also while loading: the answer must not replace this choice.
      shownId = this.tracker.selectedId;
      this.draw();
    },

    /** @param {RangeKey} key */
    chooseRange(key) {
      this.range = key;
      this.draw();
    },
  };
}
