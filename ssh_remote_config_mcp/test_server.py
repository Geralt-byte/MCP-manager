import json
import tempfile
import unittest
from pathlib import Path

from server import (
    check_command_safety,
    close_session,
    find_server,
    get_ssh_remote_config_from_file,
    list_ssh_remotes_from_file,
    open_session,
    read_session_logs,
    run_command,
)


class FakeChannel:
    def __init__(self, status):
        self.status = status

    def recv_exit_status(self):
        return self.status


class FakeStream:
    def __init__(self, text, status=0):
        self.text = text
        self.channel = FakeChannel(status)

    def read(self):
        return self.text.encode("utf-8")


class FakeClient:
    def __init__(self):
        self.commands = []
        self.closed = False

    def set_missing_host_key_policy(self, policy):
        self.policy = policy

    def connect(self, **kwargs):
        self.connect_kwargs = kwargs

    def exec_command(self, command, timeout=None):
        self.commands.append((command, timeout))
        return None, FakeStream("ok"), FakeStream("")

    def close(self):
        self.closed = True


class SshGatewayTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.config_path = self.root / "servers.json"
        self.log_dir = self.root / "logs"
        self.clients = []
        self.config_path.write_text(json.dumps({
            "global_agent_rules": [
                "默认只读优先，修改文件前先说明目的",
                "危险命令被拦截时必须先询问用户",
            ],
            "servers": [
                {
                    "alias": "西交服务器",
                    "ssh_host": "202.117.43.19",
                    "ssh_user": "mlei",
                    "ssh_port": 22,
                    "ssh_key": r"C:\Users\16231\.ssh\mlei_xjtu_ssh",
                    "has_root": False,
                    "agent_rules": ["该账户优先在用户目录下操作"],
                    "sudo_allowlist": ["sudo systemctl status"],
                },
                {
                    "alias": "xjtu-root",
                    "ssh_host": "202.117.43.19",
                    "ssh_user": "root",
                    "ssh_port": 22,
                    "ssh_key": r"C:\Users\16231\.ssh\root_key",
                    "has_root": True,
                    "agent_rules": ["root账户禁止改动启动项"],
                    "sudo_allowlist": [],
                },
            ],
        }), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def fake_client_factory(self):
        client = FakeClient()
        self.clients.append(client)
        return client

    def test_find_server_by_chinese_or_english_alias_and_merge_rules(self):
        chinese = find_server("西交服务器", self.config_path)
        english = find_server("xjtu-root", self.config_path)

        self.assertEqual(chinese["ssh_user"], "mlei")
        self.assertEqual(english["ssh_user"], "root")
        self.assertEqual(chinese["effective_agent_rules"], [
            "默认只读优先，修改文件前先说明目的",
            "危险命令被拦截时必须先询问用户",
            "该账户优先在用户目录下操作",
        ])

    def test_get_and_list_remotes_use_alias(self):
        config = json.loads(get_ssh_remote_config_from_file("西交服务器", self.config_path))
        remotes = json.loads(list_ssh_remotes_from_file(self.config_path))

        self.assertTrue(config["found"])
        self.assertEqual(config["server"]["alias"], "西交服务器")
        self.assertEqual([remote["alias"] for remote in remotes["remotes"]], ["西交服务器", "xjtu-root"])

    def test_safety_blocks_dangerous_and_non_allowlisted_sudo(self):
        server = find_server("西交服务器", self.config_path)

        blocked_rm = check_command_safety("rm -rf /", server)
        blocked_sudo = check_command_safety("sudo systemctl restart ssh", server)
        allowed_sudo = check_command_safety("sudo systemctl status ssh", server)
        blocked_after_allowlisted_sudo = check_command_safety("sudo systemctl status ssh && rm -rf /tmp/demo", server)

        self.assertFalse(blocked_rm["allowed"])
        self.assertFalse(blocked_sudo["allowed"])
        self.assertTrue(allowed_sudo["allowed"])
        self.assertFalse(blocked_after_allowlisted_sudo["allowed"])

    def test_safety_override_requires_approval_note(self):
        server = find_server("西交服务器", self.config_path)

        without_note = check_command_safety("rm -rf /tmp/demo", server, safety_override=True)
        with_note = check_command_safety(
            "rm -rf /tmp/demo",
            server,
            safety_override=True,
            approval_note="用户确认删除临时目录",
        )

        self.assertFalse(without_note["allowed"])
        self.assertTrue(with_note["allowed"])
        self.assertTrue(with_note["override"])

    def test_sessions_have_independent_cwd_env_and_log_files(self):
        first = json.loads(open_session(
            "西交服务器", "agent-a", self.config_path, self.log_dir, self.fake_client_factory
        ))
        second = json.loads(open_session(
            "西交服务器", "agent-b", self.config_path, self.log_dir, self.fake_client_factory
        ))

        run_command(first["session_id"], "cd /srv/app")
        run_command(first["session_id"], "export MODE=prod")
        executed = json.loads(run_command(first["session_id"], "pwd"))
        json.loads(run_command(second["session_id"], "pwd"))

        self.assertIn("cd /srv/app && MODE=prod pwd", self.clients[0].commands[-1][0])
        self.assertIn("cd ~ && pwd", self.clients[1].commands[-1][0])
        self.assertNotEqual(first["log_file"], second["log_file"])
        self.assertTrue(Path(first["log_file"]).exists())
        self.assertEqual(executed["exit_status"], 0)

    def test_override_execution_is_logged_per_session(self):
        opened = json.loads(open_session(
            "西交服务器", "agent-a", self.config_path, self.log_dir, self.fake_client_factory
        ))
        session_id = opened["session_id"]

        blocked = json.loads(run_command(session_id, "rm -rf /tmp/demo"))
        allowed = json.loads(run_command(
            session_id,
            "rm -rf /tmp/demo",
            safety_override=True,
            approval_note="用户确认删除临时目录",
        ))
        logs = json.loads(read_session_logs(session_id, 10))

        self.assertTrue(blocked["blocked"])
        self.assertFalse(allowed["blocked"])
        self.assertEqual(logs["entries"][-1]["approval_note"], "用户确认删除临时目录")
        self.assertTrue(logs["entries"][-1]["override"])

        close_session(session_id)
        logs_after_close = json.loads(read_session_logs(session_id, 10))
        self.assertTrue(logs_after_close["found"])
        self.assertEqual(logs_after_close["entries"][-2]["approval_note"], "用户确认删除临时目录")
