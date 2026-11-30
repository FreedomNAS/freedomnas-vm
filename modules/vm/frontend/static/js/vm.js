'use strict';

let _status = null;
let _poll = null;
let _selected = null;
let _isoChoice = '';
let _rfb = null;
let _socket = null;
let _draft = null;
let _installIso = null;
const VIRTIO = 'virtio-win.iso';

document.addEventListener('DOMContentLoaded', () => {
  if (!initShared()) return;
  document.getElementById('form-setup').addEventListener('submit', setupHypervisor);
  document.getElementById('machines-list').addEventListener('click', onListClick);
  document.getElementById('detail-body').addEventListener('click', onTabClick);
  document.getElementById('tab-summary').addEventListener('click', onSummaryClick);
  document.getElementById('tab-hardware').addEventListener('click', onHardwareClick);
  document.getElementById('tab-hardware').addEventListener('input', onHardwareInput);
  document.getElementById('tab-hardware').addEventListener('change', onHardwareInput);
  document.getElementById('f-new-iso').addEventListener('change', renderNewIsoHint);
  document.getElementById('btn-new').addEventListener('click', openNew);
  document.getElementById('form-new').addEventListener('submit', createMachine);
  document.getElementById('btn-remove').addEventListener('click', removeMachine);
  document.getElementById('f-iso-file').addEventListener('change', uploadIso);
  document.getElementById('form-iso-url').addEventListener('submit', fetchIso);
  document.getElementById('isos-body').addEventListener('click', onIsoClick);
  document.getElementById('btn-console').addEventListener('click', toggleConsole);
  document.getElementById('btn-cad').addEventListener('click', () => { if (_rfb) _rfb.sendCtrlAltDel(); });
  document.getElementById('btn-fullscreen').addEventListener('click', () => document.getElementById('console-screen').requestFullscreen());
  bindModalClose('modal-new');
  bindModalClose('modal-remove');
  setInterval(() => { if (_status && _status.enabled && !document.hidden) loadStatus(); }, 5000);
  loadStatus();
});

async function loadStatus() {
  try {
    _status = await apiJSON('GET', '/api/vm/status');
  } catch (e) {
    document.getElementById('vm-body').innerHTML =
      `<tr><td colspan="2" class="text-muted">Could not read the hypervisor: ${esc(e.message)}</td></tr>`;
    return;
  }
  render();
  const busy = (_status.job || {}).state === 'running';
  if (busy && !_poll) _poll = setInterval(loadStatus, 3000);
  if (!busy && _poll) { clearInterval(_poll); _poll = null; }
}

function esc(s) {
  return String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

function row(label, value) {
  return `<tr><td class="text-muted" style="padding:5px 0;width:140px">${label}</td><td>${value}</td></tr>`;
}

function render() {
  const s = _status;
  let state;
  if (!s.enabled) state = `<span class="badge ${s.installed ? 'badge-warn' : 'badge-muted'}">${s.installed ? 'Installed, not set up' : 'Not installed'}</span>`;
  else if (s.running) state = '<span class="badge badge-ok">Running</span>';
  else state = '<span class="badge badge-err">Not answering</span>';
  const rows = [row('State', state), row('Backend', esc(s.backend))];
  if (s.pool) rows.push(row('Pool', `<span class="font-mono">${esc(s.pool)}</span>`));
  if (s.accelerated === false) {
    rows.push(row('Processor', '<span class="badge badge-warn">No hardware virtualization</span> Turn on VT-x or AMD-V in the firmware settings.'));
  }
  document.getElementById('vm-body').innerHTML = rows.join('');
  renderJob(s.job || {});
  const access = document.getElementById('access-line');
  access.hidden = !s.enabled || !s.access_members.length;
  access.textContent = `${s.access_members.join(', ')} can use the hypervisor with their own account, as members of ` +
    `the group ${s.access_group}. Log out and back in first, also over SSH: a session keeps the groups it started with.`;
  const busy = (s.job || {}).state === 'running';
  const form = document.getElementById('form-setup');
  form.hidden = s.enabled || busy;
  const select = document.getElementById('f-pool');
  if (!s.enabled && !select.options.length) {
    select.innerHTML = s.pools.map((p) => `<option value="${esc(p)}">${esc(p)}</option>`).join('');
  }
  document.getElementById('machines-section').hidden = !s.enabled;
  document.getElementById('isos-section').hidden = !s.enabled;
  renderMachines();
  renderIsos();
}

const STATES = {
  running: ['badge-ok', 'Running'],
  stopped: ['badge-muted', 'Stopped'],
  undefined: ['badge-err', 'Not defined'],
};

function stateBadge(m) {
  if (m.stopping) return '<span class="badge badge-warn">Stopping…</span>';
  const [cls, label] = STATES[m.state] || ['badge-muted', m.state];
  return `<span class="badge ${cls}">${esc(label)}</span>`;
}

function renderConsoleNote() {
  document.getElementById('console-note').hidden = !_status.console_note;
  document.getElementById('console-note-text').textContent = _status.console_note || '';
  document.getElementById('console-note-code').textContent = _status.console_note_code || '';
}

function renderMachines() {
  const machines = _status.machines;
  renderConsoleNote();
  const choice = document.getElementById('f-install-iso');
  if (choice) _isoChoice = choice.value;
  if (!machines.some((m) => m.name === _selected)) _selected = machines.length ? machines[0].name : null;
  document.getElementById('machines-list').innerHTML = machines.length
    ? machines.map((m) => `<button class="vm-item${m.name === _selected ? ' active' : ''}" data-machine="${esc(m.name)}">
        <span>${esc(m.name)}</span>${stateBadge(m)}</button>`).join('')
    : '<p class="text-muted">No virtual machines yet.</p>';
  renderDetail(machines.find((m) => m.name === _selected));
}

function renderDetail(m) {
  document.getElementById('detail-empty').hidden = !!m;
  document.getElementById('detail-body').hidden = !m;
  if (!m) return;
  document.getElementById('detail-name').textContent = m.name;
  document.getElementById('tab-summary').innerHTML = m.foreign ? foreignSummary(m) : summary(m);
  if (m.foreign) {
    document.getElementById('tab-hardware').innerHTML = '<p class="text-muted">FreedomNAS did not create this machine, so it does not know its hardware.</p>';
  } else if (!(_draft && _draft.name === m.name && _draft.dirty)) {
    document.getElementById('tab-hardware').innerHTML = hardware(m);
  }
}

function foreignSummary(m) {
  return `<table style="width:100%;font-size:0.875rem"><tbody>${row('State', stateBadge(m))}</tbody></table>
    <p class="form-hint">This machine was not created here. Manage it with the hypervisor's own tools.</p>`;
}

function summary(m) {
  const running = m.state === 'running';
  const total = m.disks.reduce((sum, d) => sum + d.size_gb, 0);
  const rows = [row('State', stateBadge(m)), row('Processors', esc(m.cpus)), row('Memory', `${esc(m.memory_mb)} MiB`),
    row('Disks', `${esc(m.disks.length)}, ${esc(total)} GiB`),
    row('At boot', m.wanted === 'up' ? 'Starts with the NAS' : 'Stays off')];
  let actions;
  if (m.stopping) {
    actions = '<button class="btn btn-danger btn-sm" data-action="poweroff">Power off</button>';
  } else if (running) {
    actions = '<button class="btn btn-sm" data-action="stop">Shut down</button>' +
      '<button class="btn btn-danger btn-sm" data-action="poweroff">Power off</button>';
  } else {
    const images = _status.isos.map((i) => `<option value="${esc(i.name)}"${i.name === _isoChoice ? ' selected' : ''}>${esc(i.name)}</option>`).join('');
    actions = '<button class="btn btn-primary btn-sm" data-action="start">Start</button>' +
      (images ? `<select class="input" id="f-install-iso" style="max-width:260px;height:32px;padding:2px 8px">${images}</select>
        <button class="btn btn-sm" data-action="install">Start from image</button>` : '') +
      '<button class="btn btn-danger btn-sm" data-action="remove">Remove</button>';
  }
  const hint = m.stopping
    ? '<p class="form-hint">The guest was asked to shut down and is still running. Some systems ignore the request: Power off cuts it, like pulling the plug.</p>'
    : '';
  return `<table style="width:100%;font-size:0.875rem"><tbody>${rows.join('')}</tbody></table>
    ${hint}<div class="vm-actions">${actions}</div>`;
}

const CHOICES = {
  firmware: [['uefi', 'UEFI'], ['bios', 'BIOS']],
  chipset: [['pc', 'i440FX (pc)'], ['q35', 'Q35']],
  video: [['vga', 'VGA'], ['virtio', 'VirtIO']],
  boot: [['disk', 'Disks first'], ['cdrom', 'CD drives first']],
  bus: [['virtio', 'VirtIO'], ['sata', 'SATA']],
  model: [['virtio', 'VirtIO'], ['e1000e', 'Intel e1000e']],
};

function options(list, chosen) {
  return list.map(([v, label]) => `<option value="${esc(v)}"${v === chosen ? ' selected' : ''}>${esc(label)}</option>`).join('');
}

function newDraft(m) {
  return {
    name: m.name,
    dirty: false,
    destroy: false,
    cpus: m.cpus, memory_mb: m.memory_mb, firmware: m.firmware, chipset: m.chipset, video: m.video, boot: m.boot,
    cdroms: [m.cdroms[0] || '', m.cdroms[1] || ''],
    disks: m.disks.map((d) => ({ id: d.id, size_gb: d.size_gb, min: d.size_gb, bus: d.bus })),
    nics: m.nics.map((n) => ({ mac: n.mac, bridge: n.bridge, model: n.model })),
  };
}

function hardware(m) {
  if (!_draft || _draft.name !== m.name || !_draft.dirty) _draft = newDraft(m);
  const d = _draft;
  const sel = (field, list, value, attrs = '') => `<select class="input hw-in" data-field="${field}" ${attrs}
    style="max-width:220px">${options(list, value)}</select>`;
  const images = (value) => '<option value="">Empty</option>' + _status.isos.map((i) =>
    `<option value="${esc(i.name)}"${i.name === value ? ' selected' : ''}>${esc(i.name)}${i.windows ? ' (Windows)' : ''}</option>`).join('');
  const bridges = (value) => (_status.bridges.includes(value) ? _status.bridges : [value, ..._status.bridges])
    .map((b) => `<option value="${esc(b)}"${b === value ? ' selected' : ''}>${esc(b)}</option>`).join('');
  const disks = d.disks.map((disk, i) => `<tr>
      <td>${disk.id === undefined ? 'New disk' : `Disk ${esc(disk.id)}`}</td>
      <td><input class="input hw-in" type="number" data-disk="${i}" data-key="size_gb" min="${disk.min || 1}"
        value="${esc(disk.size_gb)}" style="width:100px"> GiB</td>
      <td><select class="input hw-in" data-disk="${i}" data-key="bus" style="width:110px">${options(CHOICES.bus, disk.bus)}</select></td>
      <td class="font-mono text-sm">${disk.id === undefined ? '' : `${esc(m.dataset)}/disk${esc(disk.id)}`}</td>
      <td style="text-align:right">${d.disks.length > 1 ? `<button class="btn btn-sm" data-remove-disk="${i}">Remove</button>` : ''}</td></tr>`).join('');
  const nics = d.nics.map((nic, i) => `<tr>
      <td>${nic.mac ? `Network ${i}` : 'New network'}</td>
      <td><select class="input hw-in" data-nic="${i}" data-key="bridge" style="width:150px">${bridges(nic.bridge)}</select></td>
      <td><select class="input hw-in" data-nic="${i}" data-key="model" style="width:140px">${options(CHOICES.model, nic.model)}</select></td>
      <td class="font-mono text-sm">${esc(nic.mac || 'made when saved')}</td>
      <td style="text-align:right"><button class="btn btn-sm" data-remove-nic="${i}">Remove</button></td></tr>`).join('');
  const cds = d.cdroms.map((cd, i) => `<tr><td>CD drive ${i}</td>
      <td colspan="4"><select class="input hw-in" data-cdrom="${i}" style="max-width:360px">${images(cd)}</select></td></tr>`).join('');
  const removed = m.disks.filter((old) => !d.disks.some((disk) => disk.id === old.id));
  const windows = d.cdroms.some((cd) => (_status.isos.find((i) => i.name === cd) || {}).windows);
  const drivers = d.cdroms.includes(VIRTIO);
  const haveDrivers = _status.isos.some((i) => i.name === VIRTIO);
  const running = m.state === 'running';
  return `${m.pending ? '<p class="form-hint" style="color:var(--warn,#d97706)">The new hardware is saved: the machine gets it at its next start.</p>' : ''}
    <table style="width:100%;font-size:0.875rem"><tbody>
      ${row('Processors', `<input class="input hw-in" type="number" data-field="cpus" min="1" max="256" value="${esc(d.cpus)}" style="width:100px">`)}
      ${row('Memory', `<input class="input hw-in" type="number" data-field="memory_mb" min="64" step="64" value="${esc(d.memory_mb)}" style="width:120px"> MiB`)}
      ${row('Firmware', sel('firmware', CHOICES.firmware, d.firmware))}
      ${row('Chipset', sel('chipset', CHOICES.chipset, d.chipset))}
      ${row('Video', sel('video', CHOICES.video, d.video))}
      ${row('Boot', sel('boot', CHOICES.boot, d.boot))}
    </tbody></table>
    <div class="table-wrap" style="margin-top:12px"><table class="table">
      <thead><tr><th>Device</th><th>Settings</th><th></th><th>Where</th><th></th></tr></thead>
      <tbody>${disks}${nics}${cds}</tbody></table></div>
    <div class="vm-actions">
      <button class="btn btn-sm" data-hw="add-disk"${d.disks.length >= 8 ? ' disabled' : ''}>Add disk</button>
      <button class="btn btn-sm" data-hw="add-nic"${d.nics.length >= 4 || !_status.bridges.length ? ' disabled' : ''}>Add network</button>
    </div>
    ${windows && !drivers ? `<p class="form-hint" style="margin-top:12px">Windows has no drivers for VirtIO disks and networks.
      ${haveDrivers ? 'Put Red Hat\'s VirtIO drivers in the other CD drive' : 'Get Red Hat\'s VirtIO drivers (virtio-win.iso, from fedorapeople.org)'}
      and load them when Windows setup finds no disk.
      <button class="btn btn-sm" data-hw="${haveDrivers ? 'insert-virtio' : 'get-virtio'}">${haveDrivers ? 'Insert the drivers' : 'Get the drivers'}</button></p>` : ''}
    ${removed.length ? `<label style="display:block;margin-top:12px"><input type="checkbox" class="hw-in" data-field="destroy"${d.destroy ? ' checked' : ''}${running ? ' disabled' : ''}>
      Also destroy the removed disk${removed.length > 1 ? 's' : ''} (${removed.map((r) => `disk${esc(r.id)}`).join(', ')}). This cannot be undone.
      ${running ? 'Stop the machine first.' : ''}</label>
      <p class="form-hint">Otherwise ${removed.length > 1 ? 'they stay' : 'it stays'} on the pool, out of the machine.</p>` : ''}
    <div class="vm-actions">
      <button class="btn btn-primary btn-sm" data-hw="save"${d.dirty ? '' : ' disabled'}>Save</button>
      <button class="btn btn-sm" data-hw="reset"${d.dirty ? '' : ' disabled'}>Undo changes</button>
      ${_installIso && _installIso.machine === m.name && !running
        ? `<button class="btn btn-sm" data-hw="install">Start the installation from ${esc(_installIso.iso)}</button>` : ''}
    </div>
    <table style="width:100%;font-size:0.875rem;margin-top:12px"><tbody>
      ${row('Input', 'USB tablet')}${row('Serial', 'One port')}
      ${row('Identity', `<span class="font-mono">${esc(m.uuid)}</span>`)}</tbody></table>
    <p class="form-hint">A disk only grows. A machine with the same choices runs the same on every edition, so it can move with its pool.</p>`;
}

function rerenderHardware() {
  const m = _status.machines.find((x) => x.name === _selected);
  if (m && !m.foreign) document.getElementById('tab-hardware').innerHTML = hardware(m);
}

function onHardwareInput(event) {
  const el = event.target.closest('.hw-in');
  if (!el || !_draft) return;
  const number = el.type === 'number';
  const val = el.type === 'checkbox' ? el.checked : (number ? Number(el.value) : el.value);
  if (el.dataset.field === 'destroy') _draft.destroy = val;
  else if (el.dataset.field) _draft[el.dataset.field] = val;
  else if (el.dataset.disk !== undefined) _draft.disks[Number(el.dataset.disk)][el.dataset.key] = val;
  else if (el.dataset.nic !== undefined) _draft.nics[Number(el.dataset.nic)][el.dataset.key] = val;
  else if (el.dataset.cdrom !== undefined) _draft.cdroms[Number(el.dataset.cdrom)] = val;
  _draft.dirty = true;
  if (event.type === 'change' && el.tagName === 'SELECT') rerenderHardware();
  else document.querySelectorAll('#tab-hardware [data-hw=save], #tab-hardware [data-hw=reset]').forEach((b) => { b.disabled = false; });
}

async function waitForJob() {
  for (;;) {
    await new Promise((r) => setTimeout(r, 2000));
    _status = await apiJSON('GET', '/api/vm/status');
    const job = _status.job || {};
    if (job.state !== 'running') {
      if (job.state === 'failed') throw new Error(job.error || 'the download failed');
      return;
    }
  }
}

async function getVirtio() {
  await apiJSON('POST', '/api/vm/isos/virtio');
  toast('Fetching the VirtIO drivers…', 'info');
  await waitForJob();
}

async function onHardwareClick(event) {
  const remDisk = event.target.closest('[data-remove-disk]');
  const remNic = event.target.closest('[data-remove-nic]');
  const button = event.target.closest('[data-hw]');
  if (remDisk) { _draft.disks.splice(Number(remDisk.dataset.removeDisk), 1); _draft.dirty = true; rerenderHardware(); return; }
  if (remNic) { _draft.nics.splice(Number(remNic.dataset.removeNic), 1); _draft.dirty = true; rerenderHardware(); return; }
  if (!button || button.disabled) return;
  const what = button.dataset.hw;
  if (what === 'add-disk') { _draft.disks.push({ size_gb: 32, min: 1, bus: _draft.disks[0] ? _draft.disks[0].bus : 'virtio' }); }
  if (what === 'add-nic') { _draft.nics.push({ bridge: _status.bridges[0], model: 'virtio' }); }
  if (what === 'reset') { _draft = null; rerenderHardware(); return; }
  if (what === 'get-virtio' || what === 'insert-virtio') {
    button.disabled = true;
    try {
      if (what === 'get-virtio') await getVirtio();
      const free = _draft.cdroms.indexOf('');
      _draft.cdroms[free === -1 ? 1 : free] = VIRTIO;
    } catch (e) {
      toast(`Error: ${e.message}`, 'err');
    }
  }
  if (what === 'install') { await startInstall(_installIso.machine, _installIso.iso); return; }
  if (what === 'save') { await saveHardware(button); return; }
  _draft.dirty = true;
  rerenderHardware();
}

async function saveHardware(button) {
  const d = _draft;
  setLoading(button, true, 'Saving…');
  try {
    await apiJSON('PUT', `/api/vm/machines/${encodeURIComponent(d.name)}`, {
      cpus: d.cpus, memory_mb: d.memory_mb, firmware: d.firmware, chipset: d.chipset, video: d.video, boot: d.boot,
      cdroms: d.cdroms.filter((cd) => cd),
      disks: d.disks.map((disk) => (disk.id === undefined ? { size_gb: disk.size_gb, bus: disk.bus }
        : { id: disk.id, size_gb: disk.size_gb, bus: disk.bus })),
      nics: d.nics.map((nic) => (nic.mac ? { mac: nic.mac, bridge: nic.bridge, model: nic.model }
        : { bridge: nic.bridge, model: nic.model })),
      destroy_removed_disks: d.destroy,
    });
    _draft = null;
    toast('Hardware saved.', 'ok');
  } catch (e) {
    toast(`Error: ${e.message}`, 'err');
    setLoading(button, false);
    return;
  }
  loadStatus();
}

function onListClick(event) {
  const item = event.target.closest('[data-machine]');
  if (!item) return;
  if (item.dataset.machine !== _selected) { closeConsole(); _draft = null; }
  _selected = item.dataset.machine;
  renderMachines();
}

function onTabClick(event) {
  const tab = event.target.closest('.tab-btn');
  if (!tab || tab.disabled) return;
  document.querySelectorAll('#detail-body .tab-btn').forEach((b) => b.classList.toggle('active', b === tab));
  document.querySelectorAll('#detail-body .tab-panel').forEach((p) => p.classList.toggle('active', p.id === `tab-${tab.dataset.tab}`));
}

async function onSummaryClick(event) {
  const button = event.target.closest('[data-action]');
  if (!button) return;
  const action = button.dataset.action;
  if (action === 'install') {
    button.disabled = true;
    await startInstall(_selected, document.getElementById('f-install-iso').value);
    return;
  }
  if (action === 'remove') {
    document.getElementById('remove-name').textContent = _selected;
    document.getElementById('f-destroy').checked = false;
    openModal('modal-remove');
    return;
  }
  if (action === 'poweroff' && !await confirm(`Power off ${_selected}`,
    'The machine stops at once, like pulling the plug. What the guest has not saved is lost.', 'Power off')) return;
  button.disabled = true;
  try {
    await apiJSON('POST', `/api/vm/machines/${encodeURIComponent(_selected)}/${action}`);
  } catch (e) {
    toast(`Error: ${e.message}`, 'err');
  }
  loadStatus();
}

async function startInstall(name, iso) {
  try {
    await apiJSON('POST', `/api/vm/machines/${encodeURIComponent(name)}/install`, { iso });
    if (_installIso && _installIso.machine === name) _installIso = null;
    toast('Started from the image, this once. Open the console to go on.', 'ok');
    document.querySelector('#detail-body [data-tab=console]').click();
    setTimeout(() => { if (!_rfb) toggleConsole(); }, 1500);
  } catch (e) {
    toast(`Error: ${e.message}`, 'err');
  }
  loadStatus();
}

function renderNewIsoHint() {
  const iso = _status.isos.find((i) => i.name === document.getElementById('f-new-iso').value);
  document.getElementById('new-iso-options').hidden = !iso;
  document.getElementById('new-virtio').hidden = !(iso && iso.windows);
}

function openNew() {
  document.getElementById('f-new-iso').innerHTML = '<option value="">None, I will choose later</option>' +
    _status.isos.filter((i) => !i.drivers).map((i) => `<option value="${esc(i.name)}">${esc(i.name)}${i.windows ? ' (Windows)' : ''}</option>`).join('');
  renderNewIsoHint();
  const select = document.getElementById('f-bridge');
  select.innerHTML = '<option value="">No network</option>' +
    _status.bridges.map((b) => `<option value="${esc(b)}">${esc(b)}</option>`).join('');
  if (_status.bridges.length) select.value = _status.bridges[0];
  openModal('modal-new');
}

async function createMachine(event) {
  event.preventDefault();
  const name = document.getElementById('f-name').value.trim();
  const bridge = document.getElementById('f-bridge').value;
  const iso = document.getElementById('f-new-iso').value;
  const image = _status.isos.find((i) => i.name === iso);
  const drivers = !!(image && image.windows && document.getElementById('f-new-virtio').checked);
  const customize = !!(iso && document.getElementById('f-customize').checked);
  const btn = document.getElementById('btn-create');
  setLoading(btn, true, 'Creating…');
  try {
    if (drivers && !_status.isos.some((i) => i.name === VIRTIO)) await getVirtio();
    await apiJSON('POST', '/api/vm/machines', {
      name,
      cpus: Number(document.getElementById('f-cpus').value),
      memory_mb: Number(document.getElementById('f-memory').value),
      disks: [{ size_gb: Number(document.getElementById('f-disk').value) }],
      nics: bridge ? [{ bridge }] : [],
      cdroms: drivers ? [VIRTIO] : [],
    });
    closeModal('modal-new');
    event.target.reset();
    _selected = name;
    _draft = null;
    toast(`${name} created.`, 'ok');
    if (iso && customize) {
      _installIso = { machine: name, iso };
      await loadStatus();
      document.querySelector('#detail-body [data-tab=hardware]').click();
    } else if (iso) {
      await loadStatus();
      await startInstall(name, iso);
    }
  } catch (e) {
    toast(`Error: ${e.message}`, 'err');
  }
  setLoading(btn, false);
  loadStatus();
}

async function removeMachine() {
  const destroy = document.getElementById('f-destroy').checked;
  const btn = document.getElementById('btn-remove');
  setLoading(btn, true, 'Removing…');
  try {
    await apiJSON('DELETE', `/api/vm/machines/${encodeURIComponent(_selected)}?destroy_disks=${destroy}`);
    closeModal('modal-remove');
    toast(destroy ? 'The machine and its disks were removed.' : 'The machine was removed, its disks are kept.', 'ok');
    _selected = null;
  } catch (e) {
    toast(`Error: ${e.message}`, 'err');
  }
  setLoading(btn, false);
  loadStatus();
}

function renderJob(job) {
  const line = document.getElementById(job.kind === 'download' ? 'iso-line' : 'job-line');
  const word = job.kind === 'download' ? 'Fetching the image failed' : 'Set up failed';
  if (job.state === 'running') {
    line.textContent = job.kind === 'download' ? 'Fetching the image…'
      : 'Setting up the hypervisor… (the packages can take some minutes)';
  } else if (job.state === 'failed') {
    line.textContent = `${word}: ${job.error || ''}`;
  } else {
    line.hidden = true;
    return;
  }
  line.hidden = false;
}

function formatSize(bytes) {
  return bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(bytes / 1e6))} MB`;
}

function renderIsos() {
  document.getElementById('isos-body').innerHTML = _status.isos.length
    ? _status.isos.map((i) => `<tr><td class="font-mono text-sm">${esc(i.name)}</td><td>${formatSize(i.size)}</td>
        <td style="text-align:right"><button class="btn btn-danger btn-sm" data-iso="${esc(i.name)}">Remove</button></td></tr>`).join('')
    : '<tr><td colspan="3" class="text-muted">No install images yet.</td></tr>';
}

function uploadIso(event) {
  const file = event.target.files[0];
  if (!file) return;
  const line = document.getElementById('iso-line');
  line.hidden = false;
  const request = new XMLHttpRequest();
  request.open('POST', `/api/vm/isos?name=${encodeURIComponent(file.name)}`);
  request.setRequestHeader('Authorization', `Basic ${Auth.get()}`);
  request.upload.onprogress = (e) => { line.textContent = `Uploading ${file.name}: ${Math.round(100 * e.loaded / e.total)}%`; };
  request.onload = () => {
    let detail = '';
    try { detail = JSON.parse(request.responseText).detail || ''; } catch (e) { detail = ''; }
    line.textContent = request.status === 200 ? `${file.name} uploaded.` : `Upload failed: ${detail || request.status}`;
    event.target.value = '';
    loadStatus();
  };
  request.onerror = () => { line.textContent = 'Upload failed: the connection dropped.'; event.target.value = ''; };
  request.send(file);
}

async function fetchIso(event) {
  event.preventDefault();
  const field = document.getElementById('f-iso-url');
  try {
    await apiJSON('POST', '/api/vm/isos/download', { url: field.value.trim() });
    field.value = '';
  } catch (e) {
    toast(`Error: ${e.message}`, 'err');
  }
  loadStatus();
  if (!_poll) _poll = setInterval(loadStatus, 3000);
}

async function onIsoClick(event) {
  const button = event.target.closest('[data-iso]');
  if (!button) return;
  const name = button.dataset.iso;
  if (!await confirm(`Remove ${name}`, 'The image file is deleted from the pool.', 'Remove')) return;
  try {
    await apiJSON('DELETE', `/api/vm/isos/${encodeURIComponent(name)}`);
  } catch (e) {
    toast(`Error: ${e.message}`, 'err');
  }
  loadStatus();
}

function consoleButtons(connected) {
  document.getElementById('btn-console').textContent = connected ? 'Disconnect' : 'Connect';
  document.getElementById('btn-cad').hidden = !connected;
  document.getElementById('btn-fullscreen').hidden = !connected;
  document.getElementById('console-screen').hidden = !connected;
}

function closeConsole() {
  if (_rfb) { _rfb.disconnect(); _rfb = null; }
  consoleButtons(false);
}

function toggleConsole() {
  if (_rfb || _socket) { closeConsole(); return; }
  const line = document.getElementById('console-line');
  const scheme = location.protocol === 'https:' ? 'wss' : 'ws';
  const socket = new WebSocket(`${scheme}://${location.host}/api/vm/machines/${encodeURIComponent(_selected)}/console`);
  socket.binaryType = 'arraybuffer';
  _socket = socket;
  line.textContent = 'Connecting…';
  socket.onopen = () => socket.send(JSON.stringify({ auth: Auth.get() }));
  socket.onclose = () => { _socket = null; if (!_rfb) line.textContent = line.textContent === 'Connecting…' ? 'The console did not answer.' : line.textContent; };
  socket.onmessage = (event) => {
    let answer = {};
    try { answer = JSON.parse(event.data); } catch (e) { answer = {}; }
    if (!answer.ok) { line.textContent = answer.error || 'The console did not answer.'; return; }
    socket.onmessage = null;
    socket.onclose = null;
    _socket = null;
    consoleButtons(true);
    const rfb = new window.NoVncRFB(document.getElementById('console-screen'), socket);
    rfb.scaleViewport = true;
    rfb.addEventListener('connect', () => { line.textContent = 'Connected.'; rfb.focus(); });
    rfb.addEventListener('disconnect', () => {
      if (_rfb === rfb) { _rfb = null; consoleButtons(false); }
      line.textContent = 'Disconnected.';
    });
    _rfb = rfb;
  };
}

async function setupHypervisor(event) {
  event.preventDefault();
  const btn = document.getElementById('btn-setup');
  setLoading(btn, true, 'Setting up…');
  try {
    await apiJSON('POST', '/api/vm/setup', { pool: document.getElementById('f-pool').value });
  } catch (e) {
    toast(`Error: ${e.message}`, 'err');
  }
  setLoading(btn, false);
  loadStatus();
}
