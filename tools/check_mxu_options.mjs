// Node 24. 从已检出的 MXU 标签读取纯选项逻辑，不启动客户端、设备或 Agent。
// node --experimental-vm-modules tools/check_mxu_options.mjs <MXU 仓库> <便携目录> <新 JSON> <框架版本>
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import { stripTypeScriptTypes } from "node:module";
import { join } from "node:path";
import vm from "node:vm";

const [checkout, folder, out, maaVersion] = process.argv.slice(2);
assert(checkout && folder && out && maaVersion && vm.SourceTextModule, "需要 --experimental-vm-modules、三个路径和框架版本");
const rev = "064fe22dcbcd03f7407705369e907cec34ba8a59"; // MistEO/MXU v2.5.3
const source = (path, extension = ".ts") => execFileSync(
  "git", ["-C", checkout, "--no-replace-objects", "cat-file", "blob", rev + ":src/" + path + extension],
  { encoding: "utf8", windowsHide: true },
);
function between(code, first, last) {
  const start = code.indexOf(first);
  const end = code.indexOf(last, start);
  assert(start >= 0 && end > start, first);
  return code.slice(start, end);
}

// 只载入纯函数。用内存对象承接 Zustand 的 get/set，日志警告视为验收失败。
const store = between(source("stores/appStore"), "applyPreset: (instanceId, presetName)", "// 添加延迟任务");
const grouping = between(source("components/AddTaskPanel", ".tsx"),
  "    if (!hasGroups)", "  }, [hasGroups, sortedGroups, filteredTasks]);");
const lang = between(source("i18n/index"), "export const SUPPORTED_LANGUAGES", "export const getStoredLanguagePreference");
const context = vm.createContext({ __MXU_VERSION__: "2.5.3" }, { codeGeneration: { strings: false, wasm: false } });
const modules = new Map();
function add(id, code) {
  modules.set(id, new vm.SourceTextModule(stripTypeScriptTypes(code), { context, identifier: id }));
}
add("@/i18n", lang);
add("./logger", "export const loggers = {task: {warn(msg) {throw new Error(msg)}}};");
add("./optionHelpers", source("utils/optionHelpers"));
add("@/types/specialTasks", source("types/specialTasks"));
add("@/stores/helpers", source("stores/helpers"));
add("pipeline", source("utils/pipelineOverride"));
add("environment", source("utils/piEnv"));
// 只提供语言和内存词表。使用真实回调的模板、占位符、翻译和内容类型判断。
// 这些运行提示都是纯文本，若意外走富文本、文件或网络分支，应让此项验收失败。
const resolver = source("services/contentResolver");
const logger = source("utils/useMaaCallbackLogger");
add("focus", `
  import {getInterfaceLangKey} from "@/i18n";
  ${between(resolver, "export function isUrl(", "function normalizeFilePath(")}
  ${between(resolver, "export function resolveI18nText(", "export function resolveContentSync(")}
  ${between(logger, "function parseFocusEntry(", "function isConnectAction(")}
  let current;
  const useAppStore = {getState: () => current};
  export async function render(template, language, catalogs) {
    current = {language, interfaceTranslations: catalogs};
    const item = parseFocusEntry(template);
    const result = await resolveFocusContent(item.content, {}, "offline");
    return {text: result.message, channels: item.displayChannels};
  }
`);
add("audit", `
  import {generateId, initializeAllOptionValues, convertPresetOptionValue} from "@/stores/helpers";
  import {loggers} from "./logger";
  export {initializeAllOptionValues, sanitizeOptionValues} from "@/stores/helpers";
  export {generateTaskPipelineOverride} from "pipeline";
  export {buildPiEnvVars} from "environment";
  export {SUPPORTED_LANGUAGES} from "@/i18n";
  export {render} from "focus";
  export function panel(pi) {
    const sortedGroups = pi.group, filteredTasks = pi.task;
    const hasGroups = sortedGroups.length > 0;
    ${grouping}
  }
  export function apply(pi, name) {
    let state = { projectInterface: pi, instances: [{id: "proof"}] };
    const get = () => state;
    const set = fn => { state = {...state, ...fn(state)}; };
    ({ ${store} }).applyPreset("proof", name);
    return state.instances[0].selectedTasks;
  }
`);
const audit = modules.get("audit");
await audit.link((name) => {
  const mod = modules.get(name === "@/utils/optionHelpers" ? "./optionHelpers" : name);
  assert(mod, "未登记的依赖 " + name);
  return mod;
});
await audit.evaluate({ timeout: 5000 });
const { apply, generateTaskPipelineOverride, SUPPORTED_LANGUAGES, buildPiEnvVars } = audit.namespace;
const piFile = readFileSync(join(folder, "interface.json"));
const pi = JSON.parse(piFile);
assert.deepEqual(pi.resource, [{ name: "官服", label: "$resource.official", path: ["./resource/base"] }]);
const controllerName = pi.controller[0].name;
const report = {
  mxu: rev,
  interfaceSha256: createHash("sha256").update(piFile).digest("hex"),
  environments: [], presets: {}, defaults: [], variants: [],
};

const pipeline = join(folder, "resource/base/pipeline");
const notices = [];
for (const file of readdirSync(pipeline, { recursive: true })) {
  if (!file.endsWith(".json")) continue;
  const nodes = JSON.parse(readFileSync(join(pipeline, file)));
  for (const [name, node] of Object.entries(nodes)) {
    if (name.startsWith("$")) continue;
    for (const template of Object.values(node.focus ?? {})) notices.push({name, template});
  }
}
assert(notices.some(item => item.name === "GachaTicketOnly"));
assert(!notices.some(item => item.name === "GachaDrawConfirmed"));
let focusChecks = 0;
for (const [language, { interfaceKey }] of Object.entries(SUPPORTED_LANGUAGES)) {
  const translations = JSON.parse(readFileSync(join(folder, pi.languages[interfaceKey])));
  for (const { name, template } of notices) {
    const content = typeof template === "string" ? template : template.content;
    assert(content.startsWith("$focus."), name);
    const expected = translations[content.slice(1)];
    const { text, channels } = await audit.namespace.render(template, language, { [interfaceKey]: translations });
    assert(expected?.trim() && text === expected, name + " / " + interfaceKey);
    if (name === "GachaTicketOnly" || /^Battle(Workshop|Gym).*Locked$/.test(name)) {
      assert(channels.includes("log") && channels.includes("toast"), name);
    }
    focusChecks++;
  }
  for (const resource of pi.resource) {
    const env = buildPiEnvVars({ projectInterface: pi, controllerName,
      resourceName: resource.name, translations, language, maaVersion });
    assert.equal(env.PI_CLIENT_LANGUAGE, interfaceKey);
    assert.equal(JSON.parse(env.PI_RESOURCE).name, resource.name);
    assert.equal(JSON.parse(env.PI_RESOURCE).label, translations[resource.label.slice(1)]);
    assert.equal(JSON.parse(env.PI_CONTROLLER).label, translations[pi.controller[0].label.slice(1)]);
    report.environments.push(env);
  }
  for (const group of pi.group) assert(translations[group.label.slice(1)]?.trim(), group.name);
  for (const item of [...pi.preset, ...pi.task]) {
    for (const key of [item.label, item.description]) assert(translations[key.slice(1)]?.trim(), key);
  }
}

const { groupedTasks, ungroupedTasks } = audit.namespace.panel(pi);
assert.equal(ungroupedTasks.length, 0);
report.groups = Object.fromEntries(Array.from(groupedTasks, ([name, tasks]) => [
  name, Array.from(tasks, task => task.entry),
]));
assert.equal(Object.keys(report.groups).length, pi.group.length);
assert.deepEqual(Object.values(report.groups).flat().sort(), pi.task.map(t => t.entry).sort());
for (const list of Object.values(report.groups)) assert(list.length > 0);

function verify(preset) {
  const selected = apply({ ...pi, preset: [preset] }, preset.name);
  assert.equal(selected.length, preset.task.length);
  return selected.map((item, i) => {
    const request = preset.task[i];
    assert.equal(item.taskName, request.name);
    assert.equal(item.enabled, true);
    const task = pi.task.find(t => t.name === request.name);
    const expected = task.pipeline_override ? [task.pipeline_override] : [];
    function include(name) {
      const def = pi.option[name], choice = request.option?.[name] ?? def.default_case;
      if (def.type === "input") {
        const settings = Object.fromEntries(def.inputs.map(field => {
          const value = choice?.[field.name] ?? field.default;
          assert.equal(field.pipeline_type, "int");
          assert(new RegExp(field.verify).test(value), field.name);
          return ["{" + field.name + "}", Number(value)];
        }));
        expected.push(JSON.parse(JSON.stringify(def.pipeline_override), (_, value) =>
          typeof value === "string" && Object.hasOwn(settings, value) ? settings[value] : value));
        return;
      }
      const choices = Array.isArray(choice) ? choice : [choice];
      const picked = def.cases.filter(c => choices.includes(c.name));
      assert.equal(picked.length, choices.length, name);
      for (const c of picked) {
        if (c.pipeline_override) expected.push(c.pipeline_override);
        for (const nested of c.option ?? []) include(nested);
      }
    }
    for (const name of task.option ?? []) include(name);
    let patches;
    for (const resource of pi.resource) {
      patches = JSON.parse(generateTaskPipelineOverride(item, pi, controllerName, resource.name));
      assert.deepEqual(patches, expected, preset.name + " / " + request.name);
    }
    return { entry: task.entry, patches };
  });
}

report.defaults = verify({ name: "独立添加", task: pi.task.map(({name}) => ({name})) });
for (const preset of pi.preset) report.presets[preset.name] = verify(preset);

// 复核只读旧队列报告。只向同版 MXU 工具函数传入合成选项，绝不加载本机配置。
// appStore 恢复普通任务时，先初始化默认值，再合并过滤后的有效保存值。
const oldSelect = caseName => ({ type: "select", caseName });
const oldSwitch = value => ({ type: "switch", value });
const oldCases = [
  ["领取体力", { 体力领取方式: oldSelect("固定 50"), 重新检查已记录项目: oldSwitch(true) }, { 体力领取方式: "固定 50" }],
  ["每日免费单抽", { 重新检查已记录项目: oldSwitch(false) }, {}],
  ["自动打工", { 派遣上限: oldSelect("最多 2 项"), 一键打工: oldSwitch(false) }, { 派遣数量: "在岗 5 项", 一键打工: "No" }],
  ["普通主线推图", { 主线场次上限: oldSelect("1 场"), 是否使用体力药剂推关: oldSwitch(true) },
    { 是否使用体力药剂推关: "Yes" }],
  ["集结之塔推关", { 集结之塔场次: oldSelect("仅预览") }, {}],
  ["从准备页刷取同一关", { 同关刷取场次上限: oldSelect("1 场") }, { 刷取限制: "当前体力上限" }],
  ["自动抽取XP卡", { XP卡房间: oldSelect("自动选舱"), XP卡用券兑换: oldSwitch(true) }, { XP卡用券兑换: "Yes" }],
];
for (const [name, saved, expected] of oldCases) {
  const task = pi.task.find(t => t.name === name);
  assert(task, name);
  const cleaned = audit.namespace.sanitizeOptionValues(saved, pi.option);
  assert.equal(Object.keys(cleaned).length, Object.keys(saved).length - 1, name);
  const optionValues = { ...audit.namespace.initializeAllOptionValues(task.option ?? [], pi.option), ...cleaned };
  const [explicit] = verify({ name: "旧队列核对", task: [{ name, option: expected }] });
  for (const resource of pi.resource) {
    const restored = { taskName: name, enabled: true, optionValues };
    const patches = JSON.parse(generateTaskPipelineOverride(restored, pi, controllerName, resource.name));
    assert.deepEqual(patches, explicit.patches, name);
  }
}
assert(!pi.task.some(t => t.name === "领取打工产出"));
for (const task of pi.task) {
  function variants(name, parents) {
    const def = pi.option[name];
    if (def.type === "input") {
      const examples = def.inputs.length === 2
        ? [{ chapter: "1", stage: "18" }, { chapter: "11", stage: "4" }, { chapter: "99", stage: "999" }]
        : (name === "手填素材场数" ? ["1", "2", "3"] : ["1", "2", "7", "35", "999999999"]).map(runs => ({ runs }));
      for (const value of examples) {
        const option = { ...parents, [name]: value };
        const [result] = verify({ name, task: [{ name: task.name, option }] });
        report.variants.push({ ...result, name, value, selection: option });
      }
      return;
    }
    const cases = def.cases.map(c => c.name);
    const choices = def.type === "checkbox" ? [[], ...cases.map(c => [c]), cases] : cases;
    for (const value of choices) {
      const option = {...parents, [name]: value};
      const [result] = verify({ name, task: [{name: task.name, option}] });
      report.variants.push({ ...result, name, value, selection: option });
      for (const c of def.cases) {
        if ([value].flat().includes(c.name)) {
          for (const nested of c.option ?? []) variants(nested, option);
        }
      }
    }
  }
  for (const name of task.option ?? []) variants(name, {});
}
// 一键开关不得遮住总数。折叠子项的旧输入也不能影响切换后的路径。
for (const [entry, option] of [
  ["WorkAuto", {"一键打工": "Yes", "派遣数量": "在岗 2 项"}],
  ["StoryFarm", {"主线难度": "普通", "主线选关": "指定章节和关卡", "指定主线关卡": {chapter: "1", stage: "18"},
                 "刷取限制": "手动填写场数", "手填刷取场数": {runs: "1"}, "日常通关方式": "逐场战斗"}],
  ["StoryFarm", {"主线难度": "困难", "主线选关": "指定章节和关卡", "指定主线关卡": {chapter: "11", stage: "4"},
                 "刷取限制": "手动填写场数", "手填刷取场数": {runs: "2"}, "日常通关方式": "逐场战斗"}],
  ["StoryFarm", {"主线选关": "自动选择已通关三星", "指定主线关卡": {chapter: "11", stage: "4"},
                 "刷取限制": "当前体力上限", "手填刷取场数": {runs: "2"}}],
  ["SessionDaily", {"培欲处理": "只领取", "日常用券兑换": "Yes"}],
]) {
  const task = pi.task.find(t => t.entry === entry);
  const [result] = verify({ name: "组合", task: [{ name: task.name, option }] });
  report.variants.push({ ...result, name: "组合", value: option });
}
const presetSteps = Object.values(report.presets).flat();
writeFileSync(out, JSON.stringify(report, null, 2) + "\n", { flag: "wx" });
console.log(JSON.stringify({ mxu: rev, interfaceSha256: report.interfaceSha256,
  groups: groupedTasks.size, environments: report.environments.length, defaults: report.defaults.length, presets: pi.preset.length,
  presetSteps: presetSteps.length, variants: report.variants.length, resources: pi.resource.length,
  focusChecks, savedOptionChecks: oldCases.length * pi.resource.length,
  totalCases: (report.defaults.length + presetSteps.length + report.variants.length) * pi.resource.length }));
