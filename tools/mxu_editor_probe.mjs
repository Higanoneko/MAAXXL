// 隔离运行 MXU 原版 OptionEditor 的商品多选与数字输入。Tauri 读文件由发行包的只读 PNG 映射代替。
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const textOnly = new Set(["普通碎片", "限时金酒铃礼包"]);

function excerpt(source, start, end) {
  const a = source.indexOf(start);
  const b = source.indexOf(end, a + start.length);
  assert(a >= 0 && b > a, start);
  return source.slice(a, b);
}

export function stageEditor(work, src, base, pi) {
  const source = src("components/OptionEditor.tsx");
  const resolver = src("services/contentResolver.ts");
  const images = {};
  const keys = [];
  for (const [key, opt] of Object.entries(pi.option)) {
    if (!["checkbox", "input"].includes(opt.type)) continue;
    keys.push(key);
    for (const item of opt.cases || []) {
      if (textOnly.has(key)) {
        assert.equal(item.icon, undefined, key);
        continue;
      }
      assert.match(item.icon, /^\.\/resource\/base\/image\/market\/(?:items|event|fragment\/xxl)\/[\p{L}0-9_-]+(?:\.[\p{L}0-9_-]+)*\.png$/u);
      images["MAAXXL/" + item.icon.slice(2)] = readFileSync(join(base, item.icon)).toString("base64");
    }
  }
  const probe = `
import {useState,useMemo,useEffect,useRef,useId} from 'react';
import {createRoot} from 'react-dom/client';
import clsx from 'clsx';
import {Info,AlertCircle,Loader2,FileText,Link,ChevronDown,Check,ChevronRight} from 'lucide-react';
const {language,projectInterface,interfaceTranslations,colors,images,keys} = window.ctx;
for(const [k,v] of Object.entries(colors)) document.documentElement.style.setProperty('--color-'+k,v);
const getInterfaceLangKey=()=>language;
const useTranslation=()=>({t:k=>k});
const useResolvedContent=(v)=>({html:v||'',loading:false});
const Tooltip=({children})=>children;
const isTauri=()=>true;
const log=console;
const readLocalFileBase64=async(path)=>{
  if(!images[path]) throw new Error('找不到打包的商品图 '+path);
  return images[path];
};
${excerpt(src("utils/paths.ts"), "export function normalizePath(", "// ============")}
${excerpt(resolver, "export function isUrl(", "/**")}
${excerpt(resolver, "function normalizeFilePath(", "/**")}
${excerpt(resolver, "export function resolveI18nText(", "/**")}
${excerpt(resolver, "export async function loadIconAsDataUrl(", "// 配置 marked")}
${excerpt(src("utils/checkboxOptionValidation.ts"), "export function getCheckboxMinCount", "function resolveInterfaceLabel(")}
${excerpt(src("components/FormControls.tsx"), "export function TextInput(", "// ============")}
function useAppStore() {
 const [values,setValues] = useState({});
 return {language,projectInterface,interfaceTranslations,instances:[],globalOptionValues:values,basePath:'MAAXXL',
   resolveI18nText:(key,lang)=>resolveI18nText(key,interfaceTranslations[lang]),
   setGlobalOptionValue:(key,v)=>{window.changes[key]=v;setValues(prev=>({...prev,[key]:v}));}};
}
${source.slice(source.indexOf("export function switchHasNestedOptions"))}
window.changes={};
createRoot(document.querySelector('#root')).render(<main className="p-4 space-y-3">
  {keys.map(key=><section key={key} data-group={key}><OptionEditor optionKey={key} globalScope/></section>)}
</main>);
`;
  writeFileSync(join(work, "Editor.tsx"), probe);
  return { images, keys };
}

export async function checkEditor(page, work, ctx, path) {
  const { language, projectInterface: pi, interfaceTranslations: labels, images, keys } = ctx;
  const title = (key) => labels[language][key.slice(1)];
  await page.goto("about:blank");
  await page.setViewportSize({ width: 920, height: 1380 });
  await page.setContent('<!doctype html><meta charset="utf-8"><div id="root"></div>');
  await page.addStyleTag({ path: join(work, "ui.css") });
  await page.evaluate((v) => { window.ctx = v; }, ctx);
  await page.addScriptTag({ path: join(work, "Editor.js") });
  await page.locator("main img").first().waitFor();
  const count = keys.reduce((n, key) => n + (pi.option[key].cases?.filter(c => c.icon).length || 0), 0);
  await page.waitForFunction((count) => document.querySelectorAll("main img").length === count, count);
  await page.locator("main img").evaluateAll((nodes) => Promise.all(nodes.map((n) => n.decode())));
  await page.evaluate(() => document.fonts.ready);
  await page.locator("main").screenshot({ path, animations: "disabled" });
  const report = { options: keys.length, pictures: 0, defaults: {}, fields: 0, changes: 0 };
  for (const key of keys) {
    const opt = pi.option[key];
    const root = page.locator('[data-group="' + key + '"]');
    assert((await root.textContent()).includes(title(opt.label)), key);
    if (opt.type === "checkbox") {
      const buttons = root.locator("button[aria-pressed]");
      const rows = await buttons.evaluateAll((els) => els.map((b) => {
        const img = b.querySelector("img");
        return { label: b.title, on: b.getAttribute("aria-pressed") === "true",
          size: img?.naturalWidth, data: img?.src, visible: img?.clientWidth > 0 && img?.clientHeight > 0 };
      }));
      assert.equal(rows.length, opt.cases.length);
      for (const [i, item] of opt.cases.entries()) {
        const row = rows[i];
        assert.equal(row.label, title(item.label));
        assert.equal(row.on, opt.default_case.includes(item.name));
        if (!item.icon) {
          assert(textOnly.has(key) && !row.visible, key);
          continue;
        }
        assert(row.visible && row.size > 0 && row.data === "data:image/png;base64," + images["MAAXXL/" + item.icon.slice(2)]);
        report.pictures++;
      }
      report.defaults[key] = rows.filter((r) => r.on).map((r) => r.label);
      if (key === "限时金酒铃礼包") assert.deepEqual(opt.default_case, ["0"]);
      if (key === "XXL角色碎片") {
        assert.equal(await root.locator("input").count(), 0);
        assert.deepEqual(report.defaults[key], []);
        if (language === "zh_cn") {
          await root.screenshot({ path: path.replace(/\.png$/, "-shards.png"), animations: "disabled" });
        }
        const pair = ["10425", "10446"];
        const indexes = pair.map(id => opt.cases.findIndex(c => c.name === id));
        assert(indexes.every(i => i >= 0));
        const selected = () => page.evaluate(k => window.changes[k].caseNames, key);
        for (const i of indexes) await buttons.nth(i).click();
        assert.deepEqual(await selected(), pair);
        await buttons.nth(indexes[0]).click();
        assert.deepEqual(await selected(), pair.slice(1));
        await buttons.nth(indexes[1]).click();
        assert.deepEqual(await selected(), []);
        report.changes += 4;
      }
      for (const i of [0, rows.length - 1]) {
        const button = buttons.nth(i);
        await button.click();
        assert.equal(await button.getAttribute("aria-pressed"), String(!rows[i].on));
        await button.click();
        assert.equal(await button.getAttribute("aria-pressed"), String(rows[i].on));
        report.changes += 2;
      }
    } else {
      const fields = root.locator("input");
      assert.equal(await fields.count(), opt.inputs.length);
      for (const [i, input] of opt.inputs.entries()) {
        const field = fields.nth(i);
        assert.equal(await field.inputValue(), input.default);
        assert((await root.textContent()).includes(title(input.label)));
        const error = title(input.pattern_msg);
        const invalid = new RegExp(input.verify).test("0") ? "-1" : "0";
        const valid = input.name === "chapter" ? "11" : input.name === "stage" ? "4" : input.verify.includes("1-3") ? "3" : "123";
        // 能量默认 50，允许填 0 只找免费道具。分别核对上下界及相邻的非法值。
        const samples = input.name === "energy"
          ? [["-1", false], ["0", true], ["151", false], ["150", true]]
          : [[invalid, false], [valid, true]];
        for (const [value, accepted] of samples) {
          await field.fill(value);
          const label = `${key} ${input.name}=${value}`;
          assert.equal((await root.textContent()).includes(error), !accepted, label);
          if (accepted) {
            const saved = await page.evaluate(([k, name]) => window.changes[k].values[name], [key, input.name]);
            assert.equal(saved, value, label);
          }
        }
        report.fields++;
      }
    }
  }
  return report;
}
