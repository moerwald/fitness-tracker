// The body weight in the tab "Fortschritt": the selection, the form and the
// history. This component lies inside those of progress.js and tracker.js and
// uses their names, such as `run`, `ask` and `today`. Its own names must differ
// from theirs: Alpine merges them.

import * as api from './api.js';
import { followDate, germanDate } from './dates.js';
import { toNumber } from './numbers.js';

/** @typedef {import('./api.js').BodyWeight} BodyWeight */
/** @typedef {import('./api.js').ApiError} ApiError */

/**
 * @typedef {object} Draft
 * @property {number | null} id Of the value that is being changed.
 * @property {string} date
 * @property {string} filledDate
 * @property {boolean} frozen Once true, the date no longer follows the current day.
 * @property {string} weight As typed.
 * @property {string} filled The weight at the start.
 */

/**
 * What is used of the components around this one.
 *
 * @typedef {object} Around
 * @property {string} tab
 * @property {number | null} selectedId
 * @property {boolean} weightShown
 * @property {string} today
 * @property {boolean} outdated
 * @property {() => void} followDay
 * @property {() => Promise<boolean>} mayDrop
 * @property {(id: number) => Promise<void>} show
 * @property {(question: string, yes: string, no: string) => Promise<boolean>} ask
 * @property {(message: string, failed?: boolean) => void} notify
 * @property {(action: () => Promise<void>, onError?: (error: ApiError) => void) => Promise<void>} run
 * @property {(change: () => Promise<unknown>) => Promise<void>} store
 */

/**
 * @param {BodyWeight | null} entry null: the form for a new value.
 * @param {string} today
 * @param {(weight: number) => string} format
 * @returns {Draft}
 */
function toDraft(entry, today, format) {
  const date = entry?.date ?? today;
  const weight = entry ? format(entry.weight) : '';
  return { id: entry?.id ?? null, date, filledDate: date, frozen: false, weight, filled: weight };
}

/** @param {string} text */
const typed = (text) => toNumber(text, /^-?(\d+(\.\d*)?|\.\d+)$/);

export function createWeight() {
  return {
    // Only for the type check: it adds nothing, Alpine provides these itself.
    .../** @type {AlpineMagics} */ ({}),
    draft: /** @type {Draft | null} */ (null), // the form
    draftError: '',

    /** @returns {Around & { germanNumber: (number: number) => string }} */
    get around() {
      return /** @type {any} */ (this);
    },

    /** @returns {boolean} Unsaved input. */
    get draftDirty() {
      const { draft } = this;
      return draft !== null && (typed(draft.weight) !== typed(draft.filled) || draft.date !== draft.filledDate);
    },

    /** @param {BodyWeight | null} [entry] */
    newDraft(entry = null) {
      const { today, germanNumber } = this.around;
      this.draft = toDraft(entry, today, germanNumber);
      this.draftError = '';
    },

    /**
     * Called by the page. The form appears once the server has told the day,
     * and an untouched one follows midnight.
     *
     * @param {string} today
     * @param {unknown} loaded What the points belong to.
     */
    tend(today, loaded) {
      if (!this.draft && loaded === 'weight') this.newDraft();
      if (this.draft) followDate(this.draft, today);
    },

    /** @param {Event} event The input. The first one fixes the date. */
    startDraft(event) {
      const draft = /** @type {Draft} */ (this.draft);
      if (draft.frozen) return;
      if (/** @type {HTMLInputElement} */ (event.target).type !== 'date') {
        this.around.followDay();
        followDate(draft, this.around.today);
      }
      draft.frozen = true;
    },

    async mayDropDraft() {
      return !this.draftDirty || this.around.ask('Nicht gespeicherte Eingaben verwerfen?', 'Verwerfen', 'Nein');
    },

    /**
     * The selection of this tab. Input is only dropped after every question has
     * been answered with yes.
     *
     * @param {HTMLSelectElement} select
     */
    async selectSubject(select) {
      const { around } = this;
      if (select.value === 'weight') {
        around.weightShown = true; // the workout form stays as it is
        return;
      }
      const id = Number(select.value);
      const leaving = around.weightShown;
      const another = id !== around.selectedId;
      if ((leaving && !await this.mayDropDraft()) || (another && !await around.mayDrop())) {
        select.value = leaving ? 'weight' : String(around.selectedId);
        return;
      }
      if (leaving) this.draft = null;
      around.weightShown = false;
      if (another) around.run(() => around.show(id));
    },

    saveDraft() {
      const { around } = this;
      this.draftError = '';
      around.run(async () => {
        const draft = /** @type {Draft} */ (this.draft);
        around.followDay();
        followDate(draft, around.today); // an untouched form is saved with the current day
        const { id, date, weight } = draft;
        let replaces = /** @type {number | undefined} */ (undefined);
        for (;;) {
          try {
            await around.store(async () => {
              const entry = { date, weight, replaces };
              await (id ? api.changeBodyWeight(id, entry) : api.addBodyWeight(entry));
              around.outdated = true;
            });
            break;
          } catch (thrown) {
            const { status, message, stored } = /** @type {ApiError} */ (thrown);
            if (status === 404) this.newDraft(); // deleted elsewhere
            if (status !== 409 || !stored) throw thrown;
            if (!await around.ask(message, 'Ersetzen', 'Nein')) return;
            replaces = stored.weight;
          }
        }
        around.notify(id ? 'Änderung gespeichert.' : 'Körpergewicht gespeichert.');
        this.newDraft();
      }, (error) => {
        this.draftError = error.message;
        // The form with the error is not on the screen.
        if (around.tab !== 'progress' || !around.weightShown) {
          around.notify(`Körpergewicht: ${error.message}`, true);
        }
        // No answer: it may be stored, so a repeat must send the same date.
        if (!error.status && this.draft) this.draft.frozen = true;
      });
    },

    /** @param {BodyWeight} entry */
    async editEntry(entry) {
      if (this.draft?.id !== entry.id) {
        if (!await this.mayDropDraft()) return;
        this.newDraft(entry);
      }
      this.$nextTick(() => document.getElementById('weight-form')?.scrollIntoView({ behavior: 'smooth' }));
    },

    /** @param {BodyWeight} entry */
    async deleteEntry(entry) {
      const { around } = this;
      const question = `Das Körpergewicht vom ${germanDate(entry.date)} endgültig löschen?`;
      if (!await around.ask(question, 'Löschen', 'Abbrechen')) return;
      around.run(async () => {
        await around.store(async () => {
          await api.deleteBodyWeight(entry.id);
          around.outdated = true;
        });
        if (this.draft?.id === entry.id) this.newDraft();
        around.notify('Wert gelöscht.');
      });
    },
  };
}
