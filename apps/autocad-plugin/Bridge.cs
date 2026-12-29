#if !CAD_AGENT_PROBE
using System;
using System.Collections.Generic;

using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using Autodesk.AutoCAD.ApplicationServices;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.Geometry;
using Autodesk.AutoCAD.Runtime;
using Acad=Autodesk.AutoCAD.ApplicationServices.Core.Application;
using Exception=System.Exception;
using Timer=System.Windows.Forms.Timer;

[assembly: ExtensionApplication(typeof(CadAgent.DrawingBridge))]
namespace CadAgent;

// The browser has no access to this current-user DPAPI mailbox. Never run model text as commands.
public sealed class DrawingBridge : IExtensionApplication
{
    static readonly string Root=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"CadAgent","Bridge");
    readonly Timer timer=new(){Interval=250};
    readonly string pid=Environment.ProcessId.ToString();
    readonly Dictionary<string,Document> active=new();
    long next;
    bool running;
    public void Initialize(){
        Directory.CreateDirectory(Root);
        timer.Tick+=Tick;
        timer.Start();
    }
    public void Terminate(){timer.Stop();timer.Dispose();}
    static void Send(string file, JsonNode value){
        var bytes=ProtectedData.Protect(Encoding.UTF8.GetBytes(value.ToJsonString()),null,DataProtectionScope.CurrentUser);
        File.WriteAllBytes(file+".tmp",bytes);
        File.Move(file+".tmp",file,true);
    }
    void Tick(object? sender,EventArgs args){
        if(running)return;
        running=true;
        string request=Path.Combine(Root,pid+".request");
        try{
            if(Environment.TickCount64>=next){
                next=Environment.TickCount64+2000;
                Send(Path.Combine(Root,pid+".alive"),new JsonObject{{"version",5},{"pid",pid}});
            }
            if(!File.Exists(request))return;
            var current=Acad.DocumentManager.MdiActiveDocument;
            if(current!=null&&!current.Editor.IsQuiescent)return;
            var job=JsonNode.Parse(ProtectedData.Unprotect(File.ReadAllBytes(request),null,DataProtectionScope.CurrentUser))!;
            string nonce=Guid.ParseExact(job["nonce"]!.ToString(),"N").ToString("N");
            string claim=Path.Combine(Root,nonce+".claimed");
            File.Move(request,claim);
            JsonObject reply;
            try {
                if(job["pid"]!.ToString()!=pid||DateTimeOffset.UtcNow.ToUnixTimeSeconds()>(long)job["expires"]!) throw new InvalidOperationException("任务已过期");
                reply=Run(job);
            }catch(Exception ex){
                reply=new JsonObject{{"error",ex.Message},{"where",ex.StackTrace?.Split('\n').FirstOrDefault(x=>x.Contains("CadAgent."))}};
            }
            reply["nonce"]=nonce;
            Send(Path.Combine(Root,nonce+".response"),reply);
        }catch(Exception ex){System.Diagnostics.Trace.WriteLine(ex.Message);}
        finally{running=false;}
    }

    static Document? Find(string file) => Acad.DocumentManager.Cast<Document>().FirstOrDefault(d=>string.Equals(d.Name,file,StringComparison.OrdinalIgnoreCase));
    readonly HashSet<Database> watched=new();
    readonly HashSet<Database> changed=new();
    void Watch(Database db){
        if(!watched.Add(db))return;
        void Mark(DBObject obj){
            if(!running && (obj is Entity and not Autodesk.AutoCAD.DatabaseServices.Viewport || obj is LayerTableRecord))changed.Add(db);
        }
        db.ObjectModified+=(_,e)=>Mark(e.DBObject);
        db.ObjectAppended+=(_,e)=>Mark(e.DBObject);
        db.ObjectErased+=(_,e)=>Mark(e.DBObject);
    }
    void AssertUnchanged(Document doc){
        if(watched.Contains(doc.Database)){
            if(changed.Contains(doc.Database))throw new InvalidOperationException("检测到手动修改，保留手改图后可另建工作版本");
            return;
        }
        var docs=Acad.DocumentManager;
        var before=docs.MdiActiveDocument;
        try{
            if(before!=doc)docs.MdiActiveDocument=doc;
            if((Convert.ToInt32(Acad.GetSystemVariable("DBMOD"))&1)!=0)throw new InvalidOperationException("检测到手动修改，已暂停，请保留原图并另建工作版本");
        }finally{if(before!=null&&before!=doc)docs.MdiActiveDocument=before;}
    }
    JsonObject Run(JsonNode job){
        var docs=Acad.DocumentManager;
        string op=Guid.ParseExact(job["id"]!.ToString(),"N").ToString("N");
        string kind=job["kind"]!.ToString(),file=job["file"]!.ToString();
        if(!Path.IsPathFullyQualified(file)||!file.EndsWith(".dwg",StringComparison.OrdinalIgnoreCase))throw new InvalidOperationException("无效文件");
        if(kind=="open"){
            var target=Find(file)??docs.Open(file,false);
            docs.MdiActiveDocument=target;
            return new JsonObject{{"file",target.Name}};
        }
        if(kind=="check"){
            var existing=Find(file);
            if(existing!=null)AssertUnchanged(existing);
            return new JsonObject{{"opened",existing!=null}};
        }
        var plan=job["plan"]!;
        if(kind=="inspect")return Inspect(file,op,plan);
        if(kind=="recover"){
            var path=job["checkpoint"]!.ToString();
            using var temp=new Database(false,true);
            temp.ReadDwgFile(path,FileOpenMode.OpenForReadAndAllShare,false,"");
            temp.CloseInput(true);
            CheckStamp(temp,op,(int)job["step"]!);
            var expected=job["committed"]?.AsArray()??new JsonArray();
            using var verify=temp.TransactionManager.StartTransaction();
            var result=VerifySpace(temp,verify,plan,expected);
            if(job["sheet"]!=null)Sheets.Verify(verify,temp,plan["sheets"]![(int)job["sheet"]!]!);
            return new JsonObject{{"step",(int)job["step"]!},{"readback",result}};
        }
        var step=(int)job["step"]!;
        string checkpoint=job["checkpoint"]!.ToString();
        if(kind=="begin"){
            if(File.Exists(file))throw new IOException("目标版本已存在");
            var fresh=docs.Add("acadiso.dwt");
            docs.MdiActiveDocument=fresh;
            active[op]=fresh;
            using var l=fresh.LockDocument();
            var db=fresh.Database;
            db.TileMode=true;
            db.Insunits=(bool)plan["uncalibrated"]!?UnitsValue.Undefined:UnitsValue.Millimeters;
            Sheets.Setup(db);
            Watch(db);
            Stamp(db,op,step);
            Save(db,checkpoint);
            return new JsonObject{{"step",step}};
        }
        if(!active.TryGetValue(op,out var doc)||!docs.Cast<Document>().Contains(doc)){
            string prev=job["previous"]!.ToString();
            doc=Find(prev)??docs.Open(prev,false);
            docs.MdiActiveDocument=doc;
            active[op]=doc;
        }
        if(doc!=docs.MdiActiveDocument)throw new InvalidOperationException("已切换文档，返回任务图纸后继续");
        using var guard=doc.LockDocument();
        var database=doc.Database;
        if(kind=="resume"){
            if(!string.Equals(doc.Name,checkpoint,StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException("工作图与检查点不符，请先核实当前图纸");
            AssertUnchanged(doc);
            CheckStamp(database,op,step);
            return new JsonObject{{"step",step}};
        }
        AssertUnchanged(doc);
        CheckStamp(database,op,step-1);
        Watch(database);
        if(kind=="draw"){
            var results=Append(doc,job["indices"]!.AsArray(),plan);
            Stamp(database,op,step);
            Save(database,checkpoint);
            return new JsonObject{{"step",step},{"readback",results}};
        }
        if(kind=="sheet"){
            Sheets.Create(doc,plan["sheets"]![(int)job["sheet"]!]!,plan);
            Stamp(database,op,step);
            Save(database,checkpoint);
            return new JsonObject{{"step",step}};
        }
        if(kind!="save")throw new InvalidOperationException("未知任务");
        var layouts=plan["sheets"]!.AsArray();
        foreach(var sheet in layouts)Sheets.Plot(doc,sheet!);
        Sheets.Activate(doc,layouts[0]!);
        Stamp(database,op,step);
        Save(database,file);
        active.Remove(op);
        var reply=Inspect(file,op,plan);
        using(var disk=new Database(false,true)){
            disk.ReadDwgFile(file,FileOpenMode.OpenForReadAndAllShare,false,"");
            disk.CloseInput(true);
            disk.DxfOut(Path.ChangeExtension(file,"dxf"),16,DwgVersion.Current);
        }
        return reply;
    }
    static void Save(Database db,string file){
        if(File.Exists(file))throw new IOException("拒绝覆盖已有文件");
        db.SaveAs(file,true,DwgVersion.Current,db.SecurityParameters);
    }
    static void Stamp(Database db,string op,int step){
        using var tr=db.TransactionManager.StartTransaction();
        var dict=(DBDictionary)tr.GetObject(db.NamedObjectsDictionaryId,OpenMode.ForWrite);
        using var record=new Xrecord();
        dict.SetAt("CADAGENT_"+op+"_"+step,record);tr.AddNewlyCreatedDBObject(record,true);
        record.Data=new ResultBuffer(new TypedValue(1,op));
        tr.Commit();
    }
    static void CheckStamp(Database db,string op,int step){
        using var tr=db.TransactionManager.StartTransaction();
        var dict=(DBDictionary)tr.GetObject(db.NamedObjectsDictionaryId,OpenMode.ForRead);
        if(!dict.Contains("CADAGENT_"+op+"_"+step))throw new InvalidOperationException("图内任务标记不符，禁止重复写入");
    }
    static JsonArray Append(Document doc,JsonArray indices,JsonNode plan){
        var db=doc.Database;
        var result=new JsonArray();
        using(var tr=db.TransactionManager.StartTransaction()){
            var space=(BlockTableRecord)tr.GetObject(db.CurrentSpaceId,OpenMode.ForWrite);
            foreach(var index in indices){
                int i=(int)index!;
                var item=plan["batch"]?[i.ToString()]??plan["entries"]![i]!;
                string layer=item["layer"]?.ToString()??"标注";
                var entity=NativePlan.Build(item,db);
                entity.LayerId=Sheets.Layer(tr,db,layer);
                space.AppendEntity(entity);tr.AddNewlyCreatedDBObject(entity,true);
                if(entity is Dimension dim)dim.RecomputeDimensionBlock(true);
                result.Add(ReadEntity(entity,item,i));
            }
            tr.Commit();
        }
        var b=plan["bounds"]!.AsArray().Select(n=>(double)n!).ToArray();
        using var view=doc.Editor.GetCurrentView();
        var ratio=view.Width/view.Height;
        view.CenterPoint=new Point2d((b[0]+b[2])/2,(b[1]+b[3])/2);
        view.Height=Math.Max(1,Math.Max(b[3]-b[1],(b[2]-b[0])/ratio))*1.12;
        view.Width=view.Height*ratio;
        doc.Editor.SetCurrentView(view);
        doc.Editor.Regen();
        doc.Editor.UpdateScreen();
        return result;
    }
    static JsonObject ReadEntity(Entity e,JsonNode item,int i){
        var value=NativePlan.Check(e,item);
        return new JsonObject{{"i",i},{"handle",e.Handle.ToString()},{"measurement",value}};
    }
    static JsonObject Inspect(string file,string op,JsonNode plan){
        using var db=new Database(false,true);
        db.ReadDwgFile(file,FileOpenMode.OpenForReadAndAllShare,false,"");
        db.CloseInput(true);
        CheckStamp(db,op,(int)plan["last"]!);
        using var tr=db.TransactionManager.StartTransaction();
        var results=VerifySpace(db,tr,plan,plan["order"]!.AsArray());
        foreach(var sheet in plan["sheets"]!.AsArray())Sheets.Verify(tr,db,sheet!);
        return new JsonObject{{"step",(int)plan["last"]!},{"file",file},{"readback",results},{"layouts",plan["sheets"]!.AsArray().Count}};
    }
    static JsonArray VerifySpace(Database db,Transaction tr,JsonNode plan,JsonArray order){
        var space=(BlockTableRecord)tr.GetObject(SymbolUtilityServices.GetBlockModelSpaceId(db),OpenMode.ForRead);
        var ids=space.Cast<ObjectId>().ToArray();
        if(ids.Length!=order.Count)throw new InvalidOperationException("DWG 模型图元数不一致");
        var remaining=ids.ToDictionary(id=>id.Handle.ToString());
        var results=new JsonArray();
        for(int n=0;n<order.Count;n++){
            int i=(int)order[n]!;
            var handle=plan["handles"]?[i.ToString()]?.ToString()??ids[n].Handle.ToString();
            if(!remaining.Remove(handle,out var id))throw new InvalidOperationException("缺失或重复句柄 "+handle);
            results.Add(ReadEntity((Entity)tr.GetObject(id,OpenMode.ForRead),plan["entries"]![i]!,i));
        }
        return results;
    }
}
#endif
