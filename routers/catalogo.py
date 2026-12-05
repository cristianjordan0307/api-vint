"""
routers/catalogo.py — Catálogo público y detalle de prendas sin dependencias directas del frontend.
"""

from fastapi import APIRouter, HTTPException, Query
from supabase_client import get_admin_client, get_admin_client_for_schema

router = APIRouter(prefix="/api/catalogo", tags=["Catálogo Público"])


@router.get("")
def list_catalogo_publico(
    search: str = "",
    categoria: str = "",
    talla: str = "",
    condicion: str = "",
    genero: str = "",
    price_min: float | None = None,
    price_max: float | None = None,
    vendedor_correo: str = "",
    vendedor_username: str = "",
    sort: str = "reciente",
    limit: int = Query(default=48, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    """Lista prendas DISPONIBLES desde catalogo.v_catalogo_publico con filtros."""
    client = get_admin_client_for_schema("catalogo")
    resp = client.from_("v_catalogo_publico").select("*").limit(500).execute()
    rows = resp.data or []

    if search:
        q = search.strip().lower()
        rows = [
            r for r in rows
            if q in (r.get("titulo") or "").lower()
            or q in (r.get("marca") or "").lower()
            or q in (r.get("categoria") or "").lower()
            or q in (r.get("descripcion") or "").lower()
        ]
    if categoria:
        cats = {c.strip().lower() for c in categoria.split(",") if c.strip()}
        rows = [r for r in rows if (r.get("categoria") or "").lower() in cats]
    if talla:
        tallas = {t.strip().upper() for t in talla.split(",") if t.strip()}
        rows = [r for r in rows if (r.get("talla") or "").upper() in tallas]
    if condicion:
        conds = {c.strip().lower() for c in condicion.split(",") if c.strip()}
        rows = [r for r in rows if (r.get("condicion") or "").lower() in conds]
    if genero and genero.lower() != "todos":
        g_low = genero.strip().lower()
        if "niñ" in g_low or "nin" in g_low:
            rows = [r for r in rows if "niñ" in (r.get("genero") or "").lower() or "nin" in (r.get("genero") or "").lower()]
        else:
            rows = [r for r in rows if (r.get("genero") or "").lower() == g_low]
    if price_min is not None:
        rows = [r for r in rows if float(r.get("precio") or 0) >= price_min]
    if price_max is not None:
        rows = [r for r in rows if float(r.get("precio") or 0) <= price_max]
    if vendedor_correo:
        vc = vendedor_correo.strip().lower()
        rows = [r for r in rows if (r.get("correo_vendedor") or "").lower() == vc]
    if vendedor_username:
        vu = vendedor_username.lstrip("@").strip().lower()
        rows = [r for r in rows if (r.get("username_vendedor") or "").lower() == vu]

    if sort == "precio_asc":
        rows.sort(key=lambda r: float(r.get("precio") or 0))
    elif sort == "precio_desc":
        rows.sort(key=lambda r: float(r.get("precio") or 0), reverse=True)
    else:
        rows.sort(key=lambda r: str(r.get("fecha_publicacion") or ""), reverse=True)

    total = len(rows)
    sliced = rows[offset : offset + limit]
    return {"success": True, "data": sliced, "count": total}


@router.get("/{id_prenda}")
def get_catalogo_item(id_prenda: int):
    """Detalle público de una prenda disponible con sus imágenes."""
    client = get_admin_client_for_schema("catalogo")
    resp = client.from_("v_catalogo_publico").select("*").eq("id_prenda", id_prenda).limit(1).execute()
    if not resp.data:
        raise HTTPException(status_code=404, detail="Prenda no encontrada.")

    item = resp.data[0]
    admin = get_admin_client()
    imgs_resp = (
        admin.schema("catalogo")
        .from_("imagenes_prendas")
        .select("id_imagen, url_imagen, es_principal, orden")
        .eq("id_prenda", id_prenda)
        .order("orden")
        .execute()
    )
    item["imagenes"] = imgs_resp.data or []
    return {"success": True, "data": item}
