// 用根目录的开发依赖检查打包后的手册，浏览器只读取本地文件。
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { chromium } from "playwright-core";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const [folder, output, channel = "msedge"] = process.argv.slice(2);
assert(output, "node tools/check_package_guide.mjs <安装目录> <新输出目录> [msedge|chrome]");
const base = resolve(folder);
const file = join(base, "PIPELINES.html");
const pi = JSON.parse(readFileSync(join(base, "interface.json"), "utf-8"));
const report = {
  sha256: createHash("sha256").update(readFileSync(file)).digest("hex"),
  languages: {},
  requests: [],
  errors: [],
};
const desktop = { width: 1384, height: 915 };
const phone = { width: 390, height: 1000 };
mkdirSync(output);
const browser = await chromium.launch({ channel, headless: true });
try {
  report.browser = browser.version();
  const page = await browser.newPage({
    locale: "zh-CN",
    viewport: desktop,
    colorScheme: "light",
    offline: true,
  });
  page.setDefaultTimeout(5000);
  page.on("pageerror", (err) => report.errors.push(err.message));
  page.on("console", (msg) => {
    if (msg.type() === "error") report.errors.push(msg.text());
  });
  page.on("request", (req) => {
    if (!req.url().startsWith("file:")) report.requests.push(req.url());
  });
  const guideUrl = pathToFileURL(file).href;
  await page.goto(guideUrl);
  assert.equal(await page.locator("dialog, #shard-open, #shard-code").count(), 0);
  const search = page.locator("#search"),
    language = page.locator("#language");
  const entries = () => page.locator("article code").allTextContents();
  assert.equal(await language.inputValue(), "zh_cn");
  assert.equal(await page.locator("nav button").count(), pi.group.length + 1);
  const grouped = pi.group.map((g) => pi.task.filter((t) => t.group[0] === g.name));
  const all = grouped.flat();
  const summary = await page.evaluate(() => {
    const catalog = JSON.parse(document.getElementById("catalog").textContent);
    return catalog.groups.flatMap((g) => g.tasks);
  });
  assert.deepEqual(
    summary.map((t) => t.entry),
    all.map((t) => t.entry),
  );
  const readLang = (lang) => JSON.parse(readFileSync(join(base, pi.languages[lang]), "utf-8"));
  const cn = readLang("zh_cn");
  const en = readLang("en_us");
  for (const lang of Object.keys(pi.languages)) {
    const words = readLang(lang);
    await language.selectOption(lang);
    assert.deepEqual(
      await entries(),
      all.map((t) => t.entry),
    );
    if (lang === "zh_cn") await page.screenshot({ path: join(output, "panel-guide-zh_cn.png") });
    assert.deepEqual(
      await page.locator("article h3").allTextContents(),
      all.map((t) => words[t.label.slice(1)].replace(" ", "")),
    );
    assert.deepEqual(
      await page.locator(".description").allTextContents(),
      all.map((t) => words[t.description.slice(1)]),
    );
    const options = await page.locator("article").evaluateAll((cards) =>
      cards.map((card) =>
        Array.from(card.querySelectorAll(".item"), (el) => ({
          title: el.querySelector("b").textContent,
          selected: Array.from(el.querySelectorAll(".choice.on"), (c) => c.textContent.slice(2)),
        })),
      ),
    );
    for (let i = 0; i < all.length; i++) {
      const expected = Object.entries(summary[i].defaults).map(([k, selected]) => ({
        title: words[k],
        selected: selected.map((x, n) => {
          const fields = Object.values(pi.option).find(o => o.label === "$" + k)?.inputs;
          return fields ? words[fields[n].label.slice(1)] + " " + x : words[x];
        }).sort(),
      }));
      for (const opt of options[i]) opt.selected.sort();
      assert.deepEqual(options[i], expected);
    }
    for (const [i, group] of grouped.entries()) {
      await page
        .locator("nav button")
        .nth(i + 1)
        .click();
      assert.deepEqual(
        await entries(),
        group.map((t) => t.entry),
      );
    }
    await page.locator("nav button").first().click();
    const checks = {
      entries: all.length,
      groups: grouped.length,
      options: options.flat().length,
      byId: 0,
      byLabel: 0,
      byEmoji: 0,
      byTranslation: 0,
      widths: [],
    };
    for (const task of all) {
      const key = task.label.slice(1),
        title = words[key],
        cross = (lang === "zh_cn" ? en : cn)[key];
      for (const [type, term] of [
        ["byId", task.entry.toLowerCase()],
        ["byLabel", title.slice(title.indexOf(" ") + 1)],
        ["byEmoji", title.split(" ")[0].replace(/\uFE0F/g, "")],
        ["byTranslation", cross.slice(cross.indexOf(" ") + 1)],
      ]) {
        await search.fill(term);
        const hits = await entries();
        assert(hits.includes(task.entry), JSON.stringify({ lang, type, term, entry: task.entry, hits }));
        if (type === "byEmoji") assert.equal(hits.length, 1, term);
        checks[type]++;
      }
    }
    await search.fill(words["game.item.2"]);
    checks.currencyEntries = await entries();
    for (const entry of ["WorkMarket", "DailyMarket", "EventMarket", "SessionXP", "SessionDaily"]) {
      assert(checks.currencyEntries.includes(entry), lang + " currency search missed " + entry);
    }
    await search.fill("NOT_A_PIPELINE_0405");
    assert.deepEqual(await entries(), []);
    await page.locator(".empty button").click();
    assert.equal((await entries()).length, all.length);
    await page.locator("details").evaluateAll((ds) => ds.forEach((d) => (d.open = true)));
    checks.itemIcons = await page.locator(".choice img").evaluateAll(async (imgs) => {
      await Promise.all(imgs.map((img) => img.decode()));
      return imgs.filter(img => img.naturalWidth && img.naturalHeight && img.src.startsWith(new URL("./resource/base/image/market/", location.href).href)).length;
    });
    const iconCount = summary.flatMap(t => Object.keys(t.defaults))
      .map(k => Object.values(pi.option).find(o => o.label === "$" + k))
      .flatMap(o => o.cases ?? []).filter(c => c.icon).length;
    assert.equal(checks.itemIcons, iconCount);
    const event = page.locator("article").filter({ has: page.getByText("EventMarket", { exact: true }) });
    const eventLists = event.locator(".item").filter({ has: page.locator(".choice img") });
    const groups = pi.task.find(t => t.entry === "EventMarket").option.slice(2);
    assert.equal(await eventLists.count(), groups.length);
    for (const [index, group] of groups.entries()) {
      const choices = eventLists.nth(index).locator(".choice");
      const option = pi.option[group];
      assert.equal(await choices.locator("img").count(), option.cases.length);
      assert.deepEqual(await choices.allTextContents(), option.cases.map(c =>
        (option.default_case.includes(c.name) ? "✓ " : "") + words[c.label.slice(1)]));
    }
    if (lang === "zh_cn") {
      await page.setViewportSize({ width: desktop.width, height: 1650 });
      await event.evaluate(el => el.scrollIntoView({ block: "center" }));
      await event.screenshot({ path: join(output, "event-market.png") });
      await page.setViewportSize(desktop);
    }
    for (const entry of ["EssenceMarket", "EssenceMarketRefresh"]) {
      const card = page.locator("article").filter({ has: page.locator("code", { hasText: new RegExp("^" + entry + "$") }) });
      const icons = card.locator(".item").filter({
        has: page.getByText(words["option.shardIcons.label"], { exact: true }),
      });
      assert.equal(await icons.count(), 1);
      assert.equal(await icons.locator(".choice img").count(), pi.option["XXL角色碎片"].cases.length);
      assert.deepEqual(await icons.locator(".choice").allTextContents(),
        pi.option["XXL角色碎片"].cases.map(c => words[c.label.slice(1)]));
      assert.equal(await icons.locator(".on").count(), 0);
      assert.equal(await card.locator("button, input").count(), 0);
    }
    for (const width of [320, 390, 580, 581, 820, 821, 1080, desktop.width]) {
      await page.setViewportSize({ width, height: desktop.height });
      const errors = await page.evaluate(() =>
        [document.documentElement, ...document.querySelectorAll("article, .chip, .choice, code, h3")]
          .filter((el) => el.scrollWidth > el.clientWidth + 1)
          .map((el) => [
            el.tagName,
            el.className,
            el.scrollWidth,
            el.clientWidth,
            el.textContent.slice(0, 40),
          ]),
      );
      assert.deepEqual(errors, [], lang + " / " + width + " / " + JSON.stringify(errors.slice(0, 4)));
      checks.widths.push(width);
    }
    report.languages[lang] = checks;
  }
  await search.fill("在岗目标");
  await language.selectOption("en_us");
  assert.equal(await search.inputValue(), "在岗目标");
  assert.deepEqual(await entries(), ["WorkAuto"]);
  await language.selectOption("zh_cn");
  await search.fill("WorkAuto");
  await page.setViewportSize(phone);
  await page.emulateMedia({ colorScheme: "dark" });
  await page.locator("summary").click();
  await page.evaluate(() => window.scrollTo(0, 0));
  assert.deepEqual(await page.locator(".chip strong").allTextContents(), ["打工列表上限的一半", "开启"]);
  assert.equal(await page.locator(".chip").nth(1).textContent(), cn["option.optimalWork.label"] + " · 开启");
  await page.screenshot({ path: join(output, "panel-guide-work.png"), fullPage: true });
  assert.deepEqual(report.errors, []);
  assert.deepEqual(report.requests, []);
  writeFileSync(join(output, "guide.json"), JSON.stringify(report, null, 2) + "\n");
  console.log(report.sha256, Object.keys(report.languages), "OK");
} finally {
  await browser.close();
}
