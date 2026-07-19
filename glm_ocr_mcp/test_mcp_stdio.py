"""测试 glm_ocr_mcp — 通过 MCP stdio 协议调用"""
import sys
import asyncio
import json
sys.path.insert(0, "D:/MCP-manager/glm_ocr_mcp")

IMAGE_PATH = "D:/MCP-manager/123.png"

async def test_mcp_stdio():
    """启动 MCP 服务器进程并通过 stdio 协议通信"""
    proc = await asyncio.create_subprocess_exec(
        "D:/MCP-manager/mcp_venv/Scripts/python.exe",
        "D:/MCP-manager/glm_ocr_mcp/server.py",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    request_id = 1

    async def send_request(method: str, params: dict = None):
        nonlocal request_id
        req = {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": method,
            "params": params or {},
        }
        request_id += 1
        data = json.dumps(req) + "\n"
        proc.stdin.write(data.encode("utf-8"))
        await proc.stdin.drain()

        line = await asyncio.wait_for(proc.stdout.readline(), timeout=30)
        return json.loads(line.decode("utf-8"))

    try:
        # 1. 初始化
        print("[1/4] Initializing...")
        resp = await send_request("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "test-client", "version": "1.0.0"},
        })
        print(f"  Server: {resp.get('result', {}).get('serverInfo', {})}")
        print(f"  Protocol: {resp.get('result', {}).get('protocolVersion', '')}")

        # 2. 通知初始化完成
        await send_request("notifications/initialized")

        # 3. 列出工具
        print("\n[2/4] Listing tools...")
        resp = await send_request("tools/list")
        tools = resp.get("result", {}).get("tools", [])
        for t in tools:
            print(f"  Tool: {t['name']} - {t.get('description', '')[:60]}")

        # 4. 调用 OCR
        print(f"\n[3/4] Calling ocr_image with: {IMAGE_PATH}")
        resp = await send_request("tools/call", {
            "name": "ocr_image",
            "arguments": {"image_path": IMAGE_PATH, "prompt": "请识别图中的文字"},
        })

        # 检查结果
        result = resp.get("result", {})
        content = result.get("content", [])
        is_error = result.get("isError", False)

        if is_error:
            print(f"  [ERROR] {content}")
        else:
            for item in content:
                text = item.get("text", "")
                # 只打印前 500 字符避免刷屏
                print(f"\n[4/4] OCR Result:\n{text[:800]}")

        print("\nDone!")

    except Exception as e:
        print(f"\nTest failed: {e}")
    finally:
        proc.kill()
        await proc.wait()


if __name__ == "__main__":
    asyncio.run(test_mcp_stdio())
