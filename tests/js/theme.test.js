// Run with: node --test tests/js
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const T = require('../../mom/static/theme.js');

const fakeDoc = () => { const attrs = {}; return { documentElement: { setAttribute: (k, v) => { attrs[k] = v; }, getAttribute: k => attrs[k] ?? null }, attrs }; };
const fakeStore = (init = {}) => { const m = { ...init }; return { getItem: k => (k in m ? m[k] : null), setItem: (k, v) => { m[k] = String(v); }, m }; };

test('there are exactly five themes, one dark, ids unique', () => {
  assert.strictEqual(T.THEMES.length, 5);
  assert.strictEqual(new Set(T.THEMES.map(t => t.id)).size, 5);
  assert.strictEqual(T.THEMES.filter(t => t.dark).length, 1);
  assert.strictEqual(T.THEMES.filter(t => !t.dark).length, 4);
});

test('applyTheme sets data-theme synchronously on <html>', () => {
  const d = fakeDoc();
  for (const t of T.THEMES) { T.applyTheme(d, t.id); assert.strictEqual(d.attrs['data-theme'], t.id); }
});

test('applyTheme falls back to default for unknown ids', () => {
  const d = fakeDoc(); T.applyTheme(d, 'hacker<script>');
  assert.strictEqual(d.attrs['data-theme'], T.DEFAULT);
});

test('setTheme applies and persists', () => {
  const d = fakeDoc(), s = fakeStore();
  assert.strictEqual(T.setTheme(d, s, 'midnight'), true);
  assert.strictEqual(d.attrs['data-theme'], 'midnight');
  assert.strictEqual(s.m[T.KEY], 'midnight');
  assert.strictEqual(T.getTheme(s), 'midnight');
});

test('setTheme rejects unknown theme and persists nothing', () => {
  const d = fakeDoc(), s = fakeStore();
  assert.strictEqual(T.setTheme(d, s, 'nope'), false);
  assert.strictEqual(d.attrs['data-theme'], undefined);
  assert.strictEqual(s.m[T.KEY], undefined);
});

test('getTheme rejects an invalid stored value', () => {
  assert.strictEqual(T.getTheme(fakeStore({ [T.KEY]: 'bogus' })), T.DEFAULT);
  assert.strictEqual(T.getTheme(fakeStore({ [T.KEY]: '' })), T.DEFAULT);
  assert.strictEqual(T.getTheme(fakeStore()), T.DEFAULT);
  assert.strictEqual(T.getTheme(fakeStore({ [T.KEY]: 'rose' })), 'rose');
});

test('storage errors never throw (private mode / quota)', () => {
  const broken = { getItem() { throw new Error('denied'); }, setItem() { throw new Error('quota'); } };
  const d = fakeDoc();
  assert.strictEqual(T.getTheme(broken), T.DEFAULT);
  assert.strictEqual(T.setTheme(d, broken, 'lagoon'), true);
  assert.strictEqual(d.attrs['data-theme'], 'lagoon');
});

test('init applies the stored theme', () => {
  const d = Object.assign(fakeDoc(), { querySelectorAll: () => [] });
  T.init(d, fakeStore({ [T.KEY]: 'saffron' }));
  assert.strictEqual(d.attrs['data-theme'], 'saffron');
});

test('theme ids match themes.css, the inline <head> script and the generator', () => {
  const ids = T.THEMES.map(t => t.id);
  const css = fs.readFileSync(path.join(__dirname, '../../mom/static/themes.css'), 'utf8');
  for (const id of ids) assert.ok(css.includes(`[data-theme="${id}"]`), `themes.css lacks ${id}`);
  const base = fs.readFileSync(path.join(__dirname, '../../mom/templates/base.html'), 'utf8');
  const m = base.match(/\[('indigo'[^\]]*)\]\.indexOf/);
  assert.ok(m, 'inline script list not found');
  assert.deepStrictEqual(m[1].split(',').map(x => x.trim().replace(/'/g, '')), ids);
  const gen = fs.readFileSync(path.join(__dirname, '../../tools/gen_themes.py'), 'utf8');
  for (const id of ids) assert.ok(gen.includes(`"${id}"`), `gen_themes.py lacks ${id}`);
});

test('every theme defines all required tokens', () => {
  const css = fs.readFileSync(path.join(__dirname, '../../mom/static/themes.css'), 'utf8');
  const need = ['--brand-50', '--brand-950', '--accent-50', '--accent-950', '--bg', '--surface', '--tint-1', '--tint-2', '--tint-3', '--border', '--text', '--text-soft', '--text-muted', '--glow'];
  for (const id of T.THEMES.map(t => t.id)) {
    const block = css.split(`[data-theme="${id}"]{`)[1].split('}')[0];
    for (const v of need) assert.ok(new RegExp(v + ':[0-9]+ [0-9]+ [0-9]+;').test(block), `${id} lacks ${v}`);
  }
});
