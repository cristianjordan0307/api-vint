"""
routers/social.py — Endpoints para reemplazar llamadas directas del frontend a Supabase:
favoritos, notificaciones, mensajes de chat, seguidores, comentarios y usuarios públicos.
"""

from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from dependencies import get_current_user
from supabase_client import get_admin_client

router = APIRouter(prefix="/api", tags=["Social & Interacciones"])


class MensajeCreate(BaseModel):
    destinatario_id: str
    contenido: str = Field(min_length=1, max_length=2000)


class ComentarioCreate(BaseModel):
    vendedor_id: str
    calificacion: int = Field(ge=1, le=5)
    contenido: str = Field(min_length=1, max_length=1000)


# ── FAVORITOS ─────────────────────────────────────────────────────────────────

@router.get("/favoritos")
async def list_favoritos(user=Depends(get_current_user)):
    client = get_admin_client()
    resp = client.from_("favoritos").select("id_prenda").eq("id_usuario", str(user.id)).execute()
    ids = [str(r["id_prenda"]) for r in (resp.data or [])]
    return {"success": True, "data": ids}


@router.post("/favoritos/{id_prenda}", status_code=201)
async def add_favorito(id_prenda: int, user=Depends(get_current_user)):
    client = get_admin_client()
    existing = (
        client.from_("favoritos")
        .select("id")
        .eq("id_usuario", str(user.id))
        .eq("id_prenda", id_prenda)
        .execute()
    )
    if not existing.data:
        client.from_("favoritos").insert({
            "id_usuario": str(user.id),
            "id_prenda": id_prenda,
        }).execute()
    return {"success": True}


@router.delete("/favoritos/{id_prenda}")
async def remove_favorito(id_prenda: int, user=Depends(get_current_user)):
    client = get_admin_client()
    client.from_("favoritos").delete().eq("id_usuario", str(user.id)).eq("id_prenda", id_prenda).execute()
    return {"success": True}


# ── NOTIFICACIONES ────────────────────────────────────────────────────────────

@router.get("/notificaciones")
async def list_notificaciones(user=Depends(get_current_user)):
    client = get_admin_client()
    resp = (
        client.from_("notificaciones")
        .select("*")
        .eq("usuario_id", str(user.id))
        .order("created_at", desc=True)
        .limit(30)
        .execute()
    )
    return {"success": True, "data": resp.data or []}


@router.patch("/notificaciones/leer-todas")
async def mark_all_notificaciones_read(user=Depends(get_current_user)):
    client = get_admin_client()
    client.from_("notificaciones").update({"leida": True}).eq("usuario_id", str(user.id)).eq("leida", False).execute()
    return {"success": True}


@router.delete("/notificaciones/{notif_id}")
async def delete_notificacion(notif_id: int, user=Depends(get_current_user)):
    client = get_admin_client()
    client.from_("notificaciones").delete().eq("id", notif_id).eq("usuario_id", str(user.id)).execute()
    return {"success": True}


# ── MENSAJES / CHAT ───────────────────────────────────────────────────────────

@router.get("/mensajes/conversaciones")
async def list_conversaciones(user=Depends(get_current_user)):
    client = get_admin_client()
    uid = str(user.id)
    resp = (
        client.from_("mensajes")
        .select("*")
        .or_(f"remitente_id.eq.{uid},destinatario_id.eq.{uid}")
        .order("fecha", desc=True)
        .limit(300)
        .execute()
    )
    return {"success": True, "data": resp.data or []}


@router.get("/mensajes/{partner_id}")
async def get_mensajes_con_partner(partner_id: str, user=Depends(get_current_user)):
    client = get_admin_client()
    uid = str(user.id)
    resp = (
        client.from_("mensajes")
        .select("*")
        .or_(f"remitente_id.eq.{uid},destinatario_id.eq.{uid}")
        .order("fecha")
        .limit(500)
        .execute()
    )
    msgs = [
        m for m in (resp.data or [])
        if (m.get("remitente_id") == uid and m.get("destinatario_id") == partner_id)
        or (m.get("remitente_id") == partner_id and m.get("destinatario_id") == uid)
    ]
    return {"success": True, "data": msgs}


@router.post("/mensajes", status_code=201)
async def send_mensaje(body: MensajeCreate, user=Depends(get_current_user)):
    client = get_admin_client()
    resp = client.from_("mensajes").insert({
        "remitente_id": str(user.id),
        "destinatario_id": body.destinatario_id,
        "contenido": body.contenido.strip(),
        "leido": False,
        "fecha": datetime.now(timezone.utc).isoformat(),
    }).execute()
    return {"success": True, "data": resp.data[0] if resp.data else None}


@router.patch("/mensajes/{partner_id}/leidos")
async def mark_mensajes_leidos(partner_id: str, user=Depends(get_current_user)):
    client = get_admin_client()
    (
        client.from_("mensajes")
        .update({"leido": True})
        .eq("remitente_id", partner_id)
        .eq("destinatario_id", str(user.id))
        .eq("leido", False)
        .execute()
    )
    return {"success": True}


# ── SEGUIDORES ────────────────────────────────────────────────────────────────

@router.get("/seguidores/stats/{user_uuid}")
def get_seguidores_stats(user_uuid: str):
    client = get_admin_client()
    seguidos = client.from_("seguidores").select("id", count="exact").eq("id_seguidor", user_uuid).execute()
    seguidores = client.from_("seguidores").select("id", count="exact").eq("id_seguido", user_uuid).execute()
    return {
        "success": True,
        "data": {
            "seguidos": seguidos.count or len(seguidos.data or []),
            "seguidores": seguidores.count or len(seguidores.data or []),
        },
    }


@router.post("/seguidores/{target_uuid}", status_code=201)
async def follow_user(target_uuid: str, user=Depends(get_current_user)):
    if str(user.id) == target_uuid:
        raise HTTPException(status_code=400, detail="No puedes seguirte a ti mismo.")
    client = get_admin_client()
    existing = (
        client.from_("seguidores")
        .select("id")
        .eq("id_seguidor", str(user.id))
        .eq("id_seguido", target_uuid)
        .execute()
    )
    if not existing.data:
        client.from_("seguidores").insert({
            "id_seguidor": str(user.id),
            "id_seguido": target_uuid,
        }).execute()
    return {"success": True}


@router.delete("/seguidores/{target_uuid}")
async def unfollow_user(target_uuid: str, user=Depends(get_current_user)):
    client = get_admin_client()
    client.from_("seguidores").delete().eq("id_seguidor", str(user.id)).eq("id_seguido", target_uuid).execute()
    return {"success": True}


# ── COMENTARIOS DE VENDEDOR ───────────────────────────────────────────────────

@router.get("/comentarios/{vendedor_id}")
def list_comentarios(vendedor_id: str):
    client = get_admin_client()
    resp = (
        client.from_("vendedor_comentarios")
        .select("*")
        .eq("vendedor_id", vendedor_id)
        .order("fecha", desc=True)
        .execute()
    )
    return {"success": True, "data": resp.data or []}


@router.post("/comentarios", status_code=201)
async def create_comentario(body: ComentarioCreate, user=Depends(get_current_user)):
    client = get_admin_client()
    perfil = (
        client.schema("seguridad")
        .from_("usuarios")
        .select("primer_nombre, primer_apellido, avatar_url")
        .eq("id_auth_supabase", str(user.id))
        .single()
        .execute()
    )
    autor_nombre = user.email.split("@")[0]
    autor_avatar = None
    if perfil.data:
        autor_nombre = f"{perfil.data.get('primer_nombre') or ''} {perfil.data.get('primer_apellido') or ''}".strip() or autor_nombre
        autor_avatar = perfil.data.get("avatar_url")

    resp = client.from_("vendedor_comentarios").insert({
        "vendedor_id": body.vendedor_id,
        "autor_id": str(user.id),
        "autor_nombre": autor_nombre,
        "autor_avatar": autor_avatar,
        "calificacion": body.calificacion,
        "contenido": body.contenido.strip(),
        "fecha": datetime.now(timezone.utc).isoformat(),
    }).execute()
    return {"success": True, "data": resp.data[0] if resp.data else None}


@router.delete("/comentarios/{comentario_id}")
async def delete_comentario(comentario_id: int, user=Depends(get_current_user)):
    client = get_admin_client()
    row = client.from_("vendedor_comentarios").select("autor_id").eq("id", comentario_id).single().execute()
    if not row.data:
        raise HTTPException(status_code=404, detail="Comentario no encontrado.")
    if str(row.data.get("autor_id")) != str(user.id):
        raise HTTPException(status_code=403, detail="No puedes eliminar este comentario.")
    client.from_("vendedor_comentarios").delete().eq("id", comentario_id).execute()
    return {"success": True}


# ── USUARIOS PÚBLICOS ─────────────────────────────────────────────────────────

@router.get("/usuarios/publico")
def search_usuarios_publico(
    q: str = "",
    limit: int = Query(default=10, ge=1, le=50),
):
    client = get_admin_client()
    query = client.from_("v_usuarios_publico").select(
        "id_usuario, id_auth_supabase, correo, primer_nombre, primer_apellido, nombre_completo, username, avatar_url, ciudad, ventas_exitosas"
    )
    if q.strip():
        term = q.strip()
        query = query.or_(f"primer_nombre.ilike.%{term}%,primer_apellido.ilike.%{term}%,correo.ilike.%{term}%,username.ilike.%{term}%")
    resp = query.limit(limit).execute()
    return {"success": True, "data": resp.data or []}
