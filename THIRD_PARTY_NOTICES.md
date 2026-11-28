# 第三方资源与许可

## 网页 3D 库

- three.js：`web/avatar3d/vendor/three*.js`、`GLTFLoader.js` 和 `web/avatar3d/utils/BufferGeometryUtils.js`；MIT 许可见 `web/avatar3d/vendor/THREE-LICENSE.txt`。
- three-vrm：`web/avatar3d/vendor/three-vrm.module.js`；MIT 许可见 `web/avatar3d/vendor/VRM-LICENSE.txt`。

## 当前使用的 VRM 模型

`web/avatar3d/sample.vrm` 基于 pixiv Inc. 的 VRM1_Constraint_Twist_Sample 修改。模型内保留：

- 作者：pixiv Inc.
- 版权：(c) 2022 pixiv Inc.
- 许可：https://vrm.dev/licenses/1.0/
- 修改分发：allowModificationRedistribution
- 再分发：allowRedistribution = true
- 模型的其他用途限制仍以文件中的 VRMC_vrm.meta 和 VRM 许可为准；不能只看“允许再分发”就视为没有使用限制。

未使用的 Seed-san 模型不纳入本次代码导出。项目角色图片和动画图集是绘制或渲染的形象资源，不是聊天用户的照片；导出时已重新编码 PNG，未保留 EXIF、注释、时间或个人路径等附加元数据。图集涉及的上游模型权利不因此消失。

## Python 与媒体工具

Python 包通过 `requirements.txt` 和 `requirements-desktop.txt` 安装，未直接复制本机 vendor 或二进制运行环境。Pillow、pystray、SymPy、mpmath、pypdf、edge-tts、opencv-python、websocket-client、yt-dlp 等分别保有其上游许可。安装和分发时应查阅对应版本的许可。

FFmpeg 未打包。如另行分发其二进制，应根据具体构建版本遵守 LGPL/GPL 等要求。

## 原创代码

Windows 发行包额外使用 pywebview、pythonnet、clr-loader、comtypes，以及系统 WebView2 Runtime。第三方组件保持其上游许可；构建脚本会收集已安装 Python 包的许可文件到安装包 `licenses` 目录。WebView2 Runtime 由微软提供，不在本包内重新分发。Inno Setup 只用于构建安装器，使用时应遵守所选编译器版本许可。

原创代码采用根目录 LICENSE 中的 MIT 许可。该许可不替代上述第三方库、模型或衍生形象的许可；导入的自定义资源也不自动获得再分发授权。公开发布仍需复核隐私与资源授权。
