"""#46: a replay card opens its displayed event, not the Nth event in storage.

Drive the shipped slider and card callbacks on synthetic data. Only the DOM,
person filter and detail view are stubs; the browser fixture in test_report_ui
still covers the actual rendering, focus and wiring.
"""
import json
from pathlib import Path
import shutil
import subprocess

from hypothesis import example, given, settings, strategies as st
import pytest


TEMPLATES = Path(__file__).resolve().parents[1] / "src" / "chaosfolk" / "templates"

PRELUDE = """
const window = globalThis, lang = 'en', people = [], peopleById = new Map(), findings = [];
const events = JSON.parse(process.argv[2]).map(([h, t], n) => ({h: 'h'+h, t, n, action: 'click'}));
const data = {journal: events}, ids = [...new Set(events.map(e => e.h))];
const array = x => x, t = array, seriesName = array, localImage = () => false, noop = () => {};
const appendReaction = noop, cancelAnimationFrame = noop;
const document = {querySelector: () => null, querySelectorAll: () => [], addEventListener: noop};
const node = () => ({
  children: [], dataset: {}, setAttribute: noop,
  append(...items) {this.children.push(...items);},
  replaceChildren() {this.children = [];},
  addEventListener(kind, callback) {this[kind] = callback;}
});
const controls = new Map();
function $(key) {
  if (!controls.has(key)) controls.set(key, node());
  return controls.get(key);
}
let selected, index, opened, renderMosaic;
function selectPerson(id) {selected = events.filter(e => e.h === id); index = 0; renderEvent();}
function renderEvent() {opened = selected[index]?.n;}
"""

CHECK = """
const start = Math.min(...events.map(e => e.t));
const times = [...new Set(events.map(e => e.t))].sort((a,b) => a-b);
const assert = require('node:assert/strict');
for (const at of [...times, ...times.slice().reverse()]) {
  $('#room-range').input({target: {value: at - start}});
  const cards = $('#mosaic').children;
  assert.deepEqual(cards.map(c => c.dataset.person), ids);
  for (const card of cards) {
    const expected = events.filter(e => e.h === card.dataset.person && e.t <= at).at(-1);
    if (!expected) continue;
    opened = undefined;
    card.click();
    assert.equal(opened, expected.n, 'card ' + card.dataset.person + ' at ' + at);
  }
}
"""


@settings(deadline=None, max_examples=16)
@example([(0, 1), (0, 0)])
@example([(0, 3), (1, 0), (0, 2), (0, 2)])
@given(st.lists(st.tuples(st.integers(0, 2), st.integers(0, 5)), min_size=1, max_size=32))
def test_report_card_selects_last_visible_recorded_event(rows):
    node = shutil.which("node")
    if not node:
        pytest.skip("Offline playback properties require Node.js")
    scripts = [(TEMPLATES / name).read_text(encoding="utf-8") for name in ("playback.js", "room.js")]
    result = subprocess.run([node, "-", json.dumps(rows)], input="\n".join([PRELUDE, *scripts, CHECK]),
                            encoding="utf-8", capture_output=True, timeout=10)
    assert result.returncode == 0, result.stderr
