"""glm_ocr_mcp 快速测试"""
import sys
import asyncio
sys.path.insert(0, "D:/MCP-manager/glm_ocr_mcp")

from server import _get_date_photo_dir, _save_image_with_uuid, _encode_image
from server import _save_result_file

async def test():
    sep = "=" * 50
    print(sep)
    print("GLM OCR MCP -- Function Test")
    print(sep)

    # 1. 归档图片
    print("\n[1/3] Archiving image to photo/ ...")
    photo_dir = _get_date_photo_dir()
    saved = _save_image_with_uuid("D:/MCP-manager/123.png", photo_dir)
    print(f"  [OK] Saved: {saved}")

    # 2. 编码图片
    print("\n[2/3] Encoding image to base64...")
    b64, mime = _encode_image("D:/MCP-manager/123.png")
    print(f"  [OK] MIME: {mime}")
    print(f"  [OK] Base64 length: {len(b64)} chars")

    # 3. 保存模拟结果
    print("\n[3/3] Saving OCR result file...")
    mock_text = "This is a GLM-4V OCR test result"
    usage = "\n\n---\nModel: glm-4.6v (simulated)"
    result_file = _save_result_file(saved.parent, saved.stem, mock_text, usage)
    print(f"  [OK] Result file: {result_file}")
    print(f"  [OK] Content preview: {result_file.read_text(encoding='utf-8')[:80]}")

    print("\n" + sep)
    print("All tests passed! MCP server is ready.")
    print(sep)

if __name__ == "__main__":
    asyncio.run(test())
