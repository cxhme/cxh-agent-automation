"""
图片工具函数 + 图像增强处理
"""

import logging
from pathlib import Path
from typing import Set, Optional

from PIL import Image, ImageEnhance, ImageFilter, ImageOps

logger = logging.getLogger(__name__)

SUPPORTED_FORMATS: Set[str] = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff"}


def is_supported_image(filepath: str) -> bool:
    return Path(filepath).suffix.lower() in SUPPORTED_FORMATS


def get_image_format(filepath: str) -> str:
    ext = Path(filepath).suffix.lower().lstrip(".")
    return "jpeg" if ext == "jpg" else ext


def get_all_images(folder_path: str) -> list[str]:
    folder = Path(folder_path)
    if not folder.exists() or not folder.is_dir():
        return []
    return sorted(
        str(f) for f in folder.iterdir()
        if f.is_file() and is_supported_image(str(f))
    )


# ------------------------------------------------------------------ #
#  图像增强（适用于流程图/表格/文档截图 — 保留原始内容）
# ------------------------------------------------------------------ #

def _parse_keywords(keywords: str) -> dict:
    """
    从关键词中解析出增强参数。
    支持中文/英文关键词，不区分大小写。
    """
    params = {
        "sharpness": 150,     # UnsharpMask percent 默认
        "contrast": 1.25,
        "brightness": 1.0,
        "color": 1.0,
        "denoise": False,
        "auto_levels": True,
    }

    if not keywords:
        return params

    kw = keywords.lower()

    # 锐度相关
    if any(w in kw for w in ["清晰", "锐利", "sharp", "细节", "细节丰富"]):
        params["sharpness"] = 200
    if any(w in kw for w in ["柔和", "soft", "模糊", "blur"]):
        params["sharpness"] = 80

    # 对比度相关
    if any(w in kw for w in ["对比", "contrast", "鲜明", "层次"]):
        params["contrast"] = 1.4
    if any(w in kw for w in ["柔和", "soft", "平"]):
        params["contrast"] = 1.1

    # 亮度相关
    if any(w in kw for w in ["亮", "bright", "明亮", "曝光"]):
        params["brightness"] = 1.15
    if any(w in kw for w in ["暗", "dark", "暗部"]):
        params["brightness"] = 0.85

    # 色彩相关
    if any(w in kw for w in ["鲜艳", "色彩", "color", "饱和", "vivid"]):
        params["color"] = 1.3
    if any(w in kw for w in ["黑白", "灰度", "mono"]):
        params["color"] = 0.0

    # 降噪
    if any(w in kw for w in ["降噪", "denoise", "去噪", "降噪", "平滑"]):
        params["denoise"] = True

    # 自动色阶
    if any(w in kw for w in ["色阶", "灰蒙蒙", "level", "通透"]):
        params["auto_levels"] = True

    return params


def enhance_image(
    input_path: str,
    output_path: str,
    keywords: str = "",
    quality: int = 95,
) -> dict:
    """
    对图片做增强处理，保留原始内容和尺寸。
    适用场景：流程图、表格、文档截图等需要保留精确信息的图片。

    Args:
        input_path: 原图路径
        output_path: 输出路径
        keywords: 用户关键词，影响增强参数
        quality: 保存质量 (1-100)

    Returns:
        {"success": bool, "input_size": int, "output_size": int, "error": str}
    """
    try:
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)

        with open(input_path, "rb") as f:
            raw_in = f.read()
        input_size = len(raw_in)

        # 解析关键词 → 参数
        p = _parse_keywords(keywords)

        img = Image.open(input_path)
        if img.mode != "RGB":
            img = img.convert("RGB")

        # 1. 降噪（仅关键词包含降噪时）
        if p["denoise"]:
            img = img.filter(ImageFilter.MedianFilter(size=3))

        # 2. Unsharp Mask 锐化
        img = img.filter(ImageFilter.UnsharpMask(
            radius=1,
            percent=p["sharpness"],
            threshold=0
        ))

        # 3. 亮度
        if p["brightness"] != 1.0:
            img = ImageEnhance.Brightness(img).enhance(p["brightness"])

        # 4. 对比度
        if p["contrast"] != 1.0:
            img = ImageEnhance.Contrast(img).enhance(p["contrast"])

        # 5. 色彩饱和度
        if p["color"] != 1.0:
            img = ImageEnhance.Color(img).enhance(p["color"])

        # 6. 自动色阶
        if p["auto_levels"]:
            img = ImageOps.autocontrast(img, cutoff=1)

        # 保存（保留原始格式）
        ext = Path(output_path).suffix.lower()
        if ext == ".png":
            img.save(output_path, optimize=True, compress_level=1)
        elif ext in (".jpg", ".jpeg"):
            img.save(output_path, quality=quality, optimize=True, subsampling=0)
        elif ext == ".webp":
            img.save(output_path, quality=quality, lossless=True)
        else:
            img.save(output_path, optimize=True)

        output_size = Path(output_path).stat().st_size
        return {"success": True, "input_size": input_size, "output_size": output_size}

    except Exception as e:
        logger.error(f"增强失败 {input_path}: {e}")
        return {"success": False, "input_size": 0, "output_size": 0, "error": str(e)}
