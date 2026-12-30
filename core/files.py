"""Upload handling: random file names, size limits, and real content checks."""
import io
import uuid
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from django.utils import timezone
from django.utils.deconstruct import deconstructible
from PIL import Image, ImageOps

IMAGE_FORMATS = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}
Image.MAX_IMAGE_PIXELS = 40_000_000


def public_image_path(instance, filename):
    return f"images/{timezone.now():%Y/%m}/{uuid.uuid4().hex}{Path(filename).suffix.lower()}"


def evidence_path(instance, filename):
    return f"payment_evidence/{timezone.now():%Y/%m}/{uuid.uuid4().hex}{Path(filename).suffix.lower()}"


@deconstructible
class PrivateStorage(FileSystemStorage):
    """Files with no public URL. They are only served through a permission-checked view."""

    @property
    def base_location(self):
        return settings.PRIVATE_MEDIA_ROOT

    @property
    def location(self):
        return str(Path(settings.PRIVATE_MEDIA_ROOT).resolve())

    def url(self, name):
        raise ValueError("Payment receipts have no public address. Use the payments:evidence page.")

    def __eq__(self, other):
        return isinstance(other, PrivateStorage)


def _is_new_upload(file):
    return not getattr(file, "_committed", False)


def _open_image(file):
    try:
        file.seek(0)
        image = Image.open(file)
        image.verify()
        file.seek(0)
        image = Image.open(file)
    except Exception as exc:
        raise ValidationError("This file is not a readable image.") from exc
    if image.format not in IMAGE_FORMATS:
        raise ValidationError("Use a JPG, PNG or WEBP image.")
    return image


def validate_image(file):
    if not _is_new_upload(file):
        return
    if file.size > settings.MAX_IMAGE_UPLOAD_MB * 1024 * 1024:
        raise ValidationError(f"The image must be smaller than {settings.MAX_IMAGE_UPLOAD_MB} MB.")
    _open_image(file)
    file.seek(0)


def validate_evidence(file):
    if not _is_new_upload(file):
        return
    if file.size > settings.MAX_EVIDENCE_UPLOAD_MB * 1024 * 1024:
        raise ValidationError(f"The file must be smaller than {settings.MAX_EVIDENCE_UPLOAD_MB} MB.")
    file.seek(0)
    if file.read(5) == b"%PDF-":
        file.seek(0)
        if Path(file.name).suffix.lower() != ".pdf":
            raise ValidationError("The file name must end in .pdf.")
        return
    if Path(file.name).suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp"}:
        raise ValidationError("Send a JPG, PNG, WEBP or PDF file.")
    _open_image(file)
    file.seek(0)


def clean_image(file, max_side=1400):
    """Re-save an uploaded image: removes hidden data and shrinks very large photos."""
    image = _open_image(file)
    fmt = image.format
    image = ImageOps.exif_transpose(image)
    image.thumbnail((max_side, max_side))
    if fmt == "JPEG" and image.mode != "RGB":
        image = image.convert("RGB")
    out = io.BytesIO()
    image.save(out, format=fmt, quality=86, optimize=True)
    return ContentFile(out.getvalue(), name=f"upload{IMAGE_FORMATS[fmt]}")
