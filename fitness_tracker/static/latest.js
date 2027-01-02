// Requests can overtake each other: only the latest one counts.

/**
 * One for each thing that is loaded. A call starts a new request, and with that
 * the ones before are outdated.
 *
 * @returns {() => () => boolean} The call returns: no newer one has started.
 */
export function latestOnly() {
  let turn = 0;
  return () => {
    const mine = ++turn;
    return () => mine === turn;
  };
}
