# Several browsers: Chromium, Firefox and WebKit

Most defects are the same in every browser. A few are not: a button hidden by a missing
feature, a layout that overflows, a script that throws in one engine only. Two options cover
them without tripling the number of simulated users.

## Install the engines

```bash
chaosfolk install-browser firefox webkit   # Chromium alone is the default
chaosfolk check                            # lists Chromium, Firefox and WebKit
```

`check` reports a missing Firefox or WebKit without failing the session: they only serve the
options below. WebKit approximates Safari, it does not replace a real device.

## Spread the users across browsers

```bash
chaosfolk draw --count 6 --seed 42 --browsers chromium,firefox,webkit --objectives "..." --folder .horde/run
```

`draw --browsers` gives each drawn user a `navigateur` field (`chromium`, `firefox` or `webkit`;
`chrome` and `msedge` count as Chromium) in equal parts, in an order taken from the seed. It uses its
own random generator, so the same seed without the option draws exactly what it drew before. A sheet
names the browser, and the engine opens that user in it, starting the engine at the first request.
A user whose engine is missing is an error, never a silent switch to Chromium. You can also write
`"navigateur": "firefox"` in a hand-written user's file.

An engine only changes what the browser does. The phone user agent follows the engine (Firefox for
Android, an iPhone for WebKit) so a page that reads it does not believe it sees Chrome, and
Firefox keeps the size, touch and pixel density of a device but not `is_mobile`, which Playwright
refuses there.

The journal records the browser of each arrival. `extract` keeps it (journal, then sheet, then the
session), and `replay` and `regression export` use it: a defect seen in Firefox is replayed in
Firefox. `--channel` still forces one browser for every scenario. A coordinated scenario plays in one
browser, so `extract` refuses users who played in different ones.

## Replay a journey in each browser

```bash
chaosfolk browsers .horde/run/scenarios/p01.json --browsers chromium,firefox,webkit --devices desktop,mobile
```

Each scenario is replayed without a model in every browser and on every device, with a screenshot
and an overflow measurement at the start and after each step. The first available browser is the
reference. What differs from it is listed as a gap:

| Gap | Meaning |
| --- | --- |
| `verdict` | The journey holds in the reference and not elsewhere (or the reverse), with the step that fails. |
| `javascript-error` | A page error that appears only in this browser. |
| `layout` | The page overflows the window after a step, and not in the reference. |

A gap is something to look at, not yet a defect: confirm it with `replay --times 3` in that browser.
Use `--times 3` on the pass itself to prove a gap. The result is `browsers/browsers.json` in the session
folder; `report` shows it as a **Browsers** section with a verdict table and the two screenshots of
each gap side by side.

Exit codes: 0 no gap and everything holds, 1 at least one gap, 2 no complete verdict (a browser is
missing, or the journey does not hold in the reference).

Replaying one path costs far less than adding testers for each engine, and it compares the same path.
Run it after the directed testers have a journey that holds.
