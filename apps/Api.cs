using System;
using System.Net.Http;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Threading.Tasks;

namespace CadAgent;

public sealed class Api
{
    private readonly HttpClient client = new(new HttpClientHandler { UseProxy = false, AllowAutoRedirect = false })
    { BaseAddress = new Uri("http://127.0.0.1:18763/api/v1/"), Timeout = TimeSpan.FromMinutes(4) };
    HttpRequestMessage Request(string url, HttpContent? body)
    {
        var root = Environment.GetEnvironmentVariable("CAD_AGENT_DATA") ??
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "CadAgent", "Data");
        var token = ProtectedData.Unprotect(File.ReadAllBytes(Path.Combine(root, "session.bin")), null, DataProtectionScope.CurrentUser);
        var req = new HttpRequestMessage(body == null ? HttpMethod.Get : HttpMethod.Post, url) { Content = body };
        req.Headers.Authorization = new("Bearer", Encoding.UTF8.GetString(token));
        return req;
    }
    public async Task<JsonNode> Call(string url, object? payload = null)
    {
        using var req = Request(url, payload as HttpContent ?? (payload == null ? null : new StringContent(JsonSerializer.Serialize(payload), Encoding.UTF8, "application/json")));
        using var res = await client.SendAsync(req);
        string text = await res.Content.ReadAsStringAsync();
        if (!res.IsSuccessStatusCode)
            throw new InvalidOperationException(text.StartsWith("{") ? JsonNode.Parse(text)?["detail"]?.ToString() : "服务处理失败，请检查输入和连接。");
        return JsonNode.Parse(text)!;
    }
    public async Task<JsonNode> Plan(JsonObject request, string document, bool native = false, Action<string>? report = null,
        Func<string?>? control = null)
    {
        var session = (await Call("../v2/sessions", new { client = native ? "autocad" : "desktop", document }))["session"]!.ToString();
        request["session"] = session;
        request["operation"] = Guid.NewGuid().ToString("N");
        var task = await Call("../v2/tasks", request);
        var route = "../v2/tasks/" + task["id"];
        while (true)
        {
            var row = await Call(route);
            report?.Invoke(row["message"]!.ToString());
            var state = row["state"]!.ToString();
            if (state is "failed" or "cancelled" or "interrupted") throw new InvalidOperationException(row["message"]!.ToString());
            if (state == "preview") return row;
            if (state is "done" or "writing") throw new InvalidOperationException("任务已处理，请核对已有结果。");
            var command = control?.Invoke();
            if (command == "cancel" || command == "pause" && state != "paused" || command == "resume" && state == "paused")
                await Call(route + "/actions", new { session, action = command });
            await Task.Delay(250);
        }
    }
    public Task<JsonNode> Decide(JsonNode row, string action) =>
        Call("../v2/tasks/" + row["id"] + "/actions", new { session = row["session"]!.ToString(), action, preview = row["preview"]!.ToString() });
    public async Task<byte[]> Image(string source)
    {
        using var req = Request("image/" + source, null);
        using var res = await client.SendAsync(req);
        res.EnsureSuccessStatusCode();
        return await res.Content.ReadAsByteArrayAsync();
    }
}
