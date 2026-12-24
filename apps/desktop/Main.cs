using System;
using System.Linq;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Text.Json.Nodes;
using System.Threading.Tasks;
using System.Net.Http;
using System.Collections.Generic;
using Microsoft.Win32;

namespace CadAgent;

public class Studio : Window
{
    readonly Api api = new();
    readonly Board board = new();
    readonly TextBox prompt = new() { AcceptsReturn = true, TextWrapping = TextWrapping.Wrap, Padding = new Thickness(9), MinHeight = 94, Margin = new Thickness(0, 7, 0, 6) };
    readonly TextBlock status = Label("正在连接本机服务…"), version = Label(""), summary = Label(""), projectName = Label(""), hint = Label("");
    readonly StackPanel layers = new(), parameters = new(), history = new();
    readonly ComboBox projects = new() { Height = 32 }, engine = new() { Height = 32 }, format = new() { Width = 76, Height = 30 };
    readonly TextBox page = new() { Text = "1", Width = 34, Padding = new Thickness(4) };
    readonly CheckBox cloud = new() { Content = "授权此项目发送文字及参数至云端", Margin = new Thickness(0, 10, 0, 8) };
    readonly Stack<int> undo = new(), redo = new();
    readonly Dictionary<string, TextBox> fields = new();
    readonly Dictionary<string, string> names = new()
    {
        ["length"] = "长",
        ["width"] = "宽",
        ["hole_edge_distance"] = "孔中心边距",
        ["hole_diameter"] = "安装孔直径",
        ["center_hole_diameter"] = "中孔直径",
        ["corner_radius"] = "圆角 R",
        ["pitch"] = "分度圆直径",
        ["count"] = "孔数",
        ["outside"] = "外径",
        ["thickness"] = "厚度"
    };
    string pid = "", source = "";
    int rev;
    bool busy, reference;
    string kind = "";
    string[] ids = [];
    JsonNode? current;
    const string sample = "钢板长500，宽300，圆角R20，安装孔直径20，孔中心边距40，中央开直径100的孔";
    static Brush Ink => Board.Color("#172E43");
    static TextBlock Label(string t, double size = 13, bool bold = false) => new()
    {
        Text = t,
        Foreground = Ink,
        FontSize = size,
        FontWeight = bold ? FontWeights.SemiBold : FontWeights.Normal,
        TextWrapping = TextWrapping.Wrap,
        VerticalAlignment = VerticalAlignment.Center
    };
    static StackPanel Row() => new() { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };
    static void Put(Panel p, params UIElement[] controls) { foreach (var c in controls) p.Children.Add(c); }
    static TextBlock Heading(string title)
    {
        var t = Label(title, 14, true); t.Margin = new Thickness(0, 19, 0, 9); return t;
    }
    static Button Btn(string text, Action click, bool accent = false)
    {
        var b = new Button
        {
            Content = text,
            Padding = new Thickness(9, 6, 9, 6),
            Margin = new Thickness(2, 2, 2, 2),
            Background = Board.Color(accent ? "#08786F" : "#E9EFF5"),
            Foreground = accent ? Brushes.White : Ink,
            BorderThickness = new Thickness(0),
            Cursor = System.Windows.Input.Cursors.Hand,
            MinHeight = 29
        };
        b.Click += (_, _) => click(); return b;
    }
    async void Execute(Func<Task> work)
    {
        if (busy) return;
        busy = true; IsEnabled = false; status.Text = "处理中…";
        try { await work(); }
        catch (Exception ex) { status.Text = "未完成 · " + ex.Message; MessageBox.Show(this, ex.Message, "CAD Agent"); }
        finally { busy = false; IsEnabled = true; }
    }
    Button Run(string text, Func<Task> task, bool accent = false) => Btn(text, () => Execute(task), accent);
    public Studio()
    {
        Title = "CAD Agent   /   二维设计工作台"; Width = 1440; Height = 900; MinWidth = 1120; MinHeight = 690;
        WindowStartupLocation = WindowStartupLocation.CenterScreen;
        Background = Board.Color("#F5F8FB"); FontFamily = new FontFamily("Microsoft YaHei UI"); FontSize = 13; Foreground = Ink;
        var shell = new DockPanel { Background = Background }; Content = shell;
        void Attach(UIElement item, Dock where) { DockPanel.SetDock(item, where); shell.Children.Add(item); }
        var top = new DockPanel { Background = Brushes.White, Height = 60, LastChildFill = false };
        var logo = Label("◈   CAD Agent", 21, true); logo.Margin = new Thickness(18, 0, 30, 0); logo.Foreground = Board.Color("#08786F");
        var tools = Row();
        Put(tools, logo, Run("新建", Create), Run("导入图纸", Import, true), Label("  页 "), page,
            Run("撤销", () => Traverse(undo, redo)), Run("重做", () => Traverse(redo, undo)), Btn("适合窗口", board.Fit));
        format.ItemsSource = new[] { "DXF", "DWG", "PDF", "PNG" }; format.SelectedIndex = 0;
        var output = Row(); output.Margin = new Thickness(0, 0, 14, 0);
        Put(output, Btn("模型设置", Settings), format, Run("导出图纸", Save, true));
        DockPanel.SetDock(output, Dock.Right); Put(top, output, tools); Attach(top, Dock.Top);
        status.Margin = new Thickness(14, 6, 12, 6); status.MaxHeight = 50;
        Attach(new Border { Background = Brushes.White, Child = status }, Dock.Bottom);
        var left = new StackPanel { Margin = new Thickness(14, 0, 14, 14) };
        var buttons = Row(); Put(buttons, Run("打开项目", Open), Run("刷新", async () => { await Refresh(); status.Text = "项目列表已更新"; }));
        Put(left, Heading("本机项目"), projects, buttons, Heading("图层"), layers, Heading("参考底图"));
        var alpha = new Slider { Value = .25, Maximum = 1, Minimum = 0 };
        alpha.ValueChanged += (_, _) => { board.Alpha = alpha.Value; board.InvalidateVisual(); };
        Put(left, alpha, Heading("历史版本"), history);
        Attach(new ScrollViewer { Content = left, Width = 206, VerticalScrollBarVisibility = ScrollBarVisibility.Auto }, Dock.Left);
        var right = new StackPanel { Margin = new Thickness(15, 0, 15, 18) };
        engine.ItemsSource = new[] { "本地参数解析", "云端文字设计", "云端视觉识别" }; engine.SelectedIndex = 0;
        var examples = Row();
        Put(examples, Btn("带孔板", () => prompt.Text = sample), Btn("法兰", () => prompt.Text = "法兰 外径200 内径100 分度圆直径160 孔数8 安装孔直径18"),
            Btn("实验室", () => prompt.Text = "长12米宽8米的四房实验室"));
        var actions = Row(); Put(actions, Run("生成 / 修改", Generate, true), Run("孔位比选", Compare), Run("校核", async () => {
            var c = await Call("verify");
            var issues = c["issues"]!.AsArray().Select(x => x!.ToString());
            status.Text = $"已检查 {c["entities"]} 个图元   ·   " + (issues.Any() ? string.Join("，", issues) : "未发现重复图元。未做工程安全校核。");
        }), Btn("清空", prompt.Clear));
        Put(right, Heading("设计助手"), engine, cloud, examples, prompt, actions, Heading("当前图纸"), summary, hint, Heading("设计参数"), parameters,
            Run("确认参数并重建", Confirm, true));
        hint.Foreground = Board.Color("#955010"); hint.Margin = new Thickness(0, 6, 0, 0);
        Attach(new ScrollViewer { Content = right, Width = 300, VerticalScrollBarVisibility = ScrollBarVisibility.Auto }, Dock.Right);
        var center = new DockPanel();
        var bar = new WrapPanel { Margin = new Thickness(0, 7, 0, 7) };
        foreach (string mode in new[] { "选择", "直线", "矩形", "圆", "测量", "校准" }) bar.Children.Add(Btn(mode, () => board.SetMode(mode)));
        foreach (string op in new[] { "复制", "旋转", "删除" }) bar.Children.Add(Btn(op, () => board.Transform(op)));
        var snap = new CheckBox { Content = "捕捉", VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(8, 0, 0, 0), IsChecked = true };
        snap.Click += (_, _) => board.Snap = snap.IsChecked == true; bar.Children.Add(snap);
        DockPanel.SetDock(bar, Dock.Top);
        var footer = Row(); footer.Height = 37; Put(footer, projectName, version);
        DockPanel.SetDock(footer, Dock.Bottom); Put(center, bar, footer, board); shell.Children.Add(center);
        board.Message = t => status.Text = t;
        board.Calibrate = r => Execute(async () =>
        {
            string value = Ask("两点校准", "两点实际距离（毫米）", "");
            if (!double.TryParse(value, out var val) || val <= 0) { status.Text = "校准已取消"; return; }
            await Update(await Call("apply", new() { ["mode"] = "scale", ["ratio"] = val / r }));
        });
        board.Edit = items => Execute(async () =>
        {
            if (kind != "general" && MessageBox.Show(this, "手工编辑会将此版本转为普通图元，解除参数关联。可从历史版本恢复。", "编辑图元", MessageBoxButton.OKCancel) != MessageBoxResult.OK) { status.Text = "已取消"; return; }
            await Update(await Call("apply", new() { ["mode"] = "edit", ["items"] = items }));
        });
        Loaded += (_, _) => Execute(async () =>
        {
            await Refresh();
            if (ids.Length == 0)
            {
                var p = await api.Call("projects", new { name = "带孔板示例" });
                pid = p["project"]!.ToString(); rev = 0;
                await Update(await Call("generate", new() { ["text"] = sample }), false);
                await Refresh();
            }
            else await Open();
            if (Environment.GetEnvironmentVariable("CAD_AGENT_SMOKE") == "1")
            {
                IsEnabled = true;
                await Dispatcher.InvokeAsync(UpdateLayout, System.Windows.Threading.DispatcherPriority.ApplicationIdle);
                var bitmap = new RenderTargetBitmap((int)ActualWidth, (int)ActualHeight, 96, 96, PixelFormats.Pbgra32);
                bitmap.Render((Visual)Content);
                var encoder = new PngBitmapEncoder(); encoder.Frames.Add(BitmapFrame.Create(bitmap));
                using var stream = File.Create(Path.Combine(Environment.GetEnvironmentVariable("CAD_AGENT_WORK")!, "studio.png"));
                encoder.Save(stream); Close();
            }
        });
    }
    string Ask(string title, string label, string value)
    {
        var dialog = new Window { Owner = this, Title = title, Width = 375, Height = 195, WindowStartupLocation = WindowStartupLocation.CenterOwner };
        var input = new TextBox { Text = value, Padding = new Thickness(7), Margin = new Thickness(0, 8, 0, 8) };
        var wrap = new StackPanel { Margin = new Thickness(18) };
        Put(wrap, Label(label), input, Btn("确定", () => dialog.DialogResult = true, true)); dialog.Content = wrap;
        return dialog.ShowDialog() == true ? input.Text : "";
    }
    void Settings()
    {
        var dialog = new Window { Owner = this, Title = "模型设置", Width = 470, Height = 455, WindowStartupLocation = WindowStartupLocation.CenterOwner };
        var wrap = new StackPanel { Margin = new Thickness(20) };
        TextBox Field(string s, string v = "") { var box = new TextBox { Text = v, Padding = new Thickness(6) }; Put(wrap, Heading(s), box); return box; }
        var url = Field("兼容 API 地址", "https://api.openai.com/v1"); var model = Field("文本模型"); var vision = Field("视觉模型（可留空）");
        var key = new PasswordBox { Padding = new Thickness(6) };
        Put(wrap, Heading("API Key · 当前 Windows 用户加密保存"), key, Btn("保存设置", () => dialog.DialogResult = true, true));
        dialog.Content = wrap;
        if (dialog.ShowDialog() == true) Execute(async () =>
        {
            await api.Call("settings", new { url = url.Text, model = model.Text, vision = vision.Text, key = key.Password });
            cloud.IsChecked = false; status.Text = "设置已加密保存，项目需重新授权";
        });
    }
    async Task Refresh()
    {
        var rows = (await api.Call("projects")).AsArray();
        ids = rows.Select(x => x!["project"]!.ToString()).ToArray();
        projects.ItemsSource = rows.Select(x => x!["name"]!.ToString()).ToArray();
        projects.SelectedIndex = Math.Max(0, Array.IndexOf(ids, pid));
    }
    async Task Open()
    {
        if (projects.SelectedIndex < 0) return;
        await Update(await api.Call("projects/" + ids[projects.SelectedIndex]), false);
    }
    async Task Create()
    {
        var name = Ask("新建项目", "项目名称", "新图纸");
        if (string.IsNullOrWhiteSpace(name)) { status.Text = "已取消"; return; }
        await Update(await api.Call("projects", new { name }), false); await Refresh();
    }
    async Task<JsonNode> Call(string action, JsonObject? args = null)
    {
        args ??= new(); args["project"] = pid; args["revision"] = rev;
        return await api.Call("drawings/" + action, args);
    }
    async Task Update(JsonNode row, bool? record = true)
    {
        if (record == true) { undo.Push(rev); redo.Clear(); }
        if (record == false) { undo.Clear(); redo.Clear(); cloud.IsChecked = false; source = ""; }
        current = row;
        pid = row["project"]!.ToString(); rev = (int)row["revision"]!;
        var d = row["design"]!;
        kind = d["kind"]!.ToString(); reference = (bool)d["reference"]!;
        board.Reset(row); board.Hidden.Clear();
        layers.Children.Clear();
        foreach (string layer in board.Items.Select(x => x!["layer"]!.ToString()).Concat(kind == "general" ? Array.Empty<string>() : new[] { "标注" }).Distinct())
        {
            var cb = new CheckBox { Content = layer, IsChecked = true, Margin = new Thickness(0, 4, 0, 4) };
            cb.Click += (_, _) => { if (cb.IsChecked == true) board.Hidden.Remove(layer); else board.Hidden.Add(layer); board.InvalidateVisual(); };
            layers.Children.Add(cb);
        }
        parameters.Children.Clear(); fields.Clear();
        foreach (var kv in d["params"]!.AsObject())
        {
            var label = Label(names.GetValueOrDefault(kv.Key, kv.Key)); label.Width = 112;
            var box = new TextBox { Text = ((double)kv.Value!).ToString("0.######"), Width = 120, Padding = new Thickness(4), Margin = new Thickness(0, 2, 0, 2) };
            fields[kv.Key] = box; var line = Row(); Put(line, label, box); parameters.Children.Add(line);
        }
        var src = d["source"]!.ToString().Split('|');
        if (src.Length > 1 && board.Overlay.Length == 4)
        {
            string file = src[1].Trim(); source = file.Split('/')[0]; page.Text = file.Split('/')[1];
            var bmp = new BitmapImage();
            using var stream = new MemoryStream(await api.Image(file));
            bmp.BeginInit(); bmp.StreamSource = stream; bmp.CacheOption = BitmapCacheOption.OnLoad; bmp.EndInit(); bmp.Freeze();
            board.Scan = bmp; board.InvalidateVisual();
        }
        else if (kind != "general") source = "";
        projectName.Text = src[0] + "     /     " + board.Items.Count + " 个图元";
        version.Text = "      R" + rev + "     ·     " + (reference ? "参考图" : "mm");
        summary.Text = string.Join("\n", d["stats"]!.AsObject().Select(kv => kv.Key + "   " + kv.Value));
        hint.Text = string.Join("\n", row["check"]!["issues"]!.AsArray().Select(n => n!.ToString()));
        history.Children.Clear();
        foreach (var r in (await api.Call("projects/" + pid + "/history")).AsArray().Take(24))
        {
            int v = (int)r!["revision"]!;
            string desc = r["description"]!.ToString();
            var b = Run("R" + v + "  " + desc[..Math.Min(desc.Length, 10)], async () => await Update(await Call("apply", new() { ["mode"] = "restore", ["restore"] = v })));
            b.ToolTip = desc; history.Children.Add(b);
        }
        status.Text = (projects.SelectedItem?.ToString() ?? "本地项目") + "     ·     R" + rev + " 已自动保存     ·     滚轮缩放，中键平移，Ctrl 多选";
    }
    async Task Traverse(Stack<int> from, Stack<int> to)
    {
        if (!from.TryPeek(out int target)) { status.Text = "没有更多记录"; return; }
        var result = await Call("apply", new() { ["mode"] = "restore", ["restore"] = target });
        to.Push(rev); from.Pop(); await Update(result, null);
    }
    async Task Compare()
    {
        var plans = await api.Call("designs/alternatives", new { project = pid, revision = rev });
        var key = plans["parameter"]!.ToString();
        var view = new StackPanel { Margin = new Thickness(22) };
        var dialog = new Window { Owner = this, Content = view, Title = "孔位比选", Width = 530, SizeToContent = SizeToContent.Height, WindowStartupLocation = WindowStartupLocation.CenterOwner };
        Put(view, Label("仅调整已保存图纸的孔位，其余尺寸不变。", 16, true), Heading("首行为原图。点击候选项保存新版本，未校核强度和装配。"));
        double? selected = null;
        foreach (var row in plans["options"]!.AsArray())
        {
            var v = (double)row!["value"]!;
            Put(view, Btn(row["label"]!.ToString(), () => { selected = v; dialog.DialogResult = true; }));
        }
        if (dialog.ShowDialog() != true || selected == (double)current!["design"]!["params"]![key]!)
        {
            status.Text = "保留当前方案"; return;
        }
        await Update(await Call("apply", new() { ["mode"] = "parameters", ["text"] = "孔位比选", ["params"] = new JsonObject { [key] = selected!.Value } }));
    }
    async Task Generate()
    {
        var mode = new[] { "text", "cloud", "vision" }[engine.SelectedIndex];
        if (mode != "text")
        {
            if (cloud.IsChecked != true) throw new InvalidOperationException("请先授权本项目使用云端模型");
            if (mode == "vision" && (string.IsNullOrEmpty(source) || MessageBox.Show(this, "将发送最近导入的当前页图片、输入文字和现有参数。继续？", "云端视觉", MessageBoxButton.OKCancel) != MessageBoxResult.OK)) { status.Text = "请先导入图纸并确认发送"; return; }
            await api.Call("projects/" + pid + "/consent", new { consent = true });
        }
        var args = new JsonObject { ["mode"] = mode, ["text"] = prompt.Text, ["source"] = source, ["page"] = PageNo() };
        try { await Update(await Call("generate", args)); prompt.Clear(); }
        finally {
            if(mode!="text") await api.Call("projects/" + pid + "/consent", new { consent = false });
        }
    }
    int PageNo() => int.TryParse(page.Text, out int n) && n > 0 ? n : 1;
    async Task Import()
    {
        var dialog = new OpenFileDialog { Filter = "图纸与图片|*.pdf;*.png;*.jpg;*.jpeg;*.bmp;*.tif;*.tiff" };
        if (dialog.ShowDialog() != true) { status.Text = "已取消"; return; }
        using var form = new MultipartFormDataContent();
        form.Add(new StreamContent(File.OpenRead(dialog.FileName)), "file", "input" + Path.GetExtension(dialog.FileName));
        source = (await api.Call("imports?project=" + pid, form))["source"]!.ToString();
        await Update(await Call("reconstruct", new() { ["source"] = source, ["page"] = PageNo() }));
    }
    async Task Confirm()
    {
        if (reference && MessageBox.Show(this, "确认已校准比例并逐项核对尺寸？", "确认尺寸", MessageBoxButton.OKCancel) != MessageBoxResult.OK) { status.Text = "已取消"; return; }
        var p = new JsonObject();
        foreach (var pair in fields) p[pair.Key] = double.Parse(pair.Value.Text);
        await Update(await Call("apply", new() { ["mode"] = "parameters", ["params"] = p }));
    }
    async Task Save()
    {
        var fmt = format.SelectedItem!.ToString()!.ToLowerInvariant();
        var dialog = new SaveFileDialog { Filter = fmt.ToUpper() + "|*." + fmt, FileName = "CAD-R" + rev + "." + fmt };
        if (dialog.ShowDialog() != true) { status.Text = "已取消"; return; }
        if (File.Exists(dialog.FileName)) throw new IOException("请选择新文件名，已有文件受保护。");
        var result = await Call("export", new() { ["format"] = fmt });
        File.Copy(result["path"]!.ToString(), dialog.FileName, false);
        status.Text = "已导出  " + dialog.FileName;
    }
    [STAThread] public static void Main() => new Application().Run(new Studio());
}

