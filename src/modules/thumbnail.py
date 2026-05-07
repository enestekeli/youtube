"""
Thumbnail generation for YouTube Shorts with A/B test variants and high-quality effects.
"""

from pathlib import Path
import subprocess

from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance
from loguru import logger

from config.settings import settings


class ThumbnailGenerator:
    """Generate eye-catching thumbnails for YouTube Shorts"""
    
    def __init__(self):
        self.data_dir = settings.data_dir
        # Try to find a good bold font
        self.font_path = self._find_font()
    
    def _find_font(self) -> str:
        """Locate a bold font (Impact or Arial Bold)"""
        candidates = [
            "impact.ttf",
            "arialbd.ttf",
            "arial.ttf",
            "/usr/share/fonts/truetype/impact/impact.ttf",
            "/usr/share/fonts/truetype/msttcorefonts/Impact.ttf"
        ]
        # Check system font dirs or local assets
        import os
        if os.name == 'nt':
            font_dir = Path("C:/Windows/Fonts")
            for c in candidates:
                if (font_dir / c).exists():
                    return str(font_dir / c)
        
        return "arial.ttf" # Fallback
    
    def generate(
        self,
        video_path: Path,
        title_text: str,
        movie_title: str,
        timestamp: float = None,
        variant: str = "dramatic"
    ) -> Path:
        """
        Generate thumbnail from video frame with specific style.
        
        Args:
            video_path: Path to video
            title_text: Hook text for overlay
            movie_title: Movie name
            timestamp: Frame timestamp to extract
            variant: Style variant ('dramatic', 'clean', 'pop')
            
        Returns:
            Path to generated thumbnail
        """
        if timestamp is None:
            timestamp = float(settings.thumbnail_default_timestamp_sec)
        logger.info(f"Generating thumbnail (Variant: {variant})...")
        
        # Extract frame
        frame_path = self._extract_frame(video_path, timestamp)
        
        # Load image
        img = Image.open(frame_path)
        img = img.resize((int(settings.thumbnail_width), int(settings.thumbnail_height)), Image.Resampling.LANCZOS)
        
        # Apply Style
        if variant == "clean":
            img = self._style_clean(img)
            text_color = "white"
            stroke_color = "#333333"
            stroke_width = int(settings.thumbnail_stroke_width_clean)
            font_scale = float(settings.thumbnail_font_scale_clean)
        elif variant == "pop":
            img = self._style_pop(img)
            text_color = "#FF0000" # Red
            stroke_color = "white"
            stroke_width = int(settings.thumbnail_stroke_width_pop)
            font_scale = float(settings.thumbnail_font_scale_pop)
        elif variant == "dark_mood":
            img = self._style_dark_mood(img)
            text_color = "#FFD700" # Gold
            stroke_color = "black"
            stroke_width = int(settings.thumbnail_stroke_width_dramatic)
            font_scale = float(settings.thumbnail_font_scale_dramatic)
        else: # dramatic (legacy fallback)
            img = self._style_dramatic(img)
            text_color = "#FFD700" # Gold/Yellow
            stroke_color = "black"
            stroke_width = int(settings.thumbnail_stroke_width_dramatic)
            font_scale = float(settings.thumbnail_font_scale_dramatic)
            
        # Draw Text
        draw = ImageDraw.Draw(img)
        
        # 1. Draw Hook (Top/Center)
        # Dynamic font size based on text length
        base_size = int(settings.thumbnail_font_base_size) * font_scale
        if len(title_text) > int(settings.thumbnail_text_len_scale_1_threshold):
            base_size *= float(settings.thumbnail_text_len_scale_1_factor)
        if len(title_text) > int(settings.thumbnail_text_len_scale_2_threshold):
            base_size *= float(settings.thumbnail_text_len_scale_2_factor)
        
        self._draw_multiline_text(
            draw, 
            title_text, 
            (int(settings.thumbnail_hook_center_x), int(settings.thumbnail_hook_center_y)),
            int(base_size), 
            text_color, 
            stroke_color, 
            stroke_width
        )
        
        # 2. Draw Movie Title (Bottom)
        self._draw_multiline_text(
            draw, 
            movie_title.upper(), 
            (int(settings.thumbnail_movie_title_x), int(settings.thumbnail_movie_title_y)),
            int(settings.thumbnail_movie_title_size),
            "white", 
            "black", 
            int(settings.thumbnail_movie_title_stroke_width)
        )
        
        
        # Save
        output_path = self.data_dir / f"thumbnail_{settings.get_timestamp()}_{variant}.jpg"
        img.save(output_path, quality=int(settings.thumbnail_jpeg_quality), optimize=True)
        
        logger.success(f"Thumbnail created: {output_path}")
        return output_path

    # ------------------------------------------------------------------
    # A/B variant helpers
    # ------------------------------------------------------------------

    #: All style variants defined in ExperimentManager's thumbnail_style experiment.
    ALL_VARIANTS: tuple[str, ...] = ("clean", "pop", "dark_mood")

    def generate_variants(
        self,
        video_path: Path,
        title_text: str,
        movie_title: str,
        timestamp: float = None,
        variants: tuple[str, ...] | None = None,
    ) -> dict[str, Path]:
        """Generate one thumbnail per style variant for A/B testing.

        Usage (in MetadataStep / pipeline step)::

            all_thumbs = self.thumbnail.generate_variants(video_path, hook, title)
            chosen_variant = self.experiments.get_variant("thumbnail_style")
            thumbnail_path = all_thumbs.get(chosen_variant, all_thumbs["clean"])

        Args:
            video_path:  Source video to extract the frame from.
            title_text:  Hook text for overlay.
            movie_title: Film title shown at the bottom.
            timestamp:   Frame timestamp (defaults to settings value).
            variants:    Which variants to generate; defaults to ALL_VARIANTS.

        Returns:
            ``{variant_name: Path}`` for every successfully generated variant.
            Failed variants are omitted with a warning rather than raising.
        """
        if variants is None:
            variants = self.ALL_VARIANTS

        results: dict[str, Path] = {}
        for variant in variants:
            try:
                path = self.generate(
                    video_path=video_path,
                    title_text=title_text,
                    movie_title=movie_title,
                    timestamp=timestamp,
                    variant=variant,
                )
                results[variant] = path
            except Exception as e:
                logger.warning(f"Thumbnail variant '{variant}' failed (skipped): {e}")

        if not results:
            raise RuntimeError(
                f"All thumbnail variants failed for {video_path.name}. "
                "Check FFmpeg and font availability."
            )

        logger.info(f"Generated {len(results)}/{len(variants)} thumbnail variants: {list(results)}")
        return results

    def _extract_frame(self, video_path: Path, timestamp: float) -> Path:
        """Extract high-quality frame using FFmpeg"""
        output_path = self.data_dir / "thumbnail_frame.jpg"
        cmd = [
            'ffmpeg', '-y', '-ss', str(timestamp), '-i', str(video_path),
            '-vframes', '1', '-q:v', str(settings.thumbnail_ffmpeg_quality_qv), str(output_path)
        ]
        result = subprocess.run(cmd, capture_output=True)
        if result.returncode != 0:
            raise RuntimeError(f"Frame extraction failed: {result.stderr.decode()}")
        return output_path

    # --- Styles ---
    
    def _style_dark_mood(self, img: Image.Image) -> Image.Image:
        """Dark overlay, desaturated, cinematic gold-text aesthetic."""
        img = ImageEnhance.Brightness(img).enhance(0.65)
        img = ImageEnhance.Color(img).enhance(0.7)
        img = ImageEnhance.Contrast(img).enhance(1.4)
        return self._add_vignette(img, intensity=0.8)

    def _style_dramatic(self, img: Image.Image) -> Image.Image:
        """High contrast, dark vignette, moody"""
        img = ImageEnhance.Contrast(img).enhance(float(settings.thumbnail_dramatic_contrast))
        img = ImageEnhance.Color(img).enhance(float(settings.thumbnail_dramatic_color))
        img = ImageEnhance.Brightness(img).enhance(float(settings.thumbnail_dramatic_brightness))
        return self._add_vignette(img, intensity=float(settings.thumbnail_vignette_intensity))

    def _style_clean(self, img: Image.Image) -> Image.Image:
        """Bright, sharp, minimal processing"""
        img = ImageEnhance.Brightness(img).enhance(float(settings.thumbnail_clean_brightness))
        img = ImageEnhance.Sharpness(img).enhance(float(settings.thumbnail_clean_sharpness))
        return img

    def _style_pop(self, img: Image.Image) -> Image.Image:
        """Oversaturated, blurred bg to make text pop"""
        img = ImageEnhance.Color(img).enhance(float(settings.thumbnail_pop_color_boost))
        return img.filter(ImageFilter.GaussianBlur(radius=float(settings.thumbnail_pop_blur_radius)))

    def _add_vignette(self, img: Image.Image, intensity: float = None) -> Image.Image:
        """Add radial vignette"""
        if intensity is None:
            intensity = float(settings.thumbnail_vignette_intensity)
        width, height = img.size
        # Create gradient mask
        # Simplified linear gradient for prototype speed, 
        # or use radial if numpy available but we want to stick to PIL
        overlay = Image.new('RGBA', img.size, (0,0,0,0))
        draw = ImageDraw.Draw(overlay)
        
        # Draw black rectangle with alpha
        # For true radial, we need numpy or complex pie slices.
        # Fallback to "edge darkening" via multiple rectangles
        steps = int(settings.thumbnail_vignette_steps)
        for i in range(steps):
            alpha = int(255 * intensity * (i/steps))
            margin = i * int(settings.thumbnail_vignette_step_margin_px)
            draw.rectangle(
                [margin, margin, width-margin, height-margin],
                outline=(0,0,0,alpha), width=int(settings.thumbnail_vignette_outline_width_px)
            )
            
        return Image.alpha_composite(img.convert('RGBA'), overlay).convert('RGB')

    def _draw_multiline_text(
        self, draw, text, position, size, fill, stroke, stroke_width
    ):
        """Draw centered multiline text with stroke"""
        try:
            font = ImageFont.truetype(self.font_path, size)
        except OSError:
            font = ImageFont.load_default()
        
        lines = self._wrap_text(text, font, int(settings.thumbnail_wrap_max_width))
        x, y = position
        
        # Calculate block height to center vertically if needed
        # But we pass explicit Y, so we just center X
        
        for line in lines:
            # Measure text
            bbox = draw.textbbox((0, 0), line, font=font)
            text_width = bbox[2] - bbox[0]
            text_height = bbox[3] - bbox[1]
            
            line_x = x - (text_width // 2)
            
            # Stroke
            for adj_x in range(-stroke_width, stroke_width + 1):
                for adj_y in range(-stroke_width, stroke_width + 1):
                     draw.text((line_x + adj_x, y + adj_y), line, font=font, fill=stroke)
            
            # Text
            draw.text((line_x, y), line, font=font, fill=fill)
            
            y += text_height + int(settings.subtitle_line_spacing_px)

    def _wrap_text(self, text, font, max_width):
        """Word wrap logic"""
        words = text.split()
        lines = []
        current_line = []
        
        # Simple estimation since ImageFont.getsize is deprecated/tricky in some versions
        # We rely on character count heuristic if bbox fails, but try bbox first
        dummy_draw = ImageDraw.Draw(Image.new('RGB', (1,1)))
        
        for word in words:
            test_line = ' '.join(current_line + [word])
            bbox = dummy_draw.textbbox((0, 0), test_line, font=font)
            width = bbox[2] - bbox[0]
            
            if width <= max_width:
                current_line.append(word)
            else:
                if current_line:
                    lines.append(' '.join(current_line))
                current_line = [word]
        
        if current_line:
            lines.append(' '.join(current_line))
            
        return lines
