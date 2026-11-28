# Windows App 构建与发布

目标环境是 Windows 10/11 x64。`Kele.exe` 提供独立 WebView2 窗口、托盘和开机启动；`KeleWorker.exe` 是控制台子系统的后台任务宿主，主程序隐藏它的控制台。两个文件与 `_internal` 目录必须一起分发。

用户使用安装包或完整便携包，无需安装 Python。需要 Microsoft Edge WebView2 Runtime，通常已经随 Windows 安装；缺失时从 [Microsoft 官方页面](https://developer.microsoft.com/microsoft-edge/webview2/) 获取。不要关闭系统安全保护。

## 从干净源码构建

```powershell
python -m venv .venv-build
.\.venv-build\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv-build\Scripts\python.exe tools\run_tests.py
.\.venv-build\Scripts\python.exe tools\build_windows.py --iscc "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
```

编译器从 [Inno Setup 官方页面](https://jrsoftware.org/isdl.php) 获取，本次验证版本为 6.7.4。请遵守编译器版本的商业使用许可；这不改变本项目原创代码的 MIT 许可。缺少简体中文翻译文件时，构建脚本会从编译器官方源码固定版本下载并核对 SHA-256。

输出目录为 `dist/`。安装包名为 `Kele-Setup-0.2.0-windows-x64.exe`；便携版应压缩完整的 `dist/Kele/`，不要只取一个 EXE。构建脚本只打包指定代码、网页资源和依赖，不从任何个人档案、原安装、桌面照片或 `.env` 中复制内容。

## 数据和退出

每份档案仍在 `%LOCALAPPDATA%\KeleCompanion\profiles\`。程序安装在 `%LOCALAPPDATA%\Programs\KeleCompanion\`，卸载与覆盖安装均不删除档案。关闭窗口默认收起到托盘；托盘“退出可乐”完全退出。应用菜单可切换此行为、开启桌面形象及开机启动。

应用窗口只允许当前本机服务来源，禁止网页自动下载与外部页面接管窗口；麦克风和摄像头使用原生确认提示。不会自动导入旧版聊天或 API 密钥。模型连接仍需每个人自行配置。

## 验证与分发

测试入口 `tools/run_tests.py` 创建临时档案并剔除继承的模型密钥。安装包内部验收选项只接受 `qa-` 开头的测试档案和显式数据目录，禁止借测试写入默认档案。

发布源码前运行 `python tools/check_release.py --staged`。安装包和 ZIP 不进入 Git 源码历史，通过 GitHub Releases 分发。发布前验证清单、资源许可、测试结果与内容隐私。未持有代码签名证书时，包是未签名测试版，不能宣称经过微软认证或保证没有 SmartScreen 提示。产品名称相同不代表拥有其上游模型的所有权利。

未来正式分发还应完成：可信代码签名、更多设备上的安装/语音/摄像头实测，以及经过签名和用户确认的升级渠道。当前版本不自动下载或执行更新。
