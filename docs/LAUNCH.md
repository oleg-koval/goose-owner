# Reproducing the Goose Owner demo

## Demo sequence

1. Show `current.png`. The `search-api` check saw a file containing `ready`.
2. Switch to `stale.png`. Changing `ready` to `draft` invalidates the receipt. Point out the status code, not just the color.
3. Switch to `morning.png`. Identify the stale receipt, a separate blocked task and two still-current receipts. This is local evidence, not deployment monitoring.

## Regenerate the visuals

From the project root, run `/usr/bin/python3 tools/demo.py`. For the screenshots, use a development environment with Node, the Playwright package and Chromium installed. Run `node tools/screenshots.cjs`. It renders real fixture output in a terminal frame, writes the transcript into `docs/index.html`, and checks the interactive views at desktop and mobile widths. Display commands use the installed CLI name; the demo invokes source directly, writes the file in Python and records the actual receipt exit status. No screenshots of a personal desktop or provider session are needed.

For the illustrated preview, run `rsvg-convert docs/assets/social-card.svg -o docs/assets/social-card.png`. The editable artwork uses Helvetica Neue and Menlo with fallbacks. Check type spacing when rendering on another platform. Use `assets/logo.svg` for the project mark, and `assets/social-card.png` (1200 × 630) as the repository social preview. `index.html` works offline with its `assets` directory. It does not execute any commands.
