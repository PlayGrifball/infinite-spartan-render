// The light Spartan's step after the export (run by spartan.py with Node, in the same image; no network):
//   node spartan.mjs in.glb out.glb [--phone phone.glb]
// 1. Its meshes are compressed (EXT_meshopt_compression, by filters: no quantizing, which would move an animated
//    node's mesh onto a new nameless child, and a viewer finds a weapon by its node).
// 2. With --phone, a copy whose pictures are PHONE_SIDE at most (phone.mjs) is written there too.
// The PLAYGRIFBALL_energy_sword material extension (rig.py) is kept, with its textures and their samplers.
// Prints "ISR_LITE_OPTIMIZED ..." with what it did; exits non-zero (and writes nothing) when it could not.
import { writeFile } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';
import { Extension, ExtensionProperty, Logger, PropertyType, RefMap, TextureInfo } from '@gltf-transform/core';
import { EXTMeshoptCompression } from '@gltf-transform/extensions';
import { reorder } from '@gltf-transform/functions';
import { MeshoptDecoder, MeshoptEncoder } from 'meshoptimizer';
import { io as courtIo } from './optimize.mjs';
import { shrinkPictures } from './phone.mjs';

export const ENERGY_SWORD = 'PLAYGRIFBALL_energy_sword';
/** The largest side of a phone copy's pictures: what a phone shows a Spartan's at (the Grif theater's phone cap). */
export const PHONE_SIDE = 128;

/** A blade material's PLAYGRIFBALL_energy_sword: its values as they are, and its textures by slot. */
export class EnergySword extends ExtensionProperty {
  static EXTENSION_NAME = ENERGY_SWORD;

  init() {
    this.extensionName = ENERGY_SWORD;
    this.propertyType = 'EnergySword';
    this.parentTypes = [PropertyType.MATERIAL];
  }

  getDefaults() {
    return Object.assign(super.getDefaults(), { values: {}, textures: new RefMap(), textureInfos: new RefMap() });
  }

  getValues() {
    return this.get('values');
  }

  setValues(values) {
    return this.set('values', values);
  }

  listSlots() {
    return this.listRefMapKeys('textures');
  }

  getTexture(slot) {
    return this.getRefMap('textures', slot);
  }

  getTextureInfo(slot) {
    return this.getRefMap('textureInfos', slot);
  }

  setTexture(slot, texture) {
    this.setRefMap('textures', slot, texture);
    return this.setRefMap('textureInfos', slot, new TextureInfo(this.graph, slot));
  }
}

export class EnergySwordExtension extends Extension {
  static EXTENSION_NAME = ENERGY_SWORD;
  extensionName = ENERGY_SWORD;
  prereadTypes = [PropertyType.MESH];
  prewriteTypes = [PropertyType.MESH];

  read() {
    return this;
  }

  write() {
    return this;
  }

  preread(context) {
    const json = context.jsonDoc.json;
    (json.materials ?? []).forEach((materialDef, index) => {
      const def = materialDef.extensions?.[ENERGY_SWORD];
      if (!def) return;
      const sword = new EnergySword(this.document.getGraph()).setValues(def.values ?? {});
      for (const [slot, textureIndex] of Object.entries(def.textures ?? {})) {
        sword.setTexture(slot, context.textures[json.textures[textureIndex].source]);
        context.setTextureInfo(sword.getTextureInfo(slot), { index: textureIndex });
      }
      context.materials[index].setExtension(ENERGY_SWORD, sword);
    });
    return this;
  }

  prewrite(context) {
    const json = context.jsonDoc.json;
    for (const material of this.document.getRoot().listMaterials()) {
      const sword = material.getExtension(ENERGY_SWORD);
      if (!sword) continue;
      const textures = {};
      for (const slot of sword.listSlots()) textures[slot] = context.createTextureInfoDef(sword.getTexture(slot), sword.getTextureInfo(slot)).index;
      const def = json.materials[context.materialIndexMap.get(material)];
      def.extensions = { ...def.extensions, [ENERGY_SWORD]: { textures, values: sword.getValues() } };
    }
    return this;
  }
}

export function io() {
  return courtIo().registerExtensions([EnergySwordExtension]);
}

/** Compresses the meshes of `document` by meshopt's filters, leaving its nodes as they are. */
export async function compress(document) {
  await MeshoptEncoder.ready;
  await MeshoptDecoder.ready;
  await document.transform(reorder({ encoder: MeshoptEncoder, target: 'size' }));
  document.createExtension(EXTMeshoptCompression).setRequired(true).setEncoderOptions({ method: EXTMeshoptCompression.EncoderMethod.FILTER });
}

async function main(argv) {
  const [source, target] = argv;
  const at = argv.indexOf('--phone');
  const phone = at < 0 ? null : argv[at + 1];
  if (!source || !target || (at >= 0 && !phone)) throw new Error('usage: spartan.mjs in.glb out.glb [--phone phone.glb]');
  const client = io();
  const document = await client.read(source);
  document.setLogger(new Logger(Logger.Verbosity.ERROR));
  await compress(document);
  // Both made before either is written: a failure leaves neither
  const light = await client.writeBinary(document);
  let small = null, shrunk = 0;
  if (phone) {
    shrunk = shrinkPictures(document, PHONE_SIDE);
    small = await client.writeBinary(document);
  }
  await writeFile(target, light);
  if (small) await writeFile(phone, small);
  console.log(`ISR_LITE_OPTIMIZED bytes ${light.length}${small ? ` phone_bytes ${small.length} phone_pictures_shrunk ${shrunk}` : ''}`);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main(process.argv.slice(2)).catch((error) => {
    console.error(error?.stack ?? String(error));
    process.exit(1);
  });
}
