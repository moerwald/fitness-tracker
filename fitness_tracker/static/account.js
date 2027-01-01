// The menu at the top, and changing the password there (0010). Part of the
// tracker component. Logging out is in login.js.

import * as api from './api.js';

/** @typedef {import('./api.js').ApiError} ApiError */
/** @typedef {ReturnType<typeof createAccount> & import('./login.js').Page} Page */

// Not "failed": the server may have changed it before the answer got lost.
const MAYBE_CHANGED = 'Keine Antwort vom Server. Das Passwort ist vielleicht schon geändert.';

/** @param {unknown} component */
const page = (component) => /** @type {Page} */ (component);

export function createAccount() {
  return {
    // The fields of "Passwort ändern". Not unsaved input: nothing asks before
    // they are dropped.
    changing: false, // the fields are in the page only while the window is open
    oldPassword: '',
    newPassword: '',
    newPasswordAgain: '',
    changeError: '',

    openMenu() {
      page(this).$refs.menuDialog.showModal();
    },

    // The browser does not bring the focus back everywhere: Safari does not
    // focus a button that is tapped.
    closeMenu() {
      const self = page(this);
      self.$refs.menuDialog.close();
      self.$refs.menuButton.focus();
    },

    openPassword() {
      const self = page(this);
      this.closeMenu();
      this.changing = true;
      self.$nextTick(() => self.$refs.passwordDialog.showModal());
    },

    closePassword() {
      const self = page(this);
      self.$refs.passwordDialog.close();
      self.$refs.menuButton.focus();
    },

    forgetPasswords() {
      this.changing = false;
      this.oldPassword = '';
      this.newPassword = '';
      this.newPasswordAgain = '';
      this.changeError = '';
    },

    // Nothing lies on top of the password form of the login.
    closeDialogs() {
      const { $refs } = page(this);
      // A question that is closed is answered with no.
      for (const dialog of [$refs.confirm, $refs.menuDialog, $refs.passwordDialog]) dialog.close();
      this.forgetPasswords();
    },

    changePassword() {
      const self = page(this);
      const { oldPassword, newPassword, newPasswordAgain } = this;
      this.changeError = '';
      // Compared as the server stores it, however the keyboard has typed it.
      if (newPassword.normalize() !== newPasswordAgain.normalize()) {
        this.changeError = 'Die beiden neuen Passwörter sind verschieden.';
        return;
      }
      self.run(async () => {
        const outBefore = self.outCount();
        const { refused } = self;
        const request = api.changePassword(oldPassword, newPassword);
        self.passwordChange = request;
        try {
          await request;
        } catch (thrown) {
          // Refused after a change without an answer: that change may have ended
          // this login. So nothing is said to have failed (LOGIN-18, not 15).
          if (self.lostChange && /** @type {ApiError} */ (thrown).status === 401) {
            self.refused = refused;
            self.loginError = MAYBE_CHANGED;
          }
          throw thrown;
        }
        self.lostChange = false;
        // Closed meanwhile, the form is gone, and `this`, which is of the form,
        // has no $refs anymore.
        if (this.changing) this.closePassword();
        // Another tab has logged out meanwhile: endLoggedOut() goes on.
        const loggedOut = self.outCount() !== outBefore;
        if (!loggedOut) self.tellTabs('changed');
        if (!loggedOut && self.access === 'in') {
          self.notify('Passwort geändert.');
          return;
        }
        self.passwordChanged = true; // said on the login form
        // A request on its way may have locked the page: the server is asked.
        if (!loggedOut) await self.enterIfLoggedIn();
      }, (error) => {
        // Without an answer it may be changed. An error of the page is neither.
        self.lostChange = Boolean(error.offline || error.unreadable);
        const message = self.lostChange ? MAYBE_CHANGED
          : error.status ? error.message : 'Fehler in der App.';
        if (this.changing) this.changeError = message;
        else self.notify(message, true); // the window has been closed meanwhile
      });
    },
  };
}
