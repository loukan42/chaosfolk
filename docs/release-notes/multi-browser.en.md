# Test in Chromium, Firefox and WebKit

A downstream derivative of Chaosfolk added a multi-browser mode after a field test. This change
brings it back into the engine. Until now one session kept a single browser for every simulated user,
and only `replay`, `regression run` and `visual capture` could switch engine, by hand.

## What you can now do

- **Spread the users across browsers.** `chaosfolk draw --browsers chromium,firefox,webkit` gives each
  drawn user an engine, in equal parts, in an order taken from the seed. The sheet names the browser and
  the engine opens that user in it. Without the option the same seed draws exactly what it drew before.
- **Replay a journey in every browser.** `chaosfolk browsers scenario.json --browsers
  chromium,firefox,webkit --devices desktop,mobile` replays the same path without a model, with a
  screenshot and an overflow measurement after each step, and compares each browser with the first one.
  A different verdict, a JavaScript error seen in one engine only or a page that overflows is a gap.
  The report gets a **Browsers** section with the verdict table and the screenshots of each gap.
- **Keep the browser where a defect was seen.** `extract` records the user's browser in the scenario,
  `replay` and `regression export` reuse it, so a defect seen in Firefox is replayed in Firefox.
  `--channel` still forces one browser.
- **Install the engines you need.** `chaosfolk install-browser firefox webkit` (Chromium stays the
  default) and `chaosfolk check` lists the three engines. A missing Firefox or WebKit does not fail the
  check: it only serves these options.

## What changes under the hood

- Firefox refuses `is_mobile` (Playwright raises an error when the context opens): it keeps the size,
  touch and pixel density of a device. The phone user agent follows the engine, Firefox for Android or an
  iPhone for WebKit, so a page that reads it does not believe it sees Chrome.
- An engine that is not installed is an error, never a silent switch to Chromium.
- An exported regression test runs in the engine where its scenario was played, and
  `CHAOSFOLK_BROWSER` still overrides it.

## Limits

- WebKit approximates Safari. It does not replace a real iPhone or Mac.
- A gap is something to look at, not yet a defect: confirm it with `replay --times 3` in that browser.
- A coordinated scenario plays in one browser: `extract` refuses users who played in different ones.
- CI installs Chromium only, so the cases that open Firefox and WebKit are skipped there. They run
  where the three engines are installed (`chaosfolk install-browser chromium firefox webkit`).

Guide: [docs/browsers.md](../browsers.md). Tests: `tests/test_browsers.py`.
