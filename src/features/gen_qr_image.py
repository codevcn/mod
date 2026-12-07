import os
import sys
from datetime import datetime
from pathlib import Path

import qrcode

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from configs.paths import APPDATA_FOLDER
from utils.errors import ModCLIError, handle_cli_error


def main(argv: list[str] | None = None) -> int:
    _ = argv
    data_folder_path = APPDATA_FOLDER

    if not data_folder_path:
        handle_cli_error(
            ModCLIError(
                title="Chưa cấu hình thư mục lưu ảnh QR",
                reason="Khóa `appdata_dir` (`APPDATA_FOLDER`) chưa được thiết lập.",
                suggestion='Chạy `mod setup-config set appdata_dir "<folder_path>"` rồi thử lại.',
            )
        )

    link = input("Nhập text cần tạo QR: ").strip()
    if not link:
        print("⚠️  Cảnh báo: Text không được để trống.")
        return 1

    img = qrcode.make(link)

    try:
        out_dir = Path(data_folder_path)
        out_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"qr_{timestamp}.png"
        full_file_path = str(out_dir / filename).replace("\\", "/")

        with open(full_file_path, "wb") as qr_file:
            img.save(qr_file)

        print(f"✅ Đã tạo thành công mã QR tại: {full_file_path}")

        ask_open = input("Mở thư mục lưu mã QR khi đã tạo xong mã QR? [y/n]: ").strip().lower()
        if ask_open == "y" and hasattr(os, "startfile"):
            os.startfile(str(out_dir))
        return 0
    except Exception as e:
        print(f"❌ Đã xảy ra lỗi: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
