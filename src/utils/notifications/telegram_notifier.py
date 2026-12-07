import os
import requests

from configs.app_paths import load_mod_dotenv
from .base import BaseNotifier

# Tải cấu hình từ .env (%APPDATA%\ModCLI\.env hoặc root khi dev)
load_mod_dotenv()

class TelegramNotifier(BaseNotifier):
    def __init__(self):
        self.bot_token = os.environ.get("TELEGRAM_BOT_TOKEN")
        self.chat_id = os.environ.get("TELEGRAM_CHAT_ID")
        
        if not self.bot_token or not self.chat_id:
            print("Cảnh báo: TELEGRAM_BOT_TOKEN hoặc TELEGRAM_CHAT_ID chưa được cấu hình trong file .env")

    def send_message(self, message: str, title: str = None, **kwargs) -> bool:
        if not self.bot_token or not self.chat_id:
            print("❌ Cảnh báo: TELEGRAM_BOT_TOKEN hoặc TELEGRAM_CHAT_ID chưa được cấu hình trong file .env")
            return False

        full_text = f"<b>{title}</b>\n\n{message}" if title else message

        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        payload = {
            "chat_id": self.chat_id,
            "text": full_text,
            "parse_mode": "HTML"
        }
        
        try:
            response = requests.post(url, json=payload, timeout=10)
            if response.status_code == 200:
                print("✅ Đã gửi thông báo qua Telegram thành công!")
                return True
            else:
                print(f"❌ Lỗi khi gửi Telegram (HTTP {response.status_code}): {response.text}")
                return False
        except Exception as e:
            print(f"❌ Lỗi kết nối khi gửi Telegram: {e}")
            return False

