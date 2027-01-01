// What the page uses of Alpine.js, which is a stored file without types.

/** What Alpine adds to every component. */
interface AlpineMagics {
  $refs: {
    confirm: HTMLDialogElement;
    menuDialog: HTMLDialogElement;
    passwordDialog: HTMLDialogElement;
    menuButton: HTMLButtonElement;
    formCard: HTMLElement;
    password: HTMLInputElement;
  };
  $nextTick(callback: () => void): void;
  $watch(property: string, callback: (value: string, before: string) => void): void;
}

declare const Alpine: {
  data(name: string, component: () => object): void;
};

// What the page uses of Chart.js, which is loaded only when it is needed.

interface ChartView {
  getDatasetMeta(index: number): { data: { x: number; y: number }[] };
  setActiveElements(elements: { datasetIndex: number; index: number }[]): void;
  update(): void;
  destroy(): void;
}

type ChartConstructor = new (canvas: HTMLCanvasElement, config: object) => ChartView;

interface Window {
  Chart?: ChartConstructor;
}
