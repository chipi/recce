// One project's measuring as the Live view holds it: the tray of tools, the distances and shapes,
// what is selected, and the form that gives the model its size from a distance. The pure parts
// are in measure.ts, bench.ts, shapeCard.ts and shapeDrawing.ts.
import { api, ApiError } from './api.ts';
import { bench, CLOSED, nameFor, toolOf, type Asked, type BenchEvent, type Held, type Shape, type ToolId } from './bench.ts';
import { reconstructionOf, sigmaOfTyped, type Measurement, type Reference, type Unit } from './measure.ts';
import { mayChange } from './marking.ts';
import type { ProjectStore } from './project.svelte.ts';
import { refusedCard, type Card, type NextId, type ShapeRow } from './shapeCard.ts';
import { inFrame, type Outline, type V3 } from './shapeDrawing.ts';

/** The distance being typed for two points. */
export interface SizeForm {
  reconstruction: string;
  a: Measurement['a'];
  b: Measurement['b'];
  pixel: number | null;
  detail: number | null;
  distance: string;
  unit: Unit;
  sigma: string;
  note: string;
}

/** How long a delete can be undone. */
const UNDO_MS = 8000;

export interface Refusal {
  card: Card;
  /** What was asked, to be asked again with floor spots. */
  held: Held | null;
  tool: ToolId;
}
export interface Doomed {
  id: string;
  name: string;
  shape: boolean;
}

export class Measurer {
  readonly store: ProjectStore;
  readonly readOnly: boolean;
  bench = $state.raw(CLOSED);
  list = $state.raw<Measurement[]>([]);
  references = $state.raw<Reference[]>([]);
  shapes = $state.raw<ShapeRow[]>([]);
  outlines = $state.raw<Record<string, Outline>>({});
  selected = $state<string | null>(null);
  refusal = $state.raw<Refusal | null>(null);
  doomed = $state.raw<Doomed | null>(null);
  form = $state<SizeForm | null>(null);
  error = $state('');
  busy = $state(false);
  /** Null until known. A paired phone reads and changes nothing. */
  owner = $state<boolean | null>(null);
  /** The model in the view, by the reconstruction its file belongs to; set by the view. */
  shown = $state<string | null>(null);
  /** The product the view shows, which is what a spot was clicked on; set by the view. */
  on = $state('mesh');
  /** Up in the view's frame; set by the view. */
  up = $state.raw<V3>([0, 0, 1]);
  /** Whether there is a surface to pick on; set by the view. */
  available = $state(false);
  /** Shows a mesh in the view, where a splat or points are shown; set by the view. */
  showMesh: (() => void) | null = null;
  // A distance to be given again on a new model: what was typed, waiting for its two points.
  private again: Given | null = null;
  /** The next two spots give the model its size. */
  private sizing = false;
  private poll: ReturnType<typeof setTimeout> | undefined;
  private undo: ReturnType<typeof setTimeout> | undefined;
  private disposed = false;

  constructor(
    store: ProjectStore,
    /** An earlier pass is read, and nothing new is measured on it. */
    readOnly = false
  ) {
    this.store = store;
    this.readOnly = readOnly;
  }

  /** A tool is taking clicks. */
  get clicking() {
    return this.bench.open && this.bench.tool !== null && !this.readOnly && this.owner !== false;
  }
  private readonly kept = $derived(this.doomed?.id ?? null);
  readonly distances = $derived(this.list.filter((m) => m.id !== this.kept));
  readonly measured = $derived(this.shapes.filter((s) => s.id !== this.kept));
  /** The visible measurements of the model in the view: the others' frames are not its frame. */
  readonly drawn = $derived(this.distances.filter((m) => m.visible && m.reconstruction === this.shown));
  readonly drawnShapes = $derived(this.measured.filter((s) => s.visible && s.reconstruction === this.shown && inFrame(s, this.on)));

  async load() {
    try {
      const [found, refs, shapes] = await Promise.all([api.measurements(this.store.id), api.references(this.store.id), api.shapes(this.store.id)]);
      this.list = found.measurements;
      this.references = refs.references;
      this.shapes = shapes.shapes;
    } catch (e) {
      this.error = `The measurements did not load: ${(e as Error).message}`;
      return;
    }
    if (this.owner === null) {
      this.owner = await api.about().then(
        () => true,
        (e) => mayChange(e instanceof ApiError ? e.status : null)
      );
    }
    this.follow();
  }

  /** Asks again while a shape is being worked out, and reads the outlines of those that are. */
  private follow() {
    clearTimeout(this.poll);
    if (this.disposed) return;
    // A shape worked out again has another outline.
    const stale = this.shapes.filter((s) => s.state === 'working' && this.outlines[s.id]);
    if (stale.length) this.outlines = Object.fromEntries(Object.entries(this.outlines).filter(([id]) => !stale.some((s) => s.id === id)));
    if (this.shapes.some((s) => s.state === 'working')) this.poll = setTimeout(() => void this.reload(), 1000);
    if (this.owner) for (const s of this.shapes) if (s.state === 'done' && ['area', 'volume', 'section'].includes(s.kind) && !this.outlines[s.id]) void this.outline(s.id);
  }

  private async reload() {
    try {
      this.shapes = (await api.shapes(this.store.id)).shapes;
    } catch (e) {
      this.error = `The shapes did not load: ${(e as Error).message}`;
    }
    this.follow();
  }

  private async outline(id: string) {
    try {
      const found = await api.shapeOutline(this.store.id, id);
      if ((found as { state?: string }).state === 'done') this.outlines = { ...this.outlines, [id]: found };
    } catch {
      /* the figures stand without it; the corners are drawn */
    }
  }

  private async change(what: string, run: () => Promise<unknown>) {
    this.error = '';
    this.busy = true;
    try {
      await run();
      await Promise.all([this.load(), this.store.loadScale()]);
      return true;
    } catch (e) {
      this.error = `${what}: ${(e as Error).message}`;
      return false;
    } finally {
      this.busy = false;
    }
  }

  send(event: BenchEvent) {
    const next = bench(this.bench, event);
    this.bench = next.state;
    if (!next.state.open || event.type === 'choose' || event.type === 'escape') {
      this.again = null;
      this.sizing = false;
      this.replacing = null;
    }
    if (['choose', 'close', 'toggle', 'escape'].includes(event.type)) {
      this.refusal = null;
      this.selected = null;
    }
    if (event.type === 'pick' && next.state.spots.length) this.refusal = null;
    if (next.asked) void this.ask(next.asked);
  }

  private async ask(asked: Asked) {
    const reconstruction = this.shown;
    if (!reconstruction) return;
    this.refusal = null;
    if (asked.kind === 'distance') {
      const again = this.again;
      const sizing = this.sizing;
      this.again = null;
      this.sizing = false;
      await this.change('The measurement was not saved', async () => {
        const made = await api.addMeasurement(this.store.id, reconstruction, asked.a, asked.b);
        this.selected = made.id;
        if (again) this.form = { ...this.blank(made), ...again };
        else if (sizing) this.form = this.blank(made);
      });
      return;
    }
    const held = asked.kind === 'height' || asked.kind === 'angle' || asked.kind === 'area' ? { kind: asked.kind, shape: asked.shape } : null;
    // An area asked again with floor spots takes the place of the one without.
    const replaced = held && 'floor' in asked.shape ? this.replacing : null;
    this.replacing = null;
    this.error = '';
    this.busy = true;
    try {
      const made = await api.addShape(this.store.id, { reconstruction, on: this.on, kind: asked.kind, shape: asked.shape, name: replaced?.name ?? nameFor(asked.kind, this.shapes.map((s) => s.name)) });
      if (replaced) await api.deleteShape(this.store.id, replaced.id);
      this.selected = made.id;
      await this.reload();
    } catch (e) {
      const detail = e instanceof ApiError ? (e.detail as { code?: string; text?: string } | null) : null;
      if (detail?.code && detail.text) {
        const bare = held && { kind: held.kind, shape: without(held.shape, 'floor') };
        this.refusal = { card: refusedCard(detail.code, detail.text, 'floor' in asked.shape), held: bare, tool: toolOf(asked.kind) };
      } else this.error = `The shape was not measured: ${(e as Error).message}`;
    } finally {
      this.busy = false;
    }
  }

  private replacing: ShapeRow | null = null;

  /** A figure on the model or a row of the list was clicked. */
  select(id: string) {
    this.refusal = null;
    this.selected = id;
    const shape = this.shapes.find((s) => s.id === id);
    this.send({ type: 'look', kind: shape?.kind ?? 'distance' });
  }

  /** The button under a sentence: `row` the shape it stands under, none for a refusal. */
  next(id: NextId, row: ShapeRow | null) {
    if (id === 'retry' && row) return void this.change('It was not tried again', () => api.retryShape(this.store.id, row.id));
    if (id === 'mesh') return this.showMesh?.();
    if (id === 'set') {
      const m = this.list.find((x) => x.id === this.selected);
      return m && this.sizeFrom(m);
    }
    if (id === 'size') {
      const m = !row && !this.refusal && this.list.find((x) => x.id === this.selected);
      return m ? this.sizeFrom(m) : this.pickForSize();
    }
    const tool = row ? toolOf(row.kind) : this.refusal?.tool;
    if (!tool) return;
    let held = this.refusal?.held ?? null;
    if (id === 'floor' && row?.shape && (row.kind === 'height' || row.kind === 'angle' || row.kind === 'area')) {
      held = { kind: row.kind, shape: without(row.shape, 'floor') };
    }
    this.send({ type: 'choose', tool });
    if (id === 'floor' && held) {
      this.replacing = row;
      this.send({ type: 'floor', held });
    }
  }

  /** Two spots are asked for, and then their real length. */
  pickForSize() {
    this.send({ type: 'open' });
    this.send({ type: 'choose', tool: 'long' });
    this.send({ type: 'path', on: false });
    this.sizing = true;
  }

  stop(row: ShapeRow) {
    return this.change('It was not stopped', () => api.cancelShape(this.store.id, row.id));
  }

  private blank(m: Measurement): SizeForm {
    return { reconstruction: m.reconstruction, a: m.a, b: m.b, pixel: m.pixel, detail: m.detail, distance: '', unit: 'm', sigma: '', note: '' };
  }

  /** "Set the size from this": the form for a measurement's two points. */
  sizeFrom(m: Measurement) {
    this.selected = m.id;
    this.form = this.blank(m);
  }

  /** The distance given on an earlier model, asked for on two points of this one. */
  giveAgain() {
    const e = this.store.scale?.earlier;
    if (!e) return;
    const [distance, unit] = (e.typed ?? `${e.distance_m} m`).split(' ');
    this.send({ type: 'open' });
    this.send({ type: 'choose', tool: 'long' });
    this.send({ type: 'path', on: false });
    this.again = { distance, unit: unit as Unit, note: e.note ?? '' };
  }

  async saveSize() {
    const f = this.form;
    if (!f) return;
    const sigma = sigmaOfTyped(f.sigma);
    const saved = await this.change('The size was not set', () =>
      api.setReference(this.store.id, {
        reconstruction: f.reconstruction,
        a: f.a,
        b: f.b,
        pixel: f.pixel,
        detail: f.detail,
        distance: f.distance.trim(),
        unit: f.unit,
        ...(sigma ? { sigma } : {}),
        ...(f.note.trim() ? { note: f.note.trim() } : {})
      })
    );
    if (saved) this.form = null;
  }

  rename(id: string, shape: boolean, name: string) {
    const old = (shape ? this.shapes : this.list).find((x) => x.id === id);
    if (!name.trim() || !old || name === old.name) return;
    return this.change('The name was not saved', () => (shape ? api.editShape(this.store.id, id, { name }) : api.editMeasurement(this.store.id, id, { name })));
  }

  show(id: string, shape: boolean, visible: boolean) {
    return this.change('It was not changed', () => (shape ? api.editShape(this.store.id, id, { visible }) : api.editMeasurement(this.store.id, id, { visible })));
  }

  /** Gone from sight at once, and from the project when Undo is no longer offered. */
  remove(id: string, shape: boolean, name: string) {
    void this.commit();
    if (this.selected === id) this.selected = null;
    this.doomed = { id, shape, name };
    this.undo = setTimeout(() => void this.commit(), UNDO_MS);
  }

  keep() {
    clearTimeout(this.undo);
    this.doomed = null;
  }

  async commit() {
    const gone = this.doomed;
    if (!gone) return;
    clearTimeout(this.undo);
    await this.change('It was not deleted', () => (gone.shape ? api.deleteShape(this.store.id, gone.id) : api.deleteMeasurement(this.store.id, gone.id)));
    if (this.doomed === gone) this.doomed = null;
  }

  dispose() {
    this.disposed = true;
    clearTimeout(this.poll);
    void this.commit();
  }

  removeReference(r: Reference) {
    return this.change('The distance was not removed', () => api.deleteReference(this.store.id, r.id));
  }

  trust(choice: 'model' | 'reference') {
    const rec = this.store.scale?.reconstruction;
    if (!rec) return;
    return this.change('The choice was not saved', () => api.setScaleTrust(this.store.id, rec, choice));
  }

  /** The reconstruction of the model the view shows: the full pass's file, else the preview's. */
  static shownIn(meshPath: string | null, surfaceFile: string | null, preview: string | null): string | null {
    if (meshPath) return reconstructionOf(meshPath);
    return surfaceFile ? (preview ?? reconstructionOf(surfaceFile)) : null;
  }
}

function without(shape: Shape, role: string): Shape {
  return Object.fromEntries(Object.entries(shape).filter(([k]) => k !== role));
}

type Given = { distance: string; unit: Unit; note: string };
