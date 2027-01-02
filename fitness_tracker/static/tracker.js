// The component behind the whole page.

import { createAccount } from './account.js';
import * as api from './api.js';
import { berlinDay, followDate, germanDate } from './dates.js';
import { content, isStored, keepAsNew, MAX_SETS, newSet, rebase, toForm, toWorkout } from './form.js';
import { latestOnly } from './latest.js';
import { createLogin } from './login.js';
import { GONE, loadFailed } from './messages.js';
import { germanNumber } from './numbers.js';

/** @typedef {import('./api.js').Exercise} Exercise */
/** @typedef {import('./api.js').Workout} Workout */
/** @typedef {import('./api.js').ApiError} ApiError */
/** @typedef {import('./form.js').Form} Form */
/** @typedef {typeof TABS[number]} Tab */
/**
 * The component, as this and the components inside it use it.
 *
 * @typedef {ReturnType<typeof createTracker>} Tracker
 */

const TABS = /** @type {const} */ (['training', 'progress', 'calendar']);

// How many workouts a step of the history has; also in workouts.py.
const HISTORY_STEP = 10;
// The server takes 10 ids in down_to, and the workout of the form is one of them.
const MAX_WANTED = 9;

/**
 * @param {Exercise} a
 * @param {Exercise} b
 */
const byName = (a, b) => a.name.localeCompare(b.name, 'de');

// A double tap must not answer a question, or save over a value, that nobody has
// read yet.
const READING_TIME = 400; // milliseconds

const GONE_INPUT_KEPT = `${GONE} Die Eingaben bleiben als neues Training im Formular.`;

// Getters need their type written down: TypeScript cannot work it out from `this`.
export function createTracker() {
  let settle = () => {}; // answers the question that is open
  const startReload = latestOnly();
  // The newest reload, while it runs.
  let running = /** @type {Promise<void> | undefined} */ (undefined);

  return {
    // Only for the type check: it adds nothing, Alpine provides these itself.
    .../** @type {AlpineMagics} */ ({}),
    ...createLogin(),
    ...createAccount(),
    maxSets: MAX_SETS,
    tab: /** @type {Tab} */ ('training'),
    storing: false, // a workout is being saved or deleted, or an exercise changed
    exercises: /** @type {Exercise[]} */ ([]),
    exercisesLoaded: false,
    selectedId: /** @type {number | null} */ (null),
    weightShown: false, // "Körpergewicht" is chosen in the tab "Fortschritt"
    workouts: /** @type {Workout[]} */ ([]), // the newest of the selected exercise
    older: 0, // how many more the server has
    shownDepth: 0, // how many were shown: the list does not get shorter by itself
    wantedIds: /** @type {number[]} */ ([]), // the history has to reach them, until it is loaded
    historyStep: HISTORY_STEP,
    loaded: false, // the history of the selected exercise
    loadError: '',
    form: /** @type {Form | null} */ (null),
    today: '',
    newName: '',
    suggestion: /** @type {Exercise | null} */ (null),
    renaming: /** @type {string | null} */ (null),
    addError: '',
    renameError: '',
    formError: '',
    message: '',
    failed: false,
    dialog: { question: '', yes: '', no: '' },
    fresh: false, // there is something new to read: taps are ignored
    freshTimer: 0,
    busy: false, // a user action is running
    timer: 0, // hides the message

    init() {
      api.onLoggedOut((error, action) => this.lock(error, action));
      this.listenToTabs();
      setInterval(() => this.followDay(), 10000);
      this.run(() => this.reload());
    },

    /** @returns {Exercise | undefined} */
    get selected() {
      return this.exercises.find((exercise) => exercise.id === this.selectedId);
    },

    /** @returns {boolean} */
    get missing() {
      return !this.exercisesLoaded || (this.selectedId !== null && !(this.form && this.loaded));
    },

    /** @returns {boolean} */
    get dirty() {
      const { form } = this;
      // A change without an answer may not be stored: it is not given up.
      return form !== null && (content(form) !== form.filled || form.date !== form.filledDate
        || form.unanswered.length > 0);
    },

    // Counted like in the server: characters, not UTF-16 units.
    /** @returns {number} */
    get noteLength() {
      return this.form ? [...this.form.note.replace(/\r\n/g, '\n')].length : 0;
    },

    germanDate,

    germanNumber,

    /**
     * @param {string} message
     * @param {boolean} [failed]
     */
    notify(message, failed = false) {
      this.message = message;
      this.failed = failed;
      clearTimeout(this.timer);
      if (!failed) this.timer = setTimeout(() => { this.message = ''; }, 3000);
    },

    /**
     * One user action at a time. The controls are disabled meanwhile.
     *
     * @param {() => Promise<void>} action
     * @param {(error: ApiError) => void} [onError]
     */
    async run(action, onError = (error) => this.notify(error.message, true)) {
      if (this.busy) return;
      this.busy = true;
      this.message = '';
      try {
        await action();
      } catch (thrown) {
        const error = /** @type {ApiError} */ (thrown);
        // The login has ended: the page asks for the password, see lock().
        if (error.status === 401) return;
        if (error.status === 404) {
          // Deleted elsewhere: show what is really there.
          this.notify(error.message, true);
          await this.reload();
        } else {
          onError(error);
        }
      } finally {
        this.busy = false;
      }
    },

    /**
     * Fetches the data again. It never throws, so that a failure here does not
     * look like a failed save. An outdated form is then dropped. It ends when the
     * newest reload has ended, also one that has overtaken this one.
     *
     * @param {object} [options]
     * @param {boolean} [options.newForm]
     * @param {(number | null | undefined)[]} [options.downTo] Workouts that the
     * history must reach, if they still exist. Kept until a load has succeeded.
     * @returns {Promise<void>}
     */
    reload(options) {
      running = this.fetchAll(options);
      return running;
    },

    /**
     * Only for reload().
     *
     * @param {{ newForm?: boolean, downTo?: (number | null | undefined)[] }} [options]
     * @returns {Promise<void>}
     */
    async fetchAll({ newForm = false, downTo = [] } = {}) {
      const isLatest = startReload();
      const added = downTo.filter((id) => typeof id === 'number');
      this.wantedIds = [...new Set([...this.wantedIds, ...added])].slice(-MAX_WANTED);
      try {
        const exercises = await api.listExercises();
        if (!isLatest()) return running;
        this.exercises = exercises.sort(byName);
        this.exercisesLoaded = true;
        if (this.access === 'unknown') this.access = 'in';
        if (this.selectedId !== null && !this.selected) {
          this.clear(null);
          this.notify('Diese Übung gibt es nicht mehr.', true);
        }
        const { selectedId } = this;
        if (selectedId !== null) {
          // Also the workout of the form: "not in the list" means deleted.
          const asked = [this.form?.id, ...this.wantedIds].filter((id) => typeof id === 'number');
          const limit = this.shownDepth > HISTORY_STEP ? this.shownDepth : undefined;
          const [template, { workouts, older }] = await Promise.all([
            api.getTemplate(selectedId),
            api.listWorkouts(selectedId, { limit, downTo: [...new Set(asked)] }),
          ]);
          if (!isLatest()) return running;
          this.wantedIds = [];
          this.workouts = workouts;
          this.older = older;
          this.shownDepth = workouts.length;
          this.loaded = true;
          const id = this.form?.id;
          // A workout that was opened after the request was sent is not missing.
          const gone = id && asked.includes(id) && !workouts.some((workout) => workout.id === id);
          if (gone && !newForm && this.dirty) {
            // Deleted elsewhere while it was being changed.
            keepAsNew(/** @type {Form} */ (this.form));
            this.formError = '';
            this.ignoreTaps(); // the button now creates a workout
            this.notify(GONE_INPUT_KEPT, true);
          } else if (newForm || gone || !this.form) {
            this.form = toForm(template);
            this.formError = '';
          }
          this.followDay();
        }
        this.loadError = '';
      } catch (error) {
        if (!isLatest()) return running;
        if (newForm) this.form = null;
        this.workouts = [];
        this.older = 0;
        this.loaded = false;
        const { status, message } = /** @type {ApiError} */ (error);
        this.loadError = status === 401 ? '' : loadFailed(message);
      } finally {
        if (isLatest()) running = undefined;
      }
    },

    /** @param {Tab} tab */
    showTab(tab) {
      this.tab = tab;
    },

    // With the arrow keys, as usual for tabs.
    /** @param {1 | -1} step To the right or to the left. */
    otherTab(step) {
      this.showTab(TABS[(TABS.indexOf(this.tab) + step + TABS.length) % TABS.length]);
      this.$nextTick(() => document.getElementById(`tab-${this.tab}`)?.focus());
    },

    /**
     * Marks the time in which the stored workouts change.
     *
     * @param {() => Promise<unknown>} change
     */
    async store(change) {
      this.storing = true;
      try {
        await change();
      } finally {
        this.storing = false;
      }
    },

    /** @param {number | null} id */
    clear(id) {
      this.selectedId = id;
      this.workouts = [];
      this.older = 0;
      this.shownDepth = 0;
      this.wantedIds = [];
      this.loaded = false;
      this.form = null;
      this.formError = '';
      this.renaming = null;
    },

    /**
     * @param {number | null} id
     * @param {number[]} [downTo] As in reload().
     */
    async show(id, downTo) {
      if (id !== null) this.weightShown = false;
      this.clear(id);
      await this.reload({ downTo });
    },

    // The next step of the history (TRAINING-22).
    loadMore() {
      this.run(async () => {
        const { selectedId, workouts: list } = this;
        const before = list.at(-1);
        if (selectedId === null || !before) return;
        // A reload, also one that still runs, replaces the list, and so does
        // another exercise.
        const outdated = () => running !== undefined || this.workouts !== list;
        let step;
        try {
          step = await api.listWorkouts(selectedId, { before });
        } catch (error) {
          if (outdated()) return;
          throw error;
        }
        if (outdated()) return;
        // The button may be gone now: the focus stays next to where it was.
        const focused = document.activeElement?.id === 'history-more';
        const shown = new Set(this.workouts.map(({ id }) => id));
        this.workouts = [...this.workouts, ...step.workouts.filter(({ id }) => !shown.has(id))];
        this.older = step.older;
        this.shownDepth = this.workouts.length;
        if (focused && !step.older) {
          this.$nextTick(() => document.getElementById('history-count')?.focus({ preventScroll: true }));
        }
      });
    },

    retry() {
      this.run(() => this.reload());
    },

    // An untouched new form always has the current day.
    followDay() {
      this.today = berlinDay();
      const { form } = this;
      if (form) followDate(form, this.today);
    },

    /**
     * The first input fixes the date: the day when typing started.
     *
     * @param {Event} [event]
     */
    startTyping(event) {
      const form = /** @type {Form} */ (this.form);
      if (form.frozen) return;
      if (/** @type {HTMLInputElement | undefined} */ (event?.target)?.type !== 'date') this.followDay();
      form.frozen = true;
    },

    // The page can come back after midnight, or after a failed load.
    onVisibility() {
      if (document.visibilityState !== 'visible') return;
      this.followDay();
      // Locked: only whether the device has been logged in again elsewhere.
      if (this.access === 'out' || this.access === 'setup') {
        this.enterIfLoggedIn();
        return;
      }
      if (this.busy) return;
      // Not through run(): this must not block or swallow what the user does.
      if (this.missing) this.reload();
      // Logged out elsewhere meanwhile: then nothing is shown anymore.
      else if (this.access === 'in') api.listExercises().catch(() => {});
    },

    /**
     * @param {string} question
     * @param {string} yes
     * @param {string} no
     * @returns {Promise<boolean>}
     */
    ask(question, yes, no) {
      // Nothing lies on top of the password form.
      if (this.access !== 'in') return Promise.resolve(false);
      const dialog = this.$refs.confirm;
      // The event 'close' comes with the next frame. A late one of the question
      // before must not answer this one.
      settle();
      this.dialog = { question, yes, no };
      dialog.returnValue = '';
      dialog.showModal();
      this.ignoreTaps();
      return new Promise((resolve) => {
        const closed = () => { if (!dialog.open) settle(); };
        settle = () => {
          settle = () => {};
          dialog.removeEventListener('close', closed);
          resolve(dialog.returnValue === 'yes');
        };
        dialog.addEventListener('close', closed);
      });
    },

    ignoreTaps() {
      this.fresh = true;
      clearTimeout(this.freshTimer);
      this.freshTimer = setTimeout(() => { this.fresh = false; }, READING_TIME);
    },

    /** @param {MouseEvent} event On a button that ignores early taps. */
    guardTap(event) {
      // The keyboard clicks with detail 0.
      if (this.fresh && event.detail) event.preventDefault();
    },

    /** @returns {Promise<boolean>} */
    async mayDrop() {
      return !this.dirty || this.ask('Nicht gespeicherte Eingaben im Training verwerfen?', 'Verwerfen', 'Nein');
    },

    /**
     * @param {HTMLSelectElement} select
     * @param {boolean} [weight] It shows "Körpergewicht", whatever is selected.
     */
    showSelection(select, weight = false) {
      const value = weight ? 'weight' : String(this.selectedId ?? '');
      this.exercises.map((exercise) => exercise.id); // run again when the list changes
      this.$nextTick(() => { select.value = value; });
    },

    /** @param {HTMLSelectElement} select */
    async selectExercise(select) {
      const id = Number(select.value);
      if (await this.mayDrop()) this.run(() => this.show(id));
      else select.value = String(this.selectedId);
    },

    addExercise() {
      this.addError = '';
      this.suggestion = null;
      this.run(async () => {
        const exercise = await api.addExercise(this.newName);
        this.newName = '';
        this.exercises = [...this.exercises, exercise].sort(byName);
        if (await this.mayDrop()) await this.show(exercise.id);
        else this.notify(`„${exercise.name}“ hinzugefügt.`);
      }, (error) => {
        this.addError = error.message;
        this.suggestion = error.existing ?? null;
      });
    },

    async acceptSuggestion() {
      const exercise = /** @type {Exercise} */ (this.suggestion);
      if (exercise.id === this.selectedId) {
        this.weightShown = false;
      } else {
        if (!await this.mayDrop()) return;
        if (!this.exercises.some(({ id }) => id === exercise.id)) {
          this.exercises = [...this.exercises, exercise].sort(byName);
        }
        this.run(() => this.show(exercise.id));
      }
      this.newName = '';
      this.addError = '';
      this.suggestion = null;
    },

    startRename() {
      this.renameError = '';
      this.renaming = /** @type {Exercise} */ (this.selected).name;
    },

    rename() {
      this.renameError = '';
      this.run(async () => {
        let renamed = /** @type {Exercise | undefined} */ (undefined);
        // Also marked: the calendar shows the name with each workout.
        await this.store(async () => {
          renamed = await api.renameExercise(
            /** @type {number} */ (this.selectedId),
            /** @type {string} */ (this.renaming),
          );
        });
        this.exercises = this.exercises
          .map((exercise) => (exercise.id === renamed?.id ? renamed : exercise))
          .sort(byName);
        this.renaming = null;
        this.notify('Name gespeichert.');
        await this.reload();
      }, (error) => { this.renameError = error.message; });
    },

    async deleteExercise() {
      const { id, name } = /** @type {Exercise} */ (this.selected);
      const question = `Die Übung „${name}“ und alle ihre Trainings endgültig löschen?`;
      if (!await this.ask(question, 'Löschen', 'Abbrechen')) return;
      this.run(async () => {
        await this.store(async () => {
          await api.deleteExercise(id);
          this.clear(null); // before the chart asks for it again
        });
        this.exercises = this.exercises.filter((exercise) => exercise.id !== id);
        this.notify('Übung gelöscht.');
        await this.show(null);
      });
    },

    addSet() {
      this.startTyping();
      const { sets } = /** @type {Form} */ (this.form);
      const last = sets.at(-1);
      sets.push(newSet(last?.weight ?? '', last?.reps ?? '15'));
    },

    /** @param {number} index */
    removeSet(index) {
      this.startTyping();
      /** @type {Form} */ (this.form).sets.splice(index, 1);
    },

    save() {
      this.formError = '';
      this.run(async () => {
        const form = /** @type {Form} */ (this.form);
        const { id, formId } = form;
        let savedId = id;
        this.followDay(); // an untouched form is saved with the current day
        const workout = toWorkout(form);
        const exerciseId = /** @type {number} */ (this.selectedId);
        try {
          await this.store(async () => {
            if (id) {
              await this.overOwnChange(form.unanswered, /** @type {api.Template} */ (form.shown),
                (shown) => api.changeWorkout(id, { ...workout, shown }));
            } else {
              savedId = (await api.addWorkout(exerciseId, { ...workout, form_id: formId })).id;
            }
          });
        } catch (thrown) {
          const error = /** @type {ApiError} */ (thrown);
          // No answer: the change may be stored.
          if (id && !error.status) form.unanswered.push(workout);
          if (error.status === 409 && !await this.showStored(form, error)) return;
          throw error;
        }
        this.notify(id ? 'Änderung gespeichert.' : 'Training gespeichert.');
        // Down to it, also with an old date (TRAINING-23).
        await this.reload({ newForm: true, downTo: [savedId] });
      }, (error) => {
        this.formError = error.message;
        // The form with the error is not on the screen.
        if (this.tab !== 'training') this.notify(error.message, true);
        // No answer: it may be stored, so a repeat must send the same date.
        const form = /** @type {Form} */ (this.form);
        if (!error.status) form.frozen = true;
        // The message has to be read before the next tap saves.
        if (error.status === 409) this.ignoreTaps();
      });
    },

    /**
     * Sends a change or a deletion. If it is refused only because an earlier
     * change of this form is stored, whose answer got lost, no other device has
     * changed anything: it is sent once more, for what is stored (DEVICE-4).
     *
     * @param {api.WorkoutInput[]} unanswered
     * @param {api.Template} shown
     * @param {(shown: api.Template) => Promise<unknown>} send
     */
    async overOwnChange(unanswered, shown, send) {
      try {
        await send(shown);
      } catch (thrown) {
        const { workout } = /** @type {ApiError} */ (thrown);
        if (!workout || !unanswered.some((sent) => isStored(sent, workout))) throw thrown;
        await send(workout);
      }
    },

    /**
     * A save was refused because of a stored workout: changed on another device,
     * or created by this form with other values, when the answer got lost. The
     * form changes that workout only once the history shows it: until then a
     * repeated save is refused again, and the whole input stays.
     *
     * @param {Form} form
     * @param {ApiError} error
     * @returns {Promise<boolean>} false: it is gone, and that message replaces
     * the one of the refusal.
     */
    async showStored(form, error) {
      const { workout, id } = error;
      form.frozen = true;
      await this.reload({ downTo: [workout?.id ?? id] });
      if (!this.loaded) return true;
      const stored = this.workouts.find((entry) => entry.id === (workout?.id ?? id));
      if (!stored) {
        this.notify(this.form === form ? GONE_INPUT_KEPT : GONE, true);
        this.ignoreTaps();
        return false;
      }
      form.id = stored.id;
      if (rebase(form, stored)) error.message += ' Was du nicht geändert hast, zeigt jetzt den aktuellen Stand.';
      return true;
    },

    /** @param {Workout} workout */
    async edit(workout) {
      // A form without input is filled again: the history may be newer.
      if (this.form?.id !== workout.id || !this.dirty) {
        if (!await this.mayDrop()) return;
        this.formError = '';
        this.form = toForm(workout, workout.id);
      }
      this.$nextTick(() => this.$refs.formCard.scrollIntoView({ behavior: 'smooth' }));
    },

    cancelEdit() {
      this.run(() => this.reload({ newForm: true }));
    },

    /** @param {Workout} workout */
    async deleteWorkout(workout) {
      const question = `Das Training vom ${this.germanDate(workout.date)} endgültig löschen?`;
      if (!await this.ask(question, 'Löschen', 'Abbrechen')) return;
      this.run(async () => {
        const edited = this.form?.id === workout.id ? this.form : null;
        const unanswered = edited?.unanswered ?? [];
        try {
          await this.store(() => this.overOwnChange(unanswered, workout,
            (shown) => api.deleteWorkout(workout.id, shown)));
        } catch (thrown) {
          // Changed on another device: show what is there now.
          if (/** @type {ApiError} */ (thrown).workout) {
            await this.reload({ downTo: [workout.id] });
            if (this.loaded && !this.workouts.some(({ id }) => id === workout.id)) {
              this.notify(edited && this.form === edited ? GONE_INPUT_KEPT : GONE, true);
              return;
            }
          }
          throw thrown;
        }
        this.workouts = this.workouts.filter(({ id }) => id !== workout.id);
        this.notify('Training gelöscht.');
        // An untouched new form follows the newest workout.
        const { form } = this;
        const outdated = Boolean(form && (form.id === workout.id || (!form.id && !this.dirty)));
        await this.reload({ newForm: outdated });
      });
    },

    /**
     * As high as the text. CSS field-sizing is not in every current Safari.
     *
     * @param {HTMLTextAreaElement} textarea
     */
    fit(textarea) {
      this.$nextTick(() => {
        textarea.style.height = 'auto';
        const border = textarea.offsetHeight - textarea.clientHeight;
        textarea.style.height = `${textarea.scrollHeight + border}px`;
      });
    },

    /** @param {HTMLInputElement} input */
    openPicker(input) {
      // Desktop browsers open the calendar only from their icon, which is hidden.
      try {
        input.showPicker();
      } catch {
        // Not supported: typing and tapping still work.
      }
    },
  };
}
