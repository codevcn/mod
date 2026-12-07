"""Sinh biểu tượng chính thức 'Modular Grid Prompt' đơn sắc trắng cho Mod CLI (.ico & .png) bằng Pillow."""

from __future__ import annotations

import argparse
from pathlib import Path
from PIL import Image, ImageDraw


def render_modular_grid_prompt(size: int = 1024) -> Image.Image:
    """
    Vẽ logo chính thức 'Modular Grid Prompt' (tương ứng `mod-badge-dark.svg`)
    phiên bản đơn sắc trắng (#F8FAFC) trên nền squircle tối (#0F172A).
    """
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    s = size / 100.0
    glyph_scale = 0.82
    white = (248, 250, 252, 255)

    def bg_pt(v: float) -> float:
        return v * s

    def pt(v: float) -> float:
        return (50.0 + (v - 50.0) * glyph_scale) * s

    def sc(v: float) -> float:
        return v * glyph_scale * s

    # 1. Nền squircle tối (#0F172A) với viền tinh gọn (#1E293B)
    draw.rounded_rectangle(
        [(bg_pt(4), bg_pt(4)), (bg_pt(96), bg_pt(96))],
        radius=bg_pt(22),
        fill=(15, 23, 42, 255),
        outline=(30, 41, 59, 255),
        width=max(2, round(bg_pt(2))),
    )

    # 2. Dấu nhắc '>' bên trái (#F8FAFC)
    draw.line(
        [(pt(19), pt(26)), (pt(44), pt(50)), (pt(19), pt(74))],
        fill=white,
        width=max(2, round(sc(11))),
        joint="curve",
    )
    cap_r = sc(5.5)
    for cx, cy in ((19, 26), (44, 50), (19, 74)):
        draw.ellipse(
            [(pt(cx) - cap_r, pt(cy) - cap_r), (pt(cx) + cap_r, pt(cy) + cap_r)],
            fill=white,
        )

    # 3. Lưới mô-đun 2x2 bên phải (#F8FAFC)
    draw.rounded_rectangle(
        [(pt(56), pt(22)), (pt(68.5), pt(34.5))],
        radius=sc(3),
        fill=white,
    )
    draw.rounded_rectangle(
        [(pt(73.5), pt(22)), (pt(86), pt(34.5))],
        radius=sc(3),
        outline=white,
        width=max(2, round(sc(3))),
    )
    draw.rounded_rectangle(
        [(pt(56), pt(39.5)), (pt(68.5), pt(52))],
        radius=sc(3),
        outline=white,
        width=max(2, round(sc(3))),
    )
    draw.rounded_rectangle(
        [(pt(73.5), pt(39.5)), (pt(86), pt(52))],
        radius=sc(3),
        fill=white,
    )

    # 4. Thanh lệnh '_' phía dưới (#F8FAFC)
    draw.rounded_rectangle(
        [(pt(56), pt(64)), (pt(86), pt(74))],
        radius=sc(5),
        fill=white,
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
    parser = argparse.ArgumentParser(description="Generate white Modular Grid Prompt icons for Mod CLI.")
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
    print(f"Generated white Modular Grid Prompt icon: {args.ico}")
    if args.png is not None:
        print(f"Generated PNG export ({args.png_size}px): {args.png}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
