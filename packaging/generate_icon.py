"""Sinh biểu tượng đa độ phân giải `packaging/assets/modcli.ico` cho Mod CLI bằng Pillow."""

from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw


def build_icon(output_path: Path) -> None:
    """Vẽ icon hiện đại cho Mod CLI (`M>` CLI terminal motif) và xuất file .ico đa kích thước."""
    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Nền bo góc tối (#0F172A) với viền accent (#22D3EE)
    draw.rounded_rectangle(
        [(12, 12), (244, 244)],
        radius=48,
        fill=(15, 23, 42, 255),
        outline=(34, 211, 238, 255),
        width=8,
    )

    # Thanh highlight nhẹ phía trên kiểu cửa sổ terminal
    draw.rounded_rectangle(
        [(28, 28), (228, 56)],
        radius=12,
        fill=(30, 41, 59, 255),
    )
    for cx, color in (
        (48, (248, 113, 113, 255)),
        (68, (250, 204, 21, 255)),
        (88, (74, 222, 128, 255)),
    ):
        draw.ellipse([(cx - 6, 36), (cx + 6, 48)], fill=color)

    # Dấu nhắc '>' bên trái (cyan sáng)
    draw.line(
        [(54, 100), (104, 142), (54, 184)],
        fill=(34, 211, 238, 255),
        width=22,
        joint="curve",
    )

    # Dấu gạch dưới command '_' / thanh nhấn bên phải (xanh lá ngọc)
    draw.rounded_rectangle(
        [(124, 166), (206, 188)],
        radius=9,
        fill=(52, 211, 153, 255),
    )

    # Chữ 'M' cách điệu gọn phía trên bên phải biểu thị Mod
    draw.line(
        [(130, 142), (130, 92), (165, 126), (200, 92), (200, 142)],
        fill=(248, 250, 252, 255),
        width=16,
        joint="curve",
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    ico_sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    img.save(output_path, format="ICO", sizes=ico_sizes)


def main() -> int:
    default_out = Path(__file__).resolve().parent / "assets" / "modcli.ico"
    build_icon(default_out)
    print(f"Generated icon: {default_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
