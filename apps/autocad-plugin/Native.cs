using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json.Nodes;
using System.Threading.Tasks;
using Autodesk.AutoCAD.ApplicationServices;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.Geometry;
using Autodesk.AutoCAD.GraphicsInterface;
using Autodesk.AutoCAD.Runtime;
using Acad = Autodesk.AutoCAD.ApplicationServices.Core.Application;
using Arc = Autodesk.AutoCAD.DatabaseServices.Arc;
using Line = Autodesk.AutoCAD.DatabaseServices.Line;
using Polyline = Autodesk.AutoCAD.DatabaseServices.Polyline;
using Circle = Autodesk.AutoCAD.DatabaseServices.Circle;
using Entity = Autodesk.AutoCAD.DatabaseServices.Entity;
using Exception = System.Exception;

namespace CadAgent;

// Only the drawing created by this palette can be a target. Bindings never cross documents.
sealed record Binding(Document Doc, JsonNode Row, ObjectId[] Ids);
sealed class NativePlan
{
    public readonly JsonNode Row;
    public readonly Document Doc;
    public readonly Binding? Before;
    public readonly TaskCompletionSource<Binding> Result = new(TaskCreationOptions.RunContinuationsAsynchronously);
    public bool Committed { get; private set; }
    readonly string file;
    int mod;
    internal static NativePlan? Pending;
    static JsonNode[] Entries(JsonNode row) => row["design"]!["items"]!.AsArray()
        .Concat(row["design"]!["dimensions"]!.AsArray()).Select(x=>x!).ToArray();
    static double[] Values(JsonNode n) => n["v"]!.AsArray().Select(x=>(double)x!).ToArray();
    static double Radians(double deg) => deg*Math.PI/180;
    static Point3d Point(double[] v, int i=0) => new(v[i],v[i+1],0);
    static string Layer(JsonNode item) => item["layer"]?.ToString() ?? "标注";
    static bool Same(double x,double y) => Math.Abs(x-y)<1e-5;
    static bool Angle(double a,double b) => Same(Math.IEEERemainder(a-b,2*Math.PI),0);
    public NativePlan(Document doc,JsonNode row,Binding? before)
    {
        Doc=doc; Row=row; Before=before; file=doc.Name;
        mod=Convert.ToInt32(Acad.GetSystemVariable("DBMOD"));
        Validate();
    }
    public void Validate()
    {
        if (Acad.DocumentManager.MdiActiveDocument!=Doc || Doc.Name!=file || (Before!=null && Before.Doc!=Doc)
            || Convert.ToInt32(Acad.GetSystemVariable("DBMOD"))!=mod || !Doc.Database.TileMode)
            throw new InvalidOperationException("当前文档、空间或状态已变化，请在原图重新生成预览。");
    }
    static Polyline Loop(double[] v)
    {
        var path = new Polyline(v.Length / 2);
        for(int i=0; i<v.Length; i+=2)
            path.AddVertexAt(i/2,new Point2d(v[i],v[i+1]),0,0,0);
        path.Closed=true;
        return path;
    }
    static Point3d Vertex(JsonNode n) => new((double)n["vertex"]![0]!, (double)n["vertex"]![1]!, 0);
    static Dimension Measure(JsonNode n,double[] v, Database db)
    {
        return n["type"]?.ToString() switch {
            "x" => new RotatedDimension(0,Point(v),Point(v,2),Point(v,4),"",db.Dimstyle),
            "y" => new RotatedDimension(Math.PI/2,Point(v),Point(v,2),Point(v,4),"",db.Dimstyle),
            "angle" => new Point3AngularDimension(Vertex(n),Point(v),Point(v,2),Point(v,4),"",db.Dimstyle),
            "radius" => new RadialDimension(Point(v),Point(v,2),0,"",db.Dimstyle) {TextPosition=Point(v,4)},
            "diameter" => new DiametricDimension(Point(v),Point(v,2),0,"",db.Dimstyle) {TextPosition=Point(v,4)},
            _ => new AlignedDimension(Point(v),Point(v,2),Point(v,4),"",db.Dimstyle)
        };
    }
    internal static Entity Build(JsonNode n, Database db)
    {
        var v=Values(n);
        if (v.Any(x=>!double.IsFinite(x) || Math.Abs(x)>1e8)) throw new InvalidOperationException("坐标超限");
        Entity e = n["kind"]?.ToString() switch
        {
            "polyline" when v.Length>=6 && v.Length%2==0 => Loop(v),
            "line" => new Line(Point(v),Point(v,2)),
            "arc" => new Arc(Point(v),v[2],Radians(v[3]),Radians(v[4])),
            "circle" => new Circle(Point(v),Vector3d.ZAxis,v[2]),
            "text" => new DBText { Position=Point(v), Height=v[2], TextString=n["text"]!.ToString(), Rotation=Radians((double)n["rotation"]!) },
            null when v.Length==6 => Measure(n,v,db),
            _ => throw new InvalidOperationException("不支持的图元")
        };
        e.SetDatabaseDefaults(db);
        if (e is Dimension dim)
        {
            double h=(double)n["height"]!;
            dim.Dimscale=1;dim.Dimtxt=h;dim.Dimasz=h*.65;dim.Dimexe=h*.4;dim.Dimexo=h*.2;
            dim.Dimgap=h*.32;dim.Dimtad=1;dim.Dimlfac=1;dim.Dimdec=3;dim.Dimzin=8;
        }
        if(n["weight"]!=null) e.LineWeight=(LineWeight)(int)n["weight"]!;
        return e;
    }
    internal static double Check(Entity e,JsonNode item)
    {
        var v=Values(item);
        bool Near(Point3d p,int i=0)=>p.DistanceTo(Point(v,i))<.001;
        bool ok=(item["kind"]?.ToString(),e) switch
        {
            ("polyline",Polyline p) => p.Closed && p.NumberOfVertices*2==v.Length &&
                Enumerable.Range(0,p.NumberOfVertices).All(i=>Near(p.GetPoint3dAt(i),i*2) && Same(p.GetBulgeAt(i),0)),
            (null,RotatedDimension d) => Near(d.XLine1Point) && Near(d.XLine2Point,2) && Angle(d.Rotation,item["type"]?.ToString()=="y"?Math.PI/2:0),
            (null,Point3AngularDimension d) => d.CenterPoint.DistanceTo(Vertex(item))<.001 && Near(d.XLine1Point) && Near(d.XLine2Point,2),
            (null,DiametricDimension d) => Near(d.ChordPoint) && Near(d.FarChordPoint,2),
            (null,RadialDimension d) => Near(d.Center) && Near(d.ChordPoint,2),
            ("line",Line l) => Near(l.StartPoint) && Near(l.EndPoint,2),
            ("arc",Arc a) => Near(a.Center) && Same(a.Radius,v[2]) && Angle(a.StartAngle,Radians(v[3])) && Angle(a.EndAngle,Radians(v[4])),
            ("circle",Circle c) => Near(c.Center) && Same(c.Radius,v[2]),
            ("text",DBText t) => Near(t.Position) && Same(t.Height,v[2]) && t.TextString==item["text"]!.ToString() && Angle(t.Rotation,Radians((double)item["rotation"]!)),
            (null,AlignedDimension d) => Near(d.XLine1Point) && Near(d.XLine2Point,2) && (d.DimensionText is "" or "<>" or null)
                && Same(d.Measurement,Point(v).DistanceTo(Point(v,2))) && Same(d.Dimlfac,1),
            _=>false
        };
        if(e is Dimension dim && (dim.DimensionText is not ("" or "<>" or null) || !Same(dim.Dimlfac,1))) ok=false;
        if (!ok || e.Layer!=Layer(item)) throw new InvalidOperationException("图元已变更或实测不一致，句柄 "+e.Handle);
        return e is Point3AngularDimension angle ? angle.Measurement*180/Math.PI :
            e is Dimension dimension ? dimension.Measurement : 0;
    }
    static double[] Verify(Transaction tr,Binding drawing)
    {
        var dims=new List<double>();
        var rows=Entries(drawing.Row);
        if (drawing.Ids.Length!=rows.Length) throw new InvalidOperationException("缺少图元");
        for(int i=0;i<rows.Length;i++)
        {
            var id=drawing.Ids[i];
            if (!id.IsValid || id.IsErased) throw new InvalidOperationException("原图元已删除，停止写入");
            var entity=(Entity)tr.GetObject(id,OpenMode.ForRead);
            var value=Check(entity,rows[i]);
            if(entity is Dimension)dims.Add(value);
        }
        return dims.ToArray();
    }
    static string Key(JsonNode row) => "CADAGENT_"+Guid.ParseExact(row["id"]!.ToString(),"N").ToString("N");
    public static double[] Read(Binding drawing)
    {
        if (Acad.DocumentManager.MdiActiveDocument!=drawing.Doc) throw new InvalidOperationException("请返回原图核实写入结果");
        using var l=drawing.Doc.LockDocument();
        using var tr=drawing.Doc.Database.TransactionManager.StartTransaction();
        var dict=(DBDictionary)tr.GetObject(drawing.Doc.Database.NamedObjectsDictionaryId,OpenMode.ForRead);
        if(!dict.Contains(Key(drawing.Row)))throw new InvalidOperationException("未找到操作标记，请先核实撤销状态");
        return Verify(tr,drawing);
    }
    public void Preview()
    {
        Validate();
        if(Before!=null)Read(Before);
        using var l=Doc.LockDocument();
        var pts=Row["check"]!["bounds"]!.AsArray().Select(q=>(double)q!).ToArray();
        using var view=Doc.Editor.GetCurrentView();
        var ratio=view.Width/view.Height;
        view.CenterPoint=new Point2d((pts[0]+pts[2])/2,(pts[1]+pts[3])/2);
        view.Height=Math.Max(1,Math.Max(pts[3]-pts[1],(pts[2]-pts[0])/ratio))*1.25;
        view.Width=view.Height*ratio;
        Doc.Editor.SetCurrentView(view);
        mod=Convert.ToInt32(Acad.GetSystemVariable("DBMOD"));
    }
    public async Task Animate(Func<bool> cancel, Func<bool> paused)
    {
        var transients=new List<Entity>();
        var manager=TransientManager.CurrentTransientManager;
        var ports=new IntegerCollection();
        try
        {
            var batches=Row["design"]!["items"]!.AsArray().Chunk(200);
            foreach(var batch in batches)
            {
                while(paused() && !cancel())await Task.Delay(100);
                if(cancel())throw new OperationCanceledException("已取消");
                Validate();
                using(Doc.LockDocument())
                {
                    foreach(var n in batch)
                    {
                        var e=Build(n!,Doc.Database);
                        e.ColorIndex=4;
                        if(manager.AddTransient(e,TransientDrawingMode.DirectShortTerm,128,ports))transients.Add(e);
                        else e.Dispose();
                    }
                    Doc.Editor.UpdateScreen();
                }
                await Task.Delay(25);
            }
            await Task.Delay(450);
            while(paused() && !cancel())await Task.Delay(100);
            Validate();
            if(cancel())throw new OperationCanceledException("已取消");
        }
        finally
        {
            foreach(var e in transients)
            {
                try { manager.EraseTransient(e,ports); } finally { e.Dispose(); }
            }
        }
    }
    // The fixed command supplies a single native undo group. No user/model text enters the command line.
    public Task<Binding> Queue()
    {
        Validate();
        if (Pending!=null)throw new InvalidOperationException("另有待执行的操作");
        Pending=this;
        try { Doc.SendStringToExecute("CADAGENTCOMMIT ",false,false,false); }
        catch { Pending=null;throw; }
        return Result.Task;
    }
    public Binding Execute()
    {
        Validate();
        using var l=Doc.LockDocument();
        var db=Doc.Database;
        using var tr=db.TransactionManager.StartTransaction();
        var dict=(DBDictionary)tr.GetObject(db.NamedObjectsDictionaryId,OpenMode.ForRead);
        if(dict.Contains(Key(Row))) throw new InvalidOperationException("操作已执行，请核对回执");
        var layers=(LayerTable)tr.GetObject(db.LayerTableId,OpenMode.ForRead);
        var space=(BlockTableRecord)tr.GetObject(db.CurrentSpaceId,OpenMode.ForWrite);
        var old=Before==null? Array.Empty<JsonNode>():Entries(Before.Row);
        if(Before!=null)Verify(tr,Before);
        var rows=Entries(Row);
        var ids=new ObjectId[rows.Length];
        if(Before==null) db.Insunits=Row["design"]!["kind"]!.ToString()=="general" && (bool)Row["design"]!["reference"]! ? UnitsValue.Undefined : UnitsValue.Millimeters;
        for (int i=0;i<Math.Max(rows.Length,old.Length);i++)
        {
            if(i<old.Length)
            {
                if(i<rows.Length && JsonNode.DeepEquals(rows[i],old[i])) { ids[i]=Before!.Ids[i];continue; }
                ((Entity)tr.GetObject(Before!.Ids[i],OpenMode.ForWrite)).Erase();
            }
            if(i>=rows.Length) continue;
            string layer=Layer(rows[i]);
            if(!layers.Has(layer))
            {
                if(!layers.IsWriteEnabled)layers.UpgradeOpen();
                using var record=new LayerTableRecord { Name=layer };
                layers.Add(record); tr.AddNewlyCreatedDBObject(record,true);
            }
            using var e=Build(rows[i],db);
            e.LayerId=layers[layer];
            ids[i]=space.AppendEntity(e);
            tr.AddNewlyCreatedDBObject(e,true);
            if (e is Dimension dim)dim.RecomputeDimensionBlock(true);
        }
        var binding=new Binding(Doc,Row,ids);
        Verify(tr,binding);
        dict.UpgradeOpen();
        using var recordOp=new Xrecord();
        dict.SetAt(Key(Row),recordOp);
        tr.AddNewlyCreatedDBObject(recordOp,true);
        recordOp.Data=new ResultBuffer(new TypedValue((int)DxfCode.Text,Row["project"]!.ToString()));
        tr.Commit();
        Committed=true;
        return binding;
    }
}

public partial class PanelCommands
{
    [CommandMethod("CADAGENTCOMMIT", CommandFlags.Modal | CommandFlags.NoHistory)]
    public static void Commit()
    {
        var plan=NativePlan.Pending;
        NativePlan.Pending=null;
        if(plan==null)return;
        try { plan.Result.TrySetResult(plan.Execute()); }
        catch(Exception e){plan.Result.TrySetException(e);}
    }
}
