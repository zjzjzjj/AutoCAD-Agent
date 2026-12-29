#if !CAD_AGENT_PROBE
using System;
using System.IO;
using System.Linq;
using System.Text.Json.Nodes;
using Autodesk.AutoCAD.ApplicationServices;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.Geometry;
using Autodesk.AutoCAD.PlottingServices;
using Acad=Autodesk.AutoCAD.ApplicationServices.Core.Application;
using Line=Autodesk.AutoCAD.DatabaseServices.Line;
using Viewport=Autodesk.AutoCAD.DatabaseServices.Viewport;

namespace CadAgent;
internal static class Sheets
{
    public static ObjectId Layer(Transaction tr,Database db,string name){
        var layers=(LayerTable)tr.GetObject(db.LayerTableId,OpenMode.ForRead);
        if(layers.Has(name))return layers[name];
        if(!layers.IsWriteEnabled)layers.UpgradeOpen();
        var weight=name switch{
            "图框" or "主体轮廓" or "桥面"=>LineWeight.LineWeight050,
            "轮廓" or "墙体" or "拱轴"=>LineWeight.LineWeight035,
            "标注" or "中心线" or "隐藏线"=>LineWeight.LineWeight018,
            _=>LineWeight.LineWeight025};
        using var row=new LayerTableRecord{Name=name,LineWeight=weight,IsPlottable=name!="视口"&&name!="辅助"};
        var id=layers.Add(row);tr.AddNewlyCreatedDBObject(row,true);return id;
    }
    public static void Setup(Database db){
        using var tr=db.TransactionManager.StartOpenCloseTransaction();
        var style=(TextStyleTableRecord)tr.GetObject(db.Textstyle,OpenMode.ForWrite);
        style.FileName="simhei.ttf";
        var dim=(DimStyleTableRecord)tr.GetObject(db.Dimstyle,OpenMode.ForWrite);
        dim.Dimtxsty=db.Textstyle;
        tr.Commit();
    }
    static double[] N(JsonNode node)=>node.AsArray().Select(v=>(double)v!).ToArray();
    static Point3d Pt(double x,double y)=>new Point3d(x,y,0);
    static void Configure(Layout layout, string paper){
        var v=PlotSettingsValidator.Current;
        v.SetPlotConfigurationName(layout,"DWG To PDF.pc3",null);
        v.RefreshLists(layout);
        var media=v.GetCanonicalMediaNameList(layout).Cast<string>()
            .First(n=>n.StartsWith("ISO_full_bleed_"+paper+"_")&&n.Contains(paper=="A3"?"420.00":"594.00"));
        v.SetCanonicalMediaName(layout,media);
        v.SetPlotPaperUnits(layout,PlotPaperUnit.Millimeters);
        v.SetPlotRotation(layout,layout.PlotPaperSize.X<layout.PlotPaperSize.Y?PlotRotation.Degrees090:PlotRotation.Degrees000);
        v.SetPlotType(layout,Autodesk.AutoCAD.DatabaseServices.PlotType.Layout);
        v.SetPlotOrigin(layout,Point2d.Origin);
        v.SetUseStandardScale(layout,true);
        v.SetStdScaleType(layout,StdScaleType.StdScale1To1);
        v.SetCurrentStyleSheet(layout,"monochrome.ctb");
        layout.PlotPlotStyles=true;
        layout.PrintLineweights=true;
    }
    public static void Create(Document doc,JsonNode page,JsonNode plan){
        string name=page["name"]!.ToString();
        var db=doc.Database;
        var lm=LayoutManager.Current;
        var id=lm.CreateLayout(name);
        lm.CurrentLayout=name;
        if(!doc.Editor.CurrentViewportObjectId.IsNull)doc.Editor.SwitchToPaperSpace();
        // The layout switch invalidates the editor's old graphics view. Close entities
        // before regenerating instead of flushing that view at AppTransaction.Commit.
        using var tr=db.TransactionManager.StartOpenCloseTransaction();
        var layout=(Layout)tr.GetObject(id,OpenMode.ForWrite);
        Configure(layout,page["paper"]!.ToString());
        var space=(BlockTableRecord)tr.GetObject(layout.BlockTableRecordId,OpenMode.ForWrite);
        foreach(ObjectId existing in space){
            if(tr.GetObject(existing,OpenMode.ForRead) is Viewport old && old.Number!=1){
                old.UpgradeOpen();old.Erase();
            }
        }
        ObjectId Add(Entity entity,string layer,BlockTableRecord? block=null){
            entity.SetDatabaseDefaults(db);
            entity.LayerId=Layer(tr,db,layer);
            var oid=(block??space).AppendEntity(entity);tr.AddNewlyCreatedDBObject(entity,true);
            return oid;
        }
        foreach(var line in page["lines"]!.AsArray()){
            var a=N(line!);
            Add(new Line(Pt(a[0],a[1]),Pt(a[2],a[3])),a[4]>0?"图框":"标题栏");
        }
        foreach(var text in page["texts"]!.AsArray()){
            var obj=new MText();
            Add(obj,"工程文字");
            obj.Location=Pt((double)text!["x"]!,(double)text["y"]!);
            obj.Attachment=AttachmentPoint.TopLeft;
            obj.Width=(double)text["width"]!;
            obj.TextHeight=(double)text["height"]!;
            obj.Contents=text["text"]!.ToString().Replace("\\","\\\\").Replace("{","\\{").Replace("}","\\}").Replace("\n","\\P");
            if(obj.ActualHeight>(double)text["max"]!)throw new InvalidOperationException("说明文字超过可用图幅，请拆页");
        }
        if(page["fields"]!.AsArray().Count>0){
            var table=(BlockTable)tr.GetObject(db.BlockTableId,OpenMode.ForWrite);
            var block=new BlockTableRecord{Name="标题栏_"+name};
            var blockId=table.Add(block);tr.AddNewlyCreatedDBObject(block,true);
            var br=new BlockReference(Point3d.Origin,blockId);
            Add(br,"标题栏");
            foreach(var f in page["fields"]!.AsArray()){
                var def=new AttributeDefinition();
                Add(def,"标题栏",block);
                def.Tag=f!["tag"]!.ToString();def.Prompt=def.Tag;
                def.Position=Pt((double)f["x"]!,(double)f["y"]!);
                def.Height=3.0;def.TextString=f["value"]!.ToString();
                var att=new AttributeReference();
                att.SetAttributeFromBlock(def,br.BlockTransform);
                att.TextString=def.TextString;
                br.AttributeCollection.AppendAttribute(att);tr.AddNewlyCreatedDBObject(att,true);
                if(att.TextString.Length>0){
                    var ext=att.GeometricExtents;
                    att.WidthFactor=Math.Min(1.0,(double)f["width"]!/Math.Max(1,ext.MaxPoint.X-ext.MinPoint.X));
                }
            }
        }
        foreach(var vp in page["ports"]!.AsArray()){
            var a=N(vp!);
            var v=new Viewport();
            Add(v,"视口");
            v.CenterPoint=Pt(a[0],a[1]);v.Width=a[2];v.Height=a[3];
            v.ViewDirection=Vector3d.ZAxis;v.ViewTarget=Point3d.Origin;
            v.ViewCenter=new Point2d(a[4],a[5]);v.CustomScale=a[6];
            v.GridOn=false;v.On=true;v.Locked=true;
        }
        tr.Commit();
        Activate(doc,page);
    }
    public static void Activate(Document doc,JsonNode page){
        LayoutManager.Current.CurrentLayout=page["name"]!.ToString();
        doc.Editor.SwitchToPaperSpace();
        double w=(double)page["w"]!,h=(double)page["h"]!;
        using var v=doc.Editor.GetCurrentView();
        double ratio=v.Width/v.Height;
        v.CenterPoint=new Point2d(w/2,h/2);
        v.Height=Math.Max(w/ratio,h)*1.06;v.Width=v.Height*ratio;
        doc.Editor.SetCurrentView(v);
        doc.Editor.Regen();
    }
    public static void Plot(Document doc,JsonNode page){
        Activate(doc,page);
        string file=page["pdf"]!.ToString();
        if(File.Exists(file))throw new IOException("PDF 已存在");
        var prev=Acad.GetSystemVariable("BACKGROUNDPLOT");
        try{
            Acad.SetSystemVariable("BACKGROUNDPLOT",0);
            dynamic app=Autodesk.AutoCAD.ApplicationServices.Application.AcadApplication;
            if(!app.ActiveDocument.Plot.PlotToFile(file))throw new IOException("AutoCAD 打印失败");
        }finally{Acad.SetSystemVariable("BACKGROUNDPLOT",prev);}
        if(!File.Exists(file))throw new IOException("未找到打印结果");
    }
    public static void Verify(Transaction tr,Database db,JsonNode page){
        var layouts=(DBDictionary)tr.GetObject(db.LayoutDictionaryId,OpenMode.ForRead);
        var layout=(Layout)tr.GetObject(layouts.GetAt(page["name"]!.ToString()),OpenMode.ForRead);
        var b=(BlockTableRecord)tr.GetObject(layout.BlockTableRecordId,OpenMode.ForRead);
        var rows=b.Cast<ObjectId>().Select(id=>tr.GetObject(id,OpenMode.ForRead)).ToArray();
        var ports=rows.OfType<Viewport>().Where(v=>v.Layer=="视口").ToArray();
        var expected=page["ports"]!.AsArray();
        var fields=page["fields"]!.AsArray();
        if(ports.Length!=expected.Count || rows.OfType<Line>().Count()!=page["lines"]!.AsArray().Count ||
            rows.OfType<MText>().Count()!=page["texts"]!.AsArray().Count ||
            ports.Where((v,i)=>!v.Locked||Math.Abs(v.CustomScale-N(expected[i]!)[6])>1e-8).Any())
            throw new InvalidOperationException("布局内容或比例未通过检查");
        if(fields.Count==0)return;
        var attrs=rows.OfType<BlockReference>().Single().AttributeCollection.Cast<ObjectId>()
          .Select(i=>(AttributeReference)tr.GetObject(i,OpenMode.ForRead)).ToDictionary(x=>x.Tag);
        foreach(var f in fields)if(attrs[f!["tag"]!.ToString()].TextString!=f["value"]!.ToString())
            throw new InvalidOperationException("标题栏回读异常");
    }
}
#endif
