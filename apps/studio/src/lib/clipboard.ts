// Copying a line. A page served over plain HTTP to another computer has no clipboard, and a
// browser may refuse it: the line is then selected, for the person to copy by hand.

export type Copied = 'copied' | 'select';

export const COPY_WORDS: Record<Copied, string> = { copied: 'Copied', select: 'Selected: press Cmd+C or Ctrl+C' };

export async function copyText(
  text: string,
  select: () => void,
  clipboard: { writeText(text: string): Promise<void> } | undefined = globalThis.navigator?.clipboard
): Promise<Copied> {
  try {
    if (clipboard) {
      await clipboard.writeText(text);
      return 'copied';
    }
  } catch {
    /* refused: the line is selected instead */
  }
  select();
  return 'select';
}

/** Selects an element's text on the page. */
export function selectText(element: Element | null | undefined) {
  const selection = globalThis.getSelection?.();
  if (!element || !selection) return;
  const range = document.createRange();
  range.selectNodeContents(element);
  selection.removeAllRanges();
  selection.addRange(range);
}
