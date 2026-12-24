# CAD Agent · 二维工程绘图工作台

Windows x64 的中文 CAD 原型。用尺寸描述生成带孔板或法兰，把矢量 PDF、清晰截图和简单草图转成可编辑图元。桌面端可以独立运行，DWG 交付使用本机 AutoCAD 2026 完整版。

![桌面端实际运行示例](docs/studio.png)

## 安装和运行

需要 Git、Python 3.12 x64（含 py 启动器）、能编译 net8.0-windows 的 .NET SDK 和 .NET 8 Desktop Runtime。首次安装需联网获取锁定版本。PowerShell 在仓库根目录运行：

```powershell
# 没有 E 盘时，请将工作目录设为本机可写目录，后续启动也使用同一设置
# $env:CAD_AGENT_WORK = "$env:LOCALAPPDATA\CadAgent\Runtime"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\run.ps1
```

默认环境目录是 `E:\codex work\CAD-Agent`。本机安装完成后也可双击 **CAD Agent.cmd**。服务只监听 127.0.0.1:18763，随桌面程序启动和退出。首次运行会自动创建带孔板示例。

项目、源文件副本、历史版本和已验证的导出缓存保存在 `%LOCALAPPDATA%\CadAgent\Data`。备份时请先退出程序。API 密钥和本机会话凭据使用当前用户的 Windows DPAPI 保护。请勿提交此目录。

## 试用流程

1. 在示例图的右侧输入「长度修改为600 mm，四个安装孔直径修改为25 mm，其他保持不变」。检查右孔中心 X=560，中孔中心 X=300。点历史版本可以恢复。
2. 在新项目选择法兰模板，输入「法兰 外径200 内径100 分度圆直径160 孔数8 安装孔直径18」。参数以毫米为单位。
3. 选择页码，再导入 PDF 或图片。滑动左栏透明度对照底图。普通 PDF 保留纸面比例，扫描图使用像素。先用校准工具点两点输入实际距离，再逐项核对尺寸。确认后导出新文件。
4. 中键平移、滚轮缩放、Ctrl 多选，空白处框选，拖动平移选中图元。旋转以图形包围盒中心为基准逆时针 90°。手工编辑将当前版本转为普通图元，前一版保留参数。
5. 右上选择 DXF、PDF、PNG 或 DWG。DWG 操作可能启动 AutoCAD，请等待另存和回读结束，期间避免切换文档。遇到中断先检查工作图，程序不会自动重发写操作。
6. 对已确认的带孔板或法兰点击「孔位比选」，比较当前孔位及上下浮动 10% 的候选方案。程序剔除越界和相交方案，并列出最小孔心距、孔至外缘净距。选择新方案会保存版本。此功能只比较几何关系。

**模型可选。** 本地模式用规则解析常见尺寸。设置兼容 Chat Completions 和 JSON 输出的 HTTPS 地址、模型名及自己的密钥后，可以选择云端模式。授权后会发送本轮文字与已有参数，视觉模式二次确认后发送导入页面的整页预览。请先脱敏。模型只能提议模板参数，不能执行代码。模型计费由服务商决定。

## AutoCAD 插件

运行桌面端后，在 AutoCAD 2026 完整版用 NETLOAD 加载 `dist\CadAgentPlugin\Release\net8.0-windows\CadAgentPlugin.dll`，执行 `CADAGENT`。遵循本机受信任位置策略，无需降低安全设置。点击连接，选择本机项目，查看校核、在新文档打开只读 DXF 或从 DXF 副本生成 DWG。插件不修改当前图纸。插件要求使用相同的 Windows 用户及数据目录。

## 当前边界

- 本版为开发原型。机械设计限于二维带孔板、法兰及其简化形式。实验室模板仅为四等分空间示意，不作施工依据。
- 矢量 PDF 处理路径、部分曲线和文字。带有工作台可见参数栏的标准样件可结合几何恢复参数。通用输入不保证还原图块、填充、字体、原始图层或标注关联。混合页的图片可能仅显示为底图。
- 本地图像处理采用轮廓和几何拟合，可能产生双线、漏检及偏差。复杂手写尺寸需人工核准或借助已授权的视觉模型。参考图与工程图精度分开评价。
- 文件回读校核覆盖受支持的基础几何。输出成功不代表设计通过承载、规范或生产审核。图纸请由专业人员复核。
- 实时编辑 AutoCAD 当前文档、通用本地 OCR、复杂多视图、独立 DWG SDK、商业授权管理及三维功能属于后续版本。路线见 [开发方案](CAD智能体开发方案.md)。

## 开发与验证

```powershell
$work = if ($env:CAD_AGENT_WORK) { $env:CAD_AGENT_WORK } else { 'E:\codex work\CAD-Agent' }
$env:TEMP=$work
$env:TMP=$work
& "$work\env\Scripts\python.exe" -B -m pytest -q
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\run.ps1 -Smoke
```

启动自测使用隔离项目并保存界面截图到工作目录。100 个合成样件用于验证参数、DXF 回读和异常拒绝，不能代替真实图片识别率评测。设置环境变量 `CAD_AGENT_LIVE=1` 后运行 pytest 会额外启动 AutoCAD Core Console，验证两版样件的 DWG 回读。默认使用独立进程出图，设置 `CAD_AGENT_DWG_ENGINE=com` 可选择交互式 COM，连续导出时存在连接中断风险。API 在 `backend/service.py`，以 Bearer 凭据访问。单机单服务运行，勿将端口暴露到网络。

## 来源和许可

本项目保留仓库原有 [MIT 许可证](LICENSE)。安装脚本在 upstream 下检出两个固定提交，仓库不重复上传第三方源码、Autodesk 程序集、模型或本机图纸。

- [U-C4N/Autocad-MCP](https://github.com/U-C4N/Autocad-MCP/tree/1a8c3415a83bfdbfd491211fb30ffc43b16c291e) 提供 EzdxfBackend 和 ComBackend，见 [MIT 声明](licenses/U-C4N.txt)。
- [puran-water/autocad-mcp](https://github.com/puran-water/autocad-mcp/tree/4e5aa9c6480a2096f739ff191cc5b25306c90281) 独立环境复用 PDF 绘制操作检测，见 [MIT 声明](licenses/Puran.txt)。未启用 File IPC 写入。

再分发前需单独核查所有依赖、字体、图纸和服务授权。
