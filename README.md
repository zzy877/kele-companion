# 可乐 · 本地 AI 陪伴程序

一个在 Windows 本机运行的 AI 聊天与桌面陪伴项目，包含聊天、独立记忆、情绪表达、语音、视频通话界面、只读文件分析和高数符号验算。

这是经过隐私整理的代码版本，不包含任何个人的聊天、记忆、日记、照片、录音、账号密码、模型服务密钥或已配对设备信息。首次启动会建立一份新的本地数据，不能用本仓库恢复任何人的旧记忆。

## 安装与启动

建议使用 Windows 10/11、Python 3.12 和现代浏览器。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run.py --init-config
.\.venv\Scripts\python.exe run.py --host 127.0.0.1 --port 8722
```

打开 http://127.0.0.1:8722 。未配置模型密钥时只有离线规则回复；在本机设置界面填写自己申请的模型服务密钥后，才能调用相应服务。

桌面形象另需 `requirements-desktop.txt` 中的依赖。首次启用前运行 `python make_icons.py` 生成本机托盘图标，再运行 `python desktop_companion.py --control-center`。也可继续使用网页界面。

## 功能与限制

- 情绪是程序状态与模型表达的模拟，不等于真实人类情绪或自我意识。
- 只读附件支持文本、PDF、DOCX、XLSX 和 PPTX。模型服务会接收本轮用于分析的提取文本；扫描版 PDF 暂不提供 OCR。不要发送密码或私密资料。
- SymPy 支持求导、积分、极限、方程与展开等验算，不能替代严格证明。
- 语音、摄像头与桌面工具需要本机设备、相应依赖及明确启用。语音或视觉内容可能发送至所配置的服务商。
- 视频全段解码需要另行获取 FFmpeg；本仓库不携带安装包或可执行文件。将官方适合当前系统的 FFmpeg 与 ffprobe 放在 `tools/ffmpeg-local/bin/`，这部分不会纳入 Git。
- 手机入口代码保留，但不携带手机配对记录、证书或网络配置，下载本仓库不代表手机已可连接。
- 模板默认关闭主动消息、按 IP 查询天气、摄像头和电脑操作。原有电脑上的个人版本不会被这份模板修改。

## 隐私与提交

`config.json`、`config.json.*`、`.env*`、`data/`、数据库、密钥、证书、日志和备份必须保留在本机。无密钥的模板是 `config.example.json`。

提交前检查真正暂存的全部内容：

```powershell
python tools/check_release.py --staged
```

该工具会拦截常见凭据格式、私人运行文件和图片元数据，输出只显示文件位置与问题类别。它是辅助检查，不能保证自动识别所有个人信息。新克隆的仓库如要启用提交前检查，可运行 `git config core.hooksPath .githooks`；此项只影响本地仓库。

不要把整台电脑的项目工作目录打包提交，也不要用 `git add -f` 绕过忽略规则。先使用私有仓库，不配置自动部署、不添加不必要的协作者。

## 检查

```powershell
python -m unittest discover -v
python test_app.py
```

测试应在独立副本中运行。不要把个人版本的 `data/` 或密钥配置复制进测试仓库。

## 第三方资源

依赖清单和授权说明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。上游库与 VRM 模型的原有许可和署名保留，不把第三方模型笼统归为本项目代码的许可。当前版本未为原创代码新增开源授权。
