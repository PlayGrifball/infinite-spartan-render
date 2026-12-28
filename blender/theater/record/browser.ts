// browser.ts : what the replay scene asks of a browser, with nothing behind it: a page with no size to speak of and graphics that draw nothing. The scene works out where everything is all the same.
import type * as THREE from 'three';

const page = globalThis as any;
const nothing = (): undefined => undefined;
/** Whatever is asked of it, or done with it, is itself again; it is no promise, and as a number it is 0. */
const quiet: any = new Proxy(nothing, {
  get: (_, name) => {
    if (name === Symbol.toPrimitive) return () => 0;
    return name === 'then' ? undefined : quiet;
  },
  apply: () => quiet,
  construct: () => quiet,
});

export const element = () => ({
  style: {},
  clientWidth: 640,
  clientHeight: 360,
  width: 640,
  height: 360,
  get ownerDocument() {
    return page.document;
  },
  getContext: () => null,
  getRootNode: () => page.document,
  getBoundingClientRect: () => ({ left: 0, top: 0, width: 640, height: 360 }),
  addEventListener: nothing,
  removeEventListener: nothing,
  setAttribute: nothing,
  setPointerCapture: nothing,
  releasePointerCapture: nothing,
  focus: nothing,
});

class Observer {
  observe = nothing;
  unobserve = nothing;
  disconnect = nothing;
  takeRecords = () => [];
}

const listening = { addEventListener: nothing, removeEventListener: nothing };
Object.assign(page, {
  window: page,
  self: page,
  ...listening,
  devicePixelRatio: 1,
  document: { createElement: element, createElementNS: element, ...listening, hidden: false, body: element(), documentElement: element() },
  matchMedia: () => ({ matches: false, ...listening }),
  IntersectionObserver: Observer,
  ResizeObserver: Observer,
  requestAnimationFrame: () => 0,
  cancelAnimationFrame: nothing,
  createImageBitmap: () => Promise.resolve({ width: 1, height: 1, close: nothing }),
});
page.ProgressEvent ??= class extends Event {};

/** Graphics that draw nothing, and tell `see` of the scene they were given to draw. */
export const graphics = (see: (scene: THREE.Scene) => void) => (_three: unknown, canvas: unknown) => {
  const renderer = {
    domElement: canvas,
    capabilities: { maxTextureSize: 4096, getMaxAnisotropy: () => 1 },
    info: { render: {}, memory: {}, programs: [] },
    render: see,
    setSize: nothing,
    dispose: nothing,
  };
  const all = new Proxy(renderer, {
    get: (known: any, name) => {
      if (name in known) return known[name];
      return name === 'then' ? undefined : quiet;
    },
  });
  return Promise.resolve({ renderer: all, environment: null, anisotropy: 1, gpu: { name: null, maxTextureSize: 4096 }, dispose: nothing } as any);
};
