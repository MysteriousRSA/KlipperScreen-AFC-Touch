// Execute the inline simulator against a tiny event/log surface. No browser or network.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const html = fs.readFileSync(path.join(__dirname, "../preview/index.html"), "utf8");
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];

function preview(search) {
  const nodes = new Map();
  const commands = [];
  const timers = new Map();
  let timerId = 0;
  const element = id => {
    if (!nodes.has(id)) nodes.set(id, {
      style: {}, classList: {toggle() {}}, querySelectorAll: () => [],
      prepend: line => commands.push(line.innerHTML.match(/class="cmd">([^<]+)/)[1]),
    });
    return nodes.get(id);
  };
  const document = {
    getElementById: element, querySelectorAll: () => [], createElement: () => ({}),
  };
  const {sim, render, applyScenario, applyTopology, topoPreset} = vm.runInNewContext(script + "\n;({sim, render, applyScenario, applyTopology, topoPreset})", {
    document, location: {search}, URLSearchParams,
    setTimeout(fn) { timers.set(++timerId, fn); return timerId; },
    clearTimeout(id) { timers.delete(id); },
  });
  commands.length = 0;
  function fire(id) {
    const cb = timers.get(id);
    timers.delete(id);
    if (cb) cb();
  }
  return {sim, render, applyScenario, applyTopology, topoPreset, fire, commands, element, click: id => element(id).onclick(), root: element("afcRoot")};
}

test("maintenance navigates without dispatch and confirms only a matching action", () => {
  const {click, sim, commands, root, element} = preview("?settings=tools&scenario=unloaded&lanes=8");
  click("diagnosticsTools");
  assert.match(root.innerHTML, /Prep.*Load/);
  click("ksBackBtn");
  click("laneTools");
  click("feed");
  click("nextLane");
  click("feed");
  click("distance");
  element("customValue").value = "9999";
  click("applyValue");
  assert.equal(sim.subpage, "value");
  element("customValue").value = "13";
  click("applyValue");
  click("retract");
  assert.deepEqual(commands, []);
  click("retract");
  assert.deepEqual(commands, ["LANE_MOVE LANE=lane2 DISTANCE=-13"]);
  click("T4");
  click("T4");
  assert.equal(sim.lanes[1].tool, "T4");
  assert.equal(sim.lanes[4].tool, "T1");
});

test("recovery and utilities require confirmation and respect motion locks", () => {
  const {click, sim, commands} = preview("?settings=tools&scenario=unloaded");
  click("recoveryTools");
  click("set");
  click("set");
  click("unset");
  click("unset");
  click("ksBackBtn");
  click("utilitiesTools");
  click("led");
  click("led");
  click("purge");
  sim.isPrinting = true;
  click("purge");
  assert.deepEqual(commands, ["SET_LANE_LOADED LANE=lane1", "UNSET_LANE_LOADED", "TURN_OFF_AFC_LED"]);
});

test("custom spool fields validate, send single edits and stage new spool values", () => {
  for (const page of ["edit", "new_spool"]) {
    const {element, click, commands} = preview("?lane=lane1&" + page + "=1");
    for (const [key, value] of [["weight", "762"], ["color", "0,128,255"], ["material", "pa-cf"]]) {
      click("custom" + key);
      element("customValue").value = "1\nG28";
      click("applyValue");
      element("customValue").value = value;
      click("applyValue");
    }
    assert.deepEqual(commands, page === "edit" ? ["SET_WEIGHT LANE=lane1 WEIGHT=762",
      "SET_COLOR LANE=lane1 COLOR=0080FF", "SET_MATERIAL LANE=lane1 MATERIAL=PA-CF"] : []);
  }
});

test("diagnostics distinguish prep, load and unavailable signals", () => {
  const {root, render, sim, commands} = preview("?settings=tools&tool=diagnostics");
  sim.lanes[0].load = false;
  render();
  assert.match(root.innerHTML, /Lane 1<\/span><span[^>]+>Yes<\/span><span[^>]+>No/);
  sim.available = false;
  render();
  assert.doesNotMatch(root.innerHTML, /Trailing|Yes/);
  assert.match(root.innerHTML, /Waiting for printer/);
  assert.deepEqual(commands, []);
});

test("a different tool owner or active print invalidates a pending swap", () => {
  const {click, render, sim, commands} = preview("?settings=tools&tool=lane&scenario=unloaded");
  click("T1");
  [sim.lanes[1].tool, sim.lanes[2].tool] = ["T2", "T1"];
  render();
  click("T1");
  sim.isPrinting = true;
  render();
  sim.isPrinting = false;
  render();
  click("T1");
  assert.deepEqual(commands, []);
  click("T1");
  assert.deepEqual(commands, ["SET_MAP LANE=lane1 MAP=T1"]);
});

test("RGB sliders preview color locally until Apply", () => {
  const {element, click, commands, sim} = preview("?lane=lane2&edit=1&custom=color");
  assert.equal(sim.subpage, "value");
  element("rgbR").value = "0";
  element("rgbG").value = "65";
  element("rgbB").value = "254";
  element("rgbB").oninput();
  assert.equal(element("customValue").value, "#0041FE");
  assert.deepEqual(commands, []);
  click("applyValue");
  assert.deepEqual(commands, ["SET_COLOR LANE=lane2 COLOR=0041FE"]);
});

test("settings change the picker, insert prompt and animation controls without printer commands", () => {
  const {sim, click, commands, root} = preview("?settings=1&lanes=8");
  click("iconauto");
  assert.equal(sim.iconStyle, "auto");
  click("icontoolhead");
  assert.equal(sim.iconStyle, "toolhead");
  click("iconspool");
  assert.equal(sim.iconStyle, "spool");
  click("animauto");
  assert.equal(sim.animationMode, "auto");
  click("animoff");
  assert.equal(sim.animations, false);
  click("filamentTab");
  click("filterRecent");
  click("promptOff");
  assert.equal(sim.spoolFilter, "RECENT");
  assert.deepEqual(commands, []);
  click("ksBackBtn");
  click("simInsertSpoolBtn");
  assert.equal(sim.subpage, "overview");
  click("openSettingsBtn");
  click("filamentTab");
  click("promptOn");
  click("ksBackBtn");
  click("simInsertSpoolBtn");
  assert.equal(sim.subpage, "spoolman");
  assert.match(root.innerHTML, /afc-filter-active" data-mat="RECENT"/);
});

test("smart mode waits for two taps and sensor status in both directions", () => {
  const {sim, click, commands, fire, root} = preview("?settings=filament&lanes=8");
  click("smartOn");
  assert.match(root.innerHTML, /Tap Again/);
  click("nozzleTab");
  click("filamentTab");
  click("smartOn");
  fire(sim.confirmTimer);
  assert.deepEqual(commands, []);
  for (const id of ["smartOn", "smartOff"]) {
    const previous = sim.smart;
    click(id);
    click(id);
    click(id);
    assert.equal(sim.smart, previous);
    assert.match(root.innerHTML, /Waiting for Kalico/);
    fire(sim.smartPending);
    assert.equal(sim.smart, !previous);
  }
  assert.deepEqual(commands, [1, 0].map(n => `SET_FILAMENT_SENSOR SENSOR=toolhead_sensor SMART=${n}`));
});

test("smart mode respects unavailable sensors and printer state", () => {
  assert.doesNotMatch(preview("?settings=filament&smart=unsupported").root.innerHTML, /smartOn/);
  for (const scenario of ["offline", "printing", "busy", "error"]) {
    const {click, commands, root} = preview(`?settings=filament&scenario=${scenario}`);
    click("smartOn");
    click("smartOn");
    assert.match(root.innerHTML, /id="smartOn"[^>]*disabled/);
    assert.deepEqual(commands, []);
  }
});

test("the nozzle target changes only after a completed manual unload", () => {
  for (const [choice, target] of [["keep", null], ["last", null], ["off", 0], ["standby", 155]]) {
    const {sim, click, commands, fire} = preview("?settings=nozzle");
    click("unload" + choice);
    if (choice === "standby") click("standbyPlus");
    click("ksBackBtn");
    click("quickActionBtn");
    assert.deepEqual(commands, []);
    click("quickActionBtn");
    assert.deepEqual(commands, ["TOOL_UNLOAD"]);
    fire(sim.motionTimer);
    assert.equal(sim.nozzleTarget, target ?? 215);
    assert.deepEqual(commands.slice(1), target === null ? [] :
      [`SET_HEATER_TEMPERATURE HEATER=extruder TARGET=${target}`]);
  }
});

test("unload never raises the target or cools during a print or interrupted operation", () => {
  for (const change of [{nozzleTarget: 0}, {nozzleTarget: 120}, {nozzleTemp: 120},
                        {isPrinting: true}, {errorState: true}, {afterUnload: "keep"}]) {
    const {sim, click, commands, fire} = preview("?lane=lane2&after_unload=standby");
    click("primaryBtn");
    click("primaryBtn");
    Object.assign(sim, change);
    fire(sim.motionTimer);
    assert.deepEqual(commands, ["TOOL_UNLOAD"]);
  }
});

test("last load uses the nozzle target recorded when the lane finished loading", () => {
  const {sim, click, commands, fire} = preview("?scenario=unloaded&lane=lane1&after_unload=last");
  click("primaryBtn");
  fire(sim.motionTimer);
  sim.nozzleTemp = sim.nozzleTarget = 235;
  click("primaryBtn");
  click("primaryBtn");
  fire(sim.motionTimer);
  assert.deepEqual(commands, ["CHANGE_TOOL LANE=lane1", "TOOL_UNLOAD",
    "SET_HEATER_TEMPERATURE HEATER=extruder TARGET=210"]);
});

test("bypass requires two taps each way and waits for status before dimming lanes", () => {
  const {sim, render, fire, commands, click, root} = preview("?scenario=unloaded&lanes=8");
  const before = JSON.stringify(sim.lanes);
  click("bypassBtn");
  assert.match(root.innerHTML, /Enable bypass\?/);
  assert.match(root.innerHTML, />Tap Again<\/button>/);
  assert.doesNotMatch(root.innerHTML, /id="quickActionBtn"/);
  fire(sim.confirmTimer);
  assert.doesNotMatch(root.innerHTML, /aria-label="Prep"/);
  assert.doesNotMatch(root.innerHTML, /id="quickActionBtn"/);
  click("bypassBtn");
  assert.deepEqual(commands, []);
  click("bypassBtn");
  click("bypassBtn");
  assert.equal(sim.bypassActive, false);
  assert.match(root.innerHTML, /Waiting…/);
  fire(sim.bypassPending);
  assert.equal(sim.scenario, "bypass");
  assert.match(root.innerHTML, /dimmed/);
  assert.match(root.innerHTML, /BYPASS ACTIVE/);
  click("dismissBypassBtn");
  render();
  assert.doesNotMatch(root.innerHTML, /BYPASS ACTIVE/);
  assert.match(root.innerHTML, /Bypass On/);
  click("bypassBtn");
  assert.match(root.innerHTML, /Remove filament first/);
  fire(sim.confirmTimer);
  assert.match(root.innerHTML, /Bypass On/);
  click("bypassBtn");
  assert.match(root.innerHTML, /Use AFC/);
  assert.deepEqual(commands, ["SET_FILAMENT_SENSOR SENSOR=virtual_bypass ENABLE=1"]);
  click("bypassBtn");
  assert.equal(sim.bypassActive, true);
  fire(sim.bypassPending);
  assert.equal(sim.scenario, "unloaded");
  assert.match(root.innerHTML, /Bypass Off/);
  assert.equal(JSON.stringify(sim.lanes), before);
  assert.deepEqual(commands, [1, 0].map(n => `SET_FILAMENT_SENSOR SENSOR=virtual_bypass ENABLE=${n}`));
});

test("the bypass banner is one dismissible control for both types of bypass", () => {
  for (const scenario of ["bypass", "physical"]) {
    const {sim, click, commands, root} = preview(`?scenario=${scenario}&lanes=8&w=320&h=480&pt=16`);
    assert.match(root.innerHTML, /id="dismissBypassBtn" aria-label="BYPASS ACTIVE Edit spools"/);
    assert.match(root.innerHTML, /class="afc-bypass-caption">Manual feed/);
    assert.match(root.innerHTML, /class="afc-bypass-edit">[\s\S]*?Edit spools/);
    click("dismissBypassBtn");
    assert.doesNotMatch(root.innerHTML, /id="dismissBypassBtn"/);
    assert.equal(sim.bypassActive, true);
    assert.deepEqual(commands, []);
  }
});

test("bypass keeps spool editing available without lane motion or heat", () => {
  const {sim, render, commands, click, root} = preview("?scenario=bypass&lane=lane1&lanes=8");
  sim.nozzleCold = true;
  render();
  assert.match(root.innerHTML, /id="primaryBtn" disabled/);
  assert.match(root.innerHTML, /id="secondaryBtn" disabled/);
  assert.doesNotMatch(root.innerHTML, /id="preheat|id="openSpoolmanBtn" disabled/);
  click("primaryBtn");
  click("secondaryBtn");
  click("secondaryBtn");
  click("openEditBtn");
  assert.equal(sim.subpage, "edit");
  assert.deepEqual(commands, []);
});

test("loaded, busy, printing and physical configurations cannot toggle", () => {
  const {sim, applyScenario, click, commands, root} = preview("");
  for (const scenario of ["normal", "printing", "busy", "error"]) {
    applyScenario(scenario);
    if (scenario === "printing") assert.doesNotMatch(root.innerHTML, /id="bypassBtn"/);
    else assert.match(root.innerHTML, /id="bypassBtn"[^>]+disabled/);
    click("bypassBtn");
    sim.lanes.forEach(l => l.active = false);
    if (scenario !== "normal") click("bypassBtn");
  }
  applyScenario("physical");
  assert.doesNotMatch(root.innerHTML, /id="bypassBtn"/);
  click("bypassBtn"); // A stale handler must also be harmless.
  assert.deepEqual(commands, []);
});

test("changing scenario cancels pending switch updates", () => {
  const {sim, applyScenario, click, fire} = preview("?scenario=unloaded");
  click("bypassBtn");
  click("bypassBtn");
  const timer = sim.bypassPending;
  assert.ok(timer);
  applyScenario("normal");
  fire(timer);
  assert.equal(sim.bypassActive, false);
  assert.equal(sim.lanes[1].active, true);
});

test("overview hides Prep when unloaded and Unload needs confirmation", () => {
  const {root, commands, click, applyScenario} = preview("?scenario=unloaded&lanes=8");
  assert.doesNotMatch(root.innerHTML, /id="quickActionBtn"/);
  assert.doesNotMatch(root.innerHTML, /aria-label="Prep"/);
  applyScenario("normal");
  assert.match(root.innerHTML, /id="quickActionBtn"[^>]*aria-label="Unload" title="Unload Toolhead"><svg/);
  click("quickActionBtn");
  assert.match(root.innerHTML, /Unload Lane 2\?/);
  assert.match(root.innerHTML, /id="quickActionBtn"[^>]*>Tap Again<\/button>/);
  assert.deepEqual(commands, []);
  click("quickActionBtn");
  assert.deepEqual(commands, ["TOOL_UNLOAD"]);
});

test("large text on small screens keeps the lane number in the unload prompt", () => {
  const {root, click, sim, fire, commands} = preview("?w=480&h=400&lanes=8&pt=18&hc=1&scenario=normal");
  click("quickActionBtn");
  assert.match(root.innerHTML, /Unload L2\?/);
  assert.doesNotMatch(root.innerHTML, /id="bypassBtn"/);
  fire(sim.confirmTimer);
  assert.match(root.innerHTML, /id="bypassBtn"/);
  assert.match(root.innerHTML, /aria-label="Unload"/);
  assert.deepEqual(commands, []);
});

test("the unload icon respects printing and preserves the fault on a loaded lane", () => {
  const {root, commands, click, applyScenario, sim, fire} = preview("?w=480&h=272&lanes=8&scenario=printing");
  assert.doesNotMatch(root.innerHTML, /id="quickActionBtn"/);
  assert.match(root.innerHTML, /12\/48/);
  applyScenario("error");
  assert.match(root.innerHTML, /aria-label="Unload"[^>]*><svg/);
  click("quickActionBtn");
  assert.match(root.innerHTML, /Jam L2/);
  assert.match(root.innerHTML, />Tap Again<\/button>/);
  fire(sim.confirmTimer);
  assert.match(root.innerHTML, /aria-label="Unload"[^>]*><svg/);
  assert.deepEqual(commands, []);
});

test("a previous unload cannot reset a newly selected Busy scenario", () => {
  const {sim, applyScenario, click, fire, root} = preview("");
  click("quickActionBtn");
  click("quickActionBtn");
  assert.match(sim.busyStage, /Unloading/);
  const previous = sim.motionTimer;
  assert.ok(previous);
  applyScenario("busy");
  fire(previous);
  assert.match(sim.busyStage, /Loading Lane 3/);
  assert.match(root.innerHTML, /id="quickActionBtn" disabled/);
});

test("compact headers identify the print or jam even on another lane page", () => {
  for (const size of ["w=320&h=480", "w=480&h=272", "w=480&h=400"]) {
    const {sim, applyScenario, click, root} = preview(`?${size}&pt=14&hc=1&lanes=8&scenario=printing`);
    click("nextPageBtn");
    assert.match(root.innerHTML, /afc-header-text"[^>]*>Print L2\n12\/48</);
    applyScenario("error");
    assert.equal(sim.currentPage, 0);
    click("nextPageBtn");
    assert.match(root.innerHTML, /afc-header-text"[^>]*>[^<]*jam[^<]*L2</i);
    assert.match(root.innerHTML, /check hub sensor/);
  }
});

test("stacked lanes line up when weight is missing without inventing a reading", () => {
  const {sim, render, root} = preview("?w=800&h=320&lanes=4&layout=vertical&scenario=normal");
  assert.match(root.innerHTML, /afc-lane-weight">840g/);
  assert.match(root.innerHTML, /No Filament<\/span>\s*<span class="afc-lane-weight" aria-hidden="true">/);
  for (const lane of sim.lanes) lane.weight = null;
  render();
  assert.doesNotMatch(root.innerHTML, /afc-lane-weight/);
});

test("the compact spool picker keeps the lane number beside its controls", () => {
  for (const width of [320, 480, 800]) {
    const {root} = preview(`?w=${width}&h=400&lane=lane2&spoolman=1&pt=18&hc=1`);
    assert.match(root.innerHTML, /afc-spool-header/);
    assert.match(root.innerHTML, width < 560 ? />Lane 2<\/div>/ : />Spools · Lane 2<\/div>/);
    assert.match(root.innerHTML, /Clear removes the spool ID/);
  }
});

test("tight cards keep full print badges and short screens page by row", () => {
  for (const pt of [12, 14, 16, 18]) {
    const {root} = preview(`?w=480&h=400&layout=vertical&pt=${pt}&lanes=8&scenario=printing&hc=1`);
    assert.equal(root.innerHTML.match(/afc-tight-card/g).length, 4);
    assert.match(root.innerHTML, /✓ LOADED/);
    assert.match(root.innerHTML, /→ UP NEXT/);
    const short = preview(`?w=320&h=240&layout=grid&pt=${pt}&lanes=8`);
    assert.equal(short.root.innerHTML.match(/data-lane=/g).length, 2);
    short.click("nextPageBtn");
    assert.match(short.root.innerHTML, /data-lane="lane3"/);
  }
});

test("narrow lane cards reserve space for badges and multi-unit labels", () => {
  const {root} = preview("?w=480&h=800&layout=vertical&pt=18&lanes=8&scenario=printing");
  assert.match(root.innerHTML, /afc-tight-card/);
  assert.match(root.innerHTML, /afc-stack-unit/);
  assert.match(root.innerHTML, /afc-lane-unit">Turtle 1/);
  const portrait = preview("?w=320&h=480&pt=16&lanes=8");
  assert.match(portrait.root.innerHTML, /afc-title-unit/);
  assert.match(portrait.root.innerHTML, /afc-lane-title">Lane 1<\/span>\s*<span class="afc-lane-unit">Turtle 1/);
  portrait.click("openSettingsBtn");
  assert.match(portrait.root.innerHTML, /afc-choice-current" id="size16"\s+aria-pressed="true"/);
});

test("compact headers use an accessible arrow and make room for confirmation", () => {
  for (const size of ["w=320&h=240", "w=480&h=272"]) {
    const {sim, click, fire, root} = preview(`?lanes=8&scenario=unloaded&pt=18&${size}`);
    assert.match(root.innerHTML, /id="bypassBtn" aria-label="Bypass Off"[^>]*><svg/);
    assert.match(root.innerHTML, /id="nextPageBtn"/);
    click("bypassBtn");
    assert.doesNotMatch(root.innerHTML, /id="nextPageBtn"/);
    assert.match(root.innerHTML, />Tap Again<\/button>/);
    click("bypassBtn");
    fire(sim.bypassPending);
    assert.match(root.innerHTML, /id="bypassBtn" aria-label="Bypass On"[^>]*><svg/);
    click("bypassBtn");
    assert.match(root.innerHTML, />Use AFC<\/button>/);
    assert.doesNotMatch(root.innerHTML, /id="nextPageBtn"/);
    fire(sim.confirmTimer);
    assert.match(root.innerHTML, /id="nextPageBtn"/);
  }
  const {root} = preview("?scenario=bypass&lane=lane2&lanes=8&w=480&h=272&pt=18");
  assert.match(root.innerHTML, /afc-action-box short/);
});

test("compact eight-lane pager wraps, wide screens keep both arrows", () => {
  const {sim, render, click, root} = preview("?lanes=8&w=480&h=272");
  assert.match(root.innerHTML, /1\/2 ▶/);
  assert.doesNotMatch(root.innerHTML, /id="prevPageBtn"/);
  click("nextPageBtn");
  assert.match(root.innerHTML, /Lane 5/);
  click("nextPageBtn");
  assert.equal(sim.currentPage, 0);
  sim.width = 800;
  render();
  assert.match(root.innerHTML, /id="prevPageBtn"/);
});

test("loaded lane requires confirmation and cannot eject", () => {
  const {commands, click, root} = preview("?lane=lane2");
  assert.match(root.innerHTML, /Unload First/);
  click("secondaryBtn");
  click("secondaryBtn");
  click("primaryBtn");
  assert.deepEqual(commands, []);
  click("primaryBtn");
  assert.deepEqual(commands, ["TOOL_UNLOAD"]);
});

test("changing the header action cancels consent", () => {
  const {sim, render, commands, click} = preview("");
  click("quickActionBtn");
  sim.lanes[1].active = false;
  sim.errorState = true;
  render();
  click("quickActionBtn");
  assert.deepEqual(commands, []);
  click("quickActionBtn");
  assert.deepEqual(commands, ["RESET_FAILURE"]);
});

test("clear omits the ID and removes the metadata", () => {
  const {sim, commands, click} = preview("?lane=lane1&spoolman=1");
  click("spoolClearBtn");
  assert.deepEqual(commands, ["SET_SPOOL_ID LANE=lane1"]);
  assert.equal(sim.lanes[0].spoolId, null);
  assert.equal(sim.lanes[0].weight, 0);
});

test("new spool preserves current material and weight, heat target stays capped", () => {
  const {sim, render, commands, click, root} = preview("?lane=lane1&spoolman=1");
  Object.assign(sim.lanes[0], {material: "PEEK", temp: 390, bedTemp: 0});
  click("spoolNewBtn");
  assert.match(root.innerHTML, /840 g/);
  assert.equal(sim.newExtruderTemp, 390);
  assert.equal(sim.newBedTemp, 0);
  sim.nozzleCold = true;
  sim.subpage = "detail";
  render();
  assert.match(root.innerHTML, /Heat Nozzle to 320°C/);
  click("preheatBtn");
  assert.deepEqual(commands, ["M104 S320"]);
});

test("hybrid scenario shows filter pills, standalone Dock/Pick Up, and virtual tool_start", () => {
  const {root, sim, render, click, commands} = preview("?w=800&h=480&scenario=hybrid");
  assert.match(root.innerHTML, /data-hybrid-filter="all"/);
  assert.match(root.innerHTML, /data-hybrid-filter="units"/);
  assert.match(root.innerHTML, /data-hybrid-filter="toolheads"/);
  assert.match(root.innerHTML, /aria-label="Dock"/);
  sim.hybridFilter = "toolheads";
  render();
  assert.match(root.innerHTML, /data-lane="lane5"/);
  assert.doesNotMatch(root.innerHTML, /data-lane="lane1"/);
  sim.selectedLane = "lane5";
  sim.subpage = "detail";
  render();
  assert.match(root.innerHTML, /Dock Tool/);
  sim.selectedLane = "lane1";
  render();
  assert.match(root.innerHTML, /Load to Toolhead/);
  sim.subpage = "settings";
  sim.settingsTab = "tools";
  render();
  click("recoveryTools");
  sim.toolLane = 4; // lane5 (standalone virtual tool_start)
  render();
  assert.match(root.innerHTML, /Filament present/);
  assert.match(root.innerHTML, /Filament absent/);
  assert.deepEqual(commands, []);
});

test("multi_mmu scenario groups arbitrary lanes per unit/tool and offers Dock Tool", () => {
  const {root, sim, render, click, commands} = preview("?w=800&h=480&scenario=multi_mmu");
  assert.match(root.innerHTML, /All \(7\)/);
  assert.match(root.innerHTML, /Turtle 1 \(4\)/);
  assert.match(root.innerHTML, /NightOwl \(2\)/);
  assert.match(root.innerHTML, /Toolheads \(1\)/);
  sim.hybridFilter = "eu:extruder1|NightOwl";
  render();
  assert.match(root.innerHTML, /data-lane="lane5"/);
  assert.doesNotMatch(root.innerHTML, /data-lane="lane1"/);
  sim.selectedLane = "lane5";
  sim.subpage = "detail";
  render();
  assert.match(root.innerHTML, /Unload Toolhead/);
  assert.match(root.innerHTML, /Dock Tool/);
  click("secondaryBtn");
  assert.deepEqual(commands, []);
  assert.match(root.innerHTML, /Tap Again to Dock/);
  click("secondaryBtn");
  assert.deepEqual(commands, ["AFC_UNSELECT_TOOL"]);
});

test("18-lane mega scenario shows 6 scrollable pills with active/next prefixes", () => {
  const {root, sim, render} = preview("?w=800&h=480&scenario=mega");
  assert.match(root.innerHTML, /All \(18\)/);
  assert.match(root.innerHTML, /→ BT-554 \(4\)/);
  assert.match(root.innerHTML, /● ViViD \(4\)/);
  assert.match(root.innerHTML, /ACE \(4\)/);
  assert.match(root.innerHTML, /AMS \(4\)/);
  assert.match(root.innerHTML, /Toolheads \(2\)/);
  sim.hybridFilter = "eu:extruder2|ViViD";
  render();
  assert.match(root.innerHTML, /data-lane="lane9"/);
  assert.match(root.innerHTML, /data-lane="lane12"/);
  assert.doesNotMatch(root.innerHTML, /data-lane="lane1"/);
  assert.doesNotMatch(root.innerHTML, /id="prevPageBtn"/);
});

test("pipe builder applyTopology adapts screen for multiple MMUs per tool and unpiped heads", () => {
  const {root, sim, applyTopology, topoPreset} = preview("?w=800&h=480");
  // Two MMUs piped to extruder (4 + 2) + one unpiped standalone head (extruder1) = 7 lanes.
  applyTopology({
    mmus: [
      { id: "m1", name: "BT-554", lanes: 4, color: "#E53935" },
      { id: "m2", name: "NightOwl", lanes: 2, color: "#00ACC1" },
    ],
    tools: [
      { id: "t0", extruder: "extruder" },
      { id: "t1", extruder: "extruder1" },
    ],
    pipes: [
      { mmuId: "m1", toolId: "t0" },
      { mmuId: "m2", toolId: "t0" },
    ],
    shuttleToolId: "t0",
  });
  assert.equal(sim.lanes.length, 7);
  assert.match(root.innerHTML, /All \(7\)/);
  assert.match(root.innerHTML, /● BT-554 \(4\)/);
  assert.match(root.innerHTML, /NightOwl \(2\)/);
  assert.match(root.innerHTML, /Toolheads \(1\)/);

  // Disconnecting both MMUs flips both tools to standalone (no filter bar).
  applyTopology({
    mmus: [{ id: "m1", name: "BT-554", lanes: 4, color: "#E53935" }],
    tools: [{ id: "t0", extruder: "extruder" }, { id: "t1", extruder: "extruder1" }],
    pipes: [],
    shuttleToolId: "t1",
  });
  assert.equal(sim.lanes.length, 2);
  assert.equal(sim.lanes.every(l => l.isStandalone), true);
  assert.doesNotMatch(root.innerHTML, /data-hybrid-filter=/);

  // Mega preset builds 18 lanes across 6 groups with active/next pill badges.
  applyTopology(topoPreset("mega"));
  assert.equal(sim.lanes.length, 18);
  assert.match(root.innerHTML, /All \(18\)/);
  assert.match(root.innerHTML, /● ViViD \(4\)/);
  assert.match(root.innerHTML, /→ BT-554 \(4\)/);
});

test("loading and unloading in multi-MMU/custom_topology preserves scenario and targets lane heater", () => {
  const {sim, fire, click, render, commands} = preview("?w=800&h=480&scenario=multi_mmu");
  sim.afterUnload = "standby";
  sim.standbyTemp = 150;
  // Load lane2 (extruder) while lane5 (extruder1) is on shuttle -> preserves multi_mmu, docks lane5, sets lane2 on_shuttle.
  sim.selectedLane = "lane2";
  sim.subpage = "detail";
  render();
  click("primaryBtn");
  fire(sim.motionTimer);
  assert.equal(sim.scenario, "multi_mmu");
  assert.equal(sim.lanes.find(l => l.name === "lane2").status, "on_shuttle");
  assert.equal(sim.lanes.find(l => l.name === "lane5").status, "docked");

  // Unload lane2 -> preserves multi_mmu and cools extruder. Switch to lane5 on extruder1 -> cools extruder1.
  click("primaryBtn");
  click("primaryBtn");
  fire(sim.motionTimer);
  assert.equal(sim.scenario, "multi_mmu");
  assert.equal(commands.at(-1), "SET_HEATER_TEMPERATURE HEATER=extruder TARGET=150");
  sim.selectedLane = "lane5";
  render();
  click("primaryBtn");
  fire(sim.motionTimer);
  click("primaryBtn");
  click("primaryBtn");
  fire(sim.motionTimer);
  assert.equal(sim.scenario, "multi_mmu");
  assert.equal(commands.at(-1), "SET_HEATER_TEMPERATURE HEATER=extruder1 TARGET=150");
});

test("spoolman sort/vendor chips cycle cleanly and Print & Match maps then starts", () => {
  const {sim, render, click, root, commands} = preview("?lane=lane2&spoolman=1");
  assert.match(root.innerHTML, /Sort: ID/);
  assert.match(root.innerHTML, /Brand: All/);
  click("spoolSortBtn");
  assert.equal(sim.spoolSort, "weight");
  assert.match(root.innerHTML, /Sort: Weight/);
  click("spoolVendorBtn");
  assert.notEqual(sim.spoolVendor, "ALL");

  // Open Print & Match from Tools tab.
  sim.selectedLane = null;
  sim.subpage = "settings";
  sim.settingsTab = "tools";
  render();
  click("openPrintMatchBtn");
  assert.equal(sim.subpage, "print_match");
  assert.equal(sim.pmMode, "files");
  assert.match(root.innerHTML, /Voron_Cube_2color/);

  // Select the first gcode file, arm with 1st tap, confirm with 2nd tap.
  click("pmFile0");
  assert.equal(sim.pmMode, "match");
  click("pmStartBtn");
  assert.equal(sim.pmArmed, true);
  assert.deepEqual(commands, ["WS server.files.metadata"]);
  click("pmStartBtn");
  assert.equal(sim.subpage, "overview");
  assert.ok(commands.includes("WS printer.print.start"));
});
