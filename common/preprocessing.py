# Image preprocessing for OCR (reused from MP1)
# 4-step pipeline: 1. Grayscale, 2. 3x3 Median Filter, 3. Contrast Boost, 4. Otsu Binarization
# Change from MP1: accepts raw image bytes received over the network instead of a file path

import io
import numpy as np
from PIL import Image, ImageEnhance, ImageFilter


# Finds the optimal threshold using Otsu's method
def otsu_threshold(gray_arr: np.ndarray) -> int:
    hist = np.bincount(gray_arr.ravel(), minlength=256)
    total = gray_arr.size
    sum_total = np.dot(np.arange(256), hist)

    weight_bg = np.cumsum(hist)
    weight_fg = total - weight_bg
    sum_bg = np.cumsum(np.arange(256) * hist)

    valid = (weight_bg > 0) & (weight_fg > 0)
    if not np.any(valid):
        return 128

    mean_bg = sum_bg[valid] / weight_bg[valid]
    mean_fg = (sum_total - sum_bg[valid]) / weight_fg[valid]

    # Maximize between-class variance between text ink and paper
    var_between = weight_bg[valid] * weight_fg[valid] * ((mean_bg - mean_fg) ** 2)
    return int(np.arange(256)[valid][np.argmax(var_between)])


# Runs the 4-step preprocessing entirely in memory
def preprocess_image(image_bytes: bytes) -> Image.Image:
    with Image.open(io.BytesIO(image_bytes)) as img:
        gray = img.convert("RGB").convert("L")

    denoised = gray.filter(ImageFilter.MedianFilter(size=3))
    enhanced = ImageEnhance.Contrast(denoised).enhance(1.5)

    arr = np.array(enhanced, dtype=np.uint8)
    bin_arr = np.where(arr > otsu_threshold(arr), 255, 0).astype(np.uint8)
    return Image.fromarray(bin_arr)
