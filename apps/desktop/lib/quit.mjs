// Electron drops a quit asked for while `before-quit` is still being answered: the nested one closes
// the windows, the outer one then reports that no quit is under way, and the app stays running. So
// `ask`, which may quit at once, runs only after the event has returned.
export function quitGuard({ agreed, ask, defer = setImmediate }) {
  let asking = false;
  return (event) => {
    if (agreed()) return true;
    event.preventDefault();
    if (asking) return false;
    asking = true;
    defer(() => void ask().finally(() => (asking = false)));
    return false;
  };
}
