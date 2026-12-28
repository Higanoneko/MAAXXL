/** 可变连续圆角。只重算透明度，完整保留 72429 的 RGB，包括不可见角落。 */
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync, writeFileSync } from "node:fs";
import { PNG } from "pngjs";

const standard = 23;
const samples = 16;

// 超椭圆 |x|^n + |y|^n = 1。按与等效圆角在 45° 方向的交点求 n。
// 整个轮廓共用一条连续曲线，没有直线与固定半径圆弧的拼接点。
function coverage(side, percent) {
  assert(Number.isFinite(percent) && percent >= 1 && percent <= 50, "圆角比例应为 1～50");
  const power = -Math.LN2 / Math.log1p(-(2 - Math.SQRT2) * percent / 100);
  const length = side * samples;
  const axis = Float64Array.from({ length }, (_, i) => (Math.abs(2 * i + 1 - length) / length) ** power);
  return (x, y) => {
    let count = 0;
    for (let i = x * samples; i < (x + 1) * samples; i++) {
      for (let j = y * samples; j < (y + 1) * samples; j++) {
        if (axis[i] + axis[j] <= 1) count++;
      }
    }
    return Math.round(255 * count / (samples * samples));
  };
}

function render({ width, height, data }, percent) {
  assert.equal(width, height, "图标必须为方形");
  const pixels = Buffer.from(data);
  const alpha = coverage(width, percent);
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) pixels[4 * (y * width + x) + 3] = alpha(x, y);
  }
  return { width, height, data: pixels };
}

const [input, output, ratio = standard] = process.argv.slice(2);
if (input || output) {
  assert(input && output, "node tools/app_icon.mjs 输入.png 新文件.png [比例百分数]");
  const original = PNG.sync.read(readFileSync(input));
  const result = render(original, Number(ratio));
  const encoded = PNG.sync.write(result);
  assert(PNG.sync.read(encoded).data.equals(result.data), "PNG 导出改变了像素");
  writeFileSync(output, encoded, { flag: "wx" });
} else {
  const icon = PNG.sync.read(readFileSync(new URL("../assets/MAAXXL.png", import.meta.url)));
  assert.equal(icon.width, 256);
  const rgb = icon.data.filter((_, i) => i % 4 !== 3);
  assert.equal(createHash("sha256").update(rgb).digest("hex"),
    "4706ec8bf28105f1ba4e576e1664b52c64e104cafed22799329896e3b00d34b5", "灰猫原图的 RGB 有变动");
  assert(icon.data.equals(render(icon, standard).data), "项目图标没有使用标准连续圆角");
  console.log("MAAXXL · 256 × 256 · 连续圆角 " + standard + "%");
}
