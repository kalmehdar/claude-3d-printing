# Changing the Workshop page

The page lives in `tools/workshop/`. Workshop serves `index.html` and the `.css` and `.js` files beside it, and nothing else from that folder.

| File | What is in it |
| --- | --- |
| `index.html` | The markup: the side rail, the six tabs, the sheet, the command menu |
| `tokens.css` | Every colour, font and size, in light and dark |
| `ui.css` | The components: cards, buttons, rows, the camera, the phone layout |
| `core.js` | Shared helpers, `api()`, tabs, the command menu, the theme, the sheet, live status |
| `now.js` | The Now tab: the job card, heads, cancel one part, the bed check |
| `queue.js`, `files.js`, `designs.js`, `history.js` | One tab each |
| `viewer3d.js` | The 3D views: G-code preview and the live toolpath |
| `activity.js` | Who is using it, banners, alerts, the activity log, layer photos |
| `printer.js` | The Printer tab: controls, bed mesh, temperatures, camera, full control |
| `start.js` | Starting a print, and the first load |

The scripts are plain scripts loaded in that order and share one global scope. A script may call a function from a later script only inside a function that runs after the page has loaded, never at its own top level.

## See a change before it goes near the printer

```
python tools/workshop_replay.py --record http://<workshop>:8090   # once: saves what the page reads (GETs only)
python tools/workshop_replay.py                                    # http://localhost:8091
```

Replay reads the page straight from `tools/workshop/`, so a saved edit shows on the next reload, with your real files, history and spools. It refuses every POST, so no button can reach the printer. The recording is kept in `tools/.workshop-replay/`, outside git, because it holds your file names, names and photos. The live video panel still connects to the printer's own camera if your computer can reach it. That is viewing only.

Recording needs `pip install playwright`. Replay needs only Python.

## The look

The look is KeyProof's operator app: graphite and white, hairlines, small mono capitals for labels, and figures in tabular numerals. There is no brand colour; the primary button is ink. It follows the device's light or dark setting, and the Theme button in the side rail (or the command menu, Ctrl+K) picks one for this browser.

Rules:

1. **Colours come from `tokens.css` only.** No hex or `rgba()` in `ui.css` or a script. The exceptions are the camera picture and the 3D stage, which are dark in both themes (`--media-*`, `--stage*`), and filament colours, which are data.
2. **A new colour is a new token with a value in both themes.** Check it in light and dark.
3. **Status colours mean status.** `--ok` printing or fine, `--warn` needs a hand, `--bad` stopped or broken, `--info` finished. Never decoration.
4. **Fingers get 44 px.** Every control is at least `--tap` high on a touch screen (`pointer:coarse`).
5. **Nothing sits on the camera picture except its own label.** The video shows its own messages there.
6. **Check a phone (390 px wide) and a desktop** before calling a change done. Nothing may scroll sideways.

## Tests

`python tools/test_workshop_page.py` checks that Workshop serves only the page's own files, and that every file the page names exists. `tools/test_printer_mcp.py` parse-checks each script with Node when Node is installed. The other tests read the whole folder when they look for a piece of page code.
