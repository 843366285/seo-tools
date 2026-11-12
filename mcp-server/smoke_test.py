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

proc.stdin.close()
proc.terminate()
print("SMOKE OK")
