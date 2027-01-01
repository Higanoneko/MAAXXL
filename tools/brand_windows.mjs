// 只读取上游客户端，向新路径写入发行版启动器。resedit 默认拒绝带签名的文件。
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { basename } from "node:path";
import { Data, NtExecutable, NtExecutableResource, Resource } from "resedit";

const [source, target, author, logo] = process.argv.slice(2);
assert(source && target && author);
const isMxu = basename(target) === "MAAXXL.exe";
assert(isMxu ? !!logo : !logo && basename(target) === "MFAAvalonia.exe");

const one = (entries) => {
  assert.equal(entries.length, 1, "客户端资源布局发生变化");
  return entries[0];
};
const groupOf = entries => one(Resource.IconGroupEntry.fromEntries(entries));
const versionOf = entries => one(Resource.VersionInfo.fromEntries(entries));
const program = file => file.getAllSections().filter(s => s.info.name !== ".rsrc")
  .map(s => [s.info.name, s.data]);
const exe = NtExecutable.from(readFileSync(source));
const original = program(exe);
const resources = NtExecutableResource.from(exe);
const version = versionOf(resources.entries);
const locale = one(version.getAllLanguagesForStringValues());
const previous = version.getStringValues(locale);
// MXU 的产品名在编译补丁中已设好，写入图标和发行者之前先校验构建来源。
assert.equal(previous.ProductName, isMxu ? "MAAXXL" : "MFAAvalonia");

const identity = { CompanyName: author };
const icons = [];
if (isMxu) {
  Object.assign(identity, { FileDescription: "MAAXXL", ProductName: "MAAXXL", OriginalFilename: basename(target) });
  const group = groupOf(resources.entries);
  // Pillow 生成小尺寸，256 像素直接复用客户端 PNG，保留原图的连续圆角和透明通道。
  icons.push(...Data.IconFile.from(readFileSync(0)).icons.map(item => item.data));
  icons.push(Data.RawIconItem.from(readFileSync(logo), 256, 256, 32));
  Resource.IconGroupEntry.replaceIconsForResource(resources.entries, group.id, group.lang, icons);
}
const expected = { ...previous, ...identity };
version.setStringValues(locale, identity);
version.outputToResourceEntries(resources.entries);
resources.outputResource(exe);
const output = Buffer.from(exe.generate());

// 重读成品，核实文件属性、图标和程序段。MFA 的 .NET 入口、产品名与版本均保持原样。
const result = NtExecutable.from(output);
const { entries } = NtExecutableResource.from(result);
assert.deepEqual(versionOf(entries).getStringValues(locale), expected);
assert.deepEqual(program(result), original, "客户端程序段变化");
assert.deepEqual(result.getExtraData(), exe.getExtraData(), "客户端附加数据变化");
if (isMxu) {
  const written = groupOf(entries).getIconItemsFromEntries(entries);
  assert.equal(written.length, icons.length);
  for (const icon of icons) {
    // ICO 目录中宽高各占一字节，0 表示 256。
    const match = one(written.filter(other => (other.width || 256) === icon.width && (other.height || 256) === icon.height));
    assert.deepEqual(match.bin, icon.bin, "图标像素与源文件不同");
  }
}
writeFileSync(target, output, { flag: "wx" });
console.log(basename(target), expected.CompanyName, expected.ProductVersion, icons.map(i => i.width).join("/"));
