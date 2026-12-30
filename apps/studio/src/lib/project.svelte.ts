// One project's live state: owns the event stream, the snapshot and the catch-up after a lost
// connection. Pages read it; the scene follows it. Create one per project id and dispose it.
import { api, ApiError, subscribe, type Camera, type Datasheet, type Sequenced } from './api.ts';
import { applyEvent, applyGaps, applySnapshot, emptyPoints, emptyState, type PointBuffer } from './reducer.ts';
import type { Scale } from './measure.ts';
import { fromEngine, fromGps, isMetric, median, stat } from './stats.ts';
import { copyStep, makingCopy } from './products.ts';
import { camKey, fullMeshProduct, heldKey, isConfirmed } from './model.ts';
import { noPreview, drawnCameras, drawnGaps, drawnPoints, ownPass, type PassView } from './pass.ts';
import { previewAdvises, results, sourceLabel, type Source } from './results.ts';

export class ProjectStore {
  readonly id: string;
  /** An earlier pass that is being read, by name; null: what the project shows. */
  readonly named: string | null = null;
  s = $state(emptyState());
  /** Not reactive: large. `pointsTick` says when it changed. */
  readonly points: PointBuffer = emptyPoints();
  pointsTick = $state(0);
  datasheet = $state<Datasheet | null>(null);
  /** The full pass's cameras and frame; null without a full pass. */
  pass = $state.raw<PassView | null>(null);
  name = $state('');
  /** What the person chose to read the panel's numbers from; null takes the full pass when current. */
  chosenSource = $state<Source | null>(null);
  /** A splat or a point cloud is in the view: what the floor grid switch starts from. */
  overSplat = $state(false);
  private receivedAtPass = $state(0);
  connected = $state(false);
  loaded = $state(false);
  error = $state('');
  mockMode = $state(false);

  readonly camList = $derived(this.s.order.map((k) => this.s.cams[k]));
  readonly placed = $derived(this.camList.filter((c) => c.position));
  readonly byDevice = $derived(this.camList.filter((c) => c.placed_by === 'device').length);
  // A camera or RAW set: no pose and no depth came from a phone, so nothing is worded as if one did.
  readonly cameraOnly = $derived(this.s.received > 0 && this.byDevice === 0 && !this.s.surface);
  readonly confirmed = $derived(this.camList.filter(isConfirmed));
  readonly reprojection = $derived(median(this.confirmed.map((c) => c.reprojection_px).filter((x): x is number => typeof x === 'number')));
  readonly perRun = $derived(
    this.s.runs.map((r) => ({
      id: r,
      placed: this.camList.filter((c) => c.run_id === r && c.position).length,
      confirmed: this.camList.filter((c) => c.run_id === r && isConfirmed(c)).length
    }))
  );
  // Held matters only for a photograph nothing placed: with device poses every one stands.
  readonly unplacedHeld = $derived(this.s.held.filter((h) => !this.s.cams[heldKey(h)]?.position));
  // A full pass stands and the preview placed nothing (`noPreview` in pass.ts).
  readonly noPreview = $derived(this.loaded && noPreview(this.pass, this.placed.length, !!this.s.rebuilding));
  // Without a preview its list speaks of nothing: no count, card or pin of it is shown.
  readonly latPlaced = $derived(stat(this.s.latPlaced) ?? fromEngine(this.s.engineLatency?.received_to_placed));
  readonly latGaps = $derived(stat(this.s.latGaps) ?? fromEngine(this.s.engineLatency?.received_to_gaps_updated));
  /** The one answer to the size of the model shown (GET /scale): every surface reads this. */
  scale = $state.raw<Scale | null>(null);
  readonly scaleState = $derived(this.scale?.state ?? this.s.scaleState);
  readonly gps = $derived(fromGps(this.scale, this.datasheet));
  /** Metres per model unit, null while unknown. */
  readonly factor = $derived(this.scale ? this.scale.factor : isMetric(this.s.scaleState) ? 1 : null);
  readonly metric = $derived(this.factor !== null);
  readonly fullMeshPath = $derived.by(() => {
    if (this.datasheet?.kind !== 'full') return null;
    return fullMeshProduct(this.datasheet.products)?.path ?? null;
  });

  /** Every placement number on the page, from one source. */
  readonly results = $derived(
    results(
      {
        received: this.s.received,
        placed: this.placed.length,
        byDevice: this.byDevice,
        confirmed: this.confirmed.length,
        reprojection: this.reprojection,
        runs: this.perRun,
        unplaced: this.unplacedHeld
      },
      this.pass?.photographs ?? null,
      this.chosenSource,
      Math.max(0, this.s.received - this.receivedAtPass),
      this.named !== null
    )
  );
  /** Else "Before the next pass" says what to photograph, and no gap is listed or pinned. */
  readonly previewAdvises = $derived(
    previewAdvises({
      stands: this.pass !== null || this.datasheet?.kind === 'full',
      noPreview: this.noPreview,
      named: this.named !== null,
      pass: this.pass?.photographs ?? null,
      arrived: Math.max(0, this.s.received - this.receivedAtPass),
      choice: this.chosenSource
    })
  );
  readonly openGaps = $derived(this.previewAdvises ? this.s.gaps.filter((g) => g.status?.state !== 'closed') : []);
  readonly closedGaps = $derived(this.s.gaps.filter((g) => g.status?.state === 'closed'));
  readonly sourceLabel = $derived(sourceLabel(this.results.source, this.pass?.photographs?.made_at));
  /** The mean the pass's datasheet states; the preview's is a median over its photographs. */
  readonly passReprojection = $derived.by(() => {
    const px = (this.datasheet?.sfm as { reprojection_px?: unknown } | undefined)?.reprojection_px;
    return typeof px === 'number' ? px : null;
  });
  /** The long side, in px, of the pictures each reprojection error was measured in. */
  readonly passPictureSide = $derived((this.datasheet?.sfm as { image_long_side?: number } | undefined)?.image_long_side ?? null);
  readonly previewPictureSide = $derived(this.s.engineLatency?.working_long_side ?? null);
  readonly passTriangles = $derived((this.datasheet?.mesh as { triangles?: number } | undefined)?.triangles ?? null);

  // What the Live view draws: the preview's, or a photo-only pass's in that pass's frame.
  readonly ownPass = $derived(ownPass(this.pass));
  readonly floorKnown = $derived(!this.ownPass && typeof this.s.floorZ === 'number');
  readonly drawnCams = $derived(drawnCameras(this.pass, this.camList));
  readonly drawnByKey = $derived(new Map(this.drawnCams.map((c) => [camKey(c), c])));
  readonly drawnPlaced = $derived(this.drawnCams.filter((c) => c.position).length);
  readonly drawnPoints = $derived.by(() => {
    void this.pointsTick;
    return drawnPoints(this.pass, this.points);
  });
  readonly gapView = $derived(drawnGaps(this.pass, this.openGaps));

  private stopStream: (() => void) | null = null;
  private ctrl = new AbortController();
  private buffer: Sequenced[] = [];
  private syncing: Promise<void> | null = null;
  private syncAgain = false;
  private everConnected = false;
  private copyTimer: ReturnType<typeof setTimeout> | undefined;

  constructor(id: string, named: string | null = null) {
    this.id = id;
    this.named = named;
  }

  /** Subscribes first, so no event falls between the stream and the snapshot. */
  start() {
    this.stopStream = subscribe(this.id, {
      event: (e) => (this.loaded && !this.syncing ? this.apply(e) : this.buffer.push(e)),
      state: (c) => {
        this.connected = c;
        // A reconnect may have missed events: catch up from the snapshot.
        if (c && this.everConnected) void this.resync();
        if (c) this.everConnected = true;
      }
    });
    api.health(this.ctrl.signal).then((h) => (this.mockMode = h.version.includes('mock'))).catch(() => {});
    api
      .project(this.id, this.ctrl.signal)
      .then((p) => (this.name = p.name))
      .catch(() => {});
    void this.resync().then(() => {
      this.loaded = true;
    });
  }

  dispose() {
    clearTimeout(this.copyTimer);
    this.stopStream?.();
    this.ctrl.abort();
  }

  /** Snapshot, gaps and datasheet again; runs one at a time, and once more if asked meanwhile. */
  resync(): Promise<void> {
    if (this.syncing) {
      this.syncAgain = true;
      return this.syncing;
    }
    this.syncing = (async () => {
      do {
        this.syncAgain = false;
        try {
          const signal = this.ctrl.signal;
          const [snap, gaps] = await Promise.all([api.preview(this.id, signal), api.gaps(this.id, signal).catch(() => null)]);
          applySnapshot(this.s, this.points, snap);
          if (gaps) applyGaps(this.s, gaps);
          this.pointsTick += 1;
          // Shown as soon as one snapshot is in, even while a busy import keeps asking for more.
          this.loaded = true;
          this.error = '';
          await this.loadDatasheet();
        } catch (e) {
          if (this.ctrl.signal.aborted) return;
          this.error = `The project did not load: ${(e as Error).message}`;
        }
      } while (this.syncAgain);
    })().finally(() => {
      this.syncing = null;
      const pending = this.buffer;
      this.buffer = [];
      for (const e of pending) this.apply(e);
    });
    return this.syncing;
  }

  async loadDatasheet() {
    let sheet: Datasheet | null = null;
    let pass: PassView | null = null;
    try {
      sheet = await api.datasheet(this.id, this.ctrl.signal, this.named);
      // Both together, so that the pass's mesh is never drawn among the preview's cameras.
      if (sheet.kind === 'full') pass = await api.passCameras(this.id, this.ctrl.signal, this.named).catch(() => null);
    } catch (e) {
      // 404 is "none yet". Anything else is not: what was shown stays, and the failure is said.
      if (!(e instanceof ApiError && e.status === 404)) {
        if (!this.ctrl.signal.aborted) this.error = `The datasheet did not load: ${(e as Error).message}`;
        return;
      }
      sheet = null;
    }
    await this.loadScale();
    this.receivedAtPass = this.s.received;
    this.pass = pass;
    this.datasheet = sheet;
    this.awaitCopy();
  }

  /** While the Studio makes a viewing copy, the datasheet is asked again until it is settled. */
  private awaitCopy() {
    clearTimeout(this.copyTimer);
    if (this.ctrl.signal.aborted || !makingCopy(this.datasheet)) return;
    this.copyTimer = setTimeout(() => void this.askForCopy(), 2000);
  }

  private async askForCopy() {
    const shown = this.datasheet;
    const fresh = await api.datasheet(this.id, this.ctrl.signal, this.named).catch(() => null);
    // A datasheet loaded meanwhile asks for itself.
    if (!shown || this.datasheet !== shown) return;
    const step = fresh ? copyStep(shown, fresh) : 'wait';
    if (step === 'reload') return this.loadDatasheet();
    if (step === 'take') this.datasheet = fresh;
    else this.awaitCopy();
  }

  async loadScale() {
    this.scale = await api.scale(this.id, this.ctrl.signal, this.named).catch(() => null);
  }

  private apply(e: Sequenced) {
    const fx = applyEvent(this.s, this.points, e);
    if (fx.points) this.pointsTick += 1;
    if (fx.resync) void this.resync();
    if (fx.datasheet) void this.loadDatasheet();
  }

  cam(key: string | null): Camera | null {
    return key ? (this.s.cams[key] ?? null) : null;
  }

  async cancelJob() {
    const job = this.s.job;
    if (!job) return;
    try {
      const { state } = await api.cancelJob(this.id, job.id);
      // A job that finished first reports itself on the stream.
      if (state === 'cancelled' && this.s.job?.id === job.id) this.s.job = { ...this.s.job, state };
    } catch (e) {
      this.error = `The job was not cancelled: ${(e as Error).message}`;
    }
  }

  /** Follows a job this page started; its status also arrives on the stream. */
  followJob(jobId: string) {
    this.s.job = { id: jobId, state: 'queued', progress: 0, stages: [] };
  }
}
