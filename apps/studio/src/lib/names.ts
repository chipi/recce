// A file name too long for its cell keeps its start and its end, where a camera's numbers and
// the kind of file are; the whole name shows on hover and on focus.

export function middle(name: string, most: number): string {
  const chars = [...name];
  if (chars.length <= most) return name;
  const tail = Math.ceil((most - 1) * 0.6);
  return `${chars.slice(0, most - 1 - tail).join('')}…${chars.slice(-tail).join('')}`;
}
