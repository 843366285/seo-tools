"""MCP stdio 冒烟测试：握手 → tools/list → tools/call（只调不耗额度的 serper_dorks）"""
import json
import subprocess
import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parent / "server.py"


def send(proc, payload):
    proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
    proc.stdin.flush()


def recv(proc, want_id=None):
    while True:
        line = proc.stdout.readline()
        if not line:
            raise RuntimeError("server closed stdout")
        msg = json.loads(line)
        if want_id is None or msg.get("id") == want_id:
            return msg


proc = subprocess.Popen(
    [sys.executable, str(SERVER)],
    stdin=subprocess.PIPE,
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
    text=True,
    encoding="utf-8",
    bufsize=1,
)

send(proc, {
    "jsonrpc": "2.0", "id": 1, "method": "initialize",
    "params": {
        "protocolVersion": "2024-11-05",
        "capabilities": {},
        "clientInfo": {"name": "smoke", "version": "0"},
    },
})
init = recv(proc, 1)
print("initialize ->", init["result"]["serverInfo"])

send(proc, {"jsonrpc": "2.0", "method": "notifications/initialized"})

send(proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
tools = recv(proc, 2)
print("tools:", [t["name"] for t in tools["result"]["tools"]])

send(proc, {
    "jsonrpc": "2.0", "id": 3, "method": "tools/call",
    "params": {
        "name": "serper_dorks",
        "arguments": {"seed": "swimwear manufacturer", "mode": "deep",
                      "competitor": "competitor.com"},
    },
})
call = recv(proc, 3)
content = call["result"]["content"][0]["text"]
print("serper_dorks ->")
print(content)

# 社群工具（⑰）：确认新工具已注册，并实调两个只读工具
names = [t["name"] for t in tools["result"]["tools"]]
for need in ("reddit_prospects", "reddit_title_suggest",
             "reddit_spider_checklist", "fb_group_roster", "fb_group_draft"):
    assert need in names, f"缺少工具: {need}"


def call_tool(i, name):
    send(proc, {"jsonrpc": "2.0", "id": i, "method": "tools/call",
                "params": {"name": name, "arguments": {}}})
    res = recv(proc, i)["result"]
    sc = res.get("structuredContent")
    if sc is None:
        sc = json.loads(res["content"][0]["text"])
    return sc


roster = call_tool(4, "fb_group_roster")
assert roster.get("groups"), "fb_group_roster 返回空名录"
spider = call_tool(5, "reddit_spider_checklist")
assert "stats" in spider and "items" in spider, "reddit_spider_checklist 结构异常"
print(f"fb_group_roster -> {len(roster['groups'])} 个群")
print(f"reddit_spider_checklist -> stats={spider['stats']}")

proc.stdin.close()
proc.terminate()
print("SMOKE OK")
