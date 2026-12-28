# CAD Agent · 二维设计与图纸复刻

在 Windows x64 上用浏览器打开本机工作台。在右侧描述要画的图，或直接拖入 PDF、PNG、JPG、BMP、TIFF。两条路径都能得到可选、可测量的二维图元。网页可以导出 DXF、PDF、PNG。DWG 导出需安装 AutoCAD 2026 完整版。

![通过拱桥原句生成的立面、平面和横断面及可修改设计假设](docs/studio.png)

## 先试这两件事

1. 点「新建」，输入「帮我生成一个长20m、宽5m的拱桥」，按 Ctrl + Enter。查看右侧的跨视图实测值。接着输入「把拱顶提高1m，桥面宽度保持不变」。从历史记录恢复上一版。
2. 保持「原样复刻」，选择页码后导入 PDF，或把图片拖到画布。点「线稿」隐藏底图，选一条线试着移动。「差异」中红色表示底图边缘未被图线覆盖或文字待确认，蓝色表示底图外的图线。用「校准」点两端并输入实际毫米数，再用另一段尺寸复核。

拱桥示例将总长 20 m 与总宽 5 m 作为明确约束。单跨、对称圆弧、两端各内缩 1.2 m、桥面相对拱脚高 4.4 m 和初始矢高 2.4 m 是可改的构图假设。修改后矢高为 3.4 m。图中支承仅作示意，净跨、计算跨径、材料、截面与荷载均未确定。**概念图未进行结构计算，不供施工。**

## 安装和运行

网页版需要 Git、Python 3.12 x64（含 py 启动器）和浏览器。首次安装需联网获取锁定版本。以下命令在仓库根目录执行。若还需要 AutoCAD 插件，请先安装能编译 net8.0-windows 的 .NET SDK，并去掉 -NoPlugin。

```powershell
# 没有 E 盘时，请将工作目录设为本机可写目录，后续启动也使用同一设置
# $env:CAD_AGENT_WORK = "$env:LOCALAPPDATA\CadAgent\Runtime"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1 -NoPlugin
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\run.ps1
```

默认环境目录是 `E:\codex work\CAD-Agent`。本机安装完成后也可双击 **CAD Agent.cmd**。浏览器会打开 [本机工作台](http://127.0.0.1:18763/)。服务只监听本机回环地址，关闭标签页后仍可重新访问。空项目库首次启动会生成一个拱桥示例。

项目、源文件副本、历史版本和已验证的导出缓存保存在 `%LOCALAPPDATA%\CadAgent\Data`。备份时请先退出程序。API 密钥和本机会话凭据使用当前用户的 Windows DPAPI 保护。请勿提交此目录。

## 文字生成与改图

| 方式 | 能做什么 | 如何使用 |
|---|---|---|
| 本地绘图 | 用中文尺寸规则组合投影、圆弧和阵列，保留带孔板、法兰、四房实验室 | 直接输入描述，无需密钥 |
| 开放式设计 | 由模型规划参数、多个视图和任意受支持的图元组合 | 右上「模型设置」填写兼容 Chat Completions、JSON 输出的 HTTPS 地址、模型和密钥，再选择云端并授权 |
| 图片理解 | 由视觉模型理解导入页面并尝试生成参数化方案 | 先本地导入，再授权发送整页预览与文字 |

本地可以试「画一个外径120的正六边形，分度圆直径80，6个直径8的孔」「画一个长200宽100的矩形，中心开直径40的圆孔」「钢板长500宽300圆角R20安装孔直径20边距40中孔直径100」。默认长度单位为 mm。手工拖动、复制、旋转或删除图元会将参数化版本转成普通几何，原版本可在历史中查找。

本地模式的对象和中文句式有限，复杂或陌生对象需要模型。模型可组合线、折线、多边形、矩形、圆、三点圆弧、文字、标注、三角函数和有界重复。表达式通过白名单解析，子进程展开程序，实测值从图元计算。模型无命令行或原始 CAD 命令执行权限。没有完成真实云端陌生题盲测，结果需人工核对。

在右侧「设计助手」选择已配置的模型。MiMo 使用本机服务启动时的 OPENAI_API_KEY。DeepSeek V4.1 Flash 1214 预设读取当前用户加密的 tokenplus.bin。新机器也可在「模型设置」中用 https://api.tokenplus.cn/v1 和 deepseek/deepseek-v4.1-flash-1214 配置自定义接口。密钥仅在本机输入。

试用「帮我生成一个长20m、宽5m的拱桥，细节完善一些」。系统先在本机生成三视图，再请求模型补充构件，校核通过后由用户确认保存。模型仍可能给出不合理的构造，需复核。

云端请求包括本次需求、当前参数和绘图步骤。视觉模式还包括当前页预览。请先脱敏。快速、标准、深度模式分别限制 2、5、10 次模型请求，校核失败后的修正也计入次数。次数上限针对单个任务。模型正文为空或被截断时，最多再请求一次精简输出。连续收到相同的无效方案时提前停止。界面显示当前请求进度和成功任务的用量。费用按服务商计费，暂未设置金额上限。

## 图片与 PDF

![JPG 转换后的可编辑线稿。底图已关闭，顶部断口和倾斜边缘仍然保留](docs/trace.png)

- 「原样复刻」保留局部坐标、原有断口、内外边界。矢量 PDF 提取路径、直线虚线、部分圆弧和可提取的旋转文字。混合 PDF 额外描出嵌入位图轮廓。斜线和圆弧的近似结果需人工核对。填充只取边界，遮挡、裁剪、原图层、字体和原生关联标注可能丢失。
- 栅格图按笔画边界提取，粗线常得到两条轮廓，文字主要是线稿。像素和纸面毫米不能直接当作实物尺寸。差异显示为容差 2 像素的边缘对比，文字也会标红。
- 「工程重建」会尝试纠正透视、拟合几何和恢复部分带孔板及法兰参数。可取消预览。暂未提供通用本地 OCR、多比例分区校准和完整的语义重建。
- 每次处理一页，上传限制 32 MB，单项目版本最多 25,000 个基础图元。超限时请先裁切。输出使用新文件名。

## AutoCAD 2026 插件（实验）

通过 NETLOAD 加载 `dist\CadAgentPlugin\Release\net8.0-windows\CadAgentPlugin.dll`，执行 `CADAGENT`。请遵循受信任位置策略。面板会尝试启动本机服务。插件与网页端使用相同的 Windows 用户及数据目录。云端密钥先在网页端配置。

「一句话生成新图」和「原样复刻」以新工作图为目标。修改只针对当前面板最近生成并绑定的图元，复测后再提交。发生切图、手工移动、撤销或图元丢失时请先核实状态。不确定提交结果时先用「核实实体并补交回执」。重启后无法自动恢复绑定，禁止盲目重发。外部图纸任意选区改图尚未开放。

插件已在本机编译。Core Console 未能从临时目录加载探针 DLL，面板内的原生提交、撤销和中断恢复仍需在受信任的 AutoCAD 环境实测。网页端的 DWG 链路已单独验证，默认经过两次独立 Core Console 会话保存、重开并核对几何与标注。

## 本地接口与验证

旧接口和历史项目继续可读。`/api/v1` 保留文件上传、项目、校准、历史、校核与导出。旧重建接口保持工程模式默认值。网页端、插件和 `/api/v2/tasks` 默认使用原样复刻。`POST /api/v2/sessions` 绑定文档，提交任务后用任务号轮询或通过 `WS /api/v2/events?after=序号` 补取事件。预览通过 `actions` 确认或取消。AutoCAD 写入后通过 `receipts` 提交句柄及实测值，状态未知时暂停写入。任务、预览和事件保存在本机项目库。

```powershell
$work = if ($env:CAD_AGENT_WORK) { $env:CAD_AGENT_WORK } else { 'E:\codex work\CAD-Agent' }
$env:TEMP=$work
$env:TMP=$work
& "$work\env\Scripts\python.exe" -B -m pytest -q
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\run.ps1 -Smoke
```

启动自测使用隔离项目并检查网页响应，执行前需保证本机服务端口空闲。100 个合成样件用于验证参数、DXF 回读和异常拒绝，不能代替真实图片识别率评测。

设置环境变量 `CAD_AGENT_LIVE=1` 后运行 pytest 会额外启动 AutoCAD Core Console，验证两版样件的 DWG 回读。默认使用独立进程出图，设置 `CAD_AGENT_DWG_ENGINE=com` 可选择交互式 COM，连续导出时存在连接中断风险。可选原生探针测试需设置 `CAD_AGENT_NATIVE=1` 且构建目录已获本机信任。参阅 [Autodesk 的 Core Console 限制与加载条件](https://help.autodesk.com/cloudhelp/2026/ENU/AutoCAD-Core-Console/files/AUTOCAD_CORE_CONSOLE.html)。API 在 `backend/service.py`，以 Bearer 凭据访问。单机单服务运行，勿将端口暴露到网络。

## 来源和许可

本项目保留仓库原有 [MIT 许可证](LICENSE)。安装脚本在 upstream 下检出两个固定提交，仓库不重复上传第三方源码、Autodesk 程序集、模型或本机图纸。

- [U-C4N/Autocad-MCP](https://github.com/U-C4N/Autocad-MCP/tree/1a8c3415a83bfdbfd491211fb30ffc43b16c291e) 提供 EzdxfBackend 和 ComBackend，见 [MIT 声明](licenses/U-C4N.txt)。
- [puran-water/autocad-mcp](https://github.com/puran-water/autocad-mcp/tree/4e5aa9c6480a2096f739ff191cc5b25306c90281) 独立环境复用 PDF 绘制操作检测，见 [MIT 声明](licenses/Puran.txt)。未启用 File IPC 写入。

再分发前需单独核查所有依赖、字体、图纸和服务授权。
