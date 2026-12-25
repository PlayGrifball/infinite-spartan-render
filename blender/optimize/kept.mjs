// What a picture was encoded to, kept between runs: maps and Spartans hold many of the same pictures, and encoding them is
// most of this step's time. In the folder the scripts keep what they make of the game's pictures in (kept.py), or nowhere.
import { createHash } from 'node:crypto';
import { mkdir, readFile, rename, utimes, writeFile } from 'node:fs/promises';
import { join } from 'node:path';

/** Raise it when an encoder or its settings change without their name here changing. */
const VERSION = 1;
const NONE = Buffer.alloc(0);

const folder = () => (process.env.ISR_BAKE_CACHE ? join(process.env.ISR_BAKE_CACHE, 'pictures') : null);

/** What `make` gives of `bytes`, or what it gave an earlier run for the same bytes and the same `how`. Null (it cannot be
 *  encoded so) is kept as well. */
export async function kept(bytes, how, make, where = folder()) {
  if (!where) return make();
  const file = join(where, createHash('sha256').update(`${VERSION} ${how} `).update(bytes).digest('hex').slice(0, 40));
  try {
    const made = await readFile(file), now = new Date();
    await utimes(file, now, now);
    return made.length ? made : null;
  } catch { /* not kept yet */ }
  const made = await make();
  const part = `${file}.${process.pid}.${Math.random().toString(36).slice(2)}.part`;
  try {
    await mkdir(where, { recursive: true });
    await writeFile(part, made ?? NONE);
    await rename(part, file);
  } catch (error) {
    console.log(`ISR_NOT_KEPT ${String(error?.message ?? error).split('\n')[0]}`);
  }
  return made;
}
