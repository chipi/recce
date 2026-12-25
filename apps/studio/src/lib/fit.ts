// How the top bar gives way when a project's page does not fit it (RC-IA Controls: no label is ever
// cut off). A project's name is as long as the person made it, so no window width says what fits:
// the bar is measured, and takes the first of these shapes that holds everything whole.

export interface Shape {
  /** 1: one row. 2: the project's pages and state below. 3: the name has a row of its own too. */
  rows: 1 | 2 | 3;
  tabs: 'words' | 'icons';
  search: 'words' | 'icon';
  projects: 'words' | 'icon';
}

export const SHAPES: readonly Shape[] = [
  { rows: 1, tabs: 'words', search: 'words', projects: 'words' },
  { rows: 1, tabs: 'words', search: 'icon', projects: 'words' },
  { rows: 1, tabs: 'icons', search: 'icon', projects: 'words' },
  { rows: 1, tabs: 'icons', search: 'icon', projects: 'icon' },
  { rows: 2, tabs: 'words', search: 'words', projects: 'words' },
  { rows: 2, tabs: 'words', search: 'icon', projects: 'icon' },
  { rows: 2, tabs: 'icons', search: 'icon', projects: 'icon' },
  { rows: 3, tabs: 'words', search: 'icon', projects: 'icon' },
  { rows: 3, tabs: 'icons', search: 'icon', projects: 'icon' }
];

/** Whether items of these widths, `gap` apart, fit in `room`. */
export function holds(widths: number[], gap: number, room: number): boolean {
  const shown = widths.filter((w) => w > 0);
  return shown.reduce((sum, w) => sum + w, 0) + gap * Math.max(0, shown.length - 1) <= room;
}

function apply(bar: HTMLElement, shape: Shape) {
  bar.dataset.rows = String(shape.rows);
  bar.dataset.tabs = shape.tabs;
  bar.dataset.search = shape.search;
  bar.dataset.projects = shape.projects;
}

// The bar's parts name their row with `data-part`: the name, the pages, the state chips.
function fits(bar: HTMLElement, shape: Shape): boolean {
  const style = getComputedStyle(bar);
  const gap = parseFloat(style.columnGap) || 0;
  const room = bar.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
  const parts = [...bar.children] as HTMLElement[];
  const below = parts.filter((e) => e.dataset.part === 'pages' || e.dataset.part === 'state');
  const first = parts.filter((e) => e.dataset.part !== 'break' && (shape.rows === 1 || !below.includes(e)) && (shape.rows < 3 || e.dataset.part !== 'name'));
  const width = (e: HTMLElement) => e.offsetWidth;
  if (!holds(first.map(width), gap, room)) return false;
  return shape.rows === 1 || holds(below.map(width), gap, room);
}

/** Gives `bar` its shape; the chips marked `data-extra` leave whole, from the end, before any
    other part changes. A bar without a project's name (`data-part="name"`) is left alone. */
export function fitBar(bar: HTMLElement) {
  const extras = [...bar.querySelectorAll<HTMLElement>('[data-extra]')];
  for (const chip of extras) chip.hidden = false;
  if (!bar.querySelector('[data-part="name"]')) return apply(bar, SHAPES[0]);
  for (const shape of SHAPES) {
    apply(bar, shape);
    for (const chip of extras) chip.hidden = false;
    for (let left = extras.length; left >= 0; left--) {
      if (fits(bar, shape)) return;
      if (left) extras[left - 1].hidden = true;
    }
  }
}

/** Keeps the bar fitted as the window, the name, the chips and the fonts change. */
export function fitted(bar: HTMLElement) {
  let frame = 0;
  const soon = () => {
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(() => fitBar(bar));
  };
  let width = 0;
  const size = new ResizeObserver(() => {
    if (bar.clientWidth === width) return;
    width = bar.clientWidth;
    fitBar(bar);
  });
  size.observe(bar);
  // Attributes are not watched: fitting changes only those.
  const content = new MutationObserver(soon);
  content.observe(bar, { childList: true, subtree: true, characterData: true });
  void document.fonts?.ready.then(soon);
  soon();
  return () => {
    cancelAnimationFrame(frame);
    size.disconnect();
    content.disconnect();
  };
}
