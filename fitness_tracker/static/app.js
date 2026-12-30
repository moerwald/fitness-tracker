let setKey = 0;

// Numbers may be typed with a comma or a point. Anything else is sent as typed,
// so that the server rejects it: all rules are checked there.
function toNumber(text, pattern) {
  const value = String(text).trim().replace(',', '.');
  if (value === '') return null;
  return pattern.test(value) ? Number(value) : value;
}

function toForm(workout, id = null) {
  return {
    id,
    date: workout.date,
    note: workout.note,
    sets: workout.sets.map((set) => ({
      key: ++setKey,
      weight: set.weight === null ? '' : String(set.weight).replace('.', ','),
      reps: String(set.reps),
    })),
  };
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

async function api(method, url, body) {
  let response;
  try {
    response = await fetch(url, {
      method,
      headers: body ? { 'Content-Type': 'application/json' } : {},
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw { message: 'Keine Verbindung zum Server.' };
  }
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

document.addEventListener('alpine:init', () => {
  Alpine.data('tracker', () => ({
    exercises: [],
    selectedId: null,
    workouts: [],
    loaded: false,
    form: null,
    unchanged: '', // the new-workout form as it was filled in
    today: '',
    newName: '',
    suggestion: null,
    renaming: null,
    addError: '',
    renameError: '',
    formError: '',
    message: '',
    failed: false,
    question: '',
    busy: false,

    init() {
      this.run(() => this.loadExercises());
    },

    get selected() {
      return this.exercises.find((exercise) => exercise.id === this.selectedId);
    },

    // Counted like in the server: characters, not UTF-16 units.
    get noteLength() {
      return this.form ? [...this.form.note.replace(/\r\n/g, '\n')].length : 0;
    },

    germanDate(iso) {
      return iso ? iso.split('-').reverse().join('.') : '';
    },

    germanNumber(number) {
      return number.toLocaleString('de-DE', { maximumSignificantDigits: 15 });
    },

    notify(message, failed = false) {
      this.message = message;
      this.failed = failed;
      clearTimeout(this.timer);
      if (!failed) this.timer = setTimeout(() => { this.message = ''; }, 3000);
    },

    // One request at a time, so that a double tap does not save twice.
    async run(action, onError = (error) => this.notify(error.message, true)) {
      if (this.busy) return;
      this.busy = true;
      this.message = '';
      try {
        await action();
      } catch (error) {
        onError(error);
      } finally {
        this.busy = false;
      }
    },

    async loadExercises() {
      const exercises = await api('GET', '/api/exercises');
      this.exercises = exercises.sort((a, b) => a.name.localeCompare(b.name, 'de'));
    },

    async loadWorkouts() {
      this.workouts = await api('GET', `/api/exercises/${this.selectedId}/workouts`);
      this.loaded = true;
    },

    async newForm() {
      const template = await api('GET', `/api/exercises/${this.selectedId}/template`);
      this.today = template.date;
      this.form = toForm(template);
      this.unchanged = JSON.stringify(toWorkout(this.form));
      this.formError = '';
    },

    async show(id) {
      this.selectedId = id;
      this.workouts = [];
      this.loaded = false;
      this.form = null;
      this.renaming = null;
      if (id === null) return;
      await this.newForm();
      await this.loadWorkouts();
    },

    select(id) {
      this.run(() => this.show(id));
    },

    // The page can stay open over midnight.
    refreshToday() {
      if (document.visibilityState !== 'visible' || !this.form) return;
      this.run(async () => {
        const { date } = await api('GET', `/api/exercises/${this.selectedId}/template`);
        const before = this.today;
        this.today = date;
        if (this.form.id || date === before) return;
        if (JSON.stringify(toWorkout(this.form)) === this.unchanged) await this.newForm();
        else if (this.form.date === before) this.form.date = date;
      });
    },

    addExercise() {
      this.addError = '';
      this.suggestion = null;
      this.run(async () => {
        const exercise = await api('POST', '/api/exercises', { name: this.newName });
        this.newName = '';
        await this.loadExercises();
        await this.show(exercise.id);
      }, (error) => {
        this.addError = error.message;
        this.suggestion = error.existing ?? null;
      });
    },

    acceptSuggestion() {
      const { id } = this.suggestion;
      this.run(async () => {
        await this.loadExercises();
        await this.show(id);
        this.newName = '';
        this.addError = '';
        this.suggestion = null;
      });
    },

    startRename() {
      this.renameError = '';
      this.renaming = this.selected.name;
    },

    rename() {
      this.renameError = '';
      this.run(async () => {
        await api('PUT', `/api/exercises/${this.selectedId}`, { name: this.renaming });
        await this.loadExercises();
        this.renaming = null;
        this.notify('Name gespeichert.');
      }, (error) => { this.renameError = error.message; });
    },

    ask(question) {
      const dialog = this.$refs.confirm;
      this.question = question;
      dialog.returnValue = '';
      dialog.showModal();
      return new Promise((resolve) => {
        dialog.addEventListener('close', () => resolve(dialog.returnValue === 'yes'), { once: true });
      });
    },

    async deleteExercise() {
      const { id, name } = this.selected;
      if (!await this.ask(`Die Übung „${name}“ und alle ihre Trainings endgültig löschen?`)) return;
      this.run(async () => {
        await api('DELETE', `/api/exercises/${id}`);
        await this.show(null);
        await this.loadExercises();
        this.notify('Übung gelöscht.');
      });
    },

    addSet() {
      const last = this.form.sets.at(-1);
      this.form.sets.push({ key: ++setKey, weight: last?.weight ?? '', reps: last?.reps ?? '15' });
    },

    save() {
      this.formError = '';
      this.run(async () => {
        const { id } = this.form;
        if (id) await api('PUT', `/api/workouts/${id}`, toWorkout(this.form));
        else await api('POST', `/api/exercises/${this.selectedId}/workouts`, toWorkout(this.form));
        await this.newForm();
        await this.loadWorkouts();
        this.notify(id ? 'Änderung gespeichert.' : 'Training gespeichert.');
      }, (error) => { this.formError = error.message; });
    },

    edit(workout) {
      this.formError = '';
      this.form = toForm(workout, workout.id);
      this.$nextTick(() => this.$refs.formCard.scrollIntoView({ behavior: 'smooth' }));
    },

    cancelEdit() {
      this.run(() => this.newForm());
    },

    async deleteWorkout(workout) {
      const date = this.germanDate(workout.date);
      if (!await this.ask(`Das Training vom ${date} endgültig löschen?`)) return;
      this.run(async () => {
        await api('DELETE', `/api/workouts/${workout.id}`);
        if (this.form?.id === workout.id) await this.newForm();
        await this.loadWorkouts();
        // The new-workout form follows the newest workout, unless already edited.
        if (!this.form.id && JSON.stringify(toWorkout(this.form)) === this.unchanged) {
          await this.newForm();
        }
        this.notify('Training gelöscht.');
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
