import assert from 'node:assert/strict';
import { mkdtemp, readdir, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { kept } from './kept.mjs';

test('a picture is encoded once for each way, and one that cannot be is not tried again', async () => {
  const where = join(await mkdtemp(join(tmpdir(), 'kept-')), 'pictures'), picture = Buffer.from('png');
  let made = 0;
  const make = (what) => async () => { made++; return what && Buffer.from(what); };
  assert.equal(String(await kept(picture, 'webp 4', make('small'), where)), 'small');
  assert.equal(String(await kept(picture, 'webp 4', make('again'), where)), 'small');
  assert.equal(String(await kept(picture, 'jpeg 92', make('other'), where)), 'other');
  assert.equal(await kept(Buffer.from('deep'), 'webp 4', make(null), where), null);
  assert.equal(await kept(Buffer.from('deep'), 'webp 4', make('now'), where), null);
  assert.equal(made, 3);
  assert.ok((await readdir(where)).every((name) => !name.endsWith('.part')));
});

test('without a folder, or with one that cannot be written, it is only made', async () => {
  const file = join(await mkdtemp(join(tmpdir(), 'kept-')), 'file');
  await writeFile(file, 'no folder');
  for (const where of [null, join(file, 'pictures')]) assert.equal(String(await kept(Buffer.from('a'), 'webp', async () => Buffer.from('b'), where)), 'b');
});
