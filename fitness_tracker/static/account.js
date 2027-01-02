// The menu at the top, and changing the password there (0010). Part of the
// tracker component. Logging out is in login.js.

import * as api from './api.js';

/** @typedef {import('./api.js').ApiError} ApiError */
/** @typedef {import('./tracker.js').Tracker} Tracker */

// Not "failed": the server may have changed it before the answer got lost.
const MAYBE_CHANGED = 'Keine Antwort vom Server. Das Passwort ist vielleicht schon geändert.';

// Between the list of the menu and the edge of the screen: the padding of main.
const EDGE = 12; // pixels

/**
 * Whether the pointer is on the backdrop of a dialog. Its padding and border are
 * the dialog itself too, but not beside it.
 *
 * @param {MouseEvent} event
 * @param {HTMLDialogElement} dialog
 */
function isBeside({ target, clientX, clientY }, dialog) {
  if (target !== dialog) return false;
  const { left, right, top, bottom } = dialog.getBoundingClientRect();
  return clientX < left || clientX > right || clientY < top || clientY > bottom;
}

/** @param {unknown} component */
const page = (component) => /** @type {Tracker} */ (component);

export function createAccount() {
  return {
    // The fields of "Passwort ändern". Not unsaved input: nothing asks before
    // they are dropped.
    changing: false, // the fields are in the page only while the window is open
    oldPassword: '',
    newPassword: '',
    newPasswordAgain: '',
    changeError: '',

    pressedBeside: false, // the last press was beside the list of the menu

    openMenu() {
      const self = page(this);
      this.pressedBeside = false;
      self.$refs.menuDialog.showModal();
      this.placeMenu(); // open, so that it has a width
      self.ignoreTaps(); // the second tap of a double tap
    },

    // Directly below the button, at its right edge. By script: the
    // Content-Security-Policy allows no style attributes. Within what is visible:
    // content that is too wide, as with very large text, makes the area of fixed
    // elements wider than the screen of a phone, which can then be moved sideways.
    placeMenu() {
      const { menuButton, menuDialog } = page(this).$refs;
      const { clientWidth, clientHeight } = document.documentElement;
      const button = menuButton.getBoundingClientRect();
      const top = Math.max(EDGE, button.bottom);
      menuDialog.style.maxWidth = `${clientWidth - 2 * EDGE}px`;
      menuDialog.style.maxHeight = `${clientHeight - top - EDGE}px`;
      const { width } = menuDialog.getBoundingClientRect();
      // Not when zoomed with two fingers: then the part in view is only a piece
      // of the page, and the list would be pushed past its right edge.
      const view = window.visualViewport;
      const seen = view && Math.abs(view.scale - 1) < 0.01 ? view.offsetLeft : 0;
      const right = Math.min(button.right, seen + clientWidth - EDGE);
      menuDialog.style.top = `${top}px`;
      menuDialog.style.left = `${Math.max(seen + EDGE, right - width)}px`;
    },

    /** @param {PointerEvent} event */
    pressMenu(event) {
      this.pressedBeside = isBeside(event, page(this).$refs.menuDialog);
    },

    /**
     * Closes the list, if the press and its end were both beside it: a drag from
     * the list to the outside does not.
     *
     * @param {MouseEvent} event
     */
    tapBesideMenu(event) {
      const self = page(this);
      if (!this.pressedBeside || !isBeside(event, self.$refs.menuDialog)) return;
      self.guardTap(event);
      if (!event.defaultPrevented) this.closeMenu();
    },

    /** @param {MouseEvent} event On an entry, before the entry gets it. */
    guardMenu(event) {
      page(this).guardTap(event);
      if (event.defaultPrevented) event.stopPropagation();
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
        await api.changePassword(oldPassword, newPassword);
        // Closed meanwhile, the form is gone, and `this`, which is of the form,
        // has no $refs anymore.
        if (this.changing) this.closePassword();
        // On a page that has been locked meanwhile, nothing of it is shown.
        self.notify('Passwort geändert.');
      }, (error) => {
        // Without an answer it may be changed. An error of the page is neither.
        const message = error.offline || error.unreadable ? MAYBE_CHANGED
          : error.status ? error.message : 'Fehler in der App.';
        if (this.changing) this.changeError = message;
        else self.notify(message, true); // the window has been closed meanwhile
      });
    },
  };
}
