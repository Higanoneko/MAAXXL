import type { FullConfig } from '@nekosu/maa-tools'

const config: FullConfig = {
  cwd: import.meta.dirname,
  // CI 与本机检查脚本传入 Python 绑定实际加载的版本。单独使用工具时跟随官方 latest。
  maaVersion: process.env.MAAFW_VERSION?.replace(/^v/, '') || 'latest',
  // 默认缓存目录是 `~/.maa-tools`（maa-tools 的 setupMaa：`cfg.maaCache ?? os.homedir()`）。
  // 放进工作区，受限环境（只允许写工作区）下也能跑这条闸门。
  maaCache: '.gate-tmp/maa-tools',
  interfacePath: 'assets/interface.json',
  check: { job: 1 }
}

export default config
