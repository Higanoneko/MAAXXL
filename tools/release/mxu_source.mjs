// 与 client.py 一致，只取 MXU v2.5.3 指定提交的文件。工作树里的其他修改不参与验证。
import { execFileSync } from "node:child_process";
import { resolve } from "node:path";

export const revision = "064fe22dcbcd03f7407705369e907cec34ba8a59";

export function readMxu(checkout) {
  const repo = resolve(checkout);
  return (file) => execFileSync(
    "git", ["-C", repo, "--no-replace-objects", "cat-file", "blob", revision + ":src/" + file],
    { encoding: "utf8", windowsHide: true },
  );
}
