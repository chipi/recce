// `restart(network)` stops the service and starts it listening on the network or on loopback only.
export function createPhones({ wanted, save, restart, busy }) {
  let listening = false;
  let problem = null;
  let queue = Promise.resolve();
  const state = () => ({ on: wanted(), listening, problem });

  // Without a network the Studio still starts, on loopback, and the choice is kept for next time.
  async function bringUp() {
    problem = null;
    if (wanted()) {
      try {
        await restart(true);
        listening = true;
        return;
      } catch (err) {
        if (err.fatal) throw err;
        problem = err.message;
      }
    }
    listening = false;
    await restart(false);
  }

  async function change(on) {
    if (on === wanted() && on === listening) return state();
    const running = await busy();
    if (running) return { ...state(), problem: running };
    const before = listening;
    try {
      await restart(on);
      listening = on;
      problem = null;
      save(on);
    } catch (err) {
      problem = err.message;
      await restart(before);
    }
    return state();
  }

  // One restart at a time, whoever asks.
  const inTurn = (act) => {
    const next = queue.then(act);
    queue = next.catch(() => {});
    return next;
  };

  return {
    state,
    start: () => inTurn(bringUp),
    set: (on) => inTurn(() => change(on === true))
  };
}
