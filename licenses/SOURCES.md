# MAAXXL 组件与源码

MAAXXL 是由 [higanoneko](https://github.com/Higanoneko) 维护的非官方项目。[项目源码](https://github.com/Higanoneko/MAAXXL)中的原创代码采用 MIT 许可。游戏名称、图标、商品图和用于识别的游戏画面片段归原权利人所有。

自动打工的 M、L 伙伴索引来自游戏静态角色与技能配置、卡片特征和五语任务标题。早期版本参照 [SectionHunk 角色资料](https://sectionhunk.moe/char)。客户端只保留编队需要的分类与卡面特征，不包含完整技能库或角色原图。

碎片目录根据游戏静态角色编号和品质整理，五语物品名比对了 [SectionHunk 物品表](https://sectionhunk.moe/bag)。编号 10443 至 10449 的缺失图标取自该站的物品图（例如 [IP10447](https://sectionhunk.moe/img/items/IP10447.webp)）。这些游戏素材仅用于标识和识别对应商品。

## 框架与识别资源

- [MaaFramework](https://github.com/MaaXYZ/MaaFramework) 和 Python 绑定使用 LGPL v3。原生框架及绑定版本记录在MFA 和 Android 包的 `maafw-version.json` 或MXU 包的 `maafw/version.json`。可从[对应版本的发布页](https://github.com/MaaXYZ/MaaFramework/releases)取得源码和构建脚本。MFA 和 Android 包保留 SDK 许可，MXU 包保留 Python 包附带的许可。
- [MaaCommonAssets OCR](https://github.com/MaaXYZ/MaaCommonAssets/tree/232724783340245a93e304c4209a4d0f34e78c2f) 使用子模块指定的模型，许可见 [MaaCommonAssets.txt](MaaCommonAssets.txt)。

## Windows x64 MXU

客户端以 [MXU v2.5.3 源码](https://github.com/MaaXYZ/MXU/archive/064fe22dcbcd03f7407705369e907cec34ba8a59.zip) 为基础，沿用上游 AGPL v3，许可全文见根目录的 `MXU-LICENSE`。MAAXXL 于 2027-01-01 修改了引导跳过和完成逻辑、开发选项、五语文案及版本信息，并替换文件名、产品标识、发行者和图标。修改部分与上游客户端一起按 AGPL v3 提供。

[MAAXXL 仓库](https://github.com/Higanoneko/MAAXXL) 提供本次的[客户端构建脚本及源码补丁](https://github.com/Higanoneko/MAAXXL/tree/main/tools/release)、[资源处理脚本](https://github.com/Higanoneko/MAAXXL/blob/main/tools/brand_windows.mjs)、[图标](https://github.com/Higanoneko/MAAXXL/blob/main/assets/MAAXXL.png)与[构建步骤](https://github.com/Higanoneko/MAAXXL/blob/main/docs/zh_cn/development.md#初始化与构建)。MXU 包也随附 `licenses/mxu.patch`。在上述 MXU 源码根目录执行 `git apply <补丁绝对路径>` 可还原变更。项目中的 `python -m tools.release.native` 会自动取回指定提交、应用补丁并从锁文件编译。

[OpenCV 5.0.0](https://github.com/opencv/opencv/tree/40738fb16ceddb5fb3fea747585f7ce6abb0605b) 按 [vision.py](https://github.com/Higanoneko/MAAXXL/blob/main/tools/release/vision.py) 选取核心、图像处理、PNG 编解码及 Python 绑定。相关许可见 MXU 包 `licenses` 目录中的 `OpenCV.txt`、`libpng.txt` 和 `zlib.txt`。Python 许可见 `python/LICENSE.txt`，NumPy 和其他运行依赖的许可保留在 `python/Lib/site-packages` 对应的分发目录中。

## MFA 与 Android 集成包

MFA 版使用 [MFAAvalonia](https://github.com/MaaXYZ/MFAAvalonia)，发行说明列出所用版本和源代码。2027-01-01 起，MAAXXL 通过[资源脚本](https://github.com/Higanoneko/MAAXXL/blob/main/tools/brand_windows.mjs)将 Windows 版 `MFAAvalonia.exe` 的 `CompanyName` 设为项目发行者 `higanoneko`。保留客户端产品名、版本、版权和原始 DLL。该启动器和修改沿用上游的 [GPL v3](GPL-3.0.txt)。Android 集成包不含桌面客户端。
