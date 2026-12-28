#if CAD_AGENT_PROBE
using System;
using System.IO;
using System.Text.Json.Nodes;
using Autodesk.AutoCAD.Runtime;
using Acad=Autodesk.AutoCAD.ApplicationServices.Core.Application;

namespace CadAgent;
public partial class PanelCommands
{
    // Compiled only by the opt-in, disposable Core Console integration test.
    [CommandMethod("CADAGENTPROBE",CommandFlags.Modal)]
    public static void Probe()
    {
        var doc=Acad.DocumentManager.MdiActiveDocument;
        var path=Environment.GetEnvironmentVariable("CAD_AGENT_PROBE");
        if(path==null || !Path.GetFileName(doc.Name).Equals("probe.dwg",StringComparison.OrdinalIgnoreCase))return;
        try
        {
            Binding? drawing=null;
            foreach(var node in JsonNode.Parse(File.ReadAllText(path))!.AsArray())
            {
                drawing=new NativePlan(doc,node!,drawing).Execute();
                var dims=NativePlan.Read(drawing);
                doc.Editor.WriteMessage("\nCAD_AGENT_DIM "+string.Join(",",dims)+"\n");
            }
            doc.Editor.WriteMessage("\nCAD_AGENT_NATIVE_OK\n");
        }
        catch(System.Exception e){doc.Editor.WriteMessage("\nCAD_AGENT_NATIVE_FAILED "+e.ToString()+"\n");}
    }
}
#endif
