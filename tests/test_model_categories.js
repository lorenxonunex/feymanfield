const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '..', 'frontend', 'app.js'), 'utf8');
const match = source.match(/^function groupModelCategories\(items\)\s*\{[\s\S]*?^\}/m);
assert.ok(match, 'model page should group models into downloaded and downloadable categories');
const groupModelCategories = Function(`${match[0]}; return groupModelCategories;`)();
const ready = { id: 'ready-model', name: 'Ready Model', status: 'ready' };
const installed = { id: 'installed-model', name: 'Installed Model', status: 'installed' };
const available = { id: 'available-model', name: 'Available Model', status: 'not-installed' };
const downloading = { id: 'downloading-model', name: 'Downloading Model', status: 'downloading' };
const result = groupModelCategories([ready, available, installed, downloading]);
assert.deepEqual(result.downloaded, [ready, installed]);
assert.deepEqual(result.downloadable, [available, downloading]);

const renderStart = source.indexOf('function renderModels()');
const nextFunction = source.indexOf('\nfunction selectMode', renderStart);
assert.ok(renderStart >= 0 && nextFunction > renderStart, 'model page should render category sections');
const modelRoot = { innerHTML: '' };
const context = {
  models: [ready, available, installed, downloading],
  groupModelCategories,
  statusInSpanish: status => ({ ready: 'Listo', installed: 'Instalado', downloading: 'Descargando' })[status] || status,
  escapeHtml: value => String(value),
  $: () => modelRoot,
};
vm.runInNewContext(`${source.slice(renderStart, nextFunction)}\nrenderModels();`, context);
const downloadedSection = modelRoot.innerHTML.match(/<section class="model-category" data-model-category="downloaded">([\s\S]*?)<\/section>/)?.[1];
const downloadableSection = modelRoot.innerHTML.match(/<section class="model-category" data-model-category="downloadable">([\s\S]*?)<\/section>/)?.[1];
assert.ok(downloadedSection?.includes('Descargados'));
assert.ok(downloadedSection.includes('Ready Model'));
assert.ok(downloadedSection.includes('Installed Model'));
assert.ok(!downloadedSection.includes('Available Model'));
assert.ok(downloadableSection?.includes('Descargables'));
assert.ok(downloadableSection.includes('Available Model'));
assert.ok(!downloadableSection.includes('Ready Model'));
assert.match(downloadableSection, /<span class="tag">Descargando<\/span>/);
assert.match(downloadableSection, /<button disabled>Descargando…<\/button>/);

const categoryCss = fs.readFileSync(path.join(__dirname, '..', 'frontend', 'models-categories.css'), 'utf8');
assert.match(categoryCss, /#models-list\.model-grid\{[^}]*grid-template-columns:minmax\(0,1fr\)/);
assert.match(categoryCss, /\.model-category-grid\{[^}]*repeat\(auto-fill,minmax\(190px,1fr\)\)/);
assert.match(categoryCss, /\.model-category-grid \.model-card\{[^}]*padding:14px/);
