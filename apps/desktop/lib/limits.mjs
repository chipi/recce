// How long the shell waits for the service to stop before it kills it: longer than the service's
// own worst case (src/recon/service/stopping.py), which a Python test holds.
export const STOP_MS = 100_000;
