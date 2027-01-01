// 仅处理校验过的 MXU 暂存副本，向空路径写入带 MAAXXL 标识的 Windows 客户端。
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { basename } from "node:path";
import { Data, NtExecutable, NtExecutableResource, Resource } from "resedit";

const [source, logo, target] = process.argv.slice(2);
assert(source && logo && target && basename(target) === "MAAXXL.exe");
const one = (entries) => {
  assert.equal(entries.length, 1, "MXU 资源布局发生变化");
  return entries[0];
};
const groupOf = entries => one(Resource.IconGroupEntry.fromEntries(entries));
const versionOf = entries => one(Resource.VersionInfo.fromEntries(entries));
const program = file => file.getAllSections().filter(s => s.info.name !== ".rsrc")
  .map(s => [s.info.name, s.data]);
const exe = NtExecutable.from(readFileSync(source));
const original = program(exe);
const resources = NtExecutableResource.from(exe);
const group = groupOf(resources.entries);
const version = versionOf(resources.entries);
const locale = one(version.getAllLanguagesForStringValues());
assert.equal(version.getStringValues(locale).ProductName, "mxu");

// Pillow 生成小尺寸，256 像素直接复用客户端 PNG，保留原图的连续圆角和透明通道。
const icons = Data.IconFile.from(readFileSync(0)).icons.map(item => item.data);
icons.push(Data.RawIconItem.from(readFileSync(logo), 256, 256, 32));
Resource.IconGroupEntry.replaceIconsForResource(resources.entries, group.id, group.lang, icons);
const identity = { FileDescription: "MAAXXL", ProductName: "MAAXXL", OriginalFilename: basename(target) };
version.setStringValues(locale, identity);
version.outputToResourceEntries(resources.entries);
resources.outputResource(exe);
const output = Buffer.from(exe.generate());

// 重读成品，核实每一档图标和文件属性，保留上游框架版本及所有程序段。
const result = NtExecutable.from(output);
const { entries } = NtExecutableResource.from(result);
const branding = versionOf(entries).getStringValues(locale);
assert.deepEqual(branding, version.getStringValues(locale));
const written = groupOf(entries).getIconItemsFromEntries(entries);
assert.equal(written.length, icons.length);
for (const icon of icons) {
  // ICO 目录中宽高各占一字节，0 表示 256。
  const match = one(written.filter(other => (other.width || 256) === icon.width && (other.height || 256) === icon.height));
  assert.deepEqual(match.bin, icon.bin, "图标像素与源文件不同");
}
assert.deepEqual(program(result), original, "MXU 程序段变化");
writeFileSync(target, output, { flag: "wx" });
console.log(branding.OriginalFilename, branding.ProductName, icons.map(i => i.width).join("/"));
