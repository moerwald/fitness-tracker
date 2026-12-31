// What the page uses of Alpine.js, which is a stored file without types.

/** What Alpine adds to every component. */
interface AlpineMagics {
  $refs: { confirm: HTMLDialogElement; formCard: HTMLElement };
  $nextTick(callback: () => void): void;
}

declare const Alpine: {
  data(name: string, component: () => object): void;
};
