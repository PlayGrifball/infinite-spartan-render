// A compressed model's plain copy, for a tool without a meshopt decoder (Blender's glTF importer, which the CI's
// pictures are drawn with):
//   node plain.mjs in.glb out.glb
// Its meshes decoded (EXT_meshopt_compression dropped); everything else as it was, its extensions kept.
import { writeFile } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';
import { io } from './spartan.mjs';

export async function plain(document) {
  document.getRoot().listExtensionsUsed().find((e) => e.extensionName === 'EXT_meshopt_compression')?.dispose();
  return document;
}

async function main([source, target]) {
  if (!source || !target) throw new Error('usage: plain.mjs in.glb out.glb');
  const client = io();
  const document = await plain(await client.read(source));
  await writeFile(target, await client.writeBinary(document));
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main(process.argv.slice(2)).catch((error) => {
    console.error(error?.stack ?? String(error));
    process.exit(1);
  });
}
