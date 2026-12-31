// The component of the tab "Fortschritt". It lies inside the tracker component,
// which knows the selected exercise.

import * as api from './api.js';
import { germanDate } from './dates.js';
import { drawPlot, loadLibrary } from './plot.js';

/** @typedef {import('./api.js').ProgressPoint} ProgressPoint */
/** @typedef {import('./api.js').ApiError} ApiError */
/** @typedef {import('./plot.js').PlotPoint} PlotPoint */
/** @typedef {'top_weight' | 'volume' | 'max_reps'} ValueKey */
/** @typedef {'in_3_months' | 'in_1_year' | 'all'} RangeKey */

/**
 * What is used of the tracker component.
 *
 * @typedef {object} Tracker
 * @property {string} tab
 * @property {number | null} selectedId
 * @property {{ name: string } | undefined} selected
 * @property {boolean} storing A workout is being saved or deleted.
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
    points: /** @type {ProgressPoint[] | null} */ (null), // null: not loaded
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

    /** @returns {ValueKey} */
    get value() {
      return this.override ?? this.choice;
    },

    /** @returns {ProgressPoint[]} */
    get inRange() {
      const { points, range } = this;
      return (points ?? []).filter((point) => range === 'all' || point[range]);
    },

    /** @returns {string} Of the chart, for screen readers. */
    get description() {
      // A getter: the exercise can get a new name while the chart stays.
      return this.summary && `Diagramm ${this.title}, ${this.tracker.selected?.name}. ${this.summary}`;
    },

    /** @returns {string} Why there is no chart. */
    get status() {
      if (this.loading) return 'Lädt …';
      if (!this.points) return '';
      if (!this.points.length) return 'Noch kein Training.';
      return this.inRange.length ? '' : 'Kein Training in diesem Zeitraum.';
    },

    /**
     * Called by the page whenever one of these changes.
     *
     * @param {string} tab
     * @param {number | null} id
     * @param {boolean} storing
     */
    follow(tab, id, storing) {
      queueMicrotask(() => this.load(tab === 'progress' ? id : null, { storing }));
    },

    // The page can come back, also on another day.
    onVisibility() {
      if (document.visibilityState === 'visible') this.refresh();
    },

    // Asks again. A chart that is shown stays meanwhile.
    refresh() {
      const { tab, selectedId, storing } = this.tracker;
      if (tab === 'progress') this.load(selectedId, { storing, refresh: this.points !== null });
    },

    again() {
      const { selectedId, storing, missing } = this.tracker;
      this.load(selectedId, { storing });
      // The other tab may have lost the same connection.
      if (missing) this.tracker.retry();
    },

    /**
     * Fetches the values of the exercise and draws them.
     *
     * @param {number | null} id null: the chart is not shown.
     * @param {object} options
     * @param {boolean} options.storing Wait: the answer could miss the workout.
     * @param {boolean} [options.refresh] Keep the chart while asking.
     */
    async load(id, { storing, refresh = false }) {
      const mine = ++turn;
      if (!refresh) this.discard();
      this.loading = !refresh && id !== null;
      if (id === null || storing) return;
      try {
        const [progress] = await Promise.all([api.getProgress(id), loadLibrary()]);
        if (mine !== turn) return;
        this.loading = false;
        this.error = '';
        // Redraw only for news: it removes the date and value that are shown.
        if (JSON.stringify(progress.points) === JSON.stringify(this.points)) return;
        if (id !== shownId || !progress.without_weight) {
          this.override = progress.without_weight ? 'max_reps' : null;
        }
        shownId = progress.points.length ? id : null;
        this.points = progress.points;
        this.draw();
      } catch (thrown) {
        const error = /** @type {ApiError} */ (thrown);
        // Without a connection, a chart that is shown stays.
        if (mine !== turn || (refresh && error.offline)) return;
        this.discard();
        this.loading = false;
        if (error.status === 404) {
          // Deleted elsewhere: show what is really there.
          this.tracker.notify(error.message, true);
          await this.tracker.reload();
        } else {
          this.error = `Laden fehlgeschlagen. ${error.message}`;
        }
      }
    },

    discard() {
      this.points = null;
      this.error = '';
      this.draw();
    },

    draw() {
      plot?.destroy();
      plot = null;
      this.picked = '';
      this.summary = '';
      const { value, inRange } = this;
      if (!inRange.length) return;

      const { label, unit } = /** @type {typeof VALUES[number]} */ (VALUES.find((v) => v.key === value));
      // Unlike in the form, "1.800" cannot be taken for input here.
      const format = (/** @type {number} */ number) =>
        `${number.toLocaleString('de-DE', { maximumSignificantDigits: 12 })} ${unit}`;
      const points = inRange.map((point) => ({ date: point.date, value: point[value] }));
      const oneDay = (/** @type {PlotPoint} */ point) => `${germanDate(point.date)}: ${format(point.value)}`;

      const numbers = points.map((point) => point.value);
      const [start] = /** @type {[PlotPoint]} */ (points);
      const end = /** @type {PlotPoint} */ (points.at(-1));
      const summary = points.length === 1
        ? `Ein Trainingstag, ${oneDay(start)}.`
        : `${points.length} Trainingstage. Erster ${oneDay(start)}, letzter ${oneDay(end)}. `
          + `Niedrigster Wert ${format(Math.min(...numbers))}, höchster ${format(Math.max(...numbers))}.`;
      this.title = label;
      this.summary = summary.replaceAll('..', '.'); // no second point after "Wdh."

      plot = drawPlot(/** @type {HTMLCanvasElement} */ (this.$refs.canvas), {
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
