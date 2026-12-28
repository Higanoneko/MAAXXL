// 用同版 MXU 的真实 React 组件验证打包后的入口、折叠、搜索、点击和标题宽度。
// 单独的开发检查。Node 24.4+ 和隔离的 npm 依赖见 DevDocs/spec/pipeline-workflow.md。
import assert from "node:assert/strict";
import {stageEditor, checkEditor} from "./mxu_editor_probe.mjs";
import { execFileSync } from "node:child_process";
import { readFileSync as read, writeFileSync as write, mkdirSync, mkdtempDisposableSync } from "node:fs";
import { join, resolve } from "node:path";
import { createRequire } from "node:module";
import { createHash } from "node:crypto";

const [repo, folder, packages, output, channel = "msedge"] = process.argv.slice(2);
assert(
  output,
  "node tools/check_mxu_panel.mjs <MXU 仓库> <便携目录> <独立 npm 目录> <新输出目录> [msedge|chrome]",
);
const deps = resolve(packages),
  base = resolve(folder),
  dest = join(resolve(output), "panel");
const require = createRequire(join(deps, "package.json"));
const { buildSync } = require("esbuild");
const { chromium } = require("playwright-core");
const rev = "064fe22dcbcd03f7407705369e907cec34ba8a59";
const src = (f) =>
  execFileSync("git", ["-C", resolve(repo), "--no-replace-objects", "cat-file", "blob", rev + ":src/" + f], {
    encoding: "utf8",
    windowsHide: true,
  });
mkdirSync(resolve(output));
const stage = mkdtempDisposableSync(join(deps, ".panel-"));
const work = stage.path;
try {
  const source = src("components/AddTaskPanel.tsx");
  const piBytes = read(join(base, "interface.json"));
  const pi = JSON.parse(piBytes);
  assert.deepEqual(pi.resource.map(item => item.name), ["官服"]);
  const editor = stageEditor(work, src, base, pi);
  const labels = {};
  for (const [lang, path] of Object.entries(pi.languages)) {
    assert.match(lang, /^[a-z]{2}_[a-z]{2}$/);
    labels[lang] = JSON.parse(read(join(base, path)));
    const id = lang.slice(0, 2) + "-" + lang.slice(-2).toUpperCase();
    write(join(work, lang + ".ts"), src("i18n/locales/" + id + ".ts"));
  }
  const theme = JSON.parse(src("themes/presets/light.json")),
    accent = JSON.parse(src("themes/presets/accents/emerald.json"));
  const colors = {
    border: theme.border.default,
    "border-strong": theme.border.strong,
    accent: accent.default,
  };
  for (const name of ["bg", "text"])
    for (const [key, val] of Object.entries(theme[name])) colors[name + "-" + key] = val;
  const css = src("index.css").replace(
    "@import 'tailwindcss';",
    "@import 'tailwindcss' source(none);\n@source './Panel.tsx';\n@source './Editor.tsx';",
  );
  write(join(work, "input.css"), css);
  const start = source.indexOf("const log = loggers.task;");
  assert(start > 0);
  // 保留原组件的 Hook、搜索、布局和任务点击逻辑。隔离控制器、Store、Tooltip 内容及 MXU 私有任务。
  write(
    join(work, "Panel.tsx"),
    `
import {useState,useMemo,useCallback,useRef,useEffect} from 'react';
import {createRoot} from 'react-dom/client';
import {Search,Plus,Sparkles,Loader2,AlertCircle,ChevronsDown,ChevronDown,ChevronRight,GripHorizontal} from 'lucide-react';
import clsx from 'clsx';
${Object.keys(labels)
  .map((l) => "import " + l + ' from "./' + l + '.ts";')
  .join("\n")}
const strings={${Object.keys(labels).join(",")}};
const {language,projectInterface,interfaceTranslations,preview,colors}=window.ctx;
for(const [k,v] of Object.entries(colors)) document.documentElement.style.setProperty('--color-'+k,v);
const getInterfaceLangKey=()=>language;
const useTranslation=()=>({t:k=>k.split('.').reduce((obj,n)=>obj?.[n],strings[language])??k});
const useResolvedContent=()=>({html:'',loading:false});
const loggers={task:console},getAllMxuSpecialTasks=()=>[],getPretaskItems=()=>[],Tooltip=({children})=>children;
const addTaskPanelHeightMin=100,addTaskPanelHeightMax=600,addTaskPanelResizeStep=24;
const instance={id:'local',selectedTasks:[],controllerName:projectInterface.controller[0].name,resourceName:projectInterface.resource[0].name,isRunning:false};
const store={projectInterface,language,newTaskNames:[],interfaceTranslations,basePath:'',addTaskPanelHeight:preview?2000:600,
  getActiveInstance:()=>preview?null:instance,setShowAddTaskPanel:()=>{},addTaskToInstance:(id,t)=>window.clicked.push([t.name,t.entry]),
  resolveI18nText:(key,lang)=>key?.startsWith('$')?interfaceTranslations[lang][key.slice(1)]:key};
const useAppStore=()=>store;
${source.slice(start)}
createRoot(document.querySelector('#root')).render(<AddTaskPanel/>)
`,
  );
  execFileSync(
    process.execPath,
    [join(deps, "node_modules/@tailwindcss/cli/dist/index.mjs"), "-i", "input.css", "-o", "ui.css"],
    { windowsHide: true, cwd: work },
  );
  buildSync({
    absWorkingDir: work,
    entryPoints: { ui: "Panel.tsx", Editor: "Editor.tsx" },
    bundle: true,
    jsx: "automatic",
    outdir: work,
    define: { "process.env.NODE_ENV": '"production"' },
  });
  const browser = await chromium.launch({
    channel,
    headless: true,
    args: ["--disable-extensions", "--disable-background-networking"],
  });
  const result = {
    mxu: rev,
    interfaceSha256: createHash("sha256").update(piBytes).digest("hex"),
    catalogs: Object.fromEntries(Object.entries(pi.languages).map(([lang, file]) => [
      lang, createHash("sha256").update(read(join(base, file))).digest("hex"),
    ])),
    engine: browser.version(),
    component: "AddTaskPanel",
    mode: "isolated React, memory store, no controller",
    languages: {},
  };
  const failures = [];
  try {
    const page = await browser.newPage({ viewport: { width: 1180, height: 1240 }, deviceScaleFactor: 1 });
    page.setDefaultTimeout(7500);
    page.on("pageerror", (err) => failures.push(String(err).slice(0, 300)));
    await page.route("**/*", (route) => route.abort());
    async function launch(language, preview = false) {
      await page.goto("about:blank");
      await page.setContent(
        '<!doctype html><html><head><meta charset="utf-8"></head><body><div id="root"></div></body></html>',
      );
      await page.addStyleTag({ path: join(work, "ui.css") });
      await page.evaluate(
        (v) => {
          window.ctx = v;
          window.clicked = [];
        },
        { language, projectInterface: pi, interfaceTranslations: labels, preview, colors },
      );
      await page.addScriptTag({ path: join(work, "ui.js") });
      await page.locator("#add-task-panel").waitFor();
      await page.evaluate(() => document.fonts.ready);
    }
    for (const lang of Object.keys(labels)) {
      const t = labels[lang],
        report = { groups: [], clicked: 0, termSearch: 0, emojiSearch: 0, labelsClippedByWidth: {} };
      const titles = pi.task.map((x) => t[x.label.slice(1)]);
      await launch(lang, true);
      for (const w of [640, 768, 800, 1000, 1024, 1180, 1280, 1536]) {
        await page.setViewportSize({ width: w, height: 1240 });
        const widths = await page
          .locator("button span.truncate")
          .evaluateAll((els) => els.map((el) => [el.textContent, el.scrollWidth, el.clientWidth]));
        assert.equal(widths.length, pi.task.length);
        assert(widths.every(([, textWidth, boxWidth]) => textWidth > 0 && boxWidth > 0));
        const clipped = widths.filter(([, a, b]) => a > b).map(([title]) => title);
        report.labelsClippedByWidth[w] = clipped;
        if (clipped.length) failures.push(lang + " " + w + "px " + clipped.join(", "));
        if (w === 1180)
          await page
            .locator("#add-task-panel")
            .screenshot({ path: dest + "-" + lang + ".png", animations: "disabled" });
      }
      await launch(lang, false);
      const groupedTitles = [];
      for (const group of pi.group) {
        const id = "add-task-panel-section-" + group.name,
          header = page.locator('[aria-controls="' + id + '"]');
        const expect = pi.task
          .filter((task) => task.group.includes(group.name))
          .map((task) => t[task.label.slice(1)]);
        assert((await header.innerText()).includes(t[group.label.slice(1)]));
        assert.equal(await header.getAttribute("aria-expanded"), "true");
        const section = page.locator('[id="' + id + '"]');
        assert.deepEqual(await section.locator("span.truncate").allTextContents(), expect);
        await header.click();
        assert.equal(await section.count(), 0);
        await header.click();
        assert.deepEqual(await section.locator("span.truncate").allTextContents(), expect);
        groupedTitles.push(...expect);
        report.groups.push({ label: t[group.label.slice(1)], count: expect.length });
      }
      const search = page.locator("input[type=text]"),
        items = page.locator("button span.truncate");
      for (const title of titles) {
        const [emoji, ...parts] = title.split(" ");
        const text = parts.join(" ");
        await search.fill(text.toLowerCase());
        const matches = await items.allTextContents();
        assert(matches.includes(title));
        report.termSearch++;
        await search.fill(emoji.replace("\ufe0f", ""));
        assert.deepEqual(await items.allTextContents(), [title]);
        report.emojiSearch++;
        await items.first().click();
      }
      assert.deepEqual(
        await page.evaluate(() => window.clicked),
        pi.task.map((t) => [t.name, t.entry]),
      );
      report.clicked = pi.task.length;
      await search.fill("xyz-no-such-task-172");
      assert.equal(await items.count(), 0);
      await search.fill("");
      assert.equal(await items.count(), titles.length);
      // 清空搜索后 MXU 按 PI 分组展示，组内保持任务声明顺序。
      assert.deepEqual(await items.allTextContents(), groupedTitles);
      report.resource = pi.resource[0].name;
      assert.equal(await page.locator("button.cursor-not-allowed span.truncate").count(), 0);
      report.editor = await checkEditor(page, work, {
        language: lang, projectInterface: pi, interfaceTranslations: labels, colors, ...editor,
      }, dest + "-editor-" + lang + ".png");
      result.languages[lang] = report;
      console.log(
        lang,
        report.groups.length +
          " 组，" +
          report.clicked +
          " 项，" +
          (report.termSearch + report.emojiSearch) +
          " 次搜索",
      );
    }
    write(dest + ".json", JSON.stringify(result, null, 2) + "\n");
    assert.deepEqual(failures, [], "组件报错或标签显示不全 " + failures.join(" / "));
  } finally {
    await browser.close();
  }
} finally {
  stage.remove();
}
