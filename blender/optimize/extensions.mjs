// The PLAYGRIFBALL_ material extensions the render service writes (rig.py's energy sword, coating.py's coating), as
// gltf-transform properties: a Spartan's and a court's optimisation (spartan.mjs, optimize.mjs) keep them, with their
// textures and samplers, where gltf-transform would drop an extension it does not know. And what a phone copy does
// without: the coatings (a phone draws the bake) and the pictures only they held.
import { Extension, ExtensionProperty, PropertyType, RefMap, TextureInfo } from '@gltf-transform/core';
import { dedup, joinPrimitives, prune } from '@gltf-transform/functions';

export const ENERGY_SWORD = 'PLAYGRIFBALL_energy_sword';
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

export const INFINITE_COATING = 'PLAYGRIFBALL_infinite_coating';

/** The places in a coating's JSON that hold texture indices: its part's pictures by key, each zone's two swatches. */
export function texturePlaces(def) {
  const places = Object.keys(def.textures ?? {}).map((key) => ['textures', key]);
  (def.zones ?? []).forEach((zone, k) => {
    for (const key of ['gradient', 'normal']) if (zone && Number.isInteger(zone[key])) places.push(['zones', k, key]);
  });
  return places;
}

const at = (def, place) => place.reduce((o, key) => o?.[key], def);
const put = (def, place, value) => { place.slice(0, -1).reduce((o, key) => (o[key] ??= {}), def)[place.at(-1)] = value; };

/** A material extension of ours that is JSON naming textures (texturePlaces): the gltf-transform property that keeps its
 *  JSON as it is and its textures by their place in it, and the extension that reads and writes it. */
function jsonExtension(NAME, propertyType) {
  class Property extends ExtensionProperty {
  static EXTENSION_NAME = NAME;

  init() {
    this.extensionName = NAME;
    this.propertyType = propertyType;
    this.parentTypes = [PropertyType.MATERIAL];
  }

  getDefaults() {
    return Object.assign(super.getDefaults(), { def: {}, textures: new RefMap(), textureInfos: new RefMap() });
  }

  getDef() {
    return this.get('def');
  }

  setDef(def) {
    return this.set('def', def);
  }

  listPlaces() {
    return this.listRefMapKeys('textures');
  }

  getTexture(place) {
    return this.getRefMap('textures', place);
  }

  getTextureInfo(place) {
    return this.getRefMap('textureInfos', place);
  }

  setTexture(place, texture) {
    this.setRefMap('textures', place, texture);
    return this.setRefMap('textureInfos', place, new TextureInfo(this.graph, place));
  }
}

class Ext extends Extension {
  static EXTENSION_NAME = NAME;
  extensionName = NAME;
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
      const def = materialDef.extensions?.[NAME];
      if (!def) return;
      const coating = new Property(this.document.getGraph()).setDef(structuredClone(def));
      for (const place of texturePlaces(def)) {
        const textureIndex = at(def, place);
        const key = place.join('.');
        coating.setTexture(key, context.textures[json.textures[textureIndex].source]);
        context.setTextureInfo(coating.getTextureInfo(key), { index: textureIndex });
      }
      context.materials[index].setExtension(NAME, coating);
    });
    return this;
  }

  prewrite(context) {
    const json = context.jsonDoc.json;
    for (const material of this.document.getRoot().listMaterials()) {
      const coating = material.getExtension(NAME);
      if (!coating) continue;
      const def = structuredClone(coating.getDef());
      for (const key of coating.listPlaces()) {
        const place = key.split('.').map((part) => (/^\d+$/.test(part) ? Number(part) : part));
        put(def, place, context.createTextureInfoDef(coating.getTexture(key), coating.getTextureInfo(key)).index);
      }
      const materialDef = json.materials[context.materialIndexMap.get(material)];
      materialDef.extensions = { ...materialDef.extensions, [NAME]: def };
    }
    return this;
  }
}
  return [Property, Ext];
}

export const [InfiniteCoating, InfiniteCoatingExtension] = jsonExtension(INFINITE_COATING, 'InfiniteCoating');
export const HARD_LIGHT = 'PLAYGRIFBALL_hard_light';
/** A light bridge panel's PLAYGRIFBALL_hard_light (blender/hardlight.py): its fields and its pictures by slot. */
export const [HardLight, HardLightExtension] = jsonExtension(HARD_LIGHT, 'HardLight');
export const ROCK = 'PLAYGRIFBALL_rock';
/** A baked rock's PLAYGRIFBALL_rock (blender/rocks.py): its layers, and their pictures and its weights by name. */
export const [Rock, RockExtension] = jsonExtension(ROCK, 'Rock');

/** A primitive's look and layout: two with the same can be one. */
const signature = (p) => [p.getMode(), p.listTargets().length, p.getIndices() ? 1 : 0,
  ...p.listSemantics().sort().map((s) => `${s}:${p.getAttribute(s).getType()}:${p.getAttribute(s).getComponentType()}:${p.getAttribute(s).getNormalized()}`)].join('|');

/** Each mesh's primitives that wear one material and are laid out alike, joined into one: one draw. gltf-transform's
 *  join() leaves a skinned mesh alone (it joins across nodes, which a skin binds); within one mesh, its primitives
 *  share its skin, so they can be one. Returns how many primitives went. */
export function mergePrimitives(document) {
  let merged = 0;
  for (const mesh of document.getRoot().listMeshes()) {
    const groups = new Map();
    for (const p of mesh.listPrimitives()) {
      const key = [p.getMaterial(), signature(p)];
      const found = [...groups.keys()].find(([m, s]) => m === key[0] && s === key[1]);
      groups.set(found ?? key, [...(groups.get(found) ?? []), p]);
    }
    for (const group of groups.values()) {
      if (group.length < 2) continue;
      mesh.addPrimitive(joinPrimitives(group));
      for (const p of group) {
        mesh.removePrimitive(p);
        p.dispose();
      }
      merged += group.length - 1;
    }
  }
  return merged;
}

/** The coatings, hard lights and rock layers left out of `document` (a phone draws the bake and the flat look), and the pictures
 *  only they held with them. How many it left out. */
export async function withoutCoatings(document) {
  // A phone draws neither a coating nor a hard light: it shows the flat look the file has besides
  let removed = 0;
  for (const material of document.getRoot().listMaterials()) {
    for (const name of [INFINITE_COATING, HARD_LIGHT, ROCK]) {
      if (!material.getExtension(name)) continue;
      material.setExtension(name, null);
      removed++;
    }
  }
  for (const name of [INFINITE_COATING, HARD_LIGHT, ROCK]) document.getRoot().listExtensionsUsed().find((e) => e.extensionName === name)?.dispose();
  // The light model's mesh is split by coating, one copy of its material each: alike again, they are one material and
  // the mesh's primitives one draw
  await document.transform(dedup({ propertyTypes: [PropertyType.MATERIAL] }));
  mergePrimitives(document);
  // prune drops the texture coordinates that no picture of glTF's own is looked up by, a blade's among them, whose pictures
  // are all its extension's: without them a phone drew no blade. Under a name of their own meanwhile, it leaves them
  const blades = document.getRoot().listMeshes().flatMap((mesh) => mesh.listPrimitives()).filter((p) => p.getMaterial()?.getExtension(ENERGY_SWORD) && p.getAttribute('TEXCOORD_0'));
  const rename = (from, to) => { for (const p of blades) p.setAttribute(to, p.getAttribute(from)).setAttribute(from, null); };
  rename('TEXCOORD_0', '_BLADE_UV');
  await document.transform(prune({ propertyTypes: [PropertyType.TEXTURE, PropertyType.MATERIAL, PropertyType.ACCESSOR] }));
  rename('_BLADE_UV', 'TEXCOORD_0');
  return removed;
}

export const EXTENSIONS = [EnergySwordExtension, InfiniteCoatingExtension, HardLightExtension, RockExtension];

/** What a phone reads of a court's environment (scenes[0].extras.environment): the level's sky colours, sun and ambient
 * light, where they came from, which objects the scoreboard's segments are, and the level's sky settings and the map's own
 * (dws, mapLighting: 3 KB of numbers), for the direction of the sun alone, which a map may turn. The rest is the game's own look, which
 * only a desktop draws: its display transform, water, effects, lights and reflections, megabytes of pictures between
 * them. A list of what stays, so that what a later step adds for desktops is not sent to phones until one reads it. */
export const PHONE_ENVIRONMENT = ['sky', 'source', 'sun', 'ambient', 'scoreboard', 'dws', 'mapLighting'];

/** The court's environment with only what a phone reads; how many entries were left out. */
export function withoutDesktopEnvironment(document) {
  let removed = 0;
  for (const scene of document.getRoot().listScenes()) {
    const extras = scene.getExtras();
    const environment = extras?.environment;
    if (!environment || typeof environment !== 'object') continue;
    const entries = Object.entries(environment), kept = entries.filter(([key]) => PHONE_ENVIRONMENT.includes(key));
    removed += entries.length - kept.length;
    scene.setExtras({ ...extras, environment: Object.fromEntries(kept) });
  }
  return removed;
}
