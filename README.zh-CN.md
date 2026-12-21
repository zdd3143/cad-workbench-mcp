# CAD Workbench MCP

[English](README.md) · [客户端设置](docs/clients.md) · [工具说明](docs/tools.md) · [隐私边界](SECURITY.md)

把本机的 CAD 工具接入 Codex、Claude Code 等支持 MCP 的客户端。可以用中文查文字、改图名、移动带门窗的直墙和准备打印用 PDF。每次先看修改范围，启用保存后再另存副本。

比如，给助手发这句话。

> 找出图里写着“草稿”的地方，告诉我分别在哪个图层、哪个位置。等我选中一处，再预览改成“复核稿”的效果，先别保存。

如果有重名文字，助手可以先问你选哪一处。实际执行时，工作台会核对原文、对象、图层是否锁定，以及源图有没有更新。

## 用 Codex 试一次

需要 Python 3.12 或更新版本和已安装的 Codex CLI。下载源码，在项目目录打开 PowerShell。以下命令在仓库外创建一个专用图纸目录。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
New-Item -ItemType Directory -Path ..\cad-inbox -Force
$python = (Resolve-Path .\.venv\Scripts\python.exe).Path
$inbox = (Resolve-Path ..\cad-inbox).Path
codex mcp add cad-workbench -- $python -I -m cad_workbench --root $inbox
codex mcp get cad-workbench
```

往 `cad-inbox` 里放一份有权处理的图纸副本，开启新会话，请助手列出可用图纸。默认只开放查找和预演。要生成新文件，在服务启动参数末尾加 `--allow-save`，并在客户端为 `save_copy` 设置逐次审批。[查看具体配置](docs/clients.md)。

## 能改什么

- **文字**　处理模型空间内的单行文字、受支持的多行文字和块属性。一次只改一个对象。文字过长、格式冲突或源图已变化时会阻止不安全的修改。
- **墙体**　识别符合约定的毫米图框、墙线、洞口边线和门窗块。预演会列出门窗、关联填充、尺寸和留在原位的对象。只支持部分图层和块命名，无法识别的墙请在原软件里处理。
- **打印**　按识别到的图框选择页码，生成黑白 PDF。没有标准图框时整图适配 A3，不能用来按比例量尺寸。服务不会直接启动打印机。

改图引擎支持 2007 及以后版本的标准 UTF-8 文本 DXF。Windows 上处理 DWG 需自行安装 [ODA File Converter](https://www.opendesign.com/guestfiles/oda_file_converter)，将服务环境变量 `CAD_ODA_CONVERTER` 设为程序绝对路径。请按发行方许可使用。

## 不接模型也能用

在已激活的虚拟环境中执行 `python -m pip install ".[desktop]"`，运行 `cad-workbench` 打开图形界面，或运行 `cad-workbench-chat` 试用中文指令。点 **打开图纸** 开始操作。桌面版副本和核对记录在用户主目录下的 `CAD-Workbench` 文件夹。

MCP 服务不需要模型密钥。客户端可将命中的文字、文件名和坐标发送给自己的模型服务。桌面对话版默认离线，手动启用模型后会发送本次指令。不要把保密图纸直接放进代码仓库，也不要在公开问题中粘贴真实项目内容。

工具不判断建筑或结构方案是否可行。交付前请在原 CAD 软件中复核相邻构件、其他视图、标注、字体和打印比例。仓库不含实际工程资料、第三方程序和字库。

开源许可为 [AGPL-3.0-only](LICENSE)。
