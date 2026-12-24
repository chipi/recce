// One project's measurements as the Live view holds them: the tool, the list, what is selected,
// and the form that gives the model its size from a distance. The pure parts are in measure.ts.
import { api } from './api.ts';
import { IDLE, reconstructionOf, tool, type Measurement, type Pick, type Reference, type ToolEvent, type Unit } from './measure.ts';
import type { ProjectStore } from './project.svelte.ts';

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

export class Measurer {
  tool = $state.raw(IDLE);
  list = $state.raw<Measurement[]>([]);
  references = $state.raw<Reference[]>([]);
  selected = $state<string | null>(null);
  form = $state<SizeForm | null>(null);
  error = $state('');
  busy = $state(false);
  /** The model in the view, by the reconstruction its file belongs to; set by the view. */
  shown = $state<string | null>(null);
  /** Whether there is a surface to pick on; set by the view. */
  available = $state(false);
  // A distance to be given again on a new model: what was typed, waiting for its two points.
  private again: Given | null = null;

  constructor(readonly store: ProjectStore) {}

  /** The visible measurements of the model in the view: the others' frames are not its frame. */
  readonly drawn = $derived(this.list.filter((m) => m.visible && m.reconstruction === this.shown));

  async load() {
    try {
      const [found, refs] = await Promise.all([api.measurements(this.store.id), api.references(this.store.id)]);
      this.list = found.measurements;
      this.references = refs.references;
    } catch (e) {
      this.error = `The measurements did not load: ${(e as Error).message}`;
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

  send(event: ToolEvent) {
    const next = tool(this.tool, event);
    this.tool = next.state;
    if (!next.state.on) this.again = null;
    if (next.done) void this.finish(...next.done);
  }

  private async finish(a: Pick, b: Pick) {
    const reconstruction = this.shown;
    if (!reconstruction) return;
    const again = this.again;
    this.again = null;
    await this.change('The measurement was not saved', async () => {
      const made = await api.addMeasurement(this.store.id, reconstruction, a, b);
      this.selected = made.id;
      if (again) this.form = { ...this.blank(made), ...again };
    });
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
    this.again = { distance, unit: unit as Unit, note: e.note ?? '' };
    this.tool = { on: true, first: null };
  }

  async saveSize() {
    const f = this.form;
    if (!f) return;
    const sigma = Number(f.sigma.replace(',', '.'));
    const saved = await this.change('The size was not set', () =>
      api.setReference(this.store.id, {
        reconstruction: f.reconstruction,
        a: f.a,
        b: f.b,
        pixel: f.pixel,
        detail: f.detail,
        distance: f.distance.trim(),
        unit: f.unit,
        ...(f.sigma.trim() && sigma > 0 ? { sigma } : {}),
        ...(f.note.trim() ? { note: f.note.trim() } : {})
      })
    );
    if (saved) this.form = null;
  }

  rename(m: Measurement, name: string) {
    if (!name.trim() || name === m.name) return;
    return this.change('The name was not saved', () => api.editMeasurement(this.store.id, m.id, { name }));
  }

  show(m: Measurement, visible: boolean) {
    return this.change('The measurement was not changed', () => api.editMeasurement(this.store.id, m.id, { visible }));
  }

  remove(m: Measurement) {
    if (this.selected === m.id) this.selected = null;
    return this.change('The measurement was not deleted', () => api.deleteMeasurement(this.store.id, m.id));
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

type Given = { distance: string; unit: Unit; note: string };
