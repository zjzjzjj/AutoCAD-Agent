using System;
using System.Windows;
using System.Windows.Input;
using System.Windows.Media;
using System.Text.Json.Nodes;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;

namespace CadAgent;

public class Board : FrameworkElement
{
    public JsonArray Items = new();
    public string Mode = "选择";
    public Action<string>? Message;
    public Action<JsonArray>? Edit;
    public Action<double>? Calibrate;
    public readonly HashSet<string> Hidden = new();
    public readonly HashSet<int> Selected = new();
    public ImageSource? Scan;
    public ImageSource? Difference;
    public bool ShowDrawing = true;
    JsonArray guides = new();
    public double[] Overlay = [];
    public double Alpha = .25;
    public bool Snap = true;
    bool dimensioned;
    double zoom = 1;
    Point origin, down, last;
    bool panning, dragging, boxing;
    Point? mark;
    Point cursor;
    Rect frame = new(0, 0, 500, 300);
    public static SolidColorBrush Color(string value) => new((System.Windows.Media.Color)ColorConverter.ConvertFromString(value));
    public Board()
    {
        ClipToBounds = true; Focusable = true;
        SizeChanged += (_, _) => Fit();
        MouseWheel += (_, e) =>
        {
            var p = e.GetPosition(this);
            var a = World(p);
            zoom = Math.Clamp(zoom * Math.Pow(1.18, e.Delta / 120), .00001, 1e5);
            origin = new(p.X - a.X * zoom, p.Y + a.Y * zoom);
            InvalidateVisual();
        };
        MouseMove += Move;
        MouseDown += Down;
        MouseUp += Up;
        KeyDown += (_, e) =>
        {
            if (e.Key == Key.Escape) SetMode("选择");
            if (e.Key == Key.Delete) Transform("删除");
        };
    }
    public void Reset(JsonNode d)
    {
        Items = d["design"]!["items"]!.AsArray();
        dimensioned = d["design"]!["kind"]!.ToString() is "plate" or "flange" or "rooms";
        guides = d["check"]!["guides"]!.AsArray();
        Scan = Difference = null;
        ShowDrawing = true;
        Overlay = Values(d["design"]!["overlay"]!);
        var v = Values(d["check"]!["bounds"]!);
        frame = new Rect(new Point(v[0], v[1]), new Point(v[2], v[3]));
        SetMode("选择"); Fit();
    }
    public void SetMode(string mode)
    {
        mark = null; Mode = mode; Selected.Clear(); dragging = boxing = panning = false;
        Message?.Invoke(mode == "选择" ? "单击选择，拖动移动图元，空白处框选，中键平移" : mode + " · 请依次选择两点，Esc 退出");
        InvalidateVisual();
    }
    public void Fit()
    {
        zoom = Math.Max(.00001, Math.Min(ActualWidth / (frame.Width + 1e-5), ActualHeight / (frame.Height + 1e-5)) * (dimensioned ? .74 : .86));
        origin = new Point(ActualWidth / 2 - (frame.X + frame.Width / 2) * zoom, ActualHeight / 2 + (frame.Y + frame.Height / 2) * zoom);
        InvalidateVisual();
    }
    Point Screen(Point p) => new(origin.X + p.X * zoom, origin.Y - p.Y * zoom);
    Point World(Point p) => new((p.X - origin.X) / zoom, (origin.Y - p.Y) / zoom);
    public static double[] Values(JsonNode n) => n.AsArray().Select(a => (double)a!).ToArray();
    static Point Polar(Point c, double r, double angle) => c + new Vector(Math.Cos(angle * Math.PI / 180) * r, Math.Sin(angle * Math.PI / 180) * r);
    IEnumerable<(int i, string k, string layer, double[] v)> Visible()
    {
        if (!ShowDrawing) yield break;
        for (int i = 0; i < Items.Count; i++)
        {
            var e = Items[i]!; string layer = e["layer"]!.ToString();
            if (!Hidden.Contains(layer)) yield return (i, e["kind"]!.ToString(), layer, Values(e["v"]!));
        }
    }
    Point Nearest(Point mouse)
    {
        var p = World(mouse);
        if (!Snap || dragging || boxing) return p;
        double best = 9 / zoom; Point found = p;
        void Aim(Point a) { var d = (p - a).Length; if (d < best) { best = d; found = a; } }
        foreach (var (_, kind, _, v) in Visible())
        {
            var a = new Point(v[0], v[1]); Aim(a);
            if (kind == "line") { var b = new Point(v[2], v[3]); Aim(b); Aim(a + (b - a) * .5); }
            if (kind == "arc") { Aim(Polar(a, v[2], v[3])); Aim(Polar(a, v[2], v[4])); }
        }
        return found;
    }
    int Hit(Point p)
    {
        int hit = -1;
        double best = 9 / zoom;
        foreach (var (i, k, _, v) in Visible())
        {
            Point a = new(v[0], v[1]);
            var delta = p - a;
            double d = delta.Length;
            if (k == "line")
            {
                var dir = new Point(v[2], v[3]) - a;
                d = (delta - dir * Math.Clamp((delta * dir) / dir.LengthSquared, 0, 1)).Length;
            }
            else if (k != "text")
            {
                if (k == "arc" && ((Math.Atan2(delta.Y, delta.X) * 180 / Math.PI - v[3] + 720) % 360) > (v[4] - v[3] + 360) % 360) continue;
                d = Math.Abs(d - v[2]);
            }
            if (d < best) { hit = i; best = d; }
        }
        return hit;
    }
    void Down(object sender, MouseButtonEventArgs e)
    {
        Focus(); last = e.GetPosition(this);
        if (e.ChangedButton != MouseButton.Left) { panning = true; CaptureMouse(); return; }
        var p = Nearest(last);
        if (Mode == "选择")
        {
            down = World(last); cursor = down;
            var ix = Hit(down);
            bool ctrl = Keyboard.Modifiers.HasFlag(ModifierKeys.Control);
            if (!ctrl && !Selected.Contains(ix)) Selected.Clear();
            if (ix >= 0)
            {
                if (ctrl && Selected.Contains(ix)) Selected.Remove(ix);
                else Selected.Add(ix);
                dragging = Selected.Count > 0;
            }
            else boxing = true;
            CaptureMouse(); InvalidateVisual(); return;
        }
        if (mark == null) { mark = p; return; }
        Point a = mark.Value; mark = null;
        double r = (a - p).Length;
        if (r <= 1e-7) return;
        if (Mode == "测量" || Mode == "校准")
        {
            Message?.Invoke($"距离 {r:0.###}   ΔX {p.X - a.X:0.###}   ΔY {p.Y - a.Y:0.###}");
            if (Mode == "校准") Calibrate?.Invoke(r);
        }
        else
        {
            var items = Items.DeepClone().AsArray();
            void Line(Point u, Point v) => items.Add(new JsonObject { { "kind", "line" }, { "v", new JsonArray(u.X, u.Y, v.X, v.Y) }, { "layer", "草绘" } });
            if (Mode == "圆") items.Add(new JsonObject { { "kind", "circle" }, { "v", new JsonArray(a.X, a.Y, r) }, { "layer", "草绘" } });
            else if (Mode == "矩形")
            {
                if (a.X == p.X || a.Y == p.Y) return;
                Point b = new(p.X, a.Y), d = new(a.X, p.Y); Line(a, b); Line(b, p); Line(p, d); Line(d, a);
            }
            else Line(a, p);
            Edit?.Invoke(items);
        }
        InvalidateVisual();
    }
    void Move(object sender, MouseEventArgs e)
    {
        var p = e.GetPosition(this);
        if (panning) origin += p - last;
        cursor = Nearest(p); last = p;
        InvalidateVisual();
    }
    void Up(object sender, MouseButtonEventArgs e)
    {
        if (!IsMouseCaptured) return;
        ReleaseMouseCapture();
        var p = World(e.GetPosition(this));
        if (boxing)
        {
            var box = new Rect(down, p);
            foreach (var (i, k, _, v) in Visible())
                if (box.Contains(new Point(v[0], v[1])) && (k != "line" || box.Contains(new Point(v[2], v[3])))) Selected.Add(i);
        }
        bool moved = dragging && (p - down).Length * zoom > 4;
        dragging = panning = boxing = false;
        if (moved) Transform("移动", p - down);
        else Message?.Invoke($"已选择 {Selected.Count} 个图元");
        InvalidateVisual();
    }
    public void Transform(string action, Vector shift = default)
    {
        if (Selected.Count == 0) { Message?.Invoke("请先选择图元"); return; }
        var items = Items.DeepClone().AsArray();
        var center = new Point(frame.X + frame.Width / 2, frame.Y + frame.Height / 2);
        foreach (var i in Selected.OrderByDescending(x => x))
        {
            if (action == "删除") { items.RemoveAt(i); continue; }
            var item = items[i]!;
            if (action == "复制") { item = item.DeepClone(); items.Add(item); shift = new Vector(18 / zoom, 18 / zoom); }
            var v = item["v"]!.AsArray();
            for (int j = 0; j < (v.Count == 4 ? 4 : 2); j += 2)
            {
                Point p = new((double)v[j]!, (double)v[j + 1]!);
                if (action == "旋转") p = new Point(center.X - (p.Y - center.Y), center.Y + (p.X - center.X));
                else p += shift;
                v[j] = p.X; v[j + 1] = p.Y;
            }
            if (v.Count == 5 && action == "旋转")
                for (int j = 3; j < 5; j++) v[j] = ((double)v[j]! + 90) % 360;
            if (item["kind"]!.ToString()=="text" && action=="旋转") item["rotation"]=((double)item["rotation"]!+90)%360;
        }
        Edit?.Invoke(items);
    }
    protected override void OnRender(DrawingContext g)
    {
        double w = ActualWidth, h = ActualHeight;
        g.DrawRectangle(Color("#101B29"), null, new Rect(0, 0, w, h));
        double spacing = zoom * Math.Pow(10, Math.Ceiling(Math.Log10(16 / zoom)));
        var grid = new Pen(Color("#1C2C3F"), .7);
        for (double x = origin.X % spacing; x < w; x += spacing) g.DrawLine(grid, new(x, 0), new(x, h));
        for (double y = origin.Y % spacing; y < h; y += spacing) g.DrawLine(grid, new(0, y), new(w, y));
        if (Scan != null && Overlay.Length == 4)
        {
            g.PushOpacity(Alpha);
            g.DrawImage(Scan, new Rect(Screen(new(Overlay[0], Overlay[1] + Overlay[3])), new Size(Overlay[2] * zoom, Overlay[3] * zoom)));
            g.Pop();
        }
        void Label(string text, Point p, double size, Brush brush)
        {
            var f = new FormattedText(text, CultureInfo.CurrentCulture, FlowDirection.LeftToRight, new Typeface("Microsoft YaHei UI"), Math.Clamp(size, 9, 90), brush, 1);
            g.DrawText(f, p);
        }
        var palette = new Dictionary<string, Pen>();
        foreach (var (i, k, l, v) in Visible())
        {
            var hex = Selected.Contains(i) ? "#FFBD66" : l switch { "拱轴" or "安装孔" => "#62E7BE", "图名" or "中孔" => "#69CFFF", "中心线" => "#57C6BA", "投影示意" or "辅助" => "#819CB8", "说明" => "#F5BC75", "草绘" => "#E0ABFF", _ => "#E1ECF6" };
            if (!palette.TryGetValue(hex, out var pen)) palette[hex] = pen = new Pen(Color(hex), l is "中心线" or "投影示意" or "辅助" ? 1 : 1.65);
            var shift = Selected.Contains(i) && dragging ? cursor - down : new Vector();
            var p = Screen(new Point(v[0], v[1]) + shift);
            double r = v[2] * zoom;
            if (k == "line") g.DrawLine(pen, p, Screen(new Point(v[2], v[3]) + shift));
            else if (k == "circle") g.DrawEllipse(null, pen, p, r, r);
            else if (k == "text")
            {
                g.PushTransform(new RotateTransform(-(double)Items[i]!["rotation"]!, p.X,p.Y));
                Label(Items[i]!["text"]!.ToString(), p - new Vector(0, r), r, pen.Brush);
                g.Pop();
            }
            else
            {
                var arc = new StreamGeometry();
                using (var c = arc.Open())
                {
                    c.BeginFigure(Polar(p, r, -v[3]), false, false);
                    c.ArcTo(Polar(p, r, -v[4]), new Size(r, r), 0, (v[4] - v[3] + 360) % 360 > 180, SweepDirection.Counterclockwise, true, false);
                }
                g.DrawGeometry(null, pen, arc);
            }
        }
        var guide = new Pen(Color("#5CDAC6"), 1) { DashStyle = DashStyles.Dash };
        if (boxing) g.DrawRectangle(null, guide, new Rect(Screen(down), Screen(cursor)));
        if (mark is Point s)
        {
            if (Mode == "圆") g.DrawEllipse(null, guide, Screen(s), (s - cursor).Length * zoom, (s - cursor).Length * zoom);
            else if (Mode == "矩形") g.DrawRectangle(null, guide, new Rect(Screen(s), Screen(cursor)));
            else g.DrawLine(guide, Screen(s), Screen(cursor));
        }
        if (Difference != null && Overlay.Length == 4)
            g.DrawImage(Difference, new Rect(Screen(new(Overlay[0], Overlay[1]+Overlay[3])), new Size(Overlay[2]*zoom,Overlay[3]*zoom)));
        if (ShowDrawing && !Hidden.Contains("标注") && !dragging)
        {
            var pen = new Pen(Color("#8FB5D8"),.85);
            foreach(var entry in guides)
            {
                var v = Values(entry!["v"]!);
                var p = Screen(new(v[0],v[1]));
                if (v.Length == 4) g.DrawLine(pen,p,Screen(new(v[2],v[3])));
                else Label(entry["text"]!.ToString(),p-new Vector(0,Math.Max(10,v[2]*zoom)),v[2]*zoom,pen.Brush);
            }
        }
        if (ShowDrawing && dimensioned && !Hidden.Contains("标注") && !dragging)
        {
            var tint = Color("#95B4CB");
            var fine = new Pen(tint, .85);
            var a = Screen(frame.TopLeft);
            var b = Screen(frame.TopRight);
            var c = Screen(frame.BottomLeft);
            var n = new Vector(0, 32);
            var m = new Vector(33, 0);
            foreach (var p in new[] { a, b })
            {
                g.DrawLine(fine, p + n * .3, p + n * 1.2);
                g.DrawLine(fine, p + n - new Vector(3, -3), p + n + new Vector(3, -3));
            }
            foreach (var p in new[] { a, c })
            {
                g.DrawLine(fine, p - m * .3, p - m * 1.2);
                g.DrawLine(fine, p - m - new Vector(3, -3), p - m + new Vector(3, -3));
            }
            g.DrawLine(fine, a + n, b + n);
            g.DrawLine(fine, a - m, c - m);
            Label($"{frame.Width:0.###}", a + (b - a) * .5 + new Vector(-10, 12), 12, tint);
            Label($"{frame.Height:0.###}", a + (c - a) * .5 - new Vector(65, 8), 12, tint);
            foreach (var (_, k, l, v) in Visible())
            {
                if (k != "circle" || l == "轮廓") continue;
                var pt = Screen(new(v[0], v[1]));
                double r = v[2] * zoom;
                var centerPen = new Pen(Color("#6B94A8"), .8) { DashStyle = DashStyles.DashDot };
                g.DrawLine(centerPen, pt - new Vector(r + 6, 0), pt + new Vector(r + 6, 0));
                g.DrawLine(centerPen, pt - new Vector(0, r + 6), pt + new Vector(0, r + 6));
                if (l == "中孔") Label($"Ø{v[2] * 2:0.###}", pt + new Vector(r + 10, -22), 12, tint);
            }
        }
        if (Items.Count == 0)
        {
            Label("开始一张图纸", new Point(w * .5 - 68, h * .45), 22, Color("#E1ECF6"));
            Label("导入 PDF / 图片，或在右侧输入尺寸", new Point(w * .5 - 112, h * .45 + 40), 13, Color("#93ABBF"));
        }
        Label($"X   {cursor.X:0.##}       Y   {cursor.Y:0.##}", new Point(15, h - 29), 12, Color("#98B4C9"));
        Label(Mode, new Point(15, 12), 13, guide.Brush);
    }
}
