# 可乐 · 每个人自己的本地 AI 伙伴

为自己起一个称呼，也为伙伴选一个名字。可乐可以是日常陪伴、轻松的朋友或一起学习的搭档；名字、个性、记忆和外观由当前使用者自己设置。

本项目在各自的电脑上运行，不携带开发者的 API 密钥、聊天、记忆、日记或配对信息。每个人使用自己的模型连接和本机数据，不是多人共用一个无认证服务。情绪是程序模拟，不代表真实人类情绪或自我意识。

## 第一次使用

Windows 用户优先使用 [Releases](https://github.com/zzy877/kele-companion/releases) 中的安装包或完整便携包（发布后可下载）。双击安装后从桌面“可乐 App”打开，使用独立窗口，无需另装 Python。需要 Microsoft Edge WebView2 Runtime。安装、更新和卸载保留本机个人档案；首次启动仍需设置自己的伙伴与模型连接。

从源码运行独立 Windows 窗口可安装 `requirements-windows.txt` 后执行 `python kele_app.py`。安装包构建、托盘退出、档案位置与分发限制见 [Windows App 说明](packaging/README.md)。

推荐 Windows 10/11、Python 3.12 和现代浏览器。下载或克隆代码后，在代码目录执行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe start.py
```

以后可以双击 `启动个人版.cmd`。启动器打开当前档案的本机页面，不会接入另一个档案。首次使用向导可设置名字、称呼、个性、相处方式，以及可选的模型连接。

没有密钥可以离线查看界面，但规则回复不具备完整模型能力。在线模型需要自己申请 API，费用由服务商决定；相关对话和记忆可能随请求发送给所选服务商。密钥保存在本机配置，不加入代码仓库。

## 独立档案

默认数据位置：Windows 为 `%LOCALAPPDATA%\KeleCompanion\profiles\default\`；Linux 为 `$XDG_DATA_HOME/kele-companion/profiles/default/`，未设置时为 `~/.local/share/kele-companion/profiles/default/`。桌宠和部分语音/电脑工具主要面向 Windows。

配置、聊天、记忆、情绪、日记、形象和配对资料分别保存在当前档案中，更新代码不需要复制私人数据。同一台电脑可以创建多个伙伴：

```powershell
.\.venv\Scripts\python.exe start.py --profile morning
.\.venv\Scripts\python.exe start.py --profile study
```

档案标识允许 1–32 位小写英文字母、数字、短横线或下划线。档案有各自的数据路径和默认端口，不提供网页跨档案切换接口。端口碰巧被占用时，用 `--port 18999` 另选端口。也可用 `--data-home` 指定数据根目录，勿放入代码仓库。

这是本机数据隔离，不是对抗同一操作系统账号下恶意程序的安全沙箱。多人共用电脑时应使用各自的系统账号；不要将本机服务直接暴露到公网。

旧目录已有 `config.json` 或 `data/app.db` 时，直接运行 `run.py` 保留旧路径和身份保护，不会自动搬移、清空或导入数据。要另建新伙伴，显式运行 `start.py --profile 新的英文标识`。安装本项目不会获得其他人的记忆。

## 自定义形象

打开 **设置 → 你的伙伴，你的样子**：

- 内置 3D 形象可选择预设，或自行调整上衣、下装、头发与配饰颜色。
- 静态 PNG、JPEG、WebP 头像上限 4 MB，重新编码后存入本机档案，不修改原图。
- 自包含的 **VRM 1.0** 模型上限 16 MB，需要必要的人形骨骼、内置全部资源。外部 URI、未知渲染扩展、无效骨骼与超限文件会被拒绝。VRM 0.x、Live2D、普通 GLB、FBX 和视频暂不支持导入。
- 可调整场景、景别与内置配饰。刷新后继续使用已保存设置；导入模型保留原材质，不强套内置衣着颜色。

网页聊天和视频通话使用当前形象。静态图不会自动生成人形骨骼或肢体动作。桌宠可使用另选的头像作为轻微动态封面；只导入 VRM 而未选头像时，桌宠仍使用内置图集。外观文件只用于本机展示，不自动发给模型服务。导入前请确认有权使用形象。

## 桌面陪伴与退出

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-desktop.txt
.\.venv\Scripts\python.exe desktop_companion.py --profile default --control-center
.\.venv\Scripts\python.exe stop.py --profile default
```

常驻状态和启动入口按档案区分；启动、守护和停止工具检查服务身份，避免误操作其他档案。退出不删除聊天与记忆。自行指定过端口时，停止命令也可带同一个 `--port`。

## 已有功能与权限

支持文字/语音、情绪表达、记忆、日记、视频通话界面、只读文件分析与 SymPy 高数验算。文件分析内容可能发送给配置的模型服务；扫描 PDF 暂无 OCR，符号验算不能替代严格证明。

全段视频解码需要自行获取 FFmpeg，将它与 ffprobe 放在 `tools/ffmpeg-local/bin/`；没有打包二进制程序。手机入口需要每份档案自行配置 HTTPS 与设备配对，不附带现成公网入口或证书。

主动联系、主动出声、IP 天气查询、摄像头与电脑操作默认关闭，按需要自行启用。自定义性格不会绕过工具权限。

## 测试、提交与授权

测试入口会创建临时档案并移除继承的模型密钥，避免测试写入日常使用的聊天数据：

```powershell
python tools/run_tests.py
python tools/check_release.py --staged
```

检查器扫描完整 Git 索引，拦截常见凭据和敏感运行文件，但不保证识别所有私人内容。不要提交真实配置、`.env`、`data/`、档案、照片录音、证书和配对资料，不用强制添加绕过忽略规则。

原创项目代码采用 [MIT 许可](LICENSE)。第三方网页库、VRM 模型及衍生形象有各自许可和用途限制，见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)，不能笼统当作 MIT 授权。公开发布前仍需复核隐私与资源许可。
