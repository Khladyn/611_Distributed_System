# OCR engine interface (reused from MP1)
# Uses Tesseract via pytesseract, preferring the bundled eng.traineddata in the project root

import os
import re
from PIL import Image
import pytesseract

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
_HAS_LOCAL_MODEL = os.path.exists(os.path.join(PROJECT_ROOT, "eng.traineddata"))
_CONFIG = f'--tessdata-dir "{PROJECT_ROOT}" -l eng' if _HAS_LOCAL_MODEL else "-l eng"

# Scanner borders/specks at the image edges are often read as stray symbols (| ‘ “ - _ ~ . :)
_EDGE_NOISE = re.compile(r"^[^A-Za-z0-9]+|[^A-Za-z0-9]+$")


# Extracts a whitespace-normalised text string from a preprocessed image
def extract_text(image: Image.Image) -> str:
    text = " ".join(pytesseract.image_to_string(image, config=_CONFIG).split())
    return _EDGE_NOISE.sub("", text)
