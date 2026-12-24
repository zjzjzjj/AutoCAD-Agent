using System;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Linq;
using System.Threading.Tasks;
using Autodesk.AutoCAD.Runtime;
using Autodesk.AutoCAD.ApplicationServices;
using Autodesk.AutoCAD.Windows;
using Acad = Autodesk.AutoCAD.ApplicationServices.Core.Application;
namespace CadAgent;

public class PanelCommands
{
    static PaletteSet? palette;
    static Api api = new();
    [CommandMethod("CADAGENT", CommandFlags.Session)]
    public void Display()
    {
        if (palette != null) { palette.Visible = true; return; }
        var panel = new StackPanel { Margin = new Thickness(14) };
        var status = new TextBlock { Text = "请先启动 CAD Agent", TextWrapping = TextWrapping.Wrap, Margin = new Thickness(6) };
        var projects = new ComboBox { Margin = new Thickness(6) };
        var ids = Array.Empty<string>();
        void Add(string label, Func<Task> task)
        {
            var b = new Button { Content = label, Margin = new Thickness(6), Padding = new Thickness(10) };
            b.Click += async (_, _) =>
            {
                panel.IsEnabled = false;
                try { await task(); }
                catch (System.Exception e) { status.Text = e.Message; }
                finally { panel.IsEnabled = true; }
            };
            panel.Children.Add(b);
        }
        panel.Children.Add(status);
        panel.Children.Add(projects);
        Add("连接并刷新项目", async () =>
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
        palette.AddVisual("项目", panel);
        palette.Visible = true;
    }
}
