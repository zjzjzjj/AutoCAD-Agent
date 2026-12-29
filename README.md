# CAD Agent · 网页设计与 AutoCAD 原生绘图

在 Windows 上通过网页提交需求。服务连接或启动本机 AutoCAD 2026，在新文档中分批创建图元和尺寸，生成布局、打印预览、保存 DWG，再打开文件数据库回读。完成后 AutoCAD 保持打开。网页提供参数修改、测量、对比、版本管理和文件下载。

![拱桥示例的 AutoCAD 打印布局、中文设计说明、标题栏和参数](docs/studio.png)

## 第一次使用

1. 安装 AutoCAD 2026 完整版、支持 net8.0-windows 的 .NET SDK、Git 和 Python 3.12 x64（含 py 启动器）。首次安装需要网络。安装或更新插件前保存工作并关闭 AutoCAD。
2. 在仓库根目录执行下列命令。已有旧版环境可运行 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\install-plugin.ps1` 更新插件，再重启本机服务。

```powershell
# 如需更改工作目录，后续启动也应使用相同设置
# $env:CAD_AGENT_WORK = "$env:LOCALAPPDATA\CadAgent\Runtime"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\run.ps1
```

3. 以后双击 **CAD Agent.cmd** 即可打开[本机工作台](http://127.0.0.1:18763/)。如 AutoCAD 提示加载插件，核对路径为 `%ProgramData%\Autodesk\ApplicationPlugins\CadAgent.bundle\Contents\CadAgentPlugin.dll`，确认来源可信后选择「加载一次」。无需降低 AutoCAD 安全设置。等待连接超时可在加载后点「继续」。
4. 点「新建」，选择「本地绘图」，输入「帮我生成一个长20m、宽5m的拱桥」，按 Ctrl + Enter。等待任务完成，点「在 CAD 中查看」。运行时请保持当前工作图激活，避免手动修改绘制中的对象。

## 图纸与版本

- 拱桥示例将总长 20 m 和总宽 5 m 作为明确约束，生成立面、平面、横断面。默认圆弧、单跨、两端各内缩 1.2 m、桥面相对拱脚高 4.4 m、矢高 2.4 m 均为可修改假设。可以接着输入「把拱顶提高1m，桥面宽度保持不变」。**概念图没有经过结构计算，不供施工。**
- 校准后的模型以毫米 1∶1 绘制。工程图使用纸空间图框、带属性的标题栏、中文说明和锁定视口。默认 A3 横向，尺寸文字过小时升至 A2，说明过长时分布局续排。设计、审核等未知信息留待填写。图纸布局旁的设置可更改设计单位和本机保存目录。
- 默认在 Windows「文档」下的 `CAD Agent\项目名` 保存各版 DWG 和 DXF。各页 PDF 和 PNG 位于「出图文件」。网页打印预览来自 AutoCAD 输出，点击放大。切换到「模型空间」可测量、比较和控制图层显隐，滚轮缩放，中键平移，F 适合窗口。PDF、PNG 下载对应当前布局。
- 参数修改和恢复历史版本都会生成新文件。若上一版 DWG 被改动或移走，任务暂停。可保留手改图，从上个已核实的项目版本另建新图。不会自动合并外部修改。旧项目可点「用 AutoCAD 生成此版本」。
- 「执行记录」查看各阶段。暂停在检查点生效，当前模型请求或 AutoCAD 命令可能需先返回。服务重启后重新进入项目可继续未完成任务。写入状态不明且无有效检查点时禁止重复提交，请先核实工作图。取消不会删除已保存的文件。

## 模型与用量

本地绘图无需密钥，支持带孔板、法兰、简单房间布局、拱桥和部分几何组合。云端模型可在受限的绘图程序中组合线、折线、多边形、矩形、圆、三点圆弧、文字、对齐尺寸、表达式和重复构件。程序在本机校核，模型没有系统命令和任意 CAD 命令权限。复杂构造和不同视图间的一致性仍需人工复核。

选择云端模型后，点击「开始绘制」或按 Ctrl + Enter 会直接发送本轮需求、设计参数和绘图步骤。仅勾选「发送当前页」时附带导入页预览，需模型支持图片。MiMo 使用启动服务时的 `OPENAI_API_KEY`。DeepSeek V4.1 Flash 1214 预设读取本机加密的 `tokenplus.bin`。新机器可在「模型设置」使用兼容 Chat Completions 的 HTTPS 地址、模型名和密钥，例如 `https://api.tokenplus.cn/v1` 与 `deepseek/deepseek-v4.1-flash-1214`。

网页的质量选项控制绘图细节，整图没有固定请求次数上限。模型可分批补充构件。已通过的批次保留，同一步连续 3 次无进展暂停。鉴权失败、超时和需确认的条件会直接提示。可选 Token 预算留空或填 0 即不限。每次请求前按服务商已报告的累计输入和输出检查预算，单次请求可能超额，未报告部分无法计入。实际费用以服务商账单为准。

## 图片与 PDF

选择页码及「原样复刻」或「工程重建」，拖入 PDF、PNG、JPG、BMP 或 TIFF。核对原图图框、范围和比例。普通线稿可拖框只保留完全在范围内的图元，双击清空选区。无真实比例时先画参考图；随后在模型空间用「校准」点两端并输入实际毫米数，再用另一段尺寸复核。原样复刻默认保留原框，工程重建使用新模板。可通过「叠加」和「差异」复核识别结果。

- 「原样复刻」保留局部坐标、原有断口、内外边界。矢量 PDF 提取路径、直线虚线、部分圆弧和可提取的旋转文字。混合 PDF 额外描出嵌入位图轮廓。斜线和圆弧的近似结果需人工核对。填充只取边界，遮挡、裁剪、原图层、字体和原生关联标注可能丢失。
- 栅格图按笔画边界提取，粗线常得到两条轮廓，文字主要是线稿。像素和纸面毫米不能直接当作实物尺寸。差异显示为容差 2 像素的边缘对比，文字也会标红。
- 「工程重建」会尝试纠正透视、拟合几何和恢复部分带孔板及法兰参数。可取消预览。暂未提供通用本地 OCR、多比例分区校准和完整的语义重建。
- 每次处理一页，上传限制 32 MB，单项目版本最多 25,000 个基础图元。超限时请先裁切。输出使用新文件名。

## 运行与验证

本机服务只监听回环地址，使用会话凭据。项目、源文件副本、检查点和历史位于 `%LOCALAPPDATA%\CadAgent\Data`。密钥和会话凭据由当前 Windows 用户的 DPAPI 保护。备份时请退出程序并同时备份各项目 DWG 目录。默认环境目录为 `E:\codex work\CAD-Agent`。

网页使用 `/api/v1` 管理项目和文件，向 `POST /api/v3/tasks` 提交任务，通过任务号查询状态、预览、日志及暂停与恢复操作。`/api/v3/drawings/{project}` 下提供布局、文件、目录和打开操作。原生插件经当前用户加密的本机通道串行执行。旧接口保留兼容性。自动化测试在仓库根目录执行，启动自测需先释放本机服务端口。

```powershell
$work = if ($env:CAD_AGENT_WORK) { $env:CAD_AGENT_WORK } else { 'E:\codex work\CAD-Agent' }
$env:TEMP=$work
$env:TMP=$work
& "$work\env\Scripts\python.exe" -B -m pytest -q
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\run.ps1 -Smoke
```

启动自测使用隔离项目并检查网页响应，执行前需保证本机服务端口空闲。100 个合成样件用于验证参数、DXF 回读和异常拒绝，不能代替真实图片识别率评测。

## 来源和许可

本项目保留仓库原有 [MIT 许可证](LICENSE)。安装脚本在 upstream 下检出两个固定提交，仓库不重复上传第三方源码、Autodesk 程序集、模型或本机图纸。

- [U-C4N/Autocad-MCP](https://github.com/U-C4N/Autocad-MCP/tree/1a8c3415a83bfdbfd491211fb30ffc43b16c291e) 提供 EzdxfBackend 和 ComBackend，见 [MIT 声明](licenses/U-C4N.txt)。
- [puran-water/autocad-mcp](https://github.com/puran-water/autocad-mcp/tree/4e5aa9c6480a2096f739ff191cc5b25306c90281) 独立环境复用 PDF 绘制操作检测，见 [MIT 声明](licenses/Puran.txt)。未启用 File IPC 写入。

再分发前需单独核查所有依赖、字体、图纸和服务授权。
