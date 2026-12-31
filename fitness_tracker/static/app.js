// The entry of the page. A module script runs before the deferred script of
// Alpine.js that follows it, so the component is registered in time.

import { createProgress } from './progress.js';
import { createTracker } from './tracker.js';

document.addEventListener('alpine:init', () => {
  Alpine.data('tracker', createTracker);
  Alpine.data('progress', createProgress);
});
