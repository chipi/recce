export const NOT_CONFIRMED = 'Not changed: switching phones on was not confirmed.';

export const phonesQuestion = () => ({
  type: 'question',
  message: 'Let phones reach this Studio?',
  detail:
    'Other devices on your network will be able to reach this Studio. They need a pairing code or the Studio’s token to see your projects or to send anything.',
  buttons: ['Cancel', 'Switch on'],
  defaultId: 0,
  cancelId: 0
});

export const SWITCH_ON = 1;

// `restart(network)` stops the service and starts it listening on the network or on loopback only.
// `blocked` says why the network cannot be served now; `confirm` asks the person before it is.
// `unserved` hears why phones are not served, at a start and at a switch; `changed` that the state
// may have changed.
export function createPhones({ wanted, save, restart, busy, blocked = async () => null, confirm = async () => true, unserved = () => {}, changed = () => {} }) {
  let listening = false;
  let problem = null;
  let queue = Promise.resolve();
  const state = () => ({ on: wanted(), listening, problem });

  // Without a network the Studio still starts, on loopback, and the choice is kept for next time.
  async function bringUp() {
    problem = null;
    listening = false;
    if (wanted()) {
      const taken = await blocked();
      if (!taken) return serve();
      // It may be this app's own service still stopping: the start on loopback waits it out.
      await restart(false);
      if (!(await blocked())) return serve();
      problem = taken;
      unserved(problem);
      return;
    }
    await restart(false);
  }

  async function serve() {
    try {
      await restart(true);
      listening = true;
    } catch (err) {
      if (err.fatal) throw err;
      problem = err.message;
      await restart(false);
      unserved(problem);
    }
  }

  async function change(on, from) {
    if (on === wanted() && on === listening) {
      problem = null;
      return state();
    }
    const refused = async () => {
      if (on && !listening) {
        const taken = await blocked();
        if (taken) {
          problem = taken;
          unserved(taken, from);
          return taken;
        }
      }
      return busy();
    };
    const why = await refused();
    if (why) return { ...state(), problem: why };
    if (on && !listening) {
      if (!(await confirm(from))) return { ...state(), problem: NOT_CONFIRMED };
      // The question may have stood for a long while.
      const since = await refused();
      if (since) return { ...state(), problem: since };
    }
    const before = listening;
    try {
      await restart(on);
      listening = on;
      problem = null;
      save(on);
    } catch (err) {
      problem = err.message;
      if (on) unserved(problem, from);
      await restart(before);
    }
    return state();
  }

  // One restart at a time, whoever asks.
  const inTurn = (act) => {
    const next = queue.then(act).finally(changed);
    queue = next.catch(() => {});
    return next;
  };

  return {
    state,
    start: () => inTurn(bringUp),
    set: (on, from) => inTurn(() => change(on === true, from))
  };
}
