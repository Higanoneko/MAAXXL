# MAAXXL 组件与源码

MAAXXL 是非官方项目。[项目源码](https://github.com/Higanoneko/MAAXXL)中的原创代码采用 MIT 许可。游戏名称、图标、商品图和用于识别的游戏画面片段归原权利人所有。

## 构建所用的项目

- [MaaFramework](https://github.com/MaaXYZ/MaaFramework) 与 Python 绑定采用 LGPL v3。原生框架和 Python 绑定的实际版本记录在通用包的 `maafw-version.json` 或便携包的 `maafw/version.json`。从[对应版本的发布页](https://github.com/MaaXYZ/MaaFramework/releases)下载完整源码和构建脚本。通用包随附 SDK 许可，便携包保留 wheel 中的许可文件。
- [MaaCommonAssets OCR](https://github.com/MaaXYZ/MaaCommonAssets/tree/232724783340245a93e304c4209a4d0f34e78c2f) 的许可见 [MaaCommonAssets.txt](MaaCommonAssets.txt)。
- Windows 便携版使用 [MXU v2.5.3](https://github.com/MaaXYZ/MXU/tree/v2.5.3) 的原版可执行文件。[下载此版完整源码](https://github.com/MaaXYZ/MXU/archive/refs/tags/v2.5.3.zip)。许可见便携包中的 `MXU-LICENSE`。Python 许可见 `python/LICENSE.txt`，运行依赖许可保留在各自的分发目录中。
- 桌面通用版使用 [MFAAvalonia](https://github.com/MaaXYZ/MFAAvalonia) 的原版客户端。许可见 [GPL-3.0.txt](GPL-3.0.txt)。每次发行说明列出对应版本和源代码。Android 集成包不含桌面客户端。
