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

本次整理用于私人代码备份，没有为原创代码擅自选择 MIT、Apache 或其他开源许可证。日后公开前，需要由权利人确定代码许可并再次审核资源授权和隐私。
