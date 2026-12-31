// Lint rule for the JavaScript inside Alpine attributes: its syntax, and that
// every name it uses exists. It does not check properties such as form.nope.
// To learn the names it runs the modules of the page in Node, with the rights of
// whoever runs the linter: read changes of others before you run it.

const { join } = require('node:path');
const { analyze } = require('eslint-scope');
const espree = require('espree');
const { definePlugin, Rule } = require('html-validate');

const MAGICS = ['$data', '$dispatch', '$el', '$id', '$nextTick', '$refs', '$root', '$store', '$watch'];
// Add a browser global here when the page needs one.
const GLOBALS = ['Math', 'Number', 'String', 'Date', 'JSON', 'document', 'window', 'undefined'];

// The listeners of app.js: it runs only once, however often the rule does.
const listeners = [];

// The names that the components of the page offer to it.
function componentNames() {
  const components = {};
  // What the modules need while they load and register their components.
  const before = { document: globalThis.document, Alpine: globalThis.Alpine };
  globalThis.document = {
    addEventListener: (event, listener) => {
      listeners.push(listener);
    },
  };
  globalThis.Alpine = {
    data: (name, factory) => {
      components[name] = factory;
    },
  };
  const file = join(__dirname, '..', 'fitness_tracker', 'static', 'app.js');
  try {
    // Loads each ES module once per run of the linter.
    require(file);
    for (const listener of listeners) listener();
  } finally {
    Object.assign(globalThis, before);
  }
  return Object.entries(components).flatMap(([name, factory]) => [
    name,
    ...Object.getOwnPropertyNames(factory()),
  ]);
}

const decode = (text) =>
  text.replace(/&(amp|lt|gt|quot|#39);/g, (_, entity) =>
    ({ amp: '&', lt: '<', gt: '>', quot: '"', '#39': "'" })[entity]);

// The names that the code uses and does not declare itself. Throws on a syntax error.
function freeNames(code, parameters) {
  // Alpine runs statements as they are and takes everything else as a value.
  const statement = /^\s*(if\s*\(|let\s|const\s)/.test(code);
  const body = statement ? code : `__result = ${code}`;
  const source = `async function __expression(${parameters}) { ${body}\n}`;
  const options = { ecmaVersion: 'latest', range: true };
  const scopes = analyze(espree.parse(source, options), { ecmaVersion: 2022 });
  return scopes.globalScope.through
    .map((reference) => reference.identifier.name)
    .filter((name) => name !== '__result');
}

const isAlpine = (name) =>
  /^[@:]/.test(name) || /^x-(?!ref$|cloak$|transition|ignore|teleport)/.test(name);

// The variables of all surrounding x-for loops.
function loopVariables(element) {
  const names = [];
  for (let node = element; node?.getAttribute; node = node.parent) {
    const loop = node.getAttribute('x-for')?.value;
    if (typeof loop === 'string') {
      const [variables] = loop.split(/\s(?:in|of)\s/);
      names.push(...variables.replace(/[()]/g, '').split(',').map((name) => name.trim()));
    }
  }
  return names;
}

class AlpineExpressions extends Rule {
  setup() {
    this.on('dom:ready', ({ document }) => {
      const known = new Set([...componentNames(), ...MAGICS, ...GLOBALS]);
      for (const element of document.querySelectorAll('*')) {
        for (const attribute of element.attributes) {
          if (isAlpine(attribute.key) && typeof attribute.value === 'string') {
            this.check(element, attribute, known);
          }
        }
      }
    });
  }

  check(element, attribute, known) {
    const { key } = attribute;
    let code = decode(attribute.value);
    if (code.trim() === '') return;
    let loop = loopVariables(element);
    if (key === 'x-for') {
      const match = code.match(/\s(?:in|of)\s([\s\S]*)$/);
      if (!match) return this.fail(element, attribute, 'is not "item in items"');
      code = match[1];
      loop = loopVariables(element.parent);
    }
    const event = /^(@|x-on:)/.test(key) ? ['$event'] : [];
    let names;
    try {
      names = freeNames(code, [...loop, ...event].join(', '));
    } catch (error) {
      return this.fail(element, attribute, `has a syntax error: ${error.message}`);
    }
    for (const name of new Set(names.filter((name) => !known.has(name)))) {
      this.fail(element, attribute, `uses the unknown name "${name}"`);
    }
  }

  fail(element, attribute, problem) {
    this.report({
      node: element,
      location: attribute.keyLocation,
      message: `${attribute.key} ${problem}`,
    });
  }
}

module.exports = definePlugin({
  name: 'alpine',
  rules: { 'alpine/expressions': AlpineExpressions },
});
