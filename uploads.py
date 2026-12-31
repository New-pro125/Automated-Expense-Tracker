from typing import Any

from config import (
    MAX_IMAGE_BYTES,
    MAX_IMAGES_PER_MESSAGE,
    MAX_TOTAL_IMAGE_BYTES,
    SUPPORTED_IMAGE_TYPES,
)


def _has_expected_signature(data: bytes, media_type: str) -> bool:
    if media_type == "image/jpeg":
        return data.startswith(b"\xff\xd8\xff")
    if media_type == "image/png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if media_type == "image/webp":
        return len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP"
    return False


def prepare_uploads(
    uploaded_files: list[Any],
) -> tuple[list[dict], str | None]:
    if len(uploaded_files) > MAX_IMAGES_PER_MESSAGE:
        return [], f"Attach no more than {MAX_IMAGES_PER_MESSAGE} receipt images in one message."
    total_size = sum(getattr(item, "size", 0) for item in uploaded_files)
    if total_size > MAX_TOTAL_IMAGE_BYTES:
        return [], "The combined receipt image size is over 30 MB. Please attach fewer or smaller images."

    images: list[dict] = []
    for uploaded_file in uploaded_files:
        media_type = uploaded_file.type or ""
        if media_type not in SUPPORTED_IMAGE_TYPES:
            return [], f"{uploaded_file.name} is not a supported image. Use JPG, PNG, or WEBP."
        data = uploaded_file.getvalue()
        if len(data) > MAX_IMAGE_BYTES:
            return [], f"{uploaded_file.name} is larger than the 10 MB limit."
        if not data:
            return [], f"{uploaded_file.name} is empty. Please choose the image again."
        if not _has_expected_signature(data, media_type):
            return [], f"{uploaded_file.name} does not contain a valid {media_type} image."
        images.append({"data": data, "media_type": media_type, "name": uploaded_file.name})
    return images, None

