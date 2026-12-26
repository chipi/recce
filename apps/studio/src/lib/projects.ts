/** What a project that cannot be opened says on its card: the reason, as a sentence. */
export function damagedText(reason: string): string {
  return `This project cannot be opened: ${reason}. Nothing in its folder is changed.`;
}
