const MAX_SETS = 50; // also in validation.py
let setKey = 0;
// Server time minus the phone's time, in milliseconds.
let clockSkew = 0;

// "Today" is the day in Berlin, by the server's clock: see TRAINING-16 and 17.
function berlinDay() {
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone: 'Europe/Berlin', year: 'numeric', month: '2-digit', day: '2-digit',
  }).formatToParts(Date.now() + clockSkew);
  const part = (type) => parts.find((entry) => entry.type === type).value;
  return `${part('year')}-${part('month')}-${part('day')}`;
}

// Not crypto.randomUUID: that one is missing over plain http.
function newFormId() {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
}

// Comma and point are both the decimal sign. Anything that is not a number is
// sent as typed, so that the server rejects it: the rules are checked there.
function toNumber(text, pattern) {
  const value = String(text).trim().replace(',', '.');
  if (value === '') return null;
  return pattern.test(value) ? Number(value) : value;
}

// German, and never "1.000" or "1e-7": a point is a decimal sign when typed.
function germanNumber(number) {
  return number.toLocaleString('de-DE', { useGrouping: false, maximumSignificantDigits: 15 });
}

function toWorkout(form) {
  return {
    date: form.date,
    note: form.note,
    sets: form.sets.map((set) => ({
      weight: toNumber(set.weight, /^-?(\d+(\.\d*)?|\.\d+)$/),
      reps: toNumber(set.reps, /^-?\d+$/),
    })),
  };
}

// What the user can type, apart from the date, to detect unsaved input.
function content(form) {
  const { note, sets } = toWorkout(form);
  return JSON.stringify([note, sets]);
}

function toForm(workout, id = null) {
  const form = {
    id, // of the workout that is being changed
    formId: id ? null : newFormId(),
    date: workout.date,
    filledDate: workout.date,
    frozen: false, // once true, the date no longer follows the current day
    note: workout.note,
    sets: workout.sets.map((set) => ({
      key: ++setKey,
      weight: set.weight === null ? '' : germanNumber(set.weight),
      reps: String(set.reps),
    })),
  };
  form.filled = content(form);
  return form;
}

async function api(method, url, body) {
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
  if (serverTime) clockSkew = Number(serverTime) - Date.now();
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

const byName = (a, b) => a.name.localeCompare(b.name, 'de');

document.addEventListener('alpine:init', () => {
  Alpine.data('tracker', () => ({
    maxSets: MAX_SETS,
    exercises: [],
    exercisesLoaded: false,
    selectedId: null,
    workouts: [],
    loaded: false, // the history of the selected exercise
    loadError: '',
    form: null,
    today: '',
    newName: '',
    suggestion: null,
    renaming: null,
    addError: '',
    renameError: '',
    formError: '',
    message: '',
    failed: false,
    dialog: { question: '', yes: '', no: '' },
    busy: false, // a user action is running
    turn: 0, // of reload(), so that only the latest one counts

    init() {
      setInterval(() => this.followDay(), 10000);
      this.run(() => this.reload());
    },

    get selected() {
      return this.exercises.find((exercise) => exercise.id === this.selectedId);
    },

    get missing() {
      return !this.exercisesLoaded || (this.selectedId !== null && !(this.form && this.loaded));
    },

    get dirty() {
      const { form } = this;
      return Boolean(form) && (content(form) !== form.filled || form.date !== form.filledDate);
    },

    // Counted like in the server: characters, not UTF-16 units.
    get noteLength() {
      return this.form ? [...this.form.note.replace(/\r\n/g, '\n')].length : 0;
    },

    germanDate(iso) {
      return iso ? iso.split('-').reverse().join('.') : '';
    },

    germanNumber,

    notify(message, failed = false) {
      this.message = message;
      this.failed = failed;
      clearTimeout(this.timer);
      if (!failed) this.timer = setTimeout(() => { this.message = ''; }, 3000);
    },

    // One user action at a time. The controls are disabled meanwhile.
    async run(action, onError = (error) => this.notify(error.message, true)) {
      if (this.busy) return;
      this.busy = true;
      this.message = '';
      try {
        await action();
      } catch (error) {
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

    // Fetches the data again. It never throws, so that a failure here does not
    // look like a failed save. An outdated form is then dropped.
    async reload({ newForm = false } = {}) {
      const turn = ++this.turn;
      try {
        const exercises = await api('GET', '/api/exercises');
        if (turn !== this.turn) return;
        this.exercises = exercises.sort(byName);
        this.exercisesLoaded = true;
        if (this.selectedId !== null && !this.selected) {
          this.clear(null);
          this.notify('Diese Übung gibt es nicht mehr.', true);
        }
        const url = `/api/exercises/${this.selectedId}`;
        if (this.selectedId !== null) {
          const [template, workouts] = await Promise.all([
            api('GET', `${url}/template`),
            api('GET', `${url}/workouts`),
          ]);
          if (turn !== this.turn) return;
          this.workouts = workouts;
          this.loaded = true;
          const gone = this.form?.id && !workouts.some((workout) => workout.id === this.form.id);
          if (newForm || gone || !this.form) {
            this.form = toForm(template);
            this.formError = '';
          }
          this.followDay();
        }
        this.loadError = '';
      } catch (error) {
        if (turn !== this.turn) return;
        if (newForm) this.form = null;
        this.workouts = [];
        this.loaded = false;
        this.loadError = `Laden fehlgeschlagen. ${error.message}`;
      }
    },

    clear(id) {
      this.selectedId = id;
      this.workouts = [];
      this.loaded = false;
      this.form = null;
      this.formError = '';
      this.renaming = null;
    },

    async show(id) {
      this.clear(id);
      await this.reload();
    },

    retry() {
      this.run(() => this.reload());
    },

    // An untouched new form always has the current day.
    followDay() {
      this.today = berlinDay();
      const { form } = this;
      if (form && !form.id && !form.frozen) form.date = form.filledDate = this.today;
    },

    // The first input fixes the date: the day when typing started.
    startTyping(event) {
      if (this.form.frozen) return;
      if (event?.target.type !== 'date') this.followDay();
      this.form.frozen = true;
    },

    // The page can come back after midnight, or after a failed load.
    onVisibility() {
      if (document.visibilityState !== 'visible') return;
      this.followDay();
      // Not through run(): this must not block or swallow what the user does.
      if (this.missing && !this.busy) this.reload();
    },

    ask(question, yes, no) {
      const dialog = this.$refs.confirm;
      this.dialog = { question, yes, no };
      dialog.returnValue = '';
      dialog.showModal();
      return new Promise((resolve) => {
        dialog.addEventListener('close', () => resolve(dialog.returnValue === 'yes'), { once: true });
      });
    },

    async mayDrop() {
      return !this.dirty || this.ask('Nicht gespeicherte Eingaben verwerfen?', 'Verwerfen', 'Nein');
    },

    showSelection(select) {
      const value = String(this.selectedId ?? '');
      this.exercises.map((exercise) => exercise.id); // run again when the list changes
      this.$nextTick(() => { select.value = value; });
    },

    async selectExercise(select) {
      const id = Number(select.value);
      if (await this.mayDrop()) this.run(() => this.show(id));
      else select.value = String(this.selectedId);
    },

    addExercise() {
      this.addError = '';
      this.suggestion = null;
      this.run(async () => {
        const exercise = await api('POST', '/api/exercises', { name: this.newName });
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
      const exercise = this.suggestion;
      if (exercise.id !== this.selectedId) {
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
      this.renaming = this.selected.name;
    },

    rename() {
      this.renameError = '';
      this.run(async () => {
        const renamed = await api('PUT', `/api/exercises/${this.selectedId}`, { name: this.renaming });
        this.exercises = this.exercises
          .map((exercise) => (exercise.id === renamed.id ? renamed : exercise))
          .sort(byName);
        this.renaming = null;
        this.notify('Name gespeichert.');
        await this.reload();
      }, (error) => { this.renameError = error.message; });
    },

    async deleteExercise() {
      const { id, name } = this.selected;
      const question = `Die Übung „${name}“ und alle ihre Trainings endgültig löschen?`;
      if (!await this.ask(question, 'Löschen', 'Abbrechen')) return;
      this.run(async () => {
        await api('DELETE', `/api/exercises/${id}`);
        this.exercises = this.exercises.filter((exercise) => exercise.id !== id);
        this.notify('Übung gelöscht.');
        await this.show(null);
      });
    },

    addSet() {
      this.startTyping();
      const last = this.form.sets.at(-1);
      this.form.sets.push({ key: ++setKey, weight: last?.weight ?? '', reps: last?.reps ?? '15' });
    },

    removeSet(index) {
      this.startTyping();
      this.form.sets.splice(index, 1);
    },

    save() {
      this.formError = '';
      this.run(async () => {
        const { id, formId } = this.form;
        this.followDay(); // an untouched form is saved with the current day
        const workout = toWorkout(this.form);
        if (id) await api('PUT', `/api/workouts/${id}`, workout);
        else await api('POST', `/api/exercises/${this.selectedId}/workouts`, { ...workout, form_id: formId });
        this.notify(id ? 'Änderung gespeichert.' : 'Training gespeichert.');
        await this.reload({ newForm: true });
      }, (error) => {
        this.formError = error.message;
        // No answer: it may be stored, so a repeat must send the same date.
        if (!error.status) this.form.frozen = true;
        if (error.status === 409) {
          // Stored before with other values: keep the input and change that one.
          this.form.id = error.id;
          this.reload();
        }
      });
    },

    async edit(workout) {
      if (this.form?.id !== workout.id) {
        if (!await this.mayDrop()) return;
        this.formError = '';
        this.form = toForm(workout, workout.id);
      }
      this.$nextTick(() => this.$refs.formCard.scrollIntoView({ behavior: 'smooth' }));
    },

    cancelEdit() {
      this.run(() => this.reload({ newForm: true }));
    },

    async deleteWorkout(workout) {
      const question = `Das Training vom ${this.germanDate(workout.date)} endgültig löschen?`;
      if (!await this.ask(question, 'Löschen', 'Abbrechen')) return;
      this.run(async () => {
        await api('DELETE', `/api/workouts/${workout.id}`);
        this.workouts = this.workouts.filter(({ id }) => id !== workout.id);
        this.notify('Training gelöscht.');
        // An untouched new form follows the newest workout.
        const { form } = this;
        const outdated = form && (form.id === workout.id || (!form.id && !this.dirty));
        await this.reload({ newForm: outdated });
      });
    },

    // As high as the text. CSS field-sizing is not in every current Safari.
    fit(textarea) {
      this.$nextTick(() => {
        textarea.style.height = 'auto';
        const border = textarea.offsetHeight - textarea.clientHeight;
        textarea.style.height = `${textarea.scrollHeight + border}px`;
      });
    },

    openPicker(input) {
      // Desktop browsers open the calendar only from their icon, which is hidden.
      try {
        input.showPicker();
      } catch {
        // Not supported: typing and tapping still work.
      }
    },
  }));
});
