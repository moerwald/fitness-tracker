// Logging in and out (0005). These are part of the tracker component.

import * as api from './api.js';

/** @typedef {import('./api.js').ApiError} ApiError */

/**
 * 'unknown': the server has not answered yet, so nothing is shown. 'setup': no
 * password is set on the server.
 *
 * @typedef {'unknown' | 'in' | 'out' | 'setup'} Access
 */

/**
 * What is used of the rest of the tracker component.
 *
 * @typedef {ReturnType<typeof createLogin> & AlpineMagics & {
 *   busy: boolean,
 *   dirty: boolean,
 *   message: string,
 *   failed: boolean,
 *   ask: (question: string, yes: string, no: string) => Promise<boolean>,
 *   run: (action: () => Promise<void>, onError?: (error: ApiError) => void) => Promise<void>,
 *   reload: () => Promise<void>,
 *   notify: (message: string, failed?: boolean) => void,
 *   ignoreTaps: () => void,
 * }} Page
 */

/** @param {unknown} component */
const page = (component) => /** @type {Page} */ (component);

// Nothing of this page stays, not in the chart and not for the back button.
/** @param {Page} self */
function leave(self) {
  self.access = 'unknown';
  location.replace('/');
}

export function createLogin() {
  return {
    access: /** @type {Access} */ ('unknown'),
    passwordInput: '',
    loginError: '',
    loggingIn: false,
    logins: 0, // in this page: the chart asks again after one
    // Unsaved input of the body weight, set by its component.
    weightInput: () => false,

    /** @returns {boolean} */
    unsaved() {
      return page(this).dirty || this.weightInput();
    },

    /**
     * The login has ended, or there was none. The app is hidden and keeps all
     * input (LOGIN-7).
     *
     * @param {ApiError} error Of the refused request.
     */
    lock(error) {
      const self = page(this);
      if (error.password_missing) {
        this.access = 'setup';
        this.loginError = error.message;
      } else if (this.access !== 'out') {
        this.access = 'out';
        this.loginError = '';
        this.passwordInput = '';
        self.$nextTick(() => self.$refs.password.focus());
      }
      // A question that is open must not lie on top. Closing it answers no.
      self.$refs.confirm.close();
    },

    startAgain() {
      location.reload();
    },

    async logIn() {
      const self = page(this);
      if (this.loggingIn) return;
      this.loggingIn = true;
      this.loginError = '';
      try {
        await api.logIn(this.passwordInput);
      } catch (thrown) {
        const error = /** @type {ApiError} */ (thrown);
        if (error.password_missing) this.access = 'setup';
        this.loginError = error.message;
        return;
      } finally {
        this.loggingIn = false;
        this.passwordInput = '';
      }
      this.access = 'in';
      this.logins += 1;
      if (self.failed) self.message = '';
      self.ignoreTaps(); // the second tap of a double tap must not save
      // A request from before may still be running.
      if (self.busy) self.reload();
      else self.run(() => self.reload());
    },

    async logOut() {
      const self = page(this);
      if (this.unsaved() && !await self.ask('Nicht gespeicherte Eingaben verwerfen und abmelden?', 'Abmelden', 'Nein')) return;
      self.run(async () => {
        try {
          await api.logOut();
        } catch (thrown) {
          if (/** @type {ApiError} */ (thrown).status !== 401) throw thrown; // it was already
        }
        leave(self);
      }, (error) => self.notify(`Nicht abgemeldet. ${error.message}`, true));
    },

    async logOutEverywhere() {
      const self = page(this);
      const lost = this.unsaved() ? ' Nicht gespeicherte Eingaben gehen dabei verloren.' : '';
      if (!await self.ask(`Auf allen Geräten abmelden?${lost}`, 'Abmelden', 'Abbrechen')) return;
      // Refused with 401: the other devices are still logged in, so the page
      // stays and asks for the password.
      self.run(async () => {
        await api.logOutEverywhere();
        leave(self);
      }, (error) => self.notify(`Nicht abgemeldet. ${error.message}`, true));
    },

    /**
     * The browser may bring back a page that it kept in memory, after the device
     * has been logged out elsewhere: hidden until the server has answered.
     *
     * @param {PageTransitionEvent} event
     */
    onReturn(event) {
      if (!event.persisted || this.access !== 'in') return;
      this.access = 'unknown';
      const show = () => { if (this.access === 'unknown') this.access = 'in'; };
      // Without a connection it is shown. A refusal has already locked it.
      api.listExercises().then(show, show);
    },
  };
}
