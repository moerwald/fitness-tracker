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
 * @property {string} filled The weight at the start. With `filledDate` it is the
 * stored value that the user has seen.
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
 * @property {BodyWeight[]} weightHistory
 * @property {() => void} followDay
 * @property {() => Promise<boolean>} mayDrop
 * @property {(id: number) => Promise<void>} show
 * @property {(question: string, yes: string, no: string) => Promise<boolean>} ask
 * @property {(message: string, failed?: boolean) => void} notify
 * @property {() => void} ignoreTaps
 * @property {(action: () => Promise<void>, onError?: (error: ApiError) => void) => Promise<void>} run
 * @property {(change: () => Promise<unknown>) => Promise<void>} store
 * @property {() => boolean} weightInput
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
  let seen = /** @type {unknown} */ (null); // the last list, for tend()

  return {
    // Only for the type check: it adds nothing, Alpine provides these itself.
    .../** @type {AlpineMagics} */ ({}),
    draft: /** @type {Draft | null} */ (null), // the form
    draftError: '',

    /** @returns {Around & { germanNumber: (number: number) => string }} */
    get around() {
      return /** @type {any} */ (this);
    },

    // The tracker asks before logging out, and cannot see into this component.
    init() {
      this.around.weightInput = () => this.draftDirty;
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
     * and an untouched one follows midnight and the news of the list.
     *
     * @param {string} today
     * @param {unknown} loaded What the points belong to.
     * @param {boolean} shown "Körpergewicht" is chosen.
     * @param {unknown} list The points.
     */
    tend(today, loaded, shown, list) {
      const { draft } = this;
      if (!shown) {
        // After leaving, no untouched value is still being changed (WEIGHT-5).
        if (draft?.id && !this.draftDirty) this.draft = null;
      } else if (loaded === 'weight') {
        if (!draft) this.newDraft();
        // Only for a new list, not while the user types.
        else if (draft.id && list !== seen && !this.draftDirty) this.refill(draft);
        seen = list;
      }
      if (this.draft) followDate(this.draft, today);
    },

    /** @param {Draft} draft Of a stored value, without input. */
    refill(draft) {
      const { weightHistory, germanNumber } = this.around;
      const entry = weightHistory.find(({ id }) => id === draft.id);
      if (!entry) this.newDraft();
      else if (entry.date !== draft.filledDate || germanNumber(entry.weight) !== draft.filled) this.newDraft(entry);
    },

    /**
     * The user has now been told the value that is stored. What they have typed
     * stays, the other fields show that value.
     *
     * @param {Draft} draft
     * @param {import('./api.js').StoredWeight} current
     */
    rebase(draft, current) {
      const weight = this.around.germanNumber(current.weight);
      if (typed(draft.weight) === typed(draft.filled)) draft.weight = weight;
      if (draft.date === draft.filledDate) draft.date = current.date;
      draft.filled = weight;
      draft.filledDate = current.date;
    },

    /**
     * The value of the form is gone. What the user has typed stays, as input for
     * a new value with this date.
     *
     * @param {Draft} draft
     */
    keepAsNew(draft) {
      if (!this.draftDirty) {
        this.newDraft();
        return;
      }
      draft.id = null;
      draft.frozen = true;
      draft.filled = '';
      draft.filledDate = this.around.today;
      this.around.ignoreTaps(); // the button now creates the value again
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
      return !this.draftDirty || this.around.ask('Nicht gespeicherte Eingabe zum Körpergewicht verwerfen?', 'Verwerfen', 'Nein');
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
              // Also without an answer the server may have saved it.
              around.outdated = true;
              const seenValue = { shown_date: draft.filledDate, shown_weight: Number(typed(draft.filled)) };
              await (id ? api.changeBodyWeight(id, { ...entry, ...seenValue }) : api.addBodyWeight(entry));
            });
            break;
          } catch (thrown) {
            const { status, message, stored, current } = /** @type {ApiError} */ (thrown);
            if (status === 404) this.keepAsNew(draft); // deleted elsewhere
            if (current) { // changed elsewhere
              this.rebase(draft, current);
              around.ignoreTaps(); // the message has to be read first
            }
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
      const weight = `${around.germanNumber(entry.weight)} kg`;
      const question = `Das Körpergewicht vom ${germanDate(entry.date)} (${weight}) endgültig löschen?`;
      if (!await around.ask(question, 'Löschen', 'Abbrechen')) return;
      around.run(async () => {
        const close = () => { if (this.draft?.id === entry.id) this.newDraft(); };
        await around.store(async () => {
          around.outdated = true;
          const seenValue = { shown_date: entry.date, shown_weight: entry.weight };
          await api.deleteBodyWeight(entry.id, seenValue).catch((error) => {
            if (error.status === 404) close(); // deleted elsewhere
            throw error;
          });
        });
        close();
        around.notify('Wert gelöscht.');
      });
    },
  };
}
