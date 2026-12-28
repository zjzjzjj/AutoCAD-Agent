using System;
using System.IO;
using System.Net.Http;
using System.Text.Json.Nodes;
using System.Diagnostics;
using System.Windows;
using System.Windows.Controls;
using System.Linq;
using System.Threading.Tasks;
using Autodesk.AutoCAD.Runtime;
using Autodesk.AutoCAD.ApplicationServices;
using Autodesk.AutoCAD.Windows;
using Acad = Autodesk.AutoCAD.ApplicationServices.Core.Application;
namespace CadAgent;

public partial class PanelCommands
{
    static PaletteSet? palette;
    static Api api = new();

    static Process? host;
    static async Task Connect()
    {
        if(host==null || host.HasExited)
        {
            var path=Path.GetDirectoryName(typeof(PanelCommands).Assembly.Location)!;
            var launcher=Path.GetFullPath(Path.Combine(path,@"..\..\..\..\run.ps1"));
            if(File.Exists(launcher))
            {
                var info=new ProcessStartInfo("powershell.exe"){
                    UseShellExecute=false, CreateNoWindow=true, WindowStyle=ProcessWindowStyle.Hidden
                };
                foreach(string arg in new[]{"-NoProfile","-ExecutionPolicy","Bypass","-File",launcher,"-ClientId",Environment.ProcessId.ToString()})
                    info.ArgumentList.Add(arg);
                host=Process.Start(info);
            }
        }
        for(int i=0;i<100;i++)
        {
            try { if((await api.Call("capabilities"))["planning"]!=null)return; }
            catch(System.Exception) when(i<99){}
            await Task.Delay(400);
        }
        throw new InvalidOperationException("未连上新版服务，请检查安装目录或运行 CAD Agent.cmd");
    }
    [CommandMethod("CADAGENT", CommandFlags.Session)]
    public void Display()
    {
        if (palette != null) { palette.Visible = true; return; }
        var panel = new StackPanel { Margin = new Thickness(10) };
        var status = new TextBlock { Text = "输入要求后生成新工作图。可在本面板继续改图。", TextWrapping = TextWrapping.Wrap, Margin = new Thickness(6) };
        var projects = new ComboBox { Margin = new Thickness(6) };
        var ids = Array.Empty<string>();
        var prompt = new TextBox { Text="帮我生成一个长20m、宽5m的拱桥", AcceptsReturn=true,
            TextWrapping=TextWrapping.Wrap, Margin=new Thickness(6), MinHeight=78, Padding=new Thickness(6) };
        var model=new CheckBox { Content="开放式云端设计",Margin=new Thickness(6) };
        var budget=new ComboBox { ItemsSource=new[]{"快速 · 2 次","标准 · 5 次","深度 · 10 次"},SelectedIndex=1, Margin=new Thickness(6) };
        var pause=new Button { Content="暂停", Margin=new Thickness(6) };
        var cancel=new Button { Content="取消", Margin=new Thickness(6) };
        var page=new TextBox { Text="1",Margin=new Thickness(6),Padding=new Thickness(4) };
        bool busy=false,paused=false,cancelled=false,writing=false;
        Binding? live=null,unreported=null;
        pause.Click+=(_,_)=>{if(!busy||writing)return;paused=!paused;pause.Content=paused?"继续":"暂停";};
        cancel.Click+=(_,_)=>{if(busy&&!writing){cancelled=true;paused=false;}};
        void Add(string label, Func<Task> task)
        {
            var b = new Button { Content = label, Margin = new Thickness(6,3,6,3), Padding = new Thickness(7) };
            b.Click += async (_, _) =>
            {
                if(busy)return;
                busy=true;cancelled=paused=writing=false;
                try { status.Text="正在连接本机服务…"; await Connect();await task(); }
                catch (System.Exception e) { status.Text = e.Message+(unreported==null?"":" 请核实图内标记并补交回执，切勿重画。"); }
                finally { busy=writing=paused=false; pause.Content="暂停"; }
            };
            panel.Children.Add(b);
        }
        async Task Report(Binding binding)
        {
            var r=binding.Row;
            var values=NativePlan.Read(binding);
            var receipt=new {session=r["session"]!.ToString(),document=r["document"]!.ToString(),
                operation=r["id"]!.ToString(),revision=(int)r["revision"]!,handles=binding.Ids.Select(i=>i.Handle.ToString()).ToArray(),dimensions=values};
            var saved=await api.Call("../v2/tasks/"+receipt.operation+"/receipts",receipt);
            unreported=null;
            live=new Binding(binding.Doc,saved,binding.Ids);
            status.Text=$"已回读 R{saved["revision"]} · {binding.Ids.Length} 个实体\n"+
                (values.Length>0?"实测 mm  "+string.Join(" / ",values.Select(x=>x.ToString("0.###")))+"\n":"")+
                string.Join("\n",r["check"]!["issues"]!.AsArray().Select(x=>x!.ToString()));
            prompt.Clear();
        }
        async Task Draw(string mode)
        {
            if(unreported!=null)throw new InvalidOperationException("尚有未确认的写入");
            bool edit=mode=="edit"||mode=="restore";
            var docs=Acad.DocumentManager;
            var start=docs.MdiActiveDocument;
            var before=edit?live:null;
            if(edit && (before==null || before.Doc!=start))throw new InvalidOperationException("请回到本面板刚生成的工作图");
            if(before!=null)NativePlan.Read(before);
            string text=prompt.Text;
            string? path=null;
            int number=1;
            if(mode=="import")
            {
                var dialog=new Microsoft.Win32.OpenFileDialog { Filter="图纸与图片|*.pdf;*.png;*.jpg;*.jpeg;*.tif;*.tiff;*.bmp" };
                if(dialog.ShowDialog()!=true){status.Text="未选择文件";return;}
                path=dialog.FileName;
                if(!int.TryParse(page.Text,out number)||number<1)throw new InvalidOperationException("页码应为正整数");
                text="";
            }
            bool cloud=model.IsChecked==true && mode is "edit" or "new";
            var provider=cloud?(await api.Call("capabilities"))["provider"]?.ToString():"";
            if(cloud && string.IsNullOrEmpty(provider))throw new InvalidOperationException("请在桌面端模型设置中配置 API");
            if(cloud && MessageBox.Show("将向 "+provider+" 发送以下描述及当前设计参数、绘图步骤。继续？\n"+text,"确认云端设计",MessageBoxButton.OKCancel)!=MessageBoxResult.OK)
            {status.Text="已取消";return;}
            var project=before?.Row ?? await api.Call("projects",new {name="AutoCAD · "+DateTime.Now.ToString("MM-dd HH:mm")});
            string pid=project["project"]!.ToString();
            int revision=(int)project["revision"]!;
            string docKey=before?.Row["document"]?.ToString()??Guid.NewGuid().ToString("N");
            var req=new JsonObject {["project"]=pid,["revision"]=revision,["text"]=text,
                ["mode"]=cloud?"cloud":"text",["budget"]=new[]{"quick","standard","deep"}[budget.SelectedIndex]};
            if(path!=null)
            {
                using var form=new MultipartFormDataContent();
                form.Add(new StreamContent(File.OpenRead(path)),"file","input"+Path.GetExtension(path));
                req["source"]=(await api.Call("imports?project="+pid,form))["source"]!.ToString();
                req["mode"]="import";req["page"]=number;
            }
            if(mode=="restore")
            {
                if(revision<=1)throw new InvalidOperationException("首版请用 AutoCAD 的 U 命令撤销");
                req["mode"]="restore";req["restore"]=revision-1;req["text"]="恢复 R"+(revision-1);
            }
            JsonNode draft;
            if(cloud)await api.Call("projects/"+pid+"/consent",new {consent=true});
            try {
                draft=await api.Plan(req,docKey,true,m=>status.Text=m,()=>cancelled?"cancel":paused?"pause":"resume");
            } finally { if(cloud)await api.Call("projects/"+pid+"/consent",new {consent=false}); }
            bool confirmed=false;
            NativePlan? plan=null;
            try
            {
                if(cancelled || docs.MdiActiveDocument!=start)throw new InvalidOperationException("已取消或当前图纸已切换，未写入");
                Document doc=before?.Doc??docs.Add("acadiso.dwt");
                if(before==null)docs.MdiActiveDocument=doc;
                plan=new NativePlan(doc,draft,before);
                status.Text=draft["message"]+" · 预览\n"+string.Join("\n",draft["check"]!["issues"]!.AsArray().Select(x=>x!.ToString()));
                plan.Preview();
                await plan.Animate(()=>cancelled,()=>paused);
                if(edit)
                {
                    var diff=draft["design"]!["params"]!.AsObject().Where(k=>!JsonNode.DeepEquals(before!.Row["design"]!["params"]![k.Key],k.Value))
                        .Select(k=>k.Key+"  "+before!.Row["design"]!["params"]![k.Key]+" → "+k.Value);
                    if(MessageBox.Show("将更新本次生成的关联图元及标注。其他图元保持不变。\n"+string.Join("\n",diff)+"\n确认提交？","修改预览",MessageBoxButton.OKCancel)!=MessageBoxResult.OK)
                        throw new OperationCanceledException("已取消");
                }
                plan.Validate();
                writing=true;
                await api.Decide(draft,"confirm");confirmed=true;
                status.Text="正在写入，等待 AutoCAD 命令上下文…";
                unreported=await plan.Queue();
                await Report(unreported);
            }
            catch
            {
                if(!confirmed) await api.Decide(draft,"cancel");
                else if(plan!=null && !plan.Committed)
                    await api.Call("../v2/tasks/"+draft["id"]+"/receipts",new {session=draft["session"]!.ToString(),
                        document=docKey,operation=draft["id"]!.ToString(),revision,committed=false,handles=Array.Empty<string>(),dimensions=Array.Empty<double>()});
                throw;
            }
        }
        panel.Children.Add(status);
        panel.Children.Add(prompt);
        panel.Children.Add(model);
        panel.Children.Add(budget);
        Add("一句话生成新图",()=>Draw("new"));
        Add("修改刚生成的图",()=>Draw("edit"));
        Add("恢复上一版本",()=>Draw("restore"));
        var controls=new System.Windows.Controls.Primitives.UniformGrid { Columns=2 };
        controls.Children.Add(pause);controls.Children.Add(cancel);panel.Children.Add(controls);
        panel.Children.Add(new TextBlock{Text="PDF 页码",Margin=new Thickness(6)});
        panel.Children.Add(page);
        Add("原样复刻 PDF / 图片到新图",()=>Draw("import"));
        Add("核实实体并补交回执",async()=>{
            if(unreported==null){status.Text="当前没有待补交的回执";return;}
            await Report(unreported);
        });
        panel.Children.Add(projects);
        Add("连接并刷新本地项目", async () =>
        {
            var p = (await api.Call("projects")).AsArray();
            ids = p.Select(x => x!["project"]!.ToString()).ToArray();
            projects.ItemsSource = p.Select(x => x!["name"] + " · R" + x["revision"]).ToArray();
            projects.SelectedIndex = 0;
            status.Text = "已连接 · " + ids.Length + " 个项目";
        });
        async Task<string> Output(string fmt)
        {
            if (projects.SelectedIndex < 0) throw new InvalidOperationException("请选择项目");
            var id = ids[projects.SelectedIndex];
            var d = await api.Call("projects/" + id);
            status.Text = d["check"]!.ToString();
            if (fmt == "") return "";
            var r = await api.Call("drawings/export", new { project = id, revision = (int)d["revision"]!, format = fmt });
            return r["path"]!.ToString();
        }
        Add("查看最新版本校核", async () => { await Output(""); });
        Add("在新文档打开 DXF", async () =>
        {
            var path = await Output("dxf");
            Acad.DocumentManager.Open(path, true);
        });
        Add("另存为新 DWG", async () =>
        {
            var path = await Output("dxf");
            var dialog = new Microsoft.Win32.SaveFileDialog { Filter = "AutoCAD|*.dwg", FileName = "新图.dwg" };
            if (dialog.ShowDialog() != true) return;
            if (File.Exists(dialog.FileName)) throw new IOException("请选择新文件名");
            using var db = new Autodesk.AutoCAD.DatabaseServices.Database(false, true);
            db.DxfIn(path, Path.ChangeExtension(path, "log"));
            db.SaveAs(dialog.FileName, Autodesk.AutoCAD.DatabaseServices.DwgVersion.Current);
            status.Text = dialog.FileName;
        });
        palette = new PaletteSet("CAD Agent · 设计助手", new Guid("10d4ad8c-c606-4af4-a2fd-27f88c28be24"));
        palette.AddVisual("设计", new ScrollViewer { Content=panel, VerticalScrollBarVisibility=ScrollBarVisibility.Auto });
        palette.Visible = true;
    }
}
