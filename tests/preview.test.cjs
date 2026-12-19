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
  const {sim, render} = vm.runInNewContext(script + "\n;({sim, render})", {
    document, location: {search}, URLSearchParams, setTimeout: () => 1, clearTimeout() {},
  });
  commands.length = 0;
  return {sim, render, commands, click: id => element(id).onclick(), root: element("afcRoot")};
}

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
