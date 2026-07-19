import anyio
import json
import unittest

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client


class McpStdioTest(unittest.TestCase):
    def test_list_and_get_tools_over_stdio(self):
        async def run():
            params = StdioServerParameters(
                command=r"D:\MCP-manager\mcp_venv\Scripts\python.exe",
                args=[r"D:\MCP-manager\ssh_remote_config_mcp\server.py"],
            )
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    names = {tool.name for tool in tools.tools}
                    self.assertIn("list_ssh_remotes", names)
                    self.assertIn("get_ssh_remote_config", names)
                    expected = {
                        "list_ssh_remotes",
                        "get_ssh_remote_config",
                        "open_ssh_session",
                        "close_ssh_session",
                        "list_ssh_sessions",
                        "run_ssh_command",
                        "get_ssh_session_logs",
                    }
                    descriptions = {tool.name: tool.description for tool in tools.tools if tool.name in expected}
                    self.assertEqual(set(descriptions), expected)
                    self.assertTrue(all(descriptions.values()))
                    remotes_result = await session.call_tool("list_ssh_remotes", {})
                    first_alias = json.loads(remotes_result.content[0].text)["remotes"][0]["alias"]
                    result = await session.call_tool("get_ssh_remote_config", {"alias": first_alias})
                    payload = json.loads(result.content[0].text)
                    self.assertTrue(payload["found"])

        anyio.run(run)
