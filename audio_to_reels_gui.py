#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
أداة تحويل ملفات الصوت إلى فيديوهات ريلز (9:16 - 1080x1920)
بواجهة رسومية بسيطة باستخدام Tkinter + Pillow + FFmpeg.

المتطلبات:
    pip install pillow arabic-reshaper python-bidi
    + تثبيت FFmpeg (مع ffprobe) وإضافته إلى PATH
"""

import os
import re
import shutil
import subprocess
import tempfile
import threading
import tkinter as tk
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, scrolledtext, ttk

from PIL import Image, ImageDraw, ImageFont, ImageOps

try:
    import arabic_reshaper
    from bidi.algorithm import get_display

    HAS_ARABIC_LIBS = True
except ImportError:
    HAS_ARABIC_LIBS = False


SUPPORTED_AUDIO_EXTS = (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".wma", ".opus")
REEL_WIDTH = 1080
REEL_HEIGHT = 1920

# أبعاد وموضع شريط التقدم (يشبه مشغلات الصوت على الهاتف، في مكان آمن فوق أزرار الريلز)
BAR_WIDTH = 820
BAR_HEIGHT = 12
BAR_X = (REEL_WIDTH - BAR_WIDTH) // 2
BAR_Y = 1480
THUMB_SIZE = 34


def contains_arabic(text: str) -> bool:
    """التحقق مما إذا كان النص يحتوي على حروف عربية."""
    return bool(re.search(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]", text))


def shape_text(text: str) -> str:
    """تشكيل وربط الحروف العربية وضبط اتجاه RTL إن كانت المكتبات متوفرة."""
    if not text:
        return ""
    if contains_arabic(text) and HAS_ARABIC_LIBS:
        reshaped = arabic_reshaper.reshape(text)
        return get_display(reshaped)
    return text


def format_duration(seconds: float) -> str:
    """تحويل المدة بالثواني إلى صيغة MM:SS أو HH:MM:SS."""
    total = max(0, int(round(seconds)))
    hrs, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hrs > 0:
        return f"{hrs}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def get_audio_duration(audio_path: Path) -> float:
    """الحصول على مدة ملف الصوت بالثواني باستخدام ffprobe."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(audio_path),
    ]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"تعذّر قراءة مدة ملف الصوت {audio_path.name}: {result.stderr.strip()}")
    val = result.stdout.strip()
    duration = float(val)
    if duration <= 0:
        raise RuntimeError(f"مدة ملف الصوت غير صالحة: {audio_path.name}")
    return duration


def hex_to_rgba(hex_color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    """تحويل لون بصيغة HEX إلى tuple من نوع RGBA."""
    c = hex_color.lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    if len(c) != 6:
        return (255, 255, 255, alpha)
    return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), alpha)


def find_default_font() -> str:
    """البحث عن خط عربي مناسب على أنظمة Windows / macOS / Linux."""
    candidates = [
        # Windows
        r"C:\Windows\Fonts\arialbd.ttf",
        r"C:\Windows\Fonts\arial.ttf",
        r"C:\Windows\Fonts\tahoma.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\trado.ttf",
        # macOS
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/GeezaPro.ttc",
        "/Library/Fonts/Arial.ttf",
        # Linux
        "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return ""


def wrap_text_by_pixels(text: str, font: ImageFont.FreeTypeFont, max_width: int, draw: ImageDraw.ImageDraw) -> list[str]:
    """تقسيم النص إلى أسطر مناسبة لعرض الفيديو مع الحفاظ على فواصل الأسطر اليدوية."""
    lines: list[str] = []
    for raw_para in text.splitlines():
        para = raw_para.strip()
        if not para:
            lines.append("")
            continue

        words = para.split()
        current_line = words[0]
        for word in words[1:]:
            candidate = f"{current_line} {word}"
            test_shaped = shape_text(candidate)
            bbox = draw.textbbox((0, 0), test_shaped, font=font)
            width = bbox[2] - bbox[0]
            if width <= max_width:
                current_line = candidate
            else:
                lines.append(current_line)
                current_line = word
        lines.append(current_line)
    return lines


def render_progress_assets(fill_path: str, thumb_path: str, bar_color: str = "#FFFFFF") -> None:
    """توليد صورتي الجزء الممتلئ والنقطة الدائرية المتحركة لشريط التقدم."""
    rgba_fill = hex_to_rgba(bar_color, 255)

    # الجزء الممتلئ من الشريط
    fill_img = Image.new("RGBA", (BAR_WIDTH, BAR_HEIGHT), (0, 0, 0, 0))
    fill_draw = ImageDraw.Draw(fill_img)
    fill_draw.rounded_rectangle(
        [0, 0, BAR_WIDTH - 1, BAR_HEIGHT - 1],
        radius=BAR_HEIGHT // 2,
        fill=rgba_fill,
    )
    fill_img.save(fill_path, format="PNG")

    # الدائرة المتحركة (Thumb) بدقة عالية مع تنعيم الحواف
    scale = 4
    hi_size = THUMB_SIZE * scale
    thumb_hi = Image.new("RGBA", (hi_size, hi_size), (0, 0, 0, 0))
    td = ImageDraw.Draw(thumb_hi)
    # ظل خفيف حول الدائرة
    td.ellipse([scale * 2, scale * 3, hi_size - scale * 2, hi_size - scale], fill=(0, 0, 0, 110))
    td.ellipse([scale * 2, scale * 2, hi_size - scale * 2, hi_size - scale * 2], fill=rgba_fill)
    thumb = thumb_hi.resize((THUMB_SIZE, THUMB_SIZE), Image.Resampling.LANCZOS)
    thumb.save(thumb_path, format="PNG")


def render_reel_frame(
    text: str,
    output_image_path: str,
    bg_mode: str = "black",
    bg_image_path: str = "",
    font_path: str = "",
    font_size: int = 72,
    text_color: str = "#FFFFFF",
    overlay_opacity: int = 110,
    show_progress_bar: bool = True,
    bar_color: str = "#FFFFFF",
    preview_progress: bool = False,
    total_duration_text: str = "",
) -> None:
    """توليد صورة الخلفية بدقة 1080×1920 مع النص في منتصف الشاشة ومسار شريط التقدم."""
    if bg_mode == "image" and bg_image_path and os.path.isfile(bg_image_path):
        bg = Image.open(bg_image_path).convert("RGB")
        # اقتصاص وتكبير متناسق لملء شاشة الريلز 9:16 بدون تشويه
        bg = ImageOps.fit(bg, (REEL_WIDTH, REEL_HEIGHT), method=Image.Resampling.LANCZOS)
        if overlay_opacity > 0:
            overlay = Image.new("RGBA", (REEL_WIDTH, REEL_HEIGHT), (0, 0, 0, int(overlay_opacity)))
            bg = Image.alpha_composite(bg.convert("RGBA"), overlay).convert("RGB")
    else:
        bg = Image.new("RGB", (REEL_WIDTH, REEL_HEIGHT), (0, 0, 0))

    bg_rgba = bg.convert("RGBA")
    draw = ImageDraw.Draw(bg_rgba)

    resolved_font_path = font_path if (font_path and os.path.isfile(font_path)) else find_default_font()
    if resolved_font_path:
        font = ImageFont.truetype(resolved_font_path, font_size)
        time_font = ImageFont.truetype(resolved_font_path, 30)
    else:
        font = ImageFont.load_default()
        time_font = ImageFont.load_default()

    clean_text = text.strip()
    if clean_text:
        max_text_width = int(REEL_WIDTH * 0.84)
        raw_lines = wrap_text_by_pixels(clean_text, font, max_text_width, draw)
        shaped_lines = [shape_text(line) for line in raw_lines]

        line_heights = []
        line_widths = []
        for s_line in shaped_lines:
            bbox = draw.textbbox((0, 0), s_line if s_line else "A", font=font)
            line_widths.append(bbox[2] - bbox[0])
            line_heights.append(bbox[3] - bbox[1])

        line_spacing = int(font_size * 0.35)
        total_height = sum(line_heights) + line_spacing * max(0, len(shaped_lines) - 1)
        # رفع النص قليلاً عند تفعيل شريط التقدم ليكون التوازن البصري مريحاً
        vertical_center = int(REEL_HEIGHT * 0.46) if show_progress_bar else (REEL_HEIGHT // 2)
        y = vertical_center - (total_height // 2)

        for idx, s_line in enumerate(shaped_lines):
            if s_line:
                x = (REEL_WIDTH - line_widths[idx]) // 2
                shadow_offset = max(2, font_size // 24)
                draw.text((x + shadow_offset, y + shadow_offset), s_line, font=font, fill=(0, 0, 0, 220))
                draw.text((x, y), s_line, font=font, fill=hex_to_rgba(text_color, 255))
            y += line_heights[idx] + line_spacing

    # رسم مسار شريط التقدم (خلفية الشريط شبه شفافة)
    if show_progress_bar:
        track_color = hex_to_rgba(bar_color, 78)
        draw.rounded_rectangle(
            [BAR_X, BAR_Y, BAR_X + BAR_WIDTH, BAR_Y + BAR_HEIGHT],
            radius=BAR_HEIGHT // 2,
            fill=track_color,
        )

        # عرض مدة الصوت أسفل طرف الشريط الأيمن إن توفرت
        if total_duration_text:
            t_bbox = draw.textbbox((0, 0), total_duration_text, font=time_font)
            t_w = t_bbox[2] - t_bbox[0]
            draw.text(
                (BAR_X + BAR_WIDTH - t_w, BAR_Y + BAR_HEIGHT + 22),
                total_duration_text,
                font=time_font,
                fill=hex_to_rgba(bar_color, 190),
            )

        # في وضع المعاينة نعرض مثالاً بنسبة 42% حتى يرى المستخدم شكل الشريط النهائي
        if preview_progress:
            ratio = 0.42
            fill_w = int(BAR_WIDTH * ratio)
            fill_rgba = hex_to_rgba(bar_color, 255)
            draw.rounded_rectangle(
                [BAR_X, BAR_Y, BAR_X + fill_w, BAR_Y + BAR_HEIGHT],
                radius=BAR_HEIGHT // 2,
                fill=fill_rgba,
            )
            cx = BAR_X + fill_w
            cy = BAR_Y + (BAR_HEIGHT // 2)
            r = THUMB_SIZE // 2
            draw.ellipse([cx - r, cy - r + 2, cx + r, cy + r + 2], fill=(0, 0, 0, 110))
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=fill_rgba)
            draw.text((BAR_X, BAR_Y + BAR_HEIGHT + 22), "00:25", font=time_font, fill=hex_to_rgba(bar_color, 190))

    bg_rgba.convert("RGB").save(output_image_path, format="PNG")


class AudioToReelsApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("تحويل الصوتيات إلى فيديوهات ريلز (9:16)")
        self.root.geometry("760x730")
        self.root.minsize(680, 650)

        self.stop_event = threading.Event()
        self.is_running = False

        # المتغيرات
        self.audio_dir_var = tk.StringVar()
        self.output_dir_var = tk.StringVar()
        self.bg_mode_var = tk.StringVar(value="black")
        self.bg_image_var = tk.StringVar()
        self.font_path_var = tk.StringVar(value=find_default_font())
        self.font_size_var = tk.IntVar(value=72)
        self.text_color_var = tk.StringVar(value="#FFFFFF")
        self.overlay_var = tk.IntVar(value=110)
        self.show_progress_var = tk.BooleanVar(value=True)
        self.bar_color_var = tk.StringVar(value="#FFFFFF")
        self.status_var = tk.StringVar(value="جاهز للتحويل")

        self._build_ui()
        self._check_environment()

    def _build_ui(self) -> None:
        container = ttk.Frame(self.root, padding=14)
        container.pack(fill=tk.BOTH, expand=True)

        title_lbl = ttk.Label(
            container,
            text="تحويل مجلد ملفات صوت إلى فيديوهات ريلز (1080×1920)",
            font=("Tahoma", 13, "bold"),
            anchor="e",
        )
        title_lbl.pack(fill=tk.X, pady=(0, 10))

        # 1) المجلدات
        folders_frame = ttk.LabelFrame(container, text="المجلدات", padding=10)
        folders_frame.pack(fill=tk.X, pady=(0, 8))

        self._add_path_row(
            folders_frame,
            row=0,
            label="مجلد ملفات الصوت:",
            var=self.audio_dir_var,
            command=self._choose_audio_dir,
        )
        self._add_path_row(
            folders_frame,
            row=1,
            label="مجلد حفظ الفيديوهات:",
            var=self.output_dir_var,
            command=self._choose_output_dir,
        )

        # 2) النص داخل الفيديو
        text_frame = ttk.LabelFrame(container, text="العبارة التي ستظهر في منتصف الفيديو", padding=10)
        text_frame.pack(fill=tk.X, pady=(0, 8))

        self.phrase_text = tk.Text(text_frame, height=4, wrap=tk.WORD, font=("Tahoma", 11))
        self.phrase_text.pack(fill=tk.X)
        self.phrase_text.insert("1.0", "اكتب هنا الجملة التي تريد إظهارها في الفيديو")

        # 3) الخلفية والتنسيق
        style_frame = ttk.LabelFrame(container, text="الخلفية وتنسيق النص وشريط التقدم", padding=10)
        style_frame.pack(fill=tk.X, pady=(0, 8))

        bg_row = ttk.Frame(style_frame)
        bg_row.pack(fill=tk.X, pady=(0, 6))
        ttk.Radiobutton(
            bg_row,
            text="خلفية سوداء",
            variable=self.bg_mode_var,
            value="black",
            command=self._toggle_bg_controls,
        ).pack(side=tk.RIGHT, padx=(10, 0))
        ttk.Radiobutton(
            bg_row,
            text="اختيار صورة خلفية",
            variable=self.bg_mode_var,
            value="image",
            command=self._toggle_bg_controls,
        ).pack(side=tk.RIGHT)

        bg_img_row = ttk.Frame(style_frame)
        bg_img_row.pack(fill=tk.X, pady=(0, 6))
        self.bg_btn = ttk.Button(bg_img_row, text="اختيار صورة...", command=self._choose_bg_image, state=tk.DISABLED)
        self.bg_btn.pack(side=tk.LEFT, padx=(0, 6))
        self.bg_entry = ttk.Entry(bg_img_row, textvariable=self.bg_image_var, state=tk.DISABLED)
        self.bg_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)

        font_row = ttk.Frame(style_frame)
        font_row.pack(fill=tk.X, pady=(0, 6))
        ttk.Button(font_row, text="تغيير الخط (.ttf)", command=self._choose_font).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Entry(font_row, textvariable=self.font_path_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))
        ttk.Label(font_row, text="ملف الخط:").pack(side=tk.LEFT)

        opts_row = ttk.Frame(style_frame)
        opts_row.pack(fill=tk.X, pady=(0, 8))

        self.color_btn = tk.Button(
            opts_row,
            text="لون النص",
            bg=self.text_color_var.get(),
            fg="#000000",
            width=10,
            command=self._choose_text_color,
        )
        self.color_btn.pack(side=tk.LEFT, padx=(0, 12))

        ttk.Spinbox(opts_row, from_=24, to=180, width=6, textvariable=self.font_size_var).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Label(opts_row, text="حجم الخط:").pack(side=tk.LEFT, padx=(0, 16))

        ttk.Scale(opts_row, from_=0, to=200, orient=tk.HORIZONTAL, variable=self.overlay_var, length=120).pack(
            side=tk.LEFT, padx=(0, 4)
        )
        ttk.Label(opts_row, text="تعتيم الخلفية:").pack(side=tk.LEFT)

        # خيار شريط التقدم المتحرك
        bar_row = ttk.Frame(style_frame)
        bar_row.pack(fill=tk.X)

        self.bar_color_btn = tk.Button(
            bar_row,
            text="لون الشريط",
            bg=self.bar_color_var.get(),
            fg="#000000",
            width=10,
            command=self._choose_bar_color,
        )
        self.bar_color_btn.pack(side=tk.LEFT)

        ttk.Checkbutton(
            bar_row,
            text="إضافة شريط تقدم متحرك داخل الفيديو (مثل مشغلات الصوت على الهاتف)",
            variable=self.show_progress_var,
            command=self._toggle_bar_controls,
        ).pack(side=tk.RIGHT)

        # 4) أزرار التحكم وشريط التقدم
        ctrl_frame = ttk.Frame(container)
        ctrl_frame.pack(fill=tk.X, pady=(4, 8))

        self.start_btn = ttk.Button(ctrl_frame, text="بدء التحويل", command=self._start_conversion)
        self.start_btn.pack(side=tk.RIGHT, padx=(6, 0))
        self.stop_btn = ttk.Button(ctrl_frame, text="إيقاف", command=self._stop_conversion, state=tk.DISABLED)
        self.stop_btn.pack(side=tk.RIGHT, padx=(6, 0))
        ttk.Button(ctrl_frame, text="معاينة الصورة", command=self._preview_frame).pack(side=tk.RIGHT)

        self.progress = ttk.Progressbar(container, mode="determinate")
        self.progress.pack(fill=tk.X, pady=(0, 4))

        ttk.Label(container, textvariable=self.status_var, anchor="e").pack(fill=tk.X, pady=(0, 6))

        # 5) سجل العمليات
        log_frame = ttk.LabelFrame(container, text="سجل العمليات", padding=6)
        log_frame.pack(fill=tk.BOTH, expand=True)

        self.log_box = scrolledtext.ScrolledText(log_frame, height=8, state=tk.DISABLED, font=("Consolas", 9))
        self.log_box.pack(fill=tk.BOTH, expand=True)

    def _add_path_row(self, parent: ttk.Frame, row: int, label: str, var: tk.StringVar, command) -> None:
        parent.columnconfigure(1, weight=1)
        ttk.Button(parent, text="استعراض...", command=command).grid(row=row, column=0, padx=(0, 6), pady=3)
        ttk.Entry(parent, textvariable=var).grid(row=row, column=1, sticky="ew", padx=(0, 8), pady=3)
        ttk.Label(parent, text=label).grid(row=row, column=2, sticky="e", pady=3)

    def _check_environment(self) -> None:
        if not shutil.which("ffmpeg"):
            self._log("تحذير: برنامج FFmpeg غير موجود في PATH. يرجى تثبيته لتعمل عملية التحويل.")
        if not shutil.which("ffprobe"):
            self._log("تحذير: برنامج ffprobe غير موجود في PATH (مطلوب لحساب مدة الصوت لشريط التقدم).")
        if not HAS_ARABIC_LIBS:
            self._log(
                "تنبيه: مكتبتا arabic-reshaper و python-bidi غير مثبتتين. "
                "لظهور النص العربي بشكل صحيح نفّذ: pip install arabic-reshaper python-bidi"
            )

    def _log(self, message: str) -> None:
        self.root.after(0, self._append_log, message)

    def _append_log(self, message: str) -> None:
        self.log_box.configure(state=tk.NORMAL)
        self.log_box.insert(tk.END, message + "\n")
        self.log_box.see(tk.END)
        self.log_box.configure(state=tk.DISABLED)

    def _toggle_bg_controls(self) -> None:
        state = tk.NORMAL if self.bg_mode_var.get() == "image" else tk.DISABLED
        self.bg_btn.configure(state=state)
        self.bg_entry.configure(state=state)

    def _toggle_bar_controls(self) -> None:
        state = tk.NORMAL if self.show_progress_var.get() else tk.DISABLED
        self.bar_color_btn.configure(state=state)

    def _choose_audio_dir(self) -> None:
        folder = filedialog.askdirectory(title="اختر مجلد ملفات الصوت")
        if folder:
            self.audio_dir_var.set(folder)
            if not self.output_dir_var.get():
                self.output_dir_var.set(os.path.join(folder, "reels_output"))

    def _choose_output_dir(self) -> None:
        folder = filedialog.askdirectory(title="اختر مجلد حفظ الفيديوهات")
        if folder:
            self.output_dir_var.set(folder)

    def _choose_bg_image(self) -> None:
        path = filedialog.askopenfilename(
            title="اختر صورة الخلفية",
            filetypes=[("صور", "*.png *.jpg *.jpeg *.webp *.bmp"), ("جميع الملفات", "*.*")],
        )
        if path:
            self.bg_image_var.set(path)

    def _choose_font(self) -> None:
        path = filedialog.askopenfilename(
            title="اختر ملف الخط",
            filetypes=[("خطوط", "*.ttf *.otf *.ttc"), ("جميع الملفات", "*.*")],
        )
        if path:
            self.font_path_var.set(path)

    def _choose_text_color(self) -> None:
        chosen = colorchooser.askcolor(color=self.text_color_var.get(), title="اختر لون النص")
        if chosen and chosen[1]:
            hex_color = chosen[1]
            self.text_color_var.set(hex_color)
            self.color_btn.configure(bg=hex_color)

    def _choose_bar_color(self) -> None:
        chosen = colorchooser.askcolor(color=self.bar_color_var.get(), title="اختر لون شريط التقدم")
        if chosen and chosen[1]:
            hex_color = chosen[1]
            self.bar_color_var.set(hex_color)
            self.bar_color_btn.configure(bg=hex_color)

    def _preview_frame(self) -> None:
        phrase = self.phrase_text.get("1.0", tk.END).strip()
        try:
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
                tmp_path = tmp.name
            render_reel_frame(
                text=phrase,
                output_image_path=tmp_path,
                bg_mode=self.bg_mode_var.get(),
                bg_image_path=self.bg_image_var.get().strip(),
                font_path=self.font_path_var.get().strip(),
                font_size=self.font_size_var.get(),
                text_color=self.text_color_var.get(),
                overlay_opacity=self.overlay_var.get(),
                show_progress_bar=self.show_progress_var.get(),
                bar_color=self.bar_color_var.get(),
                preview_progress=self.show_progress_var.get(),
                total_duration_text="01:00" if self.show_progress_var.get() else "",
            )
            img = Image.open(tmp_path)
            img.thumbnail((360, 640))
            img.show(title="معاينة فيديو الريلز")
            self._log("تم فتح معاينة الإطار بنجاح.")
        except Exception as exc:
            messagebox.showerror("خطأ في المعاينة", str(exc))

    def _validate_inputs(self) -> tuple[bool, list[Path]]:
        if not shutil.which("ffmpeg"):
            messagebox.showerror("FFmpeg مفقود", "لم يتم العثور على FFmpeg.\nيرجى تثبيته وإضافته إلى PATH.")
            return False, []

        if self.show_progress_var.get() and not shutil.which("ffprobe"):
            messagebox.showerror(
                "ffprobe مفقود",
                "لم يتم العثور على ffprobe المطلوب لحساب مدة الصوت لشريط التقدم.\nيرجى تثبيته مع FFmpeg وإضافته إلى PATH.",
            )
            return False, []

        audio_dir = self.audio_dir_var.get().strip()
        if not audio_dir or not os.path.isdir(audio_dir):
            messagebox.showwarning("تنبيه", "يرجى اختيار مجلد ملفات صوت صحيح.")
            return False, []

        audio_files = sorted(
            p for p in Path(audio_dir).iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_AUDIO_EXTS
        )
        if not audio_files:
            messagebox.showwarning("تنبيه", "لا توجد ملفات صوت مدعومة داخل المجلد المحدد.")
            return False, []

        if self.bg_mode_var.get() == "image":
            bg_path = self.bg_image_var.get().strip()
            if not bg_path or not os.path.isfile(bg_path):
                messagebox.showwarning("تنبيه", "يرجى اختيار صورة خلفية صحيحة أو التبديل إلى الخلفية السوداء.")
                return False, []

        output_dir = self.output_dir_var.get().strip()
        if not output_dir:
            output_dir = os.path.join(audio_dir, "reels_output")
            self.output_dir_var.set(output_dir)

        return True, audio_files

    def _start_conversion(self) -> None:
        if self.is_running:
            return
        ok, audio_files = self._validate_inputs()
        if not ok:
            return

        phrase = self.phrase_text.get("1.0", tk.END).strip()
        params = {
            "audio_files": audio_files,
            "output_dir": self.output_dir_var.get().strip(),
            "phrase": phrase,
            "bg_mode": self.bg_mode_var.get(),
            "bg_image_path": self.bg_image_var.get().strip(),
            "font_path": self.font_path_var.get().strip(),
            "font_size": self.font_size_var.get(),
            "text_color": self.text_color_var.get(),
            "overlay_opacity": self.overlay_var.get(),
            "show_progress_bar": self.show_progress_var.get(),
            "bar_color": self.bar_color_var.get(),
        }

        self.is_running = True
        self.stop_event.clear()
        self.start_btn.configure(state=tk.DISABLED)
        self.stop_btn.configure(state=tk.NORMAL)
        self.progress.configure(maximum=len(audio_files), value=0)

        thread = threading.Thread(target=self._run_worker, args=(params,), daemon=True)
        thread.start()

    def _stop_conversion(self) -> None:
        if self.is_running:
            self.stop_event.set()
            self._log("جاري إيقاف العملية بعد الملف الحالي...")

    def _run_worker(self, params: dict) -> None:
        audio_files: list[Path] = params["audio_files"]
        output_dir = Path(params["output_dir"])
        output_dir.mkdir(parents=True, exist_ok=True)

        tmp_frame = None
        tmp_fill = None
        tmp_thumb = None
        success_count = 0
        fail_count = 0

        try:
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
                tmp_frame = f.name

            if params["show_progress_bar"]:
                with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
                    tmp_fill = f.name
                with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
                    tmp_thumb = f.name
                render_progress_assets(tmp_fill, tmp_thumb, bar_color=params["bar_color"])
            else:
                self._log("جاري تصميم إطار الفيديو (1080×1920)...")
                render_reel_frame(
                    text=params["phrase"],
                    output_image_path=tmp_frame,
                    bg_mode=params["bg_mode"],
                    bg_image_path=params["bg_image_path"],
                    font_path=params["font_path"],
                    font_size=params["font_size"],
                    text_color=params["text_color"],
                    overlay_opacity=params["overlay_opacity"],
                    show_progress_bar=False,
                )

            total = len(audio_files)
            for idx, audio_path in enumerate(audio_files, start=1):
                if self.stop_event.is_set():
                    break

                # حفظ الفيديو بنفس اسم ملف الصوت بالضبط (مع امتداد mp4)
                out_file = output_dir / f"{audio_path.stem}.mp4"
                self.root.after(0, self.status_var.set, f"جاري تحويل ({idx}/{total}): {audio_path.name}")
                self._log(f"[{idx}/{total}] تحويل: {audio_path.name} -> {out_file.name}")

                if params["show_progress_bar"]:
                    duration = get_audio_duration(audio_path)
                    render_reel_frame(
                        text=params["phrase"],
                        output_image_path=tmp_frame,
                        bg_mode=params["bg_mode"],
                        bg_image_path=params["bg_image_path"],
                        font_path=params["font_path"],
                        font_size=params["font_size"],
                        text_color=params["text_color"],
                        overlay_opacity=params["overlay_opacity"],
                        show_progress_bar=True,
                        bar_color=params["bar_color"],
                        preview_progress=False,
                        total_duration_text=format_duration(duration),
                    )

                    half_thumb = THUMB_SIZE // 2
                    thumb_y = BAR_Y + (BAR_HEIGHT // 2) - half_thumb
                    filter_complex = (
                        f"[0:v]format=rgba[base];"
                        f"color=c=black@0.0:s={BAR_WIDTH}x{BAR_HEIGHT}:r=30:d={duration:.3f},format=rgba[track_bg];"
                        f"[1:v]format=rgba[fill_src];"
                        f"[track_bg][fill_src]overlay=x='-w+w*min(1\\,t/{duration:.3f})':y=0:eval=frame[fill_masked];"
                        f"[base][fill_masked]overlay=x={BAR_X}:y={BAR_Y}[with_bar];"
                        f"[with_bar][2:v]overlay=x='{BAR_X}-{half_thumb}+{BAR_WIDTH}*min(1\\,t/{duration:.3f})':y={thumb_y}:eval=frame,format=yuv420p[vout]"
                    )

                    cmd = [
                        "ffmpeg",
                        "-y",
                        "-loop",
                        "1",
                        "-r",
                        "30",
                        "-i",
                        tmp_frame,
                        "-loop",
                        "1",
                        "-r",
                        "30",
                        "-i",
                        tmp_fill,
                        "-loop",
                        "1",
                        "-r",
                        "30",
                        "-i",
                        tmp_thumb,
                        "-i",
                        str(audio_path),
                        "-filter_complex",
                        filter_complex,
                        "-map",
                        "[vout]",
                        "-map",
                        "3:a:0",
                        "-c:v",
                        "libx264",
                        "-preset",
                        "veryfast",
                        "-tune",
                        "stillimage",
                        "-r",
                        "30",
                        "-c:a",
                        "aac",
                        "-b:a",
                        "192k",
                        "-t",
                        f"{duration:.3f}",
                        "-movflags",
                        "+faststart",
                        str(out_file),
                    ]
                else:
                    cmd = [
                        "ffmpeg",
                        "-y",
                        "-loop",
                        "1",
                        "-i",
                        tmp_frame,
                        "-i",
                        str(audio_path),
                        "-c:v",
                        "libx264",
                        "-tune",
                        "stillimage",
                        "-r",
                        "30",
                        "-c:a",
                        "aac",
                        "-b:a",
                        "192k",
                        "-pix_fmt",
                        "yuv420p",
                        "-shortest",
                        "-movflags",
                        "+faststart",
                        str(out_file),
                    ]

                result = subprocess.run(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    text=True,
                )

                if result.returncode == 0:
                    success_count += 1
                    self._log(f"   تم الحفظ: {out_file.name}")
                else:
                    fail_count += 1
                    err_tail = (result.stderr or "").strip().splitlines()[-1:] or ["خطأ غير معروف"]
                    self._log(f"   فشل تحويل {audio_path.name}: {err_tail[0]}")

                self.root.after(0, self.progress.configure, {"value": idx})

            if self.stop_event.is_set():
                summary = f"تم الإيقاف. نجح: {success_count} | فشل: {fail_count}"
            else:
                summary = f"اكتمل التحويل! نجح: {success_count} | فشل: {fail_count}"
            self.root.after(0, self.status_var.set, summary)
            self._log(summary)
            self.root.after(0, lambda: messagebox.showinfo("النتيجة", f"{summary}\nمجلد الحفظ:\n{output_dir}"))

        except Exception as exc:
            self._log(f"حدث خطأ: {exc}")
            self.root.after(0, lambda: messagebox.showerror("خطأ", str(exc)))
        finally:
            for tmp_path in (tmp_frame, tmp_fill, tmp_thumb):
                if tmp_path and os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass
            self.is_running = False
            self.root.after(0, lambda: self.start_btn.configure(state=tk.NORMAL))
            self.root.after(0, lambda: self.stop_btn.configure(state=tk.DISABLED))


def main() -> None:
    root = tk.Tk()
    AudioToReelsApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()