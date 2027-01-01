// The first level of measuring speaks no surveyor's words (ADR-0052's rule, carried to the tools).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';

const FORBIDDEN = /\b(residuals?|sigma|datum|normal|rms|plane)\b/i;
const read = (path: string) => readFileSync(new URL(`../src/lib/${path}`, import.meta.url), 'utf8');
/** What a person can read in a file: its strings and its markup, not its comments or names. */
function words(source: string): string[] {
  const plain = source.replace(/<style[\s\S]*?<\/style>|<!--[\s\S]*?-->/g, ' ').replace(/\/\/.*$|\/\*[\s\S]*?\*\//gm, ' ');
  // Quoted in turn, so that no code between two strings is taken for one.
  const quoted = plain.match(/'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*"|`(?:\\.|[^`\\])*`/g) ?? [];
  const strings = quoted.map((s) => s.replace(/\$\{[^{}]*\}|\{[^{}]*\}/g, ' ')).filter((s) => s.includes(' '));
  const markup = source.startsWith('<') ? plain.replace(/<script[\s\S]*?<\/script>/g, ' ').replace(/\{[^{}]*\}/g, ' ') : '';
  return [...strings, ...(markup.match(/>[^<>]+</g) ?? [])];
}
const FILES = ['bench.ts', 'shapeCard.ts', 'shapeDrawing.ts', 'live/Bench.svelte', 'live/ShapeCard.svelte', 'live/Numbers.svelte', 'live/CutPicture.svelte', 'live/ShapeLayer.svelte'];

test('the reader of words finds strings and markup, and not names or comments', () => {
  assert.deepEqual(words("const a = base.normal; // the plane\nconst b = `to ${base.normal}`;\nconst c = 'a plane';"), ['`to  `', "'a plane'"]);
  assert.ok(words('<p>The datum</p>').some((w) => FORBIDDEN.test(w)));
});

test('no surveying word is read on the tools, their sentences, their cards or the list', () => {
  for (const file of FILES) {
    assert.ok(existsSync(new URL(`../src/lib/${file}`, import.meta.url)), file);
    for (const said of words(read(file))) assert.ok(!FORBIDDEN.test(said), `${file}: ${said}`);
  }
});
