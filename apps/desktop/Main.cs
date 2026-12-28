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
    readonly ComboBox conversion = new() { Width = 110, Height=30 }, budget = new() { Height=28 };
    readonly Slider alpha = new() { Value=.25, Maximum=1, Minimum=0 };
    readonly CheckBox cloud = new() { Content = "授权发送文字、参数和绘图步骤", Margin = new Thickness(0, 10, 0, 8) };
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
    const string sample = "帮我生成一个长20m、宽5m的拱桥";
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
        catch (Exception ex)
        {
            if (Environment.GetEnvironmentVariable("CAD_AGENT_SMOKE")=="1")
            {
                File.WriteAllText(Path.Combine(Environment.GetEnvironmentVariable("CAD_AGENT_WORK")!,"smoke-error.txt"),ex.Message);
                Application.Current.Shutdown(1);
                return;
            }
            status.Text = "未完成 · " + ex.Message;
            MessageBox.Show(this, ex.Message, "CAD Agent");
        }
        finally { busy = false; IsEnabled = true; }
    }
    Button Run(string text, Func<Task> task, bool accent = false) => Btn(text, () => Execute(task), accent);
    public Studio()
    {
        Title = "CAD Agent   /   二维设计工作台"; Width = 1440; Height = 900; MinWidth = 1120; MinHeight = 690;
        WindowStartupLocation = WindowStartupLocation.CenterScreen;
        AllowDrop=true;
        Drop+=(_,e)=>
        {
            if (e.Data.GetData(DataFormats.FileDrop) is string[] files && files.Length==1 && pid.Length>0)
                Execute(()=>ImportPath(files[0]));
        };
        prompt.PreviewKeyDown+=(_,e)=>
        {
            if(e.Key==System.Windows.Input.Key.Enter && System.Windows.Input.Keyboard.Modifiers==System.Windows.Input.ModifierKeys.Control)
            {e.Handled=true;Execute(Generate);}
        };
        Background = Board.Color("#F5F8FB"); FontFamily = new FontFamily("Microsoft YaHei UI"); FontSize = 13; Foreground = Ink;
        var shell = new DockPanel { Background = Background }; Content = shell;
        void Attach(UIElement item, Dock where) { DockPanel.SetDock(item, where); shell.Children.Add(item); }
        var top = new DockPanel { Background = Brushes.White, Height = 60, LastChildFill = false };
        var logo = Label("◈   CAD Agent", 21, true); logo.Margin = new Thickness(18, 0, 30, 0); logo.Foreground = Board.Color("#08786F");
        var tools = Row();
        conversion.ItemsSource = new[] {"原样复刻","工程重建"}; conversion.SelectedIndex = 0;
        Put(tools, logo, Run("新建", Create), conversion, Run("导入 PDF / 图片", Import, true), Label("  页 "), page,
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
        alpha.ValueChanged += (_, _) => { board.Alpha = alpha.Value; board.InvalidateVisual(); };
        var views = new WrapPanel();
        foreach(var title in new[]{"原图","线稿","叠加","差异"}) views.Children.Add(Run(title,()=>CompareSource(title)));
        Put(left, views,alpha, Heading("历史版本"), history);
        Attach(new ScrollViewer { Content = left, Width = 206, VerticalScrollBarVisibility = ScrollBarVisibility.Auto }, Dock.Left);
        var right = new StackPanel { Margin = new Thickness(15, 0, 15, 18) };
        engine.ItemsSource = new[] { "本地绘图 · 无需密钥", "开放式设计 · 云端", "图片理解 · 云端", "MiMo V2.6 Flash", "MiMo V2.6 Pro", "DeepSeek V4.1 Flash 1214 · TokenPlus" };
        engine.SelectedIndex = 0;
        budget.ItemsSource=new[]{"快速 · 最多 2 次请求","标准 · 最多 5 次请求","深度 · 最多 10 次请求"}; budget.SelectedIndex=1;
        cloud.Visibility=budget.Visibility=Visibility.Collapsed;
        engine.SelectionChanged+=(_,_)=>cloud.Visibility=budget.Visibility=engine.SelectedIndex>0? Visibility.Visible : Visibility.Collapsed;
        var examples = Row();
        Put(examples, Btn("拱桥", () => prompt.Text = sample), Btn("抬高拱顶", () => prompt.Text = "把拱顶提高1m，桥面宽度保持不变"),
            Btn("阵列", () => prompt.Text = "画外径120的正六边形，分布圆直径80，6个孔，孔径8"), Btn("钢板",()=>prompt.Text="钢板长500宽300圆角R20安装孔直径20边距40中孔直径100"));
        var actions = Row(); Put(actions, Run("生成 / 修改", Generate, true), Run("孔位比选", Compare), Run("校核", async () => {
            var c = await Call("verify");
            var issues = c["issues"]!.AsArray().Select(x => x!.ToString());
            status.Text = $"已检查 {c["entities"]} 个图元   ·   " + (issues.Any() ? string.Join("，", issues) : "未发现重复图元。未做工程安全校核。");
        }), Btn("清空", prompt.Clear));
        Put(right, Heading("描述要画的图或要改的尺寸"),engine,budget,cloud,prompt,examples,actions, Heading("图元实测"), summary,hint, Heading("设计参数"), parameters,
            Run("确认参数并重建", Confirm, true));
        hint.Foreground = Board.Color("#955010"); hint.Margin = new Thickness(0, 6, 0, 0);
        Attach(new ScrollViewer { Content = right, Width = 330, VerticalScrollBarVisibility = ScrollBarVisibility.Auto }, Dock.Right);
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
            if (ids.Length == 0 || projects.Items.Cast<string>().All(name=>name=="带孔板示例"))
            {
                var p = await api.Call("projects", new { name = "拱桥 · 设计示例" });
                pid = p["project"]!.ToString(); rev = 0;
                await Update(await Submit(new() { ["text"] = sample }), false);
                await Refresh();
            }
            else await Open();
            if ((await api.Call("capabilities"))["tokenplus_ready"]?.GetValue<bool>()==true) engine.SelectedIndex=5;
            prompt.Text = kind=="program" && fields.ContainsKey("rise") ? "把拱顶提高 1 m，桥面宽度保持不变" : "";
            if (Environment.GetEnvironmentVariable("CAD_AGENT_SMOKE") == "1")
            {
                var input=Environment.GetEnvironmentVariable("CAD_AGENT_SMOKE_INPUT");
                if(!string.IsNullOrEmpty(input))
                {
                    await Generate();
                    if(fields["rise"].Text!="3400")throw new InvalidOperationException("拱顶调整没有生效");
                    await Traverse(undo,redo);
                    if(fields["rise"].Text!="2400")throw new InvalidOperationException("撤销没有恢复原图");
                    await ImportPath(input);
                    await CompareSource("差异");
                    if(board.Items.Count==0 || board.Difference==null)throw new InvalidOperationException("未生成图元或差异图");
                    await CompareSource("线稿");
                }
                IsEnabled = true;
                await Dispatcher.InvokeAsync(UpdateLayout, System.Windows.Threading.DispatcherPriority.ApplicationIdle);
                var bitmap = new RenderTargetBitmap((int)ActualWidth, (int)ActualHeight, 96, 96, PixelFormats.Pbgra32);
                bitmap.Render((Visual)Content);
                var encoder = new PngBitmapEncoder(); encoder.Frames.Add(BitmapFrame.Create(bitmap));
                using var stream = File.Create(Path.Combine(Environment.GetEnvironmentVariable("CAD_AGENT_WORK")!, string.IsNullOrEmpty(input)?"studio.png":"trace.png"));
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
    async Task<JsonNode> Submit(JsonObject request)
    {
        request["project"]=pid; request["revision"]=rev;
        request["budget"]=new[]{"quick","standard","deep"}[budget.SelectedIndex];
        request["conversion"]=conversion.SelectedIndex==0?"faithful":"engineering";
        var draft = await api.Plan(request,pid,false, message=>status.Text=message);
        if(request["mode"]?.ToString()=="import" && conversion.SelectedIndex==1)
        {
            board.Reset(draft);
            if(MessageBox.Show(this,"请检查重建预览。自动校正可能改变轮廓或孔位，保存为新版本？","工程重建",MessageBoxButton.OKCancel)!=MessageBoxResult.OK)
            {
                await api.Decide(draft,"cancel");
                return await api.Call("projects/"+pid);
            }
        }
        return await api.Decide(draft,"confirm");
    }
    static BitmapImage Bitmap(byte[] data)
    {
        var bmp = new BitmapImage();
        using var stream = new MemoryStream(data);
        bmp.BeginInit(); bmp.StreamSource=stream; bmp.CacheOption=BitmapCacheOption.OnLoad; bmp.EndInit(); bmp.Freeze(); return bmp;
    }
    async Task CompareSource(string title)
    {
        if(board.Scan==null){status.Text="请先导入 PDF 或图片";return;}
        board.Difference=title=="差异"? Bitmap(await api.Image("../comparison/"+pid+"/"+rev)):null;
        alpha.Value=title switch {"原图"=>1,"线稿"=>0,"差异"=>.1,_=>.35};
        board.ShowDrawing=title!="原图"; board.InvalidateVisual();
        status.Text=title=="差异"?"红色为原图未覆盖边缘或文字，蓝色为新增线。比较容差 2 像素。":title;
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
            var label = Label((d["program"]?["labels"]?[kv.Key]?.ToString()??names.GetValueOrDefault(kv.Key, kv.Key))+(d["origins"]?[kv.Key]?.ToString()=="设计假设"?" · 假设":"")); label.Width = 134;
            var box = new TextBox { Text = ((double)kv.Value!).ToString("0.######"), Width = 120, Padding = new Thickness(4), Margin = new Thickness(0, 2, 0, 2) };
            fields[kv.Key] = box; var line = Row(); Put(line, label, box); parameters.Children.Add(line);
        }
        var src = d["source"]!.ToString().Split('|');
        if (src.Length > 1 && board.Overlay.Length == 4)
        {
            string file = src[1].Trim(); source = file.Split('/')[0]; page.Text = file.Split('/')[1];
            bool trace=src[0].StartsWith("原样复刻");
            conversion.SelectedIndex=trace?0:1;
            board.Scan = Bitmap(await api.Image(file+(trace?"?trace=true":""))); board.InvalidateVisual();
        }
        else source = "";
        projectName.Text = src[0] + "     /     " + board.Items.Count + " 个图元";
        version.Text = "      R" + rev + "     ·     " + (kind=="program"?"概念图 · mm":reference ? "参考图" : "mm");
        summary.Text = string.Join("\n", d["stats"]!.AsObject().Select(kv => kv.Key + "   " + kv.Value));
        if(d["usage"]?["calls"]!=null)summary.Text+=$"\n模型请求 {d["usage"]!["calls"]} 次 · 输入 {d["usage"]!["input_tokens"]} / 输出 {d["usage"]!["output_tokens"]}";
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
        var mode = new[] { "text", "cloud", "vision", "cloud", "cloud", "cloud" }[engine.SelectedIndex];
        string? mimo=engine.SelectedIndex switch {3=>"mimo-v2.6-flash",4=>"mimo-v2.6-pro",5=>"deepseek/deepseek-v4.1-flash-1214",_=>null};
        if (mode != "text")
        {
            if (cloud.IsChecked != true) throw new InvalidOperationException("请先授权本项目使用云端模型");
            if (mode=="vision" && string.IsNullOrEmpty(source)) throw new InvalidOperationException("请先导入图纸");
            var caps=await api.Call("capabilities");
            if(engine.SelectedIndex is 3 or 4 && caps["mimo_ready"]?.GetValue<bool>()!=true)throw new InvalidOperationException("请将小米密钥 OPENAI_API_KEY 注入应用启动环境后重启");
            var provider=mimo==null?caps["provider"]?.ToString():(engine.SelectedIndex==5?"api.tokenplus.cn · ":"api.xiaomimimo.com · ")+mimo;
            if(string.IsNullOrEmpty(provider))throw new InvalidOperationException("请先在「模型设置」中配置 API");
            var attachment=mode=="vision"?$"及第 {PageNo()} 页整张预览图":"";
            if(MessageBox.Show(this,$"将向 {provider} 发送当前设计参数、绘图步骤{attachment}和本轮文字。\n{prompt.Text}\n继续？","确认云端传输",MessageBoxButton.OKCancel)!=MessageBoxResult.OK){status.Text="已取消";return;}
            await api.Call("projects/" + pid + "/consent", new { consent = true });
        }
        var args = new JsonObject { ["mode"] = mode, ["text"] = prompt.Text, ["source"] = source, ["page"] = PageNo() };
        if(mimo!=null)args["mimo"]=mimo;
        try { await Update(await Submit(args)); prompt.Clear(); }
        finally {
            if(mode!="text") await api.Call("projects/" + pid + "/consent", new { consent = false });
        }
    }
    int PageNo() => int.TryParse(page.Text, out int n) && n > 0 ? n : 1;
    async Task Import()
    {
        var dialog = new OpenFileDialog { Filter = "图纸与图片|*.pdf;*.png;*.jpg;*.jpeg;*.bmp;*.tif;*.tiff" };
        if (dialog.ShowDialog() != true) { status.Text = "已取消"; return; }
        await ImportPath(dialog.FileName);
    }
    async Task ImportPath(string path)
    {
        using var form = new MultipartFormDataContent();
        form.Add(new StreamContent(File.OpenRead(path)), "file", "input" + Path.GetExtension(path));
        string fileId = (await api.Call("imports?project=" + pid, form))["source"]!.ToString();
        await Update(await Submit(new() { ["mode"]="import",["source"] = fileId, ["page"] = PageNo() }));
        prompt.Clear();
    }
    async Task Confirm()
    {
        if (reference && kind!="program" && MessageBox.Show(this, "确认已校准比例并逐项核对尺寸？", "确认尺寸", MessageBoxButton.OKCancel) != MessageBoxResult.OK) { status.Text = "已取消"; return; }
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

