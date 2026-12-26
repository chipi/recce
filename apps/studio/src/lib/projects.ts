/** Why deleting is off for a protected project. */
export const PROTECTED_HINT = 'Protected: switch protection off first';

/** What a project that cannot be opened says on its card: the reason, as a sentence. */
export function damagedText(reason: string): string {
  return `This project cannot be opened: ${reason}. Nothing in its folder is changed.`;
}
