"""Receipt OCR — extract amount and date from receipt images."""

import re
from io import BytesIO

try:
    import pytesseract
    from PIL import Image
except ImportError:
    pytesseract = None
    Image = None


def extract_amount(text: str) -> float | None:
    """Extract amount from receipt text using regex."""
    # Prefer an explicit final total. Never infer a total from an arbitrary phone/date/ID.
    totals = re.findall(r"(?im)^\s*(?:grand\s+total|amount\s+(?:paid|due)|total(?:\s+amount)?|net payable)\s*[:=\-]?\s*(?:₹|rs\.?|inr|\$)?\s*([\d,]+(?:\.\d{1,2})?)\s*(?:inr|₹)?\s*$", text)
    values = totals or re.findall(r"(?i)(?:₹|rs\.?|inr|\$)\s*([\d,]+(?:\.\d{1,2})?)", text)
    unique = {v.replace(",", "") for v in values}
    if len(unique) == 1:
        try:
            value = float(unique.pop())
            return value if 0 < value <= 1e12 else None
        except ValueError:
            pass
    return None


def extract_date(text: str) -> str | None:
    """Extract date from receipt text."""
    date_patterns = [
        r'\b(\d{1,2}[-/]\d{1,2}[-/]\d{2,4})\b',  # 12/31/2024 or 31-12-2024
        r'(\d{4}[-/]\d{1,2}[-/]\d{1,2})',  # 2024-12-31
    ]

    for pattern in date_patterns:
        match = re.search(pattern, text)
        if match:
            return match.group(1)

    return None


def process_receipt(image_bytes: bytes) -> dict:
    """Process receipt image and extract details."""
    if not Image or not pytesseract:
        return {
            "error": "OCR not available (pytesseract/Tesseract not installed)",
            "amount": None,
            "date": None,
            "text": None,
        }

    try:
        # Open image
        image = Image.open(BytesIO(image_bytes))

        # Convert to RGB if needed
        if image.mode != "RGB":
            image = image.convert("RGB")

        # Extract text using OCR
        text = pytesseract.image_to_string(image, timeout=12)

        # Parse text
        amount = extract_amount(text)
        date = extract_date(text)

        return {
            "success": True,
            "amount": amount,
            "date": date,
            "text": text[:500],  # First 500 chars
            "review_required": True,
        }
    except Exception as e:
        return {
            "error": str(e),
            "amount": None,
            "date": None,
            "text": None,
        }
