// build.mjs <Grif checkout> <out.cjs> : the recorder (record.ts) as one file that Node runs. The replay scene is Grif's own (PlayGrifball/GrifballWebApp, at the commit the Dockerfile
// pins), read from its checkout: a match's Blender file plays as the match does on the site.
import fs from 'node:fs';
import path from 'node:path';
import { build } from 'esbuild';

const [root, out] = process.argv.slice(2).map(p => path.resolve(p));
if (!out) throw new Error('usage: node build.mjs <Grif checkout> <out.cjs>');
const here = import.meta.dirname, app = `${root}/grifballwebapp.client/src/app`;
const stub = name => () => ({ path: `${here}/stubs/${name}.ts` });
// Of the players' pages the replay takes the Spartan viewer's helpers: all but its components, which are Angular's
const helpers = () => fs.readFileSync(`${app}/features/players/index.ts`, 'utf8').split('\n')
  .filter(line => /^export .* from '\.\/profile\/spartanViewer\//.test(line) && !/component'|store'/.test(line))
  .map(line => line.replace("'./", `'${app}/features/players/`)).join('\n');
await build({
  entryPoints: [`${here}/record.ts`], bundle: true, format: 'cjs', platform: 'node', target: 'node24', outfile: out, logLevel: 'warning',
  nodePaths: [`${here}/node_modules`], supported: { 'dynamic-import': false },
  plugins: [{
    name: 'grif',
    setup(b) {
      b.onResolve({ filter: /^@replay\// }, a => ({ path: `${app}/features/matches/matchReplay/${a.path.slice(8)}.ts` }));
      b.onResolve({ filter: /^@angular\/core$/ }, stub('angular'));
      b.onResolve({ filter: /^@core\/telemetry\/appLog$/ }, stub('appLog'));
      b.onResolve({ filter: /^@shared\// }, a => ({ path: `${app}/shared/${a.path.slice(8)}.ts` }));
      b.onResolve({ filter: /^\.\.\/\.\.\/players$/ }, () => ({ path: 'players', namespace: 'grif' }));
      b.onLoad({ filter: /^players$/, namespace: 'grif' }, () => ({ loader: 'ts', resolveDir: here, contents: helpers() }));
    },
  }],
});
