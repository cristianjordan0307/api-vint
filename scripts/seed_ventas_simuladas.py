"""
scripts/seed_ventas_simuladas.py — Genera ventas simuladas para TODOS los vendedores
existentes, de modo que los reportes de ventas (PDF/Excel) tengan datos.

Qué crea, por cada vendedor (usuario de Supabase Auth con rol vendedor/seller):
  - ~18 a 24 prendas nuevas, ya marcadas como VENDIDA (con foto copiada de una prenda
    real de la misma categoría). No aparecen en el catálogo público.
  - Un pedido por prenda en `public.pedidos`, repartidos entre julio y hoy, con una
    tendencia de crecimiento mes a mes. Algunas prendas tienen además un pedido
    cancelado previo (la prenda se canceló y se revendió a otro comprador).
  - Estados: meses cerrados → completado/cancelado; últimas semanas → enviado/pendiente.
  - Compradores: usuarios reales con rol comprador/buyer (algunos se repiten para que
    el reporte muestre compradores recurrentes).

Todo lo creado queda marcado con `direccion_envio.seed = "reportes-simulados"`,
así que se puede borrar completo con --limpiar.

Uso (desde la carpeta api-vint):
    python scripts/seed_ventas_simuladas.py              # simulación: no escribe nada
    python scripts/seed_ventas_simuladas.py --aplicar    # inserta los datos
    python scripts/seed_ventas_simuladas.py --limpiar    # borra todo lo generado
"""

from __future__ import annotations

import argparse
import random
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from supabase_client import get_admin_client  # noqa: E402

SEED_TAG = "reportes-simulados"
COSTO_ENVIO = 15000.0
TZ_CO = timezone(timedelta(hours=-5))
MESES = [(2026, 7), (2026, 8), (2026, 9), (2026, 10), (2026, 11), (2026, 12)]
# Ventas base por mes (tendencia de crecimiento; diciembre recién empieza).
# A cada mes cerrado se le suma una variación de -1 a +2 → ~18 a 24 prendas por vendedor.
VENTAS_BASE_MES = [2, 3, 3, 4, 5, 1]
PROB_CANCELADO_PREVIO = 0.15

# categoría → (nombre en el título, rango de precio COP, tallas)
CATEGORIAS = {
    "Camisetas": ("Camiseta", (18000, 55000), ["S", "M", "L", "XL"]),
    "Camisas": ("Camisa", (30000, 85000), ["S", "M", "L", "XL"]),
    "Pantalones": ("Pantalón", (45000, 120000), ["28", "30", "32", "34", "M", "L"]),
    "Vestidos": ("Vestido", (40000, 150000), ["XS", "S", "M", "L"]),
    "Chaquetas": ("Chaqueta", (70000, 220000), ["S", "M", "L", "XL"]),
    "Zapatos": ("Tenis", (60000, 250000), ["37", "38", "39", "40", "41", "42"]),
    "Accesorios": ("Gorra", (15000, 45000), ["Única"]),
    "Deportiva": ("Conjunto deportivo", (50000, 130000), ["S", "M", "L"]),
    "Abrigos": ("Abrigo", (90000, 280000), ["S", "M", "L"]),
    "Faldas": ("Falda", (25000, 70000), ["XS", "S", "M", "L"]),
    "Shorts": ("Short", (20000, 50000), ["S", "M", "L", "30", "32"]),
    "Sudaderas": ("Sudadera", (45000, 120000), ["S", "M", "L", "XL"]),
}
COLORES = ["Negro", "Azul", "Blanco", "Gris", "Verde", "Beis", "Rojo", "Camel", "Café", "Rosado"]
MARCAS_PREFERIDAS = ["Nike", "Adidas", "Zara", "H&M", "Levi's", "Pull&Bear", "Bershka",
                     "Tommy Hilfiger", "Chevignon", "Arturo Calle", "Americanino", "GAP", "Mango"]
DESCRIPCIONES = {
    "NUEVO": "Prenda nueva, sin uso. Se vende porque no me quedó de la talla.",
    "USADO": "Prenda en muy buen estado, usada pocas veces y bien conservada.",
}
CIUDADES = ["Bogotá", "Medellín", "Cali", "Barranquilla", "Bucaramanga", "Pereira"]
CALLES = ["Calle", "Carrera", "Avenida", "Transversal", "Diagonal"]


def _titulo_valido(titulo: str) -> str:
    """Ajusta el título a la restricción ck_titulo de catalogo.prendas
    (solo letras, números, espacios y . + : -). Ej.: "H&M" → "HM", "Levi's" → "Levis"."""
    limpio = re.sub(r"[^A-Za-z0-9áéíóúÁÉÍÓÚñÑ .+:\-]", "", titulo)
    return re.sub(r"\s+", " ", limpio).strip()[:100]


def _rol(user) -> str | None:
    return (user.user_metadata or {}).get("role")


def _todos_los_usuarios_auth(client) -> list:
    usuarios, pagina = [], 1
    while True:
        lote = client.auth.admin.list_users(page=pagina, per_page=1000)
        usuarios.extend(lote)
        if len(lote) < 1000:
            return usuarios
        pagina += 1


def _cargar_contexto(client) -> dict:
    auth_users = _todos_los_usuarios_auth(client)
    perfiles = (
        client.schema("seguridad").from_("usuarios")
        .select("id_usuario, id_auth_supabase, primer_nombre, primer_apellido, correo, telefono, ciudad")
        .execute().data or []
    )
    perfil_por_auth = {str(p["id_auth_supabase"]): p for p in perfiles if p.get("id_auth_supabase")}

    vendedores = []
    for u in auth_users:
        if _rol(u) in ("vendedor", "seller") and str(u.id) in perfil_por_auth:
            vendedores.append({"auth_id": str(u.id), "perfil": perfil_por_auth[str(u.id)]})

    compradores = []
    for u in auth_users:
        if _rol(u) not in ("comprador", "buyer"):
            continue
        perfil = perfil_por_auth.get(str(u.id), {})
        meta = u.user_metadata or {}
        nombre = (
            f"{perfil.get('primer_nombre') or ''} {perfil.get('primer_apellido') or ''}".strip()
            or meta.get("full_name") or meta.get("name")
            or (u.email or "Comprador").split("@")[0]
        )
        compradores.append({
            "auth_id": str(u.id),
            "nombre": nombre,
            "email": u.email,
            "telefono": perfil.get("telefono"),
            "ciudad": perfil.get("ciudad"),
        })

    categorias = {
        c["nombre"]: c["id_categoria"]
        for c in client.schema("catalogo").from_("categorias").select("id_categoria, nombre").execute().data or []
    }
    marcas = {
        m["nombre"]: m["id_marca"]
        for m in client.schema("catalogo").from_("marcas").select("id_marca, nombre").execute().data or []
    }

    # Fotos reales por categoría para reutilizar en las prendas simuladas
    prendas = client.schema("catalogo").from_("prendas").select("id_prenda, id_categoria").execute().data or []
    cat_por_prenda = {p["id_prenda"]: p["id_categoria"] for p in prendas}
    imagenes = (
        client.schema("catalogo").from_("imagenes_prendas")
        .select("id_prenda, url_imagen, es_principal").execute().data or []
    )
    fotos_por_categoria: dict[int, list[str]] = defaultdict(list)
    todas_las_fotos: list[str] = []
    for img in imagenes:
        if not img.get("es_principal"):
            continue
        todas_las_fotos.append(img["url_imagen"])
        cat = cat_por_prenda.get(img["id_prenda"])
        if cat is not None:
            fotos_por_categoria[cat].append(img["url_imagen"])

    return {
        "vendedores": vendedores,
        "compradores": compradores,
        "categorias": categorias,
        "marcas": marcas,
        "fotos_por_categoria": fotos_por_categoria,
        "todas_las_fotos": todas_las_fotos,
    }


def _fecha_aleatoria(rng: random.Random, anio: int, mes: int, ahora: datetime) -> datetime:
    inicio = datetime(anio, mes, 1, 8, 0, tzinfo=TZ_CO)
    fin_mes = datetime(anio + (mes == 12), (mes % 12) + 1, 1, tzinfo=TZ_CO) - timedelta(hours=2)
    fin = min(fin_mes, ahora - timedelta(minutes=30))
    if fin <= inicio:
        return inicio
    segundos = int((fin - inicio).total_seconds())
    fecha = inicio + timedelta(seconds=rng.randint(0, segundos))
    # Mantener horarios razonables (8:00–22:59)
    if fecha.hour < 8 or fecha.hour > 22:
        fecha = fecha.replace(hour=rng.randint(8, 22))
    return min(fecha, fin)


def _estado_para(fecha: datetime, ahora: datetime, rng: random.Random) -> str:
    dias = (ahora - fecha).days
    if dias <= 3:
        return rng.choice(["pendiente", "pendiente", "enviado"])
    if dias <= 10:
        return rng.choice(["enviado", "enviado", "completado"])
    return "completado"


def _direccion(comprador: dict, rng: random.Random) -> dict:
    return {
        "nombre": comprador["nombre"],
        "email": comprador["email"],
        "telefono": comprador["telefono"] or f"3{rng.randint(0, 2)}{rng.randint(10000000, 99999999)}",
        "ciudad": comprador["ciudad"] or rng.choice(CIUDADES),
        "direccion": f"{rng.choice(CALLES)} {rng.randint(1, 150)} # {rng.randint(1, 99)}-{rng.randint(1, 99)}",
        "info_adicional": rng.choice(["", "Apto 302", "Torre 2", "Casa", "Dejar en portería"]),
        "seed": SEED_TAG,
    }


def _planear(ctx: dict, rng: random.Random, ahora: datetime) -> list[dict]:
    """Devuelve, por vendedor, las prendas a crear y sus pedidos (sin tocar la BD)."""
    nombres_cat = [n for n in CATEGORIAS if n in ctx["categorias"]]
    marcas = [m for m in MARCAS_PREFERIDAS if m in ctx["marcas"]] or list(ctx["marcas"])
    plan = []

    for vendedor in ctx["vendedores"]:
        candidatos = [c for c in ctx["compradores"] if c["auth_id"] != vendedor["auth_id"]]
        # Algunos compradores "fieles" con más peso → aparecen compradores recurrentes
        pesos = [rng.choice([1, 1, 1, 3, 5]) for _ in candidatos]
        # Ventas por mes: base creciente + variación, con mínimo garantizado por mes
        meses = []
        for (anio, mes), base in zip(MESES, VENTAS_BASE_MES):
            cantidad = base if (anio, mes) == MESES[-1] else max(2, base + rng.randint(-1, 2))
            meses.extend([(anio, mes)] * cantidad)
        items = []

        for anio, mes in meses:
            cat_nombre = rng.choice(nombres_cat)
            tipo, (pmin, pmax), tallas = CATEGORIAS[cat_nombre]
            marca = rng.choice(marcas)
            color = rng.choice(COLORES)
            condicion = "NUEVO" if rng.random() < 0.2 else "USADO"
            precio = float(round(rng.randint(pmin, pmax), -3))
            fecha_venta = _fecha_aleatoria(rng, anio, mes, ahora)
            fecha_pub = fecha_venta - timedelta(days=rng.randint(5, 40), hours=rng.randint(0, 12))
            fotos = ctx["fotos_por_categoria"].get(ctx["categorias"][cat_nombre]) or ctx["todas_las_fotos"]

            pedidos = []
            if rng.random() < PROB_CANCELADO_PREVIO:
                inicio_rango = datetime(MESES[0][0], MESES[0][1], 1, 9, 0, tzinfo=TZ_CO)
                desde = max(fecha_pub, inicio_rango)
                fecha_cancel = desde + (fecha_venta - desde) * rng.uniform(0.3, 0.8)
                pedidos.append({"fecha": fecha_cancel, "estado": "cancelado",
                                "comprador": rng.choices(candidatos, weights=pesos)[0]})
            pedidos.append({"fecha": fecha_venta, "estado": _estado_para(fecha_venta, ahora, rng),
                            "comprador": rng.choices(candidatos, weights=pesos)[0]})

            items.append({
                "prenda": {
                    "id_usuario": vendedor["perfil"]["id_usuario"],
                    "id_categoria": ctx["categorias"][cat_nombre],
                    "id_marca": ctx["marcas"][marca],
                    "titulo": _titulo_valido(f"{tipo} {marca} {color.lower()}"),
                    "descripcion": DESCRIPCIONES[condicion],
                    "talla": rng.choice(tallas),
                    "color": color,
                    "precio": precio,
                    "genero": rng.choice(["Mujer", "Hombre", "Unisex"]),
                    "condicion": condicion,
                    "id_estado_prenda": rng.choice([1, 2]) if condicion == "NUEVO" else rng.choice([3, 4, 4, 5]),
                    "estado_publicacion": "VENDIDA",
                    "fecha_publicacion": fecha_pub.astimezone(timezone.utc).replace(tzinfo=None).isoformat(),
                },
                "foto": rng.choice(fotos) if fotos else None,
                "pedidos": pedidos,
            })

        plan.append({"vendedor": vendedor, "items": items})
    return plan


def _resumen(plan: list[dict]) -> None:
    total_prendas = total_pedidos = 0
    for p in plan:
        perfil = p["vendedor"]["perfil"]
        pedidos = [ped for it in p["items"] for ped in it["pedidos"]]
        estados = Counter(ped["estado"] for ped in pedidos)
        por_mes = Counter(ped["fecha"].strftime("%Y-%m") for ped in pedidos)
        ingresos = sum(it["prenda"]["precio"] for it in p["items"]
                       for ped in it["pedidos"] if ped["estado"] == "completado")
        nombre = f"{perfil.get('primer_nombre') or ''} {perfil.get('primer_apellido') or ''}".strip()
        print(f"\n• {nombre} (id_usuario={perfil['id_usuario']})")
        print(f"    prendas: {len(p['items'])} | pedidos: {len(pedidos)} | estados: {dict(estados)}")
        print(f"    por mes: {dict(sorted(por_mes.items()))} | ingresos completados: ${ingresos:,.0f}")
        total_prendas += len(p["items"])
        total_pedidos += len(pedidos)
    print(f"\nTOTAL: {len(plan)} vendedores, {total_prendas} prendas, {total_pedidos} pedidos")


def _ids_existentes(client) -> tuple[list[str], set[int]]:
    filas = (
        client.from_("pedidos").select("id, id_prenda")
        .eq("direccion_envio->>seed", SEED_TAG).execute().data or []
    )
    return [f["id"] for f in filas], {f["id_prenda"] for f in filas}


def _borrar_en_lotes(query_factory, ids: list, lote: int = 100) -> None:
    for i in range(0, len(ids), lote):
        query_factory(ids[i:i + lote]).execute()


def limpiar(client) -> None:
    ids_pedidos, ids_prendas = _ids_existentes(client)
    if not ids_pedidos:
        print("No hay datos simulados para borrar.")
        return
    ids_prendas_l = list(ids_prendas)
    _borrar_en_lotes(lambda ids: client.from_("pedidos").delete().in_("id", ids), ids_pedidos)
    _borrar_en_lotes(lambda ids: client.schema("catalogo").from_("imagenes_prendas").delete().in_("id_prenda", ids), ids_prendas_l)
    _borrar_en_lotes(lambda ids: client.schema("catalogo").from_("prendas").delete().in_("id_prenda", ids), ids_prendas_l)
    print(f"Borrados {len(ids_pedidos)} pedidos y {len(ids_prendas_l)} prendas simuladas.")


def aplicar(client, plan: list[dict]) -> None:
    ids_pedidos, _ = _ids_existentes(client)
    if ids_pedidos:
        print(f"Ya existen {len(ids_pedidos)} pedidos simulados. Ejecuta --limpiar antes de volver a generar.")
        sys.exit(1)

    prendas_creadas: list[int] = []
    pedidos_creados: list[str] = []
    try:
        for p in plan:
            items = p["items"]
            resp = client.schema("catalogo").from_("prendas").insert([it["prenda"] for it in items]).execute()
            filas = resp.data or []
            if len(filas) != len(items):
                raise RuntimeError("No se insertaron todas las prendas")
            ids = [f["id_prenda"] for f in filas]
            prendas_creadas.extend(ids)

            imagenes = [
                {"id_prenda": id_prenda, "url_imagen": it["foto"], "es_principal": True, "orden": 0}
                for id_prenda, it in zip(ids, items) if it["foto"]
            ]
            if imagenes:
                client.schema("catalogo").from_("imagenes_prendas").insert(imagenes).execute()

            pedidos = []
            for id_prenda, it in zip(ids, items):
                for ped in it["pedidos"]:
                    pedidos.append({
                        "user_id": ped["comprador"]["auth_id"],
                        "vendedor_id": p["vendedor"]["auth_id"],
                        "id_prenda": id_prenda,
                        "titulo_prenda": it["prenda"]["titulo"],
                        "imagen_prenda": it["foto"],
                        "precio": it["prenda"]["precio"],
                        "total": it["prenda"]["precio"] + COSTO_ENVIO,
                        "estado": ped["estado"],
                        "metodo_pago": "simulado",
                        "direccion_envio": _direccion(ped["comprador"], random.Random(id_prenda)),
                        "created_at": ped["fecha"].isoformat(),
                    })
            resp = client.from_("pedidos").insert(pedidos).execute()
            pedidos_creados.extend(f["id"] for f in resp.data or [])
            print(f"  ✓ {p['vendedor']['perfil'].get('primer_nombre')}: {len(ids)} prendas, {len(pedidos)} pedidos")
    except Exception:
        print("Error insertando; deshaciendo lo creado en esta ejecución…")
        if pedidos_creados:
            _borrar_en_lotes(lambda ids: client.from_("pedidos").delete().in_("id", ids), pedidos_creados)
        if prendas_creadas:
            _borrar_en_lotes(lambda ids: client.schema("catalogo").from_("imagenes_prendas").delete().in_("id_prenda", ids), prendas_creadas)
            _borrar_en_lotes(lambda ids: client.schema("catalogo").from_("prendas").delete().in_("id_prenda", ids), prendas_creadas)
        raise
    print(f"\nListo: {len(prendas_creadas)} prendas y {len(pedidos_creados)} pedidos simulados creados.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    grupo = parser.add_mutually_exclusive_group()
    grupo.add_argument("--aplicar", action="store_true", help="Inserta los datos simulados")
    grupo.add_argument("--limpiar", action="store_true", help="Borra todos los datos simulados")
    parser.add_argument("--semilla", type=int, default=2026, help="Semilla aleatoria (default 2026)")
    args = parser.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    client = get_admin_client()
    if args.limpiar:
        limpiar(client)
        return

    ctx = _cargar_contexto(client)
    if not ctx["vendedores"]:
        print("No se encontraron vendedores.")
        return
    if not ctx["compradores"]:
        print("No se encontraron compradores para asignar a los pedidos.")
        return

    plan = _planear(ctx, random.Random(args.semilla), datetime.now(TZ_CO))
    _resumen(plan)

    if args.aplicar:
        print("\nInsertando…")
        aplicar(client, plan)
    else:
        print("\n(Simulación: no se escribió nada. Usa --aplicar para insertar.)")


if __name__ == "__main__":
    main()
