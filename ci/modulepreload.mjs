// index.html must preload every module that app.js imports, directly or
// indirectly. Without that the browser asks for them one step after the other.
import { readFileSync } from 'node:fs';
import { parse } from 'espree';

const page = new URL('../fitness_tracker/static/index.html', import.meta.url);
const entry = new URL('app.js', page);
const imported = new Set();
const todo = [entry];
while (todo.length) {
  const file = todo.pop();
  const program = parse(readFileSync(file, 'utf8'), { ecmaVersion: 'latest', sourceType: 'module' });
  // "import ... from" and "export ... from"
  for (const { source } of program.body.filter((node) => node.source)) {
    const module = new URL(source.value, file);
    if (!imported.has(module.href)) todo.push(module);
    imported.add(module.href);
  }
}

const links = readFileSync(page, 'utf8').matchAll(/<link rel="modulepreload" href="\/static\/([^"]+)">/g);
const preloaded = new Set(Array.from(links, ([, path]) => new URL(path, page).href));
const name = (href) => href.slice(new URL('.', page).href.length);
const problems = [
  ...[...imported].filter((href) => !preloaded.has(href)).map((href) => `missing: ${name(href)}`),
  ...[...preloaded].filter((href) => !imported.has(href)).map((href) => `not imported: ${name(href)}`),
];
if (problems.length) {
  console.error(`modulepreload links in index.html, ${problems.join(', ')}`);
  process.exit(1);
}
