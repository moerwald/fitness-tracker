// Logging in and out (0005). These are part of the tracker component.

import * as api from './api.js';

/** @typedef {import('./api.js').ApiError} ApiError */

/**
 * 'unknown': the server has not answered yet, so nothing is shown. 'setup': no
 * password is set on the server. 'leaving': logged out, the page is about to be
 * loaded anew; nothing shows it again.
 *
 * @typedef {'unknown' | 'in' | 'out' | 'setup' | 'leaving'} Access
 */

/**
 * What is used of the rest of the tracker component.
 *
 * @typedef {ReturnType<typeof createLogin> & AlpineMagics & {
 *   busy: boolean,
 *   dirty: boolean,
 *   newName: string,
 *   renaming: string | null,
 *   selected: { name: string } | undefined,
 *   message: string,
 *   failed: boolean,
 *   ask: (question: string, yes: string, no: string) => Promise<boolean>,
 *   run: (action: () => Promise<void>, onError?: (error: ApiError) => void) => Promise<void>,
 *   reload: () => Promise<void>,
 *   notify: (message: string, failed?: boolean) => void,
 *   ignoreTaps: () => void,
 *   closeDialogs: () => void,
 * }} Page
 */

// In sessionStorage: the login form of the page that is loaded anew says that the
// password has been changed.
const CHANGED = 'passwordChanged';

function takeChanged() {
  const changed = sessionStorage.getItem(CHANGED) !== null;
  sessionStorage.removeItem(CHANGED);
  return changed;
}

/** @param {unknown} component */
const page = (component) => /** @type {Page} */ (component);

// Nothing of this page stays, not in the chart and not for the back button.
/** @param {Page} self */
function leave(self) {
  self.access = 'leaving';
  location.replace('/');
}

export function createLogin() {
  // To the other tabs of this browser. Not part of the state: Alpine would wrap it.
  const tabs = new BroadcastChannel('login');
  let loggedOutElsewhere = 0; // how often another tab has said so

  return {
    access: /** @type {Access} */ ('unknown'),
    passwordInput: '',
    loginError: '',
    loggingIn: false,
    logins: 0, // in this page: the chart asks again after one
    refused: false, // an action was not carried out because the login had ended
    // Where the page was when it was hidden, until it has been scrolled back.
    scrollAt: /** @type {number | null} */ (null),
    // The latest request of this page to change the password. Its answer brings
    // a new cookie.
    passwordChange: /** @type {Promise<unknown> | null} */ (null),
    passwordChanged: false, // to be said on the login form
    // A change got no answer and may have been made (LOGIN-18).
    lostChange: false,
    ending: false, // endLoggedOut() is running
    // Unsaved input of the body weight, set by its component.
    weightInput: () => false,

    /** @returns {boolean} Input that logging out would lose. */
    unsaved() {
      const { dirty, newName, renaming, selected } = page(this);
      return dirty || this.weightInput() || newName.trim() !== ''
        || (renaming !== null && renaming !== selected?.name);
    },

    /** @param {'out' | 'changed' | 'unsure'} news Of the login, for the other tabs. */
    tellTabs(news) {
      tabs.postMessage(news);
    },

    outCount() {
      return loggedOutElsewhere;
    },

    // Not known whether the device is logged out: nothing is shown.
    notConfirmed() {
      this.lock({ message: '' });
      this.loginError = 'Das Abmelden ist nicht bestätigt.';
    },

    /**
     * Another tab has logged out while this page changed the password, or after
     * that. The logout may have been refused for the old cookie, and the new one
     * would keep the device logged in: this page ends it (LOGIN-5).
     *
     * @param {Promise<unknown>} change
     */
    async endLoggedOut(change) {
      this.lock({ message: '' });
      if (this.ending) return;
      this.ending = true;
      await change.catch(() => {}); // only now the browser has the new cookie
      const { refused } = this;
      try {
        await api.logOut();
        this.tellTabs('out'); // a tab may have loaded its data anew meanwhile
      } catch (thrown) {
        if (/** @type {ApiError} */ (thrown).status !== 401) {
          this.tellTabs('unsure');
          this.notConfirmed();
          this.ending = false;
          return;
        }
      }
      this.refused = refused; // nothing that the user did was refused
      this.ending = false;
      if (this.unsaved()) return;
      if (this.passwordChanged) sessionStorage.setItem(CHANGED, '');
      leave(page(this));
    },

    // Another tab has logged this device out (LOGIN-5), or changed the password.
    listenToTabs() {
      this.passwordChanged = takeChanged(); // of the page before this one
      tabs.onmessage = ({ data }) => {
        if (data === 'changed') {
          // This browser has a new cookie (LOGIN-16). A request that is refused
          // for the old one is sent again, and a tab that it has locked opens.
          api.noteLogin();
          if (this.access === 'out') this.enterIfLoggedIn();
          return;
        }
        loggedOutElsewhere += 1;
        if (data === 'unsure') this.notConfirmed();
        else if (this.passwordChange) this.endLoggedOut(this.passwordChange);
        // Without input, nothing of this page stays. With input it is hidden.
        else if (this.unsaved()) this.lock({ message: '' });
        else leave(page(this));
      };
    },

    hide() {
      if (this.access === 'in') this.scrollAt = window.scrollY;
    },

    // Scrolls a page that is shown again back to where it was. Returns a second
    // try, for content that is loaded later. It leaves a user who has scrolled
    // meanwhile alone.
    scrollBack() {
      const at = this.scrollAt;
      if (at === null) return () => {};
      this.scrollAt = null;
      let reached = 0;
      const scroll = () => {
        window.scrollTo(0, at);
        reached = window.scrollY;
      };
      page(this).$nextTick(scroll);
      return () => page(this).$nextTick(() => {
        if (this.access === 'in' && window.scrollY === reached) scroll();
      });
    },

    /**
     * The login has ended, or there was none. The app is hidden and keeps all
     * input (LOGIN-7).
     *
     * @param {ApiError} error Of the refused request.
     * @param {boolean} [action] It would have changed something.
     */
    lock(error, action = false) {
      const self = page(this);
      if (this.access === 'leaving') return;
      if (action) this.refused = true;
      this.hide();
      if (error.password_missing) {
        this.access = 'setup';
        this.loginError = error.message;
      } else if (this.access !== 'out') {
        this.access = 'out';
        this.loginError = '';
        this.passwordInput = '';
        self.$nextTick(() => self.$refs.password.focus());
      }
      self.closeDialogs();
    },

    startAgain() {
      location.reload();
    },

    async logIn() {
      if (this.loggingIn) return;
      this.loggingIn = true;
      this.loginError = '';
      try {
        await api.logIn(this.passwordInput);
      } catch (thrown) {
        const error = /** @type {ApiError} */ (thrown);
        if (error.password_missing) this.access = 'setup';
        // A wrong password is typed anew. Without a connection, or while waiting,
        // it stays for the next try.
        if (error.status === 401) this.passwordInput = '';
        this.loginError = error.message;
        return;
      } finally {
        this.loggingIn = false;
      }
      await this.enter();
    },

    // Shows the app again, as it was, after a login here or in another tab.
    async enter() {
      const self = page(this);
      if (this.access === 'leaving') return;
      this.access = 'in';
      const scrollAgain = this.scrollBack();
      this.loginError = '';
      this.passwordInput = '';
      this.logins += 1;
      if (self.failed) self.message = '';
      self.ignoreTaps(); // the second tap of a double tap must not save
      // A request from before may still be running.
      const loading = self.busy ? self.reload() : self.run(() => self.reload());
      // After run(), which clears the message.
      if (this.refused) self.notify('Die letzte Aktion wurde nicht ausgeführt.', true);
      this.refused = false;
      if (this.passwordChanged) self.notify('Passwort geändert.');
      this.passwordChanged = false;
      this.lostChange = false;
      await loading;
      scrollAgain();
    },

    // A locked tab comes back: the device may be logged in again meanwhile.
    async enterIfLoggedIn() {
      if (this.ending) return;
      const before = loggedOutElsewhere;
      try {
        await api.listExercises();
      } catch {
        return;
      }
      // Another tab has logged out meanwhile: the answer is out of date.
      if (this.access === 'in' || loggedOutElsewhere !== before) return;
      api.noteLogin();
      await this.enter();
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
        this.tellTabs('out');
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
        try {
          await api.logOutEverywhere();
        } catch (thrown) {
          // Refused: this device is logged out all the same (LOGIN-5).
          if (/** @type {ApiError} */ (thrown).status === 401) this.tellTabs('out');
          throw thrown;
        }
        this.tellTabs('out');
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
      this.hide();
      this.access = 'unknown';
      const show = () => {
        if (this.access === 'unknown') this.access = 'in';
        if (this.access === 'in') this.scrollBack();
      };
      // Without a connection it is shown. A refusal has already locked it.
      api.listExercises().then(show, show);
    },
  };
}
