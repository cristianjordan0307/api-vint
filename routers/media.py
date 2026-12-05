"""
routers/media.py — Subida de imágenes hacia el volumen local /media/ (reemplaza Supabase Storage).
"""

import os
import re
import time
import uuid
from pathlib import Path
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from config import get_settings
from dependencies import get_current_user

router = APIRouter(prefix="/api/media", tags=["Media"])

ALLOWED_BUCKETS = {"prendas", "avatars"}
ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".jfif"}
MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 MB


def _es_imagen_real(content: bytes) -> bool:
    """Valida la firma del archivo (no solo la extensión): JPEG, PNG o WEBP."""
    if content[:3] == bytes([0xFF, 0xD8, 0xFF]):
        return True  # JPEG / JFIF
    if content[:8] == bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]):
        return True  # PNG
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return True
    return False


@router.post("/upload")
async def upload_media(
    file: UploadFile = File(...),
    bucket: str = Form("prendas"),
    user_id: str = Form("anon"),
    user=Depends(get_current_user),
):
    """Guarda la imagen en MEDIA_DIR/{bucket}/ y devuelve la URL pública relativa /media/...

    Requiere sesión (Authorization: Bearer). El nombre del archivo usa el id del
    token, no el user_id que envía el cliente (se ignora, se mantiene por compatibilidad).
    """
    settings = get_settings()
    bucket_clean = bucket.strip().lower()
    if bucket_clean not in ALLOWED_BUCKETS:
        raise HTTPException(status_code=400, detail="Bucket inválido. Use 'prendas' o 'avatars'.")

    orig_name = file.filename or "imagen.jpg"
    ext = Path(orig_name).suffix.lower() or ".jpg"
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Formato de imagen no permitido.")

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="El archivo está vacío.")
    if len(content) > MAX_FILE_BYTES:
        raise HTTPException(status_code=413, detail="La imagen supera el límite de 10 MB.")
    if not _es_imagen_real(content):
        raise HTTPException(status_code=400, detail="El archivo no es una imagen JPG, PNG o WEBP válida.")

    safe_uid = re.sub(r"[^a-zA-Z0-9_-]", "", str(getattr(user, "id", "") or ""))[:48] or "anon"
    filename = f"{safe_uid}_{int(time.time())}_{uuid.uuid4().hex[:8]}{ext}"

    target_dir = Path(settings.MEDIA_DIR) / bucket_clean
    os.makedirs(target_dir, exist_ok=True)
    target_path = target_dir / filename
    target_path.write_bytes(content)

    base_url = settings.MEDIA_BASE_URL.rstrip("/")
    public_url = f"{base_url}/{bucket_clean}/{filename}"
    return {"success": True, "url": public_url, "bucket": bucket_clean, "filename": filename}
