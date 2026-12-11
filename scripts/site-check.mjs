// Axe scan, overflow, keyboard and language-switch checks for the concept pages, with screenshots.
// Run inside the Playwright image: node site-check.mjs <site-dir> <fixture-site-dir> <screenshot-dir>
// Needs `playwright` and `@axe-core/playwright`. Exits 1 on any violation or failed check.
import { chromium } from "playwright";
import AxeBuilder from "@axe-core/playwright";

const [site, fixture, shots] = process.argv.slice(2);
const pages = [
  ["index", `${site}/index.html`],
  ["scheme", `${site}/products/index.html`],
  ["concept", `${site}/components/c0002.html`],
  ["deprecated", `${fixture}/tools/t03.html`],
  ["languages", `${fixture}/tools/t02.html`],
];
const tags = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"];
let failures = 0;
const check = (name, ok, detail = "") => {
  console.log(`${ok ? "ok  " : "FAIL"} ${name}${ok ? "" : ` ${detail}`}`);
  if (!ok) failures += 1;
};

const browser = await chromium.launch();
const outside = [];
const block = (context) => context.route(/^(https?|wss?):/, (route) => { outside.push(route.request().url()); return route.abort(); });
for (const [width, scheme] of [[1280, "light"], [390, "light"], [390, "dark"], [1280, "dark"]]) {
  const context = await browser.newContext({ viewport: { width, height: 900 }, colorScheme: scheme });
  await block(context);
  const page = await context.newPage();
  for (const [name, path] of pages) {
    const label = `${name} ${width}px ${scheme}`;
    await page.goto(`file://${path}`);
    const { violations } = await new AxeBuilder({ page }).withTags(tags).analyze();
    check(`axe ${label}`, violations.length === 0, violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join("; ")}`).join(" | "));
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    check(`no sideways scroll ${label}`, overflow <= 0, `${overflow}px`);
    await page.screenshot({ path: `${shots}/${name}-${width}-${scheme}.png`, fullPage: true });
  }
  await context.close();
}

const context = await browser.newContext({ viewport: { width: 390, height: 900 } });
await block(context);
const page = await context.newPage();
await page.goto(`file://${fixture}/tools/t02.html`);
await page.keyboard.press("Tab");
const skip = await page.evaluate(() => {
  const el = document.activeElement;
  const box = el.getBoundingClientRect();
  return { cls: el.className, visible: box.left >= 0 && box.top >= 0, outline: getComputedStyle(el).outlineStyle };
});
check("first Tab lands on the visible skip link with an outline", skip.cls === "skip" && skip.visible && skip.outline !== "none", JSON.stringify(skip));
await page.keyboard.press("Enter");
check("the skip link moves focus to main", (await page.evaluate(() => document.activeElement.id)) === "main");
await page.selectOption("#lang", "nl");
check("the switch shows the Dutch label", (await page.locator("h1").innerText()) === "schroevendraaier");
await page.screenshot({ path: `${shots}/languages-nl.png`, fullPage: true });
await page.goto(`file://${fixture}/tools/t01.html`);
check("the choice holds on the next page, with an (en) fallback", (await page.locator("h1").innerText()) === "hand tool (en)");
const axe = await new AxeBuilder({ page }).withTags(tags).analyze();
check("axe with Dutch chosen", axe.violations.length === 0, axe.violations.map((v) => v.id).join(", "));
check("no page asks for anything outside the site", outside.length === 0, outside.join(", "));
await browser.close();
console.log(failures ? `${failures} failed` : "all passed");
process.exit(failures ? 1 : 0);
