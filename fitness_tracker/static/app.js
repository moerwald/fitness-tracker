// The entry of the page. A module script runs before the deferred script of
// Alpine.js that follows it, so the component is registered in time.

import { createCalendar } from './calendar.js';
import { createProgress } from './progress.js';
import { createTracker } from './tracker.js';
import { createWeight } from './weight.js';

document.addEventListener('alpine:init', () => {
  Alpine.data('tracker', createTracker);
  Alpine.data('progress', createProgress);
  Alpine.data('bodyweight', createWeight);
  Alpine.data('calendar', createCalendar);
});
