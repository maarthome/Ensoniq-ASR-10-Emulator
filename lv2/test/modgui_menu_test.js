// Runs the generated modgui JS the way mod-ui does: a jQuery icon element, a (event, funcs)
// call, and the same event shapes modgui.js sends.
const fs = require('fs');
const { JSDOM } = require('jsdom');

const LV2 = require('path').join(__dirname, '..', 'modgui') + '/';
let html = fs.readFileSync(LV2 + 'asr10.html', 'utf8');
// expand the Mustache the way MOD would, with one audio in and one out
html = html.replace(/\{\{#effect\.ports\.(audio|midi|cv)\.(input|output)\}\}([\s\S]*?)\{\{\/effect\.ports\.\1\.\2\}\}/g,
  (_m, kind, dir, body) => (kind === 'cv' ? '' : body.replace(/\{\{name\}\}/g, kind).replace(/\{\{symbol\}\}/g, kind + '_' + dir)));
html = html.replace(/\{\{\{instanceID\}\}\}/g, 'graph_asr10');

const dom = new JSDOM(`<!doctype html><body><div id="host">${html}</div></body>`,
  { pretendToBeVisual: true });
const window = dom.window;
window.HTMLCanvasElement.prototype.getContext = () => null;
global.window = window;
global.document = window.document;
const jq = require('jquery');
const $ = (typeof jq === 'function' && !jq.fn) ? jq(window) : jq;
global.$ = $;

const src = fs.readFileSync(LV2 + 'asr10.js', 'utf8');
const plugin = new Function('return (' + src + ')')();

const calls = [];
const funcs = {
  set_port_value: (s, v) => calls.push(['port', s, v]),
  patch_get: (u) => calls.push(['get', u]),
  patch_set: (u, t, v) => calls.push(['set', u.split('#').pop(), String(v)]),
};
const icon = $('#host > .mod-asr10');
const data = {};
const ev = (e) => plugin(Object.assign({ icon, data, settings: $('<div>') }, e), funcs);

let fails = 0;
(async () => {
function ok(name, cond, extra) {
  console.log((cond ? '  PASS  ' : '  FAIL  ') + name + (cond ? '' : '   <- ' + extra));
  if (!cond) fails++;
}
const titles = () => icon.find('.asr10-title').map((i, e) => $(e).text()).get();
function clickTitle(t) {
  icon.find('.asr10-title').filter((i, e) => $(e).text() === t).trigger('mousedown');
}
function close_menu() { $(document).trigger('mousedown'); }
function items() { return icon.find('.asr10-menus .asr10-menu').first().children('.asr10-item'); }
function clickItem(label) {
  const el = icon.find('.asr10-menus .asr10-item').filter((i, e) => $(e).text().indexOf(label) === 0).first();
  if (!el.length) return false;
  el.trigger('mousedown');
  return true;
}

// ---- start
ev({ type: 'start', ports: [], parameters: [] });
ok('seven menus, in the X11 order',
   titles().join(',') === 'File,View,Settings,OEX,Floppy,SCSI,States', titles().join(','));
ok('asks the plug-in for its state on open',
   calls.some(c => c[0] === 'get'), JSON.stringify(calls));
ok('the pedal still has a drag handle', icon.find('[mod-role=drag-handle]').length === 1);
ok('the handle covers the pedal, not just the menu bar',
   icon.children('[mod-role=drag-handle]').length === 1 &&
   icon.find('.asr10-menubar [mod-role=drag-handle]').length === 0);
{
  // jsdom applies no stylesheet, so the stacking rules are checked in the css itself:
  // a press must reach a button or a menu title, and anything else must reach the handle
  const css = require('fs').readFileSync(LV2 + 'asr10.css', 'utf8');
  const rule = (sel, prop) => {
    const m = css.match(new RegExp(sel.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\s*\\{[^}]*\\}'));
    return m && m[0].includes(prop);
  };
  ok('the handle spans the whole pedal', rule('.mod-asr10 .mod-drag-handle', 'inset: 0'));
  ok('the faceplate does not swallow presses', rule('.mod-asr10 .asr10-face', 'pointer-events: none'));
  ok('buttons take their own presses back', rule('.mod-asr10 .asr10-btn', 'pointer-events: auto'));
  ok('the menu bar lets presses through', rule('.mod-asr10 .asr10-menubar', 'pointer-events: none'));
  ok('menu titles take theirs back', rule('.mod-asr10 .asr10-title', 'pointer-events: auto'));
  // the faceplate holds the controls, so a z-index on it makes a stacking context and
  // pins every one of them under the drag handle whatever their own z-index
  ok('the faceplate sets no z-index, so it cannot trap the controls',
     !rule('.mod-asr10 .asr10-face', 'z-index'));
  ok('controls stack above the handle',
     rule('.mod-asr10 .asr10-btn', 'z-index: 2') &&
     rule('.mod-asr10 .mod-drag-handle', 'z-index: 1'));
}
ok('the pedal has its audio jacks',
   icon.find('[mod-role=input-audio-port]').length > 0 && icon.find('[mod-role=output-audio-port]').length > 0);

// ---- File menu
clickTitle('File');
ok('File has five entries (4 items + separator)', items().length === 4, items().length);
calls.length = 0;
ok('Eject Disk is clickable', clickItem('Eject Disk'));
ok('Eject Disk sends an eject event, not a latching port write',
   calls.some(c => c[0] === 'set' && c[1] === 'command' && c[2].indexOf('eject|') === 0), JSON.stringify(calls));
ok('the menu closes after a choice', icon.find('.asr10-menus .asr10-menu').length === 0);

calls.length = 0;
clickTitle('File'); clickItem('Save Disk');
ok('Save Disk sends the saveDisk command',
   calls.some(c => c[0] === 'set' && c[1] === 'command' && c[2].indexOf('saveDisk|') === 0), JSON.stringify(calls));

// the host drops a repeated identical value, so two presses must differ
calls.length = 0;
clickTitle('File'); clickItem('Save Disk');
clickTitle('File'); clickItem('Save Disk');
const two = calls.filter(c => c[1] === 'command').map(c => c[2]);
ok('a second press sends a different value', two.length === 2 && two[0] !== two[1], two.join(' / '));

// ---- States reflects what the plug-in reported
ev({ type: 'change', uri: 'x#stateSlots', value: '10100000' });
clickTitle('States');
const st = icon.find('.asr10-menus .asr10-item').map((i, e) => $(e).text()).get().join('|');
ok('Save State and Load State are submenus', st.indexOf('Save State') >= 0 && st.indexOf('Load State') >= 0, st);
const load = icon.find('.asr10-menus .asr10-item').filter((i, e) => $(e).text().indexOf('Load State') === 0);
const subs = load.find('.asr10-item').map((i, e) => $(e).text()).get();
ok('slot 1 is in use, slot 2 is empty',
   subs[0].indexOf('(empty)') < 0 && subs[1].indexOf('(empty)') >= 0, subs.slice(0, 3).join(' / '));
calls.length = 0;
load.find('.asr10-item').eq(0).trigger('mousedown');
ok('loading slot 1 sends stateLoad:0',
   calls.some(c => c[1] === 'command' && c[2].indexOf('stateLoad:0|') === 0), JSON.stringify(calls));

// ---- the disk library, filled from the plug-in's listing
ev({ type: 'change', uri: 'x#floppyDir', value: '/home/maart/floppies' });
ev({ type: 'change', uri: 'x#floppyList',
     value: 'TUTORIAL.img\t/home/maart/floppies/TUTORIAL.img\t1638400\nDRUMS.EDA\t/home/maart/floppies/DRUMS.EDA\t819200\n' });
clickTitle('Floppy'); clickItem('Disk Library');
const rows = icon.find('.asr10-dialog .asr10-row');
ok('the disk library lists both images', rows.length === 2, rows.length);
ok('it shows a readable size', icon.find('.asr10-dialog .asr10-sz').first().text() === '1.6 MB',
   icon.find('.asr10-dialog .asr10-sz').first().text());
calls.length = 0;
rows.eq(0).trigger('mousedown');
ok('choosing a disk inserts it by full path',
   calls.some(c => c[1] === 'command' && c[2].indexOf('insert:/home/maart/floppies/TUTORIAL.img|') === 0),
   JSON.stringify(calls));

// ---- SCSI
ev({ type: 'change', uri: 'x#scsiBus', value: '0\t/srv/disks/BIG.img\n1\t\n2\t\n3\t\n4\t\n5\t\n6\t\n7\t\n' });
ev({ type: 'change', uri: 'x#driveList',
     value: 'SPARE.hd\t/srv/disks/SPARE.hd\t104857600\tHD\n' +
            'OLDCD.iso\t/srv/disks/OLDCD.iso\t41943040\tROM\n' });
clickTitle('SCSI'); clickItem('SCSI Drives');
const srows = icon.find('.asr10-dialog .asr10-row');
ok('the SCSI page shows the mounted drive and both spares', srows.length === 3, srows.length);
ok('each image says whether it is a hard disk or a CD-ROM',
   icon.find('.asr10-dialog .asr10-kind').map((i, e) => $(e).text()).get().join(',') === 'HD,ROM',
   icon.find('.asr10-dialog .asr10-kind').map((i, e) => $(e).text()).get().join(','));
ok('ID 3 is not offered for mounting (the engine refuses it)',
   icon.find('.asr10-dialog select').first().find('option').filter((i,e)=>$(e).attr('value')==='3').length === 0);
calls.length = 0;
srows.eq(0).trigger('mousedown');
ok('clicking a mounted drive unmounts that ID',
   calls.some(c => c[1] === 'command' && /^mount:0\t\|/.test(c[2])), JSON.stringify(calls));
calls.length = 0;
icon.find('.asr10-dialog .asr10-row').eq(1).trigger('mousedown');
ok('clicking a spare mounts it on the first free ID',
   calls.some(c => c[1] === 'command' && /^mount:1\t\/srv\/disks\/SPARE\.hd\|/.test(c[2])),
   JSON.stringify(calls));


// ---- making a new drive image
ev({ type: 'change', uri: 'x#driveDir', value: '/srv/disks' });
clickTitle('SCSI'); clickItem('New Drive Image');
const nd = icon.find('.asr10-dialog');
ok('the new drive dialog offers a name, a size and an ID',
   nd.find('input[type=text]').length === 1 && nd.find('input[type=number]').length === 1 &&
   nd.find('select').length === 1);
ok('ID 3 is not offered (it is the machine itself)',
   nd.find('select').find('option').filter((i,e)=>$(e).attr('value')==='3').length === 0);
calls.length = 0;
nd.find('button').trigger('mousedown');
const made = calls.find(c => c[1] === 'command' && c[2].indexOf('newdrive:') === 0);
ok('Create asks for the image with its ID, size and full path',
   !!made && /^newdrive:\d+:100\t\/srv\/disks\/NEWDRIVE\.hd\|/.test(made[2]),
   made ? made[2] : JSON.stringify(calls));
// Read it back exactly as asr10_lv2.cpp does - id, then size, then a tab and the path.
// The two numbers were swapped there while this file only checked the text, so a 100 MB
// drive on ID 1 became a 1 MB drive on ID 100 and the host silently refused it.
if (made) {
  const body = made[2].slice('newdrive:'.length, made[2].lastIndexOf('|'));
  const id = parseInt(body, 10);
  const mb = parseInt(body.slice(body.indexOf(':') + 1), 10);
  const path = body.slice(body.indexOf('\t') + 1);
  ok('the plug-in reads a usable ID from it', id >= 0 && id < 8 && id !== 3, id);
  ok('the plug-in reads the size, not the ID', mb === 100, mb);
  ok('and the path survives, named as a hard disk', path === '/srv/disks/NEWDRIVE.hd', path);
}

// ---- View: colour and screen
clickTitle('View');
const colour = icon.find('.asr10-menus .asr10-item').filter((i, e) => $(e).text().indexOf('Colour') === 0);
ok('Colour has the nine choices from display_colours.h', colour.find('.asr10-item').length === 9,
   colour.find('.asr10-item').length);
ok('Screen: VFD is ticked to start with',
   icon.find('.asr10-menus .asr10-item').filter((i, e) => $(e).text().indexOf('Screen: VFD') >= 0)
       .find('.asr10-check').length === 1);

// ---- the panel's own buttons
calls.length = 0;
const btn = icon.find('.asr10-btn[data-code]').first();
ok('a panel button carries its panel code', btn.length === 1 && btn.attr('data-code') !== undefined);
ok('panel buttons are not MOD switch widgets (they would fire twice)',
   icon.find('.asr10-btn[mod-role]').length === 0, icon.find('.asr10-btn[mod-role]').length);
btn.trigger('mousedown'); $(document).trigger('mouseup');
const code = btn.attr('data-code');
ok('press sends a down event then an up event',
   calls.filter(c => c[1] === 'command').length === 2 &&
   calls[0][2].indexOf('btn:' + code + ':1|') === 0 &&
   calls[1][2].indexOf('btn:' + code + ':0|') === 0, JSON.stringify(calls));
// the bug that made buttons need two or three presses
calls.length = 0;
for (let i = 0; i < 3; i++) { btn.trigger('mousedown'); $(document).trigger('mouseup'); }
const vals = calls.filter(c => c[1] === 'command').map(c => c[2]);
ok('three presses send six events, all distinct',
   vals.length === 6 && new Set(vals).size === 6, vals.join(' '));
calls.length = 0;
icon.find('.asr10-btn[data-command=eject]').trigger('mousedown');
ok('the eject hotspot sends an eject event',
   calls.some(c => c[1] === 'command' && c[2].indexOf('eject|') === 0), JSON.stringify(calls));

// ---- instrument LEDs: ind1 is the red 'loaded' state, ind2 the selected one,
// two bits per instrument, 0 off / 1 on / 2 blinking
const inst = n => icon.find('.asr10-led[data-led="' + n + '"]');
ev({ type: 'change', symbol: 'ind1', value: 1 });        // instrument 1 loaded
ok('there are eight lamps, separate from the buttons',
   icon.find('.asr10-led').length === 8 && icon.find('.asr10-btn.lit-load').length === 0);
ok('a loaded instrument lights its lamp', inst(1).hasClass('lit-load'));
ok('its neighbour stays dark', !inst(2).hasClass('lit-load') && !inst(2).hasClass('lit-sel'));
ev({ type: 'change', symbol: 'ind1', value: 1 + (1 << 4) });   // 1 and 3 loaded
ok('the bits map to the right instruments',
   inst(3).hasClass('lit-load') && !inst(2).hasClass('lit-load'));
ev({ type: 'change', symbol: 'ind2', value: 1 });        // instrument 1 selected
ok('a selected instrument shows the selected colour, not the loaded one',
   inst(1).hasClass('lit-sel') && !inst(1).hasClass('lit-load'));
ev({ type: 'change', symbol: 'ind1', value: 0 });
ev({ type: 'change', symbol: 'ind2', value: 0 });
ok('clearing both turns the lamps off',
   !inst(1).hasClass('lit-load') && !inst(1).hasClass('lit-sel'));

// ---- Volume, Data Entry and the Input Level knob
ok('all three continuous controls are on the panel',
   icon.find('.asr10-slider[data-port=volume]').length === 1 &&
   icon.find('.asr10-slider[data-port=data]').length === 1 &&
   icon.find('.asr10-knob[data-port=input_level]').length === 1);
calls.length = 0;
const vol = icon.find('.asr10-slider[data-port=volume]');
vol[0].getBoundingClientRect = () => ({ top: 100, bottom: 200, height: 100, left: 0, right: 40, width: 40 });
vol.trigger($.Event('mousedown', { clientY: 100 }));   // the top of the track
$(document).trigger('mouseup.asr10s');
let v = calls.find(c => c[0] === 'port' && c[1] === 'volume');
ok('pressing the top of the track sends the maximum', v && Math.abs(v[2] - 1) < 0.001, JSON.stringify(calls));
calls.length = 0;
vol.trigger($.Event('mousedown', { clientY: 175 }));   // a quarter up
$(document).trigger('mouseup.asr10s');
v = calls.find(c => c[0] === 'port' && c[1] === 'volume');
ok('and part way up sends that fraction', v && Math.abs(v[2] - 0.25) < 0.001, v ? v[2] : 'none');
ok('the cap follows the value', vol.find('.asr10-cap').css('top') === '75%', vol.find('.asr10-cap').css('top'));
// the host moving a control moves the GUI too
ev({ type: 'change', symbol: 'data', value: 0.5 });
ok('a value from the host moves the cap',
   icon.find('.asr10-slider[data-port=data] .asr10-cap').css('top') === '50%');
calls.length = 0;
const knob = icon.find('.asr10-knob[data-port=input_level]');
ev({ type: 'change', symbol: 'input_level', value: 0.5 });
knob.trigger($.Event('mousedown', { clientY: 200 }));
$(document).trigger($.Event('mousemove.asr10s', { clientY: 140 }));  // 60px up
$(document).trigger('mouseup.asr10s');
const k = calls.filter(c => c[0] === 'port' && c[1] === 'input_level').pop();
ok('dragging the knob up raises the input level', k && k[2] > 0.5 && k[2] <= 1, k ? k[2] : 'none');
ok('the knob has a pointer again', knob.find('.asr10-pointer').length === 1);
ev({ type: 'change', symbol: 'input_level', value: 0 });
const lo = knob.find('.asr10-pointer').css('transform');
ev({ type: 'change', symbol: 'input_level', value: 1 });
const hi = knob.find('.asr10-pointer').css('transform');
ok('and it turns with the value', lo !== hi && /rotate/.test(lo) && /rotate/.test(hi), lo + ' / ' + hi);

// ---- the display carries the character and its attribute in one port value
ev({ type: 'change', symbol: 'disp01', value: 65 });                 // 'A', no attribute
{
  const st = icon.data('asr10');
  ok('the character is the low byte', st.chars[0] === 65, st.chars[0]);
  ok('no attribute means none set', (st.attr ? st.attr[0] : 0) === 0);
  ev({ type: 'change', symbol: 'disp02', value: 66 + (2 << 8) });    // 'B' + edit cursor
  ok('the attribute is the next byte', st.chars[1] === 66 && st.attr[1] === 2,
     st.chars[1] + '/' + st.attr[1]);
  ev({ type: 'change', symbol: 'disp03', value: 67 + (4 << 8) });    // 'C' + blinking
  ok('a blinking cell keeps its character', st.chars[2] === 67 && st.attr[2] === 4);
  ok('the port range reaches the packed values',
     require('fs').readFileSync(LV2 + '../asr10.ttl', 'utf8').includes('lv2:maximum 4095'));
}

// ---- the chip showing the device the machine is using
ev({ type: 'change', uri: 'x#scsiBus',
     value: 'cur\t6\n0\t/srv/disks/BIG.img\n6\t/srv/disks/NEWDRIVE.hd\n' });
let chip = icon.find('.asr10-chip');
ok('the bar shows the SCSI device in use', chip.length === 1 && /SCSI 6/.test(chip.text()), chip.text());
ok('with its name and kind', /HD/.test(chip.text()) && /NEWDRIVE/.test(chip.text()), chip.text());
ev({ type: 'change', uri: 'x#floppy', value: '/srv/floppies/TUTORIAL.img' });
ev({ type: 'change', uri: 'x#scsiBus', value: 'cur\tfd\n6\t/srv/disks/NEWDRIVE.hd\n' });
chip = icon.find('.asr10-chip');
ok('and switches to the floppy when the machine does',
   chip.length === 1 && /FLOPPY/.test(chip.text()) && /TUTORIAL/.test(chip.text()), chip.text());
ev({ type: 'change', uri: 'x#scsiBus', value: 'cur\t\n6\t/srv/disks/NEWDRIVE.hd\n' });
ok('and shows nothing before the machine has touched either',
   icon.find('.asr10-chip').length === 0);

// ---- the fast disk marker
ok('nothing is shown while fast disk access is off', icon.find('.asr10-fast').length === 0);
ev({ type: 'change', symbol: 'fast_disk', value: 1 });
ok('turning it on shows a marker in the bar', icon.find('.asr10-fast').length === 1);
ok('and the Settings item is ticked',
   (clickTitle('Settings'), icon.find('.asr10-menus .asr10-item')
      .filter((i, e) => $(e).text().indexOf('Fast disk') >= 0).find('.asr10-check').length === 1));
close_menu();
calls.length = 0;
icon.find('.asr10-fast').trigger('mousedown');
ok('clicking the marker turns it off again',
   calls.some(c => c[0] === 'port' && c[1] === 'fast_disk' && c[2] === 0), JSON.stringify(calls));
ev({ type: 'change', symbol: 'fast_disk', value: 0 });
ok('and then it is gone', icon.find('.asr10-fast').length === 0);

// ---- the Power switch: held, not tapped
const pw = icon.find('.asr10-power');
ok('the panel has a Power switch', pw.length === 1);
calls.length = 0;
pw.trigger('mousedown'); $(document).trigger('mouseup');     // a tap
ok('a tap does not restart the machine',
   !calls.some(c => c[1] === 'command' && c[2].indexOf('reset|') === 0), JSON.stringify(calls));
calls.length = 0;
pw.trigger('mousedown');
await new Promise(r => setTimeout(r, 1150));
ok('holding it a second does',
   calls.some(c => c[1] === 'command' && c[2].indexOf('reset|') === 0), JSON.stringify(calls));
$(document).trigger('mouseup');

// ---- status line
ev({ type: 'change', uri: 'x#status', value: 'Saved slot 3' });
ok('the status line shows what the plug-in reported',
   icon.find('.asr10-status').text() === 'Saved slot 3', icon.find('.asr10-status').text());

console.log(fails ? `\n${fails} FAILED` : '\nall passed');
  process.exit(fails ? 1 : 0);
})();
