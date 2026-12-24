// A pane of glass's PLAYGRIFBALL_glass (blender/hardlight.py) as a gltf-transform property: the picture its opacity
// varies by. In a file of its own, read by the court's step alone (court.mjs): extensions.mjs is a Spartan's too.
import { Extension, ExtensionProperty, PropertyType, TextureInfo } from '@gltf-transform/core';

export const GLASS = 'PLAYGRIFBALL_glass';

export class Glass extends ExtensionProperty {
  static EXTENSION_NAME = GLASS;

  init() {
    this.extensionName = GLASS;
    this.propertyType = 'Glass';
    this.parentTypes = [PropertyType.MATERIAL];
  }

  getDefaults() {
    return Object.assign(super.getDefaults(), { opacity: null, opacityInfo: new TextureInfo(this.graph, 'opacityInfo') });
  }

  getOpacity() {
    return this.getRef('opacity');
  }

  getOpacityInfo() {
    return this.getRef('opacityInfo');
  }

  setOpacity(texture) {
    return this.setRef('opacity', texture);
  }
}

export class GlassExtension extends Extension {
  static EXTENSION_NAME = GLASS;
  extensionName = GLASS;
  prereadTypes = [PropertyType.MESH];
  prewriteTypes = [PropertyType.MESH];

  read() {
    return this;
  }

  write() {
    return this;
  }

  preread(context) {
    const { json } = context.jsonDoc;
    (json.materials ?? []).forEach((material, i) => {
      const def = material.extensions?.[GLASS];
      if (!def) return;
      const glass = new Glass(this.document.getGraph()), index = def.textures.opacity;
      glass.setOpacity(context.textures[json.textures[index].source]);
      context.setTextureInfo(glass.getOpacityInfo(), { index, texCoord: def.texCoord });
      context.materials[i].setExtension(GLASS, glass);
    });
    return this;
  }

  prewrite(context) {
    const { json } = context.jsonDoc;
    for (const material of this.document.getRoot().listMaterials()) {
      const glass = material.getExtension(GLASS);
      if (!glass) continue;
      const { index } = context.createTextureInfoDef(glass.getOpacity(), glass.getOpacityInfo()), def = json.materials[context.materialIndexMap.get(material)];
      def.extensions = { ...def.extensions, [GLASS]: { texCoord: glass.getOpacityInfo().getTexCoord(), textures: { opacity: index } } };
    }
    return this;
  }
}
