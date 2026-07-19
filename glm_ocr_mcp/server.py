"""
GLM-4.6V MCP OCR Server — 增强版

功能：
  - 提供 ocr_image 工具，识别图片中的文字
  - 自动将图片拷贝到 photo/YYYY-MM-DD/ 目录下，以 UUID 命名（重名重试）
  - OCR 结果自动保存为同名的 .txt 文件，与图片放在同一目录
  - 返回识别文字 + 文件存储信息

使用方法：
  1. 安装依赖: .\install.ps1
  2. 在 Reasonix config.toml 中注册:
     [[plugins]]
     name    = "ocr-image-recognition"
     type    = "stdio"
     command = "D:/MCP-manager/mcp_venv/Scripts/python.exe"
     args    = ["D:/MCP-manager/glm_ocr_mcp/server.py"]
  3. 重启 Reasonix
"""

import os
import base64
import shutil
import time
import uuid
from datetime import date
from pathlib import Path
from typing import Any

import httpx
from mcp.server.models import InitializationOptions
import mcp.types as types
from mcp.server import NotificationOptions, Server

# ============================================================
# >>>  填入你的智谱 API Key  <<<
# ============================================================
ZHIPU_API_KEY = "90a611a86de54fba9d9a82e78c177922.75FaswpmPYx1WWR3"

ZHIPU_BASE_URL = "https://open.bigmodel.cn/api/paas/v4"
OCR_MODEL = "glm-4.6v"
OCR_SYSTEM_PROMPT = (
    "你是一个专业的OCR文字识别助手。"
    "请逐字、准确地识别图片中的所有文字，包括中英文、数字、标点符号和特殊字符。"
    "保持原文的排版格式。"
)

server = Server("glm-ocr")

# 脚本所在目录
SCRIPT_DIR = Path(__file__).parent.resolve()
# photo 目录
PHOTO_DIR = SCRIPT_DIR / "photo"


# ── 工具函数 ───────────────────────────────────────────────


def _get_api_key() -> str:
    """优先取环境变量，否则用代码中硬编码的 Key。"""
    env_key = os.environ.get("ZHIPU_API_KEY", "").strip()
    if env_key:
        return env_key
    if ZHIPU_API_KEY:
        return ZHIPU_API_KEY
    raise ValueError("未设置 ZHIPU_API_KEY！")


def _get_date_photo_dir() -> Path:
    """返回 photo/YYYY-MM-DD/ 目录，不存在则创建。"""
    today = date.today().isoformat()  # e.g. "2026-07-09"
    dir_path = PHOTO_DIR / today
    dir_path.mkdir(parents=True, exist_ok=True)
    return dir_path


def _save_image_with_uuid(src_path: str | Path, target_dir: Path) -> Path:
    """
    将源图片拷贝到目标目录，以 UUID 命名。
    若文件名冲突（极小概率），自动重试新 UUID。
    返回保存后的完整路径。
    """
    src = Path(src_path)
    if not src.exists():
        raise FileNotFoundError(f"图片文件不存在: {src_path}")

    suffix = src.suffix.lower()
    if suffix not in (".png", ".jpg", ".jpeg", ".bmp", ".webp", ".gif"):
        suffix = ".png"  # fallback

    # 重试机制：最多尝试 5 次避免碰撞
    for attempt in range(5):
        filename = f"{uuid.uuid4().hex}{suffix}"
        dest = target_dir / filename
        if not dest.exists():
            shutil.copy2(src, dest)
            return dest
        # 极小概率碰撞，重试
    # 极端情况：使用当前时间戳 + 随机后缀
    fallback_name = f"{uuid.uuid4().hex}_{int(time.time() * 1_000_000)}{suffix}"
    dest = target_dir / fallback_name
    shutil.copy2(src, dest)
    return dest


def _save_result_file(target_dir: Path, stem: str, text: str, usage_info: str) -> Path:
    """将 OCR 结果保存为与图片同名的 .txt 文件。"""
    result_path = target_dir / f"{stem}.txt"
    content = text + "\n" + usage_info
    result_path.write_text(content, encoding="utf-8")
    return result_path


def _encode_image(image_path: str | Path) -> tuple[str, str]:
    """读取图片文件，返回 (base64_data, mime_type)。"""
    path = Path(image_path)
    if not path.exists():
        raise FileNotFoundError(f"图片文件不存在: {image_path}")
    suffix = path.suffix.lower()
    mime_map = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".bmp": "image/bmp",
        ".webp": "image/webp",
        ".gif": "image/gif",
    }
    mime = mime_map.get(suffix, "image/png")
    with open(path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode("utf-8")
    return b64, mime


async def _call_glm(b64_data: str, mime_type: str, user_prompt: str) -> tuple[str, dict, str]:
    """
    调用智谱 GLM-4V API 进行 OCR 识别。
    返回 (识别文本, usage 字典, 模型名称)。
    """
    api_key = _get_api_key()
    data_url = f"data:{mime_type};base64,{b64_data}"
    payload = {
        "model": OCR_MODEL,
        "messages": [
            {"role": "system", "content": OCR_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": data_url}},
                    {"type": "text", "text": user_prompt},
                ],
            },
        ],
        "temperature": 0.1,
        "stream": False,
    }
    async with httpx.AsyncClient(timeout=120.0) as client:
        resp = await client.post(
            f"{ZHIPU_BASE_URL}/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
        )
        resp.raise_for_status()
        result = resp.json()

    text = result["choices"][0]["message"]["content"]
    usage = result.get("usage", {})
    model_name = result.get("model", OCR_MODEL)
    return text, usage, model_name


# ── MCP 工具注册 ────────────────────────────────────────────


@server.list_tools()
async def handle_list_tools() -> list[types.Tool]:
    return [
        types.Tool(
            name="ocr_image",
            description=(
                "识别指定路径图片中的文字。"
                "当用户明确给出了图片完整路径时使用。"
                "图片会自动归档到 photo/ 目录下。"
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "image_path": {
                        "type": "string",
                        "description": "图片文件的完整路径，例如 D:/图片/截图.png",
                    },
                    "prompt": {
                        "type": "string",
                        "description": "可选的识别指令，例如「请识别图中的表格」",
                    },
                },
                "required": ["image_path"],
            },
        ),
    ]


@server.call_tool()
async def handle_call_tool(
    name: str, arguments: dict[str, Any] | None
) -> list[types.TextContent | types.ImageContent | types.EmbeddedResource]:
    if name != "ocr_image":
        raise ValueError(f"未知工具: {name}")
    if not arguments:
        raise ValueError("缺少参数")

    image_path = arguments.get("image_path", "").strip()
    user_prompt = arguments.get(
        "prompt", "请逐字识别图片中的所有文字"
    )

    if not image_path:
        return [types.TextContent(type="text", text="错误：请提供 image_path 参数")]

    # ── 1. 归档图片到 photo/ 目录 ─────────────────────
    try:
        photo_dir = _get_date_photo_dir()
        saved_image_path = _save_image_with_uuid(image_path, photo_dir)
        archive_info = (
            f"📁 图片已归档: {saved_image_path}\n"
        )
    except FileNotFoundError as e:
        return [types.TextContent(type="text", text=f"错误：{e}")]
    except Exception as e:
        return [types.TextContent(type="text", text=f"归档图片失败：{e}")]

    # ── 2. 编码图片并调用 API ────────────────────────
    try:
        b64_data, mime_type = _encode_image(image_path)
    except Exception as e:
        return [types.TextContent(type="text", text=f"读取图片失败：{e}")]

    try:
        text, usage, model_name = await _call_glm(b64_data, mime_type, user_prompt)
    except Exception as e:
        return [types.TextContent(type="text", text=f"API 调用异常：{e}")]

    # ── 3. 保存结果 ──────────────────────────────────
    usage_info = (
        f"模型: {model_name}\n"
        f"输入 tokens: {usage.get('prompt_tokens', '?')} | "
        f"输出 tokens: {usage.get('completion_tokens', '?')}"
    )
    usage_block = f"\n\n---\n{usage_info}"

    try:
        saved_result_path = _save_result_file(
            saved_image_path.parent,
            saved_image_path.stem,
            text,
            usage_block,
        )
        archive_info += f"📄 OCR 结果已保存: {saved_result_path}"
    except Exception as e:
        archive_info += f"\n⚠️  保存结果文件失败: {e}"

    # ── 4. 返回识读文字 + 文件信息 ──────────────────
    full_response = f"{archive_info}\n\n{text}{usage_block}"
    return [types.TextContent(type="text", text=full_response)]


async def main():
    from mcp.server.stdio import stdio_server

    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            InitializationOptions(
                server_name="glm-ocr",
                server_version="1.0.0",
                capabilities=server.get_capabilities(
                    notification_options=NotificationOptions(),
                    experimental_capabilities={},
                ),
            ),
        )


if __name__ == "__main__":
    import asyncio

    asyncio.run(main())
