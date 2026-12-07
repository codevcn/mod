"""Sinh biểu tượng chính thức 'Modular Grid Prompt' cho Mod CLI (.ico & .png) bằng Pillow."""

from __future__ import annotations

import argparse
from pathlib import Path
from PIL import Image, ImageDraw


def render_modular_grid_prompt(size: int = 1024) -> Image.Image:
    """
    Vẽ logo chính thức 'Modular Grid Prompt' (tương ứng `mod-badge-dark.svg`)
    trên canvas phân giải cao (`1024x1024` mặc định) với hệ tọa độ tỷ lệ 0..100.
    """
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    s = size / 100.0

    def pt(v: float) -> float:
        return v * s

    # 1. Nền squircle tối (#0F172A) với viền tinh gọn (#1E293B)
    draw.rounded_rectangle(
        [(pt(4), pt(4)), (pt(96), pt(96))],
        radius=pt(22),
        fill=(15, 23, 42, 255),
        outline=(30, 41, 59, 255),
        width=max(2, round(pt(2))),
    )

    # 2. Dấu nhắc '>' bên trái (cyan sáng #22D3EE)
    draw.line(
        [(pt(21), pt(30)), (pt(42), pt(50)), (pt(21), pt(70))],
        fill=(34, 211, 238, 255),
        width=max(2, round(pt(9.5))),
        joint="curve",
    )
    cap_r = pt(4.75)
    for cx, cy in ((21, 30), (42, 50), (21, 70)):
        draw.ellipse(
            [(pt(cx) - cap_r, pt(cy) - cap_r), (pt(cx) + cap_r, pt(cy) + cap_r)],
            fill=(34, 211, 238, 255),
        )

    # 3. Lưới mô-đun 2x2 bên phải
    # [0,0] Trắng sáng đặc (#F8FAFC)
    draw.rounded_rectangle(
        [(pt(53), pt(26)), (pt(64), pt(37))],
        radius=pt(2.8),
        fill=(248, 250, 252, 255),
    )
    # [1,0] Viền cyan (#22D3EE)
    draw.rounded_rectangle(
        [(pt(68), pt(26)), (pt(79), pt(37))],
        radius=pt(2.8),
        outline=(34, 211, 238, 255),
        width=max(2, round(pt(2.6))),
    )
    # [0,1] Viền cyan (#22D3EE)
    draw.rounded_rectangle(
        [(pt(53), pt(41)), (pt(64), pt(52))],
        radius=pt(2.8),
        outline=(34, 211, 238, 255),
        width=max(2, round(pt(2.6))),
    )
    # [1,1] Xanh ngọc đặc (#34D399)
    draw.rounded_rectangle(
        [(pt(68), pt(41)), (pt(79), pt(52))],
        radius=pt(2.8),
        fill=(52, 211, 153, 255),
    )

    # 4. Thanh lệnh '_' phía dưới (#34D399)
    draw.rounded_rectangle(
        [(pt(53), pt(63)), (pt(79), pt(71.5))],
        radius=pt(4.25),
        fill=(52, 211, 153, 255),
    )

    return canvas


def build_icon(output_path: Path, png_output: Path | None = None, png_size: int = 512) -> None:
    """Xuất file .ico đa kích thước (16..256px) và tùy chọn xuất PNG sắc nét."""
    master = render_modular_grid_prompt(size=1024)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    ico_sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    master.save(output_path, format="ICO", sizes=ico_sizes)

    if png_output is not None:
        png_output.parent.mkdir(parents=True, exist_ok=True)
        resized = master.resize((png_size, png_size), Image.Resampling.LANCZOS)
        resized.save(png_output, format="PNG")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate Modular Grid Prompt icons for Mod CLI.")
    parser.add_argument(
        "--ico",
        type=Path,
        default=Path(__file__).resolve().parent / "assets" / "modcli.ico",
        help="Đường dẫn đầu ra cho file .ico",
    )
    parser.add_argument(
        "--png",
        type=Path,
        default=None,
        help="Đường dẫn tùy chọn để xuất thêm file PNG",
    )
    parser.add_argument("--png-size", type=int, default=512, help="Kích thước PNG xuất ra")
    args = parser.parse_args(argv)

    build_icon(args.ico, png_output=args.png, png_size=args.png_size)
    print(f"Generated Modular Grid Prompt icon: {args.ico}")
    if args.png is not None:
        print(f"Generated PNG export ({args.png_size}px): {args.png}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
