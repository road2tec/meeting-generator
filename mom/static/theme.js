/* Theme engine: 5 themes, persisted in localStorage, applied via <html data-theme="...">.
 * Pure logic is exported (UMD) so it can be unit-tested with `node --test` without a DOM.
 * The id list must match: tools/gen_themes.py, themes.css and the inline <head> script in base.html.
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.MomTheme = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  var KEY = 'mom-theme', DEFAULT = 'indigo';
  var THEMES = [
    {id: 'indigo',   label: 'Indigo Ink',    dark: false, swatch: ['#6366f1', '#06b6d4', '#f4f5fa']},
    {id: 'lagoon',   label: 'Teal Lagoon',   dark: false, swatch: ['#14b8a6', '#f59e0b', '#f0f8f7']},
    {id: 'rose',     label: 'Rose Quartz',   dark: false, swatch: ['#f43f5e', '#8b5cf6', '#fbf3f5']},
    {id: 'saffron',  label: 'Saffron Grove', dark: false, swatch: ['#f97316', '#16a34a', '#fbf5f0']},
    {id: 'midnight', label: 'Midnight',      dark: true,  swatch: ['#818cf8', '#22d3ee', '#0d1018']}
  ];

  function isValid(id) { return THEMES.some(function (t) { return t.id === id; }); }

  function readStored(storage) {
    try { var v = storage.getItem(KEY); return isValid(v) ? v : null; } catch (e) { return null; }
  }
  function getTheme(storage) { return readStored(storage) || DEFAULT; }

  /* Sets the attribute synchronously; unknown ids fall back to the default. */
  function applyTheme(doc, id) {
    if (!isValid(id)) id = DEFAULT;
    doc.documentElement.setAttribute('data-theme', id);
    return id;
  }

  function setTheme(doc, storage, id) {
    if (!isValid(id)) return false;
    applyTheme(doc, id);
    try { storage.setItem(KEY, id); } catch (e) { /* private mode / quota: still applied for this page */ }
    if (typeof doc.dispatchEvent === 'function' && typeof CustomEvent === 'function')
      doc.dispatchEvent(new CustomEvent('themechange', {detail: {theme: id}}));
    return true;
  }

  /* Concrete colours for charts / canvas / SVG attributes that cannot use CSS variables. */
  function chartColors(doc, win) {
    var cs = (win || window).getComputedStyle(doc.documentElement);
    var c = function (n, a) { return 'rgb(' + cs.getPropertyValue(n).trim().split(/\s+/).join(' ') + (a == null ? '' : ' / ' + a) + ')'; };
    return {grid: c('--border'), tick: c('--text-muted'), text: c('--text'), surface: c('--surface'), brand: c('--brand-500'),
            accent: c('--accent-500'), positive: c('--ok'), negative: c('--bad'), neutral: c('--text-muted', .55),
            tooltipBg: c('--surface'), tooltipText: c('--text')};
  }

  /* ---------- switcher UI (browser only) ---------- */
  function icon(n) { return '<svg class="i" aria-hidden="true" focusable="false"><use href="#i-' + n + '"/></svg>'; }

  function buildSwitcher(host, doc, storage) {
    var uid = 'ts' + Math.random().toString(36).slice(2, 7);
    host.innerHTML =
      '<button type="button" class="ts-btn" aria-haspopup="true" aria-expanded="false" aria-controls="' + uid + '" title="Change theme">' +
      icon('palette') + '<span class="ts-label">Theme</span></button>' +
      '<div class="ts-pop" id="' + uid + '" role="menu" aria-label="Colour theme" hidden>' +
      THEMES.map(function (t) {
        return '<button type="button" class="ts-item" role="menuitemradio" data-theme-id="' + t.id + '" aria-checked="false">' +
          '<span class="ts-sw" aria-hidden="true">' + t.swatch.map(function (c) { return '<i style="background:' + c + '"></i>'; }).join('') + '</span>' +
          '<span class="ts-name">' + t.label + (t.dark ? ' <small>dark</small>' : '') + '</span>' +
          '<span class="ts-check" aria-hidden="true">' + icon('check') + '</span></button>';
      }).join('') + '</div>';
    var btn = host.querySelector('.ts-btn'), pop = host.querySelector('.ts-pop');
    var items = [].slice.call(pop.querySelectorAll('.ts-item'));

    function sync() {
      var cur = doc.documentElement.getAttribute('data-theme') || DEFAULT;
      items.forEach(function (it) {
        var on = it.getAttribute('data-theme-id') === cur;
        it.setAttribute('aria-checked', on ? 'true' : 'false');
        it.classList.toggle('on', on);
      });
    }
    function open() { pop.hidden = false; btn.setAttribute('aria-expanded', 'true'); sync();
      (pop.querySelector('.ts-item.on') || items[0]).focus(); }
    function close(refocus) { if (pop.hidden) return; pop.hidden = true; btn.setAttribute('aria-expanded', 'false'); if (refocus) btn.focus(); }

    btn.addEventListener('click', function (e) { e.stopPropagation(); pop.hidden ? open() : close(true); });
    btn.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); open(); }
    });
    items.forEach(function (it, i) {
      it.addEventListener('click', function () { setTheme(doc, storage, it.getAttribute('data-theme-id')); sync(); close(true); });
      it.addEventListener('keydown', function (e) {
        var k = e.key, n = items.length;
        if (k === 'ArrowDown') { e.preventDefault(); items[(i + 1) % n].focus(); }
        else if (k === 'ArrowUp') { e.preventDefault(); items[(i - 1 + n) % n].focus(); }
        else if (k === 'Home') { e.preventDefault(); items[0].focus(); }
        else if (k === 'End') { e.preventDefault(); items[n - 1].focus(); }
        else if (k === 'Tab') close(false);
      });
    });
    host.addEventListener('keydown', function (e) { if (e.key === 'Escape') { e.stopPropagation(); close(true); } });
    doc.addEventListener('click', function (e) { if (!host.contains(e.target)) close(false); });
    doc.addEventListener('themechange', sync);
    sync();
  }

  function init(doc, storage) {
    applyTheme(doc, getTheme(storage));
    [].slice.call(doc.querySelectorAll('[data-theme-switcher]')).forEach(function (h) { buildSwitcher(h, doc, storage); });
  }

  return {KEY: KEY, DEFAULT: DEFAULT, THEMES: THEMES, isValid: isValid, getTheme: getTheme, applyTheme: applyTheme,
          setTheme: setTheme, chartColors: chartColors, init: init};
});

if (typeof document !== 'undefined') {
  var _store = null;
  try { _store = window.localStorage; } catch (e) { _store = { getItem: function () { return null; }, setItem: function () {} }; }
  MomTheme.init(document, _store);
}
