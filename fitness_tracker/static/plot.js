// One line over time, drawn with Chart.js. The library is big, so it is loaded
// when a chart is needed for the first time.

import { germanDate } from './dates.js';
import { NO_CONNECTION } from './messages.js';

/** @typedef {{ date: string, value: number }} PlotPoint */

const LIBRARY = '/static/vendor/chart-4.6.4.umd.min.js';
// Long enough for a slow connection. The browser alone may wait for minutes.
const LIBRARY_TIMEOUT = 60000;
const DAY = 86400000; // in milliseconds

/** @type {Promise<void> | null} */
let library = null;

/** Loads Chart.js once. After a failure the next call tries again. */
export function loadLibrary() {
  library ??= new Promise((resolve, reject) => {
    const script = document.createElement('script');
    const fail = () => {
      clearTimeout(timer);
      script.remove();
      library = null;
      reject({ message: NO_CONNECTION });
    };
    const timer = setTimeout(fail, LIBRARY_TIMEOUT);
    script.onload = () => {
      if (!window.Chart) return fail();
      clearTimeout(timer);
      resolve();
    };
    script.onerror = fail;
    script.src = LIBRARY;
    document.head.append(script);
  });
  return library;
}

/** @param {number} day Days since 1970. */
const isoDate = (day) => new Date(day * DAY).toISOString().slice(0, 10);

/**
 * Up to `count` whole days, evenly spread from the first to the last.
 *
 * @param {number} first
 * @param {number} last
 * @param {number} count
 */
function spread(first, last, count) {
  const steps = Math.min(count - 1, last - first);
  if (!steps) return [first];
  return Array.from({ length: steps + 1 }, (_, i) => first + Math.round((i * (last - first)) / steps));
}

/**
 * Draws the points, oldest first, at their real distances in time. A click
 * marks the nearest point, however far away it is. Needs loadLibrary() before.
 *
 * @param {HTMLCanvasElement} canvas
 * @param {object} options
 * @param {PlotPoint[]} options.points At least one.
 * @param {(value: number) => string} options.format Of the labels of the value axis.
 * @param {boolean} options.whole Only whole numbers on the value axis.
 * @param {(point: PlotPoint) => void} options.onPick
 * @returns {{ destroy(): void }}
 */
export function drawPlot(canvas, { points, format, whole, onPick }) {
  // The colors of style.css, for the light or dark mode of this moment.
  const style = getComputedStyle(canvas);
  const [line, text, grid, surface] = ['--line', '--text', '--grid', '--card']
    .map((name) => style.getPropertyValue(name).trim());
  const days = points.map((point) => Date.parse(point.date) / DAY);
  const first = days[0] ?? 0;
  const last = days.at(-1) ?? 0;
  const manyYears = last - first > 300;
  const axis = { grid: { color: grid, drawTicks: false }, border: { display: false } };

  const Chart = /** @type {ChartConstructor} */ (window.Chart);
  const chart = new Chart(canvas, {
    type: 'line',
    data: {
      datasets: [{
        data: points.map((point, i) => ({ x: days[i], y: point.value })),
        borderColor: line,
        clip: false, // whole points also at the edges
        borderWidth: 2,
        pointBackgroundColor: line,
        pointBorderColor: line,
        // Many markers that overlap would make the line thick. A tapped point is
        // still marked.
        pointRadius: points.length <= 60 ? 4
          : (/** @type {{ chart: { width: number } }} */ { chart }) => (chart.width < points.length * 4 ? 0 : 2),
        pointHoverRadius: 8,
        pointHoverBorderColor: surface,
        pointHoverBorderWidth: 2,
        pointHoverBackgroundColor: line,
      }],
    },
    options: {
      animation: false, // nothing moves, also with "reduced motion"
      maintainAspectRatio: false,
      events: [], // the click below is all
      layout: { padding: { top: 10, right: 10 } },
      plugins: { legend: { display: false }, tooltip: { enabled: false } },
      scales: {
        x: {
          ...axis,
          type: 'linear',
          // One day alone is in the middle.
          min: first === last ? first - 1 : first,
          max: first === last ? last + 1 : last,
          afterBuildTicks: (/** @type {{ ticks: { value: number }[] }} */ scale) => {
            scale.ticks = spread(first, last, manyYears ? 3 : 4).map((value) => ({ value }));
          },
          ticks: {
            color: text,
            padding: 6,
            maxRotation: 0,
            callback: (/** @type {number} */ day) => {
              const date = germanDate(isoDate(day));
              return manyYears ? date.slice(0, 6) + date.slice(-2) : date.slice(0, 6);
            },
          },
        },
        y: {
          ...axis,
          grace: '5%',
          // No weight and no reps below 0. Around a flat line near 0 the library
          // would widen the axis to below 0, after the limit below.
          beginAtZero: points.some((point) => point.value <= 1),
          afterDataLimits: (/** @type {{ min: number }} */ scale) => {
            scale.min = Math.max(0, scale.min);
          },
          ticks: {
            color: text,
            padding: 10, // room for a point on the axis
            maxTicksLimit: 6,
            precision: whole ? 0 : undefined,
            callback: (/** @type {number} */ value) => format(value),
          },
        },
      },
    },
  });

  canvas.onclick = (event) => {
    const distances = chart.getDatasetMeta(0).data
      .map((point) => Math.hypot(point.x - event.offsetX, point.y - event.offsetY));
    const index = distances.indexOf(Math.min(...distances));
    const point = points[index];
    if (!point) return;
    chart.setActiveElements([{ datasetIndex: 0, index }]);
    chart.update();
    onPick(point);
  };

  return {
    destroy() {
      canvas.onclick = null;
      chart.destroy();
    },
  };
}
