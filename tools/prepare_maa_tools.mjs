// 使用 npm 的重试和完整性校验。Maa Tools 1.4.4 的内置下载器有 30 秒超时且不报告下载错误。
import { execFileSync } from 'node:child_process'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, renameSync, writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'

const tag = process.env.MAAFW_VERSION
if (!/^v\d+\.\d+\.\d+(?:-(?:alpha|beta|rc)\.\d+)?$/.test(tag)) {
  throw new Error('请先通过 maafw_release.py verify 获取 MAAFW_VERSION')
}
const version = tag.slice(1)
const packages = ['@maaxyz/maa-node', `@maaxyz/maa-node-${process.platform}-${process.arch}`]
// 与 maatools.config.mts 及 @nekosu/maa-version-manager 的缓存布局一致。
const cache = resolve(import.meta.dirname, '../.gate-tmp/maa-tools/install')
const dest = join(cache, version)
const options = { windowsHide: true, encoding: 'utf8' }

function verify(folder) {
  for (const name of packages) {
    const meta = JSON.parse(readFileSync(join(folder, 'node_modules', name, 'package.json'), 'utf8'))
    if (meta.name !== name || meta.version !== version) throw new Error(`${name} 版本与 ${tag} 不符`)
  }
  const probe = "require('@maaxyz/maa-node'); process.stdout.write(maa.Global.version)"
  const actual = execFileSync(process.execPath, ['-e', probe], { cwd: folder, ...options })
  if (actual !== tag) throw new Error(`Node 实际加载了 ${actual}，期望 ${tag}`)
}

mkdirSync(cache, { recursive: true })
if (!existsSync(dest)) {
  const tmp = mkdtempSync(join(cache, '.npm-'))
  writeFileSync(join(tmp, 'package.json'), '{"private":true}\n')
  execFileSync(process.execPath, [
    process.env.npm_execpath, 'install', '--prefix', tmp, '--no-save', '--package-lock=false',
    '--ignore-scripts', '--no-fund', '--no-audit', '--omit=optional', '--fetch-retries=3',
    '--fetch-timeout=300000', ...packages.map(name => `${name}@${version}`)
  ], { cwd: tmp, ...options, stdio: 'inherit' })
  verify(tmp)
  writeFileSync(join(tmp, 'timestamp'), Date.now().toString())
  renameSync(tmp, dest)
} else {
  verify(dest)
}
console.log(`Maa Tools · Node ${process.version} · MaaFramework ${tag}`)
