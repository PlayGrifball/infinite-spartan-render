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

/** A material's PLAYGRIFBALL_infinite_coating: its JSON as it is, and the textures it names, by their place in it. */
export class InfiniteCoating extends ExtensionProperty {
  static EXTENSION_NAME = INFINITE_COATING;

  init() {
    this.extensionName = INFINITE_COATING;
    this.propertyType = 'InfiniteCoating';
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

export class InfiniteCoatingExtension extends Extension {
  static EXTENSION_NAME = INFINITE_COATING;
  extensionName = INFINITE_COATING;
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
      const def = materialDef.extensions?.[INFINITE_COATING];
      if (!def) return;
      const coating = new InfiniteCoating(this.document.getGraph()).setDef(structuredClone(def));
      for (const place of texturePlaces(def)) {
        const textureIndex = at(def, place);
        const key = place.join('.');
        coating.setTexture(key, context.textures[json.textures[textureIndex].source]);
        context.setTextureInfo(coating.getTextureInfo(key), { index: textureIndex });
      }
      context.materials[index].setExtension(INFINITE_COATING, coating);
    });
    return this;
  }

  prewrite(context) {
    const json = context.jsonDoc.json;
    for (const material of this.document.getRoot().listMaterials()) {
      const coating = material.getExtension(INFINITE_COATING);
      if (!coating) continue;
      const def = structuredClone(coating.getDef());
      for (const key of coating.listPlaces()) {
        const place = key.split('.').map((part) => (/^\d+$/.test(part) ? Number(part) : part));
        put(def, place, context.createTextureInfoDef(coating.getTexture(key), coating.getTextureInfo(key)).index);
      }
      const materialDef = json.materials[context.materialIndexMap.get(material)];
      materialDef.extensions = { ...materialDef.extensions, [INFINITE_COATING]: def };
    }
    return this;
  }
}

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

/** The coatings left out of `document` (a phone draws the bake), and the pictures only they held with them. */
export async function withoutCoatings(document) {
  let removed = 0;
  for (const material of document.getRoot().listMaterials()) {
    if (!material.getExtension(INFINITE_COATING)) continue;
    material.setExtension(INFINITE_COATING, null);
    removed++;
  }
  document.getRoot().listExtensionsUsed().find((e) => e.extensionName === INFINITE_COATING)?.dispose();
  // The light model's mesh is split by coating, one copy of its material each: alike again, they are one material and
  // the mesh's primitives one draw
  await document.transform(dedup({ propertyTypes: [PropertyType.MATERIAL] }));
  mergePrimitives(document);
  await document.transform(prune({ propertyTypes: [PropertyType.TEXTURE, PropertyType.MATERIAL, PropertyType.ACCESSOR] }));
  return removed;
}

export const EXTENSIONS = [EnergySwordExtension, InfiniteCoatingExtension];
