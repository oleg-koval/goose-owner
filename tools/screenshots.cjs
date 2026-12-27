// Run from the repository root with Node and Playwright Chromium installed.
const { chromium } = require("playwright");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const { pathToFileURL } = require("node:url");
const data = JSON.parse(
  execFileSync("/usr/bin/python3", ["-B", "tools/demo.py", "--json"]),
);
const escape = (s) =>
  s.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
const labels = {
  current: "01   /   CHECK PASSED",
  stale: "02   /   FILE CHANGED",
  morning: "03   /   MORNING REPORT",
};
const css = `*{box-sizing:border-box}body{margin:0;background:#191b2b;color:#fff6e2;font:20px/1.55 Menlo,monospace}header{display:flex;align-items:center;justify-content:space-between;background:#23263a;border-bottom:1px solid #383b52;color:#ede2d3;font-size:16px;letter-spacing:1.1px;padding:22px 40px}header b{font-weight:500;color:#ffa56d}main{padding:30px 40px 34px}pre{font:inherit;margin:0;white-space:pre-wrap}pre+div{margin-top:22px}div+div{margin-top:12px}i{font-style:normal;color:#ff9e65}strong{font-weight:500;color:#79e0be}em{font-style:normal;color:#ffa56d}small{color:#afb6d3;font-size:inherit}`;
function draw(output) {
  if (output.startsWith("{"))
    output = JSON.stringify(JSON.parse(output), null, 2);
  return escape(output)
    .replace(
      /^(Needs review.*|Ready for local review.*|Current receipts.*)$/gm,
      "<small>$1</small>",
    )
    .replace(
      /\b(true|PASS|current \(1\/1 checks\)|ready in cli)\b|current \(1\/1 checks\)/g,
      "<strong>$&</strong>",
    )
    .replace(/\b(false|BLOCKED|stale)\b/g, "<em>$&</em>");
}
(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({
      viewport: { width: 980, height: 940 },
      deviceScaleFactor: 2,
    });
    let transcript = "";
    for (const [key, lines] of Object.entries(data)) {
      const body = lines
        .map(([cmd, output]) => {
          transcript += `$ ${cmd}\n${output ? output + "\n" : ""}`;
          return `<div><i>❯</i> ${escape(cmd)}</div>${output ? `<pre>${draw(output)}</pre>` : ""}`;
        })
        .join("");
      await page.setContent(
        `<meta charset="utf-8"><style>${css}</style><article><header><span>Goose Owner &nbsp;·&nbsp; demo</span><b>${labels[key]}</b></header><main>${body}</main></article>`,
      );
      await page
        .locator("article")
        .screenshot({ path: `docs/assets/${key}.png` });
    }
    const path = "docs/index.html";
    const html = fs
      .readFileSync(path, "utf8")
      .replace(
        /<pre id="transcript">[\s\S]*?<\/pre\s*>/,
        () => `<pre id="transcript">${escape(transcript)}</pre>`,
      );
    fs.writeFileSync(path, html);
    for (const width of [1440, 390]) {
      await page.setViewportSize({ width, height: 900 });
      await page.goto(pathToFileURL(path).href);
      await page.locator('a[href="#try"]').click();
      if (!page.url().endsWith('#try') || !(await page.locator('#try > pre').isVisible()))
        throw Error('Local demo link or command missing');
      for (const [i, key] of Object.keys(data).entries()) {
        await page.locator("nav button").nth(i).click();
        if (
          !(await page
            .locator(`figure:visible img[src="assets/${key}.png"]`)
            .count())
        )
          throw Error(key);
        if (
          !(await page.evaluate(
            () =>
              document.documentElement.scrollWidth <= innerWidth &&
              [...document.images].every((img) => img.naturalWidth),
          ))
        )
          throw Error("Overflow or image failure");
      }
      await page.locator("details:has(#transcript) summary").click();
      if (!(await page.locator("#transcript").isVisible()))
        throw Error("Transcript");
      console.log(
        `Verified ${width}px: 3 screenshots, switches, transcript and page width`,
      );
    }
  } finally {
    await browser.close();
  }
})().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
