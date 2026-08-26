from __future__ import annotations

from getpass import getpass
import os
from pathlib import Path
import sys


PROJECT_DIR = Path(__file__).resolve().parents[1]
ENV_PATH = PROJECT_DIR / "backend" / ".env"


def is_configured() -> bool:
    environment_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    if environment_key and environment_key != "replace_with_new_key":
        return True
    if not ENV_PATH.exists():
        return False
    for raw_line in ENV_PATH.read_text(encoding="utf-8-sig").splitlines():
        if raw_line.startswith("DEEPSEEK_API_KEY="):
            value = raw_line.split("=", 1)[1].strip().strip('"').strip("'")
            return bool(value and value != "replace_with_new_key")
    return False


def main() -> int:
    if "--check" in sys.argv:
        return 0 if is_configured() else 1
    print("DeepSeek 本地配置（密钥不会显示在屏幕上）")
    print("请先在 DeepSeek 后台撤销曾经发到聊天中的旧密钥，并创建新密钥。")
    print("粘贴后屏幕不会出现字符，这是正常的；粘贴完成后直接按回车。")
    try:
        api_key = getpass("粘贴新 API Key：").strip()
    except (KeyboardInterrupt, EOFError):
        print("\n已取消，没有写入任何密钥。")
        return 1
    if not api_key or api_key == "replace_with_new_key":
        print("未写入：密钥为空。")
        return 1
    ENV_PATH.write_text(
        "\n".join(
            [
                f"DEEPSEEK_API_KEY={api_key}",
                "DEEPSEEK_BASE_URL=https://api.deepseek.com",
                "DEEPSEEK_MODEL=deepseek-v4-pro",
                "",
            ]
        ),
        encoding="utf-8",
    )
    print(f"配置已保存到：{ENV_PATH}")
    print("密钥只供本机后端读取；前端状态刷新后即可生成。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
