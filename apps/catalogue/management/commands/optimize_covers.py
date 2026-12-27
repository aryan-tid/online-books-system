"""Management command to generate WebP/AVIF derivatives for local book covers."""

from __future__ import annotations

from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from PIL import Image, features


class Command(BaseCommand):
    help = "Generate optimized WebP (and AVIF when supported) derivatives for static/images/covers/*.jpg."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--quality",
            type=int,
            default=82,
            help="WebP compression quality (1-100, default 82).",
        )
        parser.add_argument(
            "--skip-avif",
            action="store_true",
            help="Skip AVIF generation even if Pillow includes libavif.",
        )

    def handle(self, *args, **options) -> None:
        covers_dir = Path(settings.BASE_DIR) / "static" / "images" / "covers"
        if not covers_dir.exists():
            self.stdout.write(self.style.WARNING(f"Covers directory not found: {covers_dir}"))
            return

        quality = max(40, min(95, int(options["quality"])))
        generate_avif = not options["skip_avif"] and features.check("avif")
        jpg_files = sorted(covers_dir.glob("*.jpg"))
        jpg_total = 0
        webp_total = 0
        avif_total = 0
        undersized: list[str] = []

        for jpg_path in jpg_files:
            jpg_total += jpg_path.stat().st_size
            with Image.open(jpg_path) as img:
                rgb = img.convert("RGB")
                width, height = rgb.size
                if width < 300:
                    undersized.append(f"{jpg_path.name} ({width}x{height})")

                webp_path = jpg_path.with_suffix(".webp")
                rgb.save(webp_path, "WEBP", quality=quality, method=6)
                webp_total += webp_path.stat().st_size

                if generate_avif:
                    avif_path = jpg_path.with_suffix(".avif")
                    rgb.save(avif_path, "AVIF", quality=62, speed=6)
                    avif_total += avif_path.stat().st_size

        self.stdout.write(
            self.style.SUCCESS(
                f"Converted {len(jpg_files)} covers: "
                f"JPG={jpg_total / 1024:.1f}KB -> WebP={webp_total / 1024:.1f}KB"
                + (f", AVIF={avif_total / 1024:.1f}KB" if generate_avif else "")
            )
        )
        if undersized:
            self.stdout.write(
                self.style.WARNING(
                    f"Undersized covers (<300px wide, consider replacing): {', '.join(undersized)}"
                )
            )
