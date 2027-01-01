// 用已打补丁的 MXU 源码和 Vite 样式验证新手引导。仅替换客户端状态和日志边界。
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { join, resolve } from "node:path";
import { build } from "esbuild";
import { chromium } from "playwright-core";

assert(process.argv[2], "node tests/release/onboarding.mjs <已构建的 MXU 源码目录>");
const source = resolve(process.argv[2]);
const assets = join(source, "dist/assets");
const styles = readdirSync(assets).filter(name => name.endsWith(".css")).sort().reverse()
  .map(name => readFileSync(join(assets, name), "utf8")).join("\n");
const languages = {
  "zh-CN": "跳过", "zh-TW": "跳過", "en-US": "Skip", "ja-JP": "スキップ", "ko-KR": "건너뛰기",
};
const stubs = {
  "react-i18next": "export const useTranslation = () => ({ t: key => window.words[key.split('.')[1]] });",
  "@/utils/logger": "export const loggers = { app: console };",
  "@/stores/appStore": [
    "export const useAppStore = () => ({",
    "  projectInterface: {version: 'v1.0.0'},",
    "  onboardingCompleted: window.scenario === 'completed',",
    "  setOnboardingCompleted: value => window.events.push(['done', value]),",
    "  setShowAddTaskPanel: value => window.events.push(['panel', value]),",
    "});",
  ].join("\n"),
};

const { outputFiles } = await build({
  absWorkingDir: source, bundle: true, platform: "browser", jsx: "automatic", format: "iife", write: false,
  define: { "process.env.NODE_ENV": '"production"', "import.meta.env.DEV": "false" },
  loader: { ".css": "empty" },
  stdin: {
    resolveDir: source, loader: "tsx",
    contents: [
      "import { createRoot } from 'react-dom/client';",
      "import { OnboardingOverlay } from './src/components/OnboardingOverlay';",
      ...Object.keys(languages).map((lang, i) => "import L" + i + " from './src/i18n/locales/" + lang + "';"),
      "window.words = [" + Object.keys(languages).map((_, i) => "L" + i).join() + "][window.index].onboarding;",
      "const root = createRoot(document.querySelector('#root'));",
      "root.render(<OnboardingOverlay />); window.leave = () => root.unmount();",
    ].join("\n"),
  },
  plugins: [{
    name: "app-boundary",
    setup(b) {
      b.onResolve({ filter: /.*/ }, ({ path }) => Object.hasOwn(stubs, path) ? { path, namespace: "stub" } : null);
      b.onLoad({ filter: /.*/, namespace: "stub" }, ({ path }) => ({ contents: stubs[path] }));
    },
  }],
});

async function verify(browser, scenario, index = 0) {
  const page = await browser.newPage();
  const errors = [];
  page.on("pageerror", e => errors.push(e.message));
  await page.route("**/*", route => route.abort());
  await page.setContent('<div id="root"></div><div id="connection-panel">设备</div>' +
    '<div id="tab-bar-area">队列</div><div id="add-task-panel">添加任务</div>');
  await page.addStyleTag({ content: styles });
  await page.evaluate(({ scenario, index }) => {
    Object.assign(window, { index, scenario, events: [] });
    if (scenario === "instant") {
      // 在 driver.js 完成第一帧动画前点击，覆盖 onDestroyed 未触发的情形。
      const observer = new MutationObserver(() => {
        const button = document.querySelector(".mxu-onboarding-skip");
        if (button) {
          observer.disconnect();
          button.click();
        }
      });
      observer.observe(document.body, { childList: true, subtree: true });
    }
  }, { scenario, index });
  await page.addScriptTag({ content: outputFiles[0].text });
  const skip = page.locator("button.mxu-onboarding-skip");
  let expected = [["done", true]];
  if (scenario === "completed") {
    await page.waitForTimeout(1300);
    expected = [];
  } else if (scenario === "instant") {
    await page.waitForFunction(() => window.events.length > 0);
  } else if (scenario === "leave") {
    await skip.waitFor();
    await page.evaluate(() => window.leave());
    expected = [];
  } else if (scenario === "next") {
    for (let i = 0; i < 3; ++i) {
      const previous = await page.locator(".driver-popover-title").innerText();
      await page.locator(".driver-popover-next-btn").click();
      if (i < 2) await page.waitForFunction(old => {
        const title = document.querySelector(".driver-popover-title")?.innerText;
        return title && title !== old;
      }, previous);
    }
    expected = [["panel", true], ["done", true]];
  } else {
    assert.equal(await skip.innerText(), languages[scenario]);
    assert.equal(await skip.count(), 1);
    await skip.click();
  }
  await skip.waitFor({ state: "hidden" });
  assert.deepEqual(await page.evaluate(() => window.events), expected, scenario);
  assert.deepEqual(errors, [], scenario);
  await page.close();
}

const browser = await chromium.launch({ channel: "msedge", headless: true });
try {
  const cases = [...Object.keys(languages), "instant", "next", "leave", "completed"];
  for (const [i, scenario] of cases.entries()) {
    await verify(browser, scenario, i < 5 ? i : 0);
    console.log("Onboarding OK", scenario);
  }
} finally {
  await browser.close();
}
