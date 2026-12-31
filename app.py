import base64
import io
import json
import os
import random
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import streamlit as st
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageSequence

ARCHIVO_BD = "biblioteca.json"
ANCHO_FOTO = 320  # ancho (px) de las fotos de los ejercicios en las listas
CARPETA_IMAGENES = "imagenes"
PASSWORD_ADMIN = st.secrets.get("ADMIN_PASSWORD", "")

GITHUB_TOKEN = st.secrets.get("GITHUB_TOKEN", "")
GITHUB_REPO = st.secrets.get("GITHUB_REPO", "IsraelRM20/gimnasio-app")
GITHUB_BRANCH = st.secrets.get("GITHUB_BRANCH", "main")  # rama del código (la que vigila Streamlit)
# Rama donde se guardan los datos (biblioteca.json y fotos nuevas). Al ser distinta de la del código,
# guardar un ejercicio NO reinicia la web.
DATA_BRANCH = st.secrets.get("GITHUB_DATA_BRANCH", "datos")


def github_api(ruta, metodo="GET", payload=None):
    if not GITHUB_TOKEN:
        return None
    url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{urllib.parse.quote(ruta)}"
    if metodo == "GET":
        url += f"?ref={DATA_BRANCH}"
    headers = {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "GymFit-App",
    }
    data = json.dumps(payload).encode("utf-8") if payload else None
    req = urllib.request.Request(url, data=data, headers=headers, method=metodo)
    try:
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        st.error(f"Error de GitHub ({e.code}): {e.read().decode('utf-8', errors='ignore')}")
        return None


def subir_archivo_github(ruta_repo, contenido_bytes, mensaje):
    actual = github_api(ruta_repo, "GET")
    payload = {
        "message": mensaje,
        "content": base64.b64encode(contenido_bytes).decode("utf-8"),
        "branch": DATA_BRANCH,
    }
    if actual and "sha" in actual:
        payload["sha"] = actual["sha"]
    return github_api(ruta_repo, "PUT", payload) is not None


def borrar_archivo_github(ruta_repo, mensaje):
    actual = github_api(ruta_repo, "GET")
    if not actual or "sha" not in actual:
        return True
    payload = {
        "message": mensaje,
        "sha": actual["sha"],
        "branch": DATA_BRANCH,
    }
    return github_api(ruta_repo, "DELETE", payload) is not None


def leer_bd_local():
    if not os.path.exists(ARCHIVO_BD):
        return {}
    try:
        with open(ARCHIVO_BD, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}


def ordenar_bd(bd):
    """Ordena por nombre los músculos y los ejercicios de cada músculo (sin tener en cuenta tildes ni mayúsculas)."""
    def clave(texto):
        return "".join(c for c in unicodedata.normalize("NFD", str(texto).lower()) if unicodedata.category(c) != "Mn")

    for lista in bd.values():
        if isinstance(lista, list):
            lista.sort(key=lambda e: clave(e.get("nombre", "")))
    ordenados = sorted(bd.items(), key=lambda par: clave(par[0]))
    bd.clear()
    bd.update(ordenados)
    return bd


def cargar_bd(forzar=False):
    """Devuelve (bd, ok). ok=False si no se pudo leer la versión real guardada en GitHub."""
    cache = st.session_state.get("bd_cache")
    if cache and not forzar and time.time() - cache["t"] < 60:
        return cache["bd"], cache["ok"]
    if not GITHUB_TOKEN:
        return ordenar_bd(leer_bd_local()), False
    datos_gh = github_api(ARCHIVO_BD, "GET")
    if datos_gh and "content" in datos_gh:
        bd = json.loads(base64.b64decode(datos_gh["content"]).decode("utf-8"))
        ok = True
    else:
        bd, ok = leer_bd_local(), False
    ordenar_bd(bd)
    st.session_state["bd_cache"] = {"bd": bd, "ok": ok, "t": time.time()}
    return bd, ok


def guardar_bd(bd, mensaje="Actualizar biblioteca.json desde la web"):
    ordenar_bd(bd)
    contenido_str = json.dumps(bd, indent=4, ensure_ascii=False)
    if subir_archivo_github(ARCHIVO_BD, contenido_str.encode("utf-8"), mensaje):
        st.session_state["bd_cache"] = {"bd": bd, "ok": True, "t": time.time()}
        return True
    return False


def normalizar_ejercicio(nombre):
    return " ".join(sorted(nombre.lower().strip().split()))


def existe_ejercicio(bd, musculo, nombre, ignorar_idx=None):
    objetivo = normalizar_ejercicio(nombre)
    for i, e in enumerate(bd.get(musculo, [])):
        if i == ignorar_idx:
            continue
        if normalizar_ejercicio(e["nombre"]) == objetivo:
            return True
    return False


def imagen_en_uso(bd, ruta):
    return any(e.get("imagen") == ruta for ejs in bd.values() for e in ejs)


TAM_GIF_SIN_TOCAR = 4 * 1024 * 1024   # un GIF de hasta 4 MB se sube tal cual
TAM_GIF_MAX = 8 * 1024 * 1024         # si tras reducirlo sigue pasando de 8 MB, se rechaza


def reducir_gif(img, ancho_max, saltar=1):
    """Devuelve los bytes de un GIF animado más pequeño (menos ancho y, si hace falta, menos fotogramas)."""
    cuadros, duraciones = [], []
    for i, cuadro in enumerate(ImageSequence.Iterator(img)):
        dur = cuadro.info.get("duration", 80)
        if i % saltar:
            duraciones[-1] += dur          # el fotograma saltado alarga al anterior para no cambiar la velocidad
            continue
        c = cuadro.convert("RGB")
        if c.width > ancho_max:
            c = c.resize((ancho_max, max(1, round(c.height * ancho_max / c.width))), Image.LANCZOS)
        cuadros.append(c)
        duraciones.append(dur)
    buf = io.BytesIO()
    cuadros[0].save(buf, format="GIF", save_all=True, append_images=cuadros[1:], duration=duraciones,
                    loop=img.info.get("loop", 0), optimize=True)
    return buf.getvalue()


def preparar_gif(archivo, base):
    """GIF animado: se conserva la animación. Si es muy pesado se reduce; si aun así no cabe, se rechaza."""
    datos = archivo.getvalue()
    if len(datos) > TAM_GIF_SIN_TOCAR:
        img = Image.open(io.BytesIO(datos))
        for ancho, saltar in ((640, 1), (480, 1), (400, 2)):
            datos = reducir_gif(img, ancho, saltar)
            if len(datos) <= TAM_GIF_SIN_TOCAR:
                break
        if len(datos) > TAM_GIF_MAX:
            raise ValueError("El GIF pesa demasiado incluso reducido. Prueba con uno más corto o más pequeño.")
    return f"{CARPETA_IMAGENES}/{base}-{int(time.time())}.gif", datos


def preparar_imagen(archivo):
    """Foto: se reduce a 1200px máx. y se pasa a JPG. GIF animado: se conserva. Con nombre único."""
    base = re.sub(r"[^a-z0-9]+", "-", os.path.splitext(archivo.name)[0].lower()).strip("-")[:40] or "imagen"
    original = Image.open(archivo)
    if getattr(original, "n_frames", 1) > 1 and original.format == "GIF":
        return preparar_gif(archivo, base)
    archivo.seek(0)
    img = ImageOps.exif_transpose(Image.open(archivo))
    img.thumbnail((1200, 1200))
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        fondo = Image.new("RGB", img.size, (255, 255, 255))
        fondo.paste(img, mask=img.split()[-1])
        img = fondo
    else:
        img = img.convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85, optimize=True)
    return f"{CARPETA_IMAGENES}/{base}-{int(time.time())}.jpg", buf.getvalue()


def guardar_imagen(archivo):
    try:
        ruta, datos = preparar_imagen(archivo)
    except ValueError as err:
        st.error(str(err))
        return None
    if subir_archivo_github(ruta, datos, f"Subir imagen {ruta}"):
        return ruta
    return None


def borrar_imagen_si_sobra(bd, ruta):
    """Borra la imagen del repositorio solo si es una subida desde la web y ningún ejercicio la usa."""
    if (
        ruta
        and ruta.startswith(f"{CARPETA_IMAGENES}/")
        and ruta != f"{CARPETA_IMAGENES}/fondo.jpg"
        and not imagen_en_uso(bd, ruta)
    ):
        borrar_archivo_github(ruta, f"Borrar imagen {ruta}")


def aviso(tipo, texto, zona="general"):
    """Guarda un mensaje para mostrarlo tras recargar. `zona` dice dónde: justo bajo el botón que se pulsó."""
    st.session_state["aviso"] = (tipo, texto, zona)


def mostrar_aviso(zona):
    """Muestra el mensaje pendiente de esta zona (si lo hay) justo donde se llama, es decir, bajo el botón."""
    pendiente = st.session_state.get("aviso")
    if pendiente and pendiente[2] == zona:
        st.session_state.pop("aviso")
        getattr(st, pendiente[0])(pendiente[1])


def mostrar_info(ej):
    """Botón ℹ️ con una explicación breve: para qué sirve el ejercicio y cómo se hace."""
    sirve = (ej.get("sirve") or "").strip()
    como = (ej.get("como") or "").strip()
    if not (sirve or como):
        return
    with st.popover("ℹ️ Información"):
        if sirve:
            st.markdown("**Para qué sirve**")
            st.write(sirve)
        if como:
            st.markdown("**Cómo se hace**")
            st.write(como)


def obtener_url_imagen(ruta_img):
    if not ruta_img:
        return None
    if ruta_img.startswith("http"):
        return ruta_img
    if os.path.exists(ruta_img):
        return ruta_img
    return f"https://raw.githubusercontent.com/{GITHUB_REPO}/{DATA_BRANCH}/{urllib.parse.quote(ruta_img)}"


# --- Rutina variada: reconoce el tipo de cada ejercicio para no repetir el mismo movimiento ---
def _sin_tildes(texto):
    return "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if unicodedata.category(c) != "Mn")


# (tipo, patrón) en orden: gana el primero que encaja.
REGLAS_TIPO = [
    ("serrato", r"serrato"),
    ("pullover", r"pullover"),
    ("martillo", r"martillo"),
    ("extension_cabeza", r"katana|tras nuca|sobre la cabeza|por encima"),
    ("frances", r"frances"),
    ("patada_gluteo", r"patada de gluteo"),
    ("patada", r"patada"),
    ("predicador", r"predicador|scott|concentrado|curl en maquina"),
    ("estiramiento", r"bayesian|banco inclinado"),
    ("fondos", r"fondo"),
    ("flexiones", r"flexion"),
    ("apertura", r"apertura|crossover|cruce|contractora|pec deck"),
    ("press", r"press"),
    ("jalon", r"jalon|dominada|traccion"),
    ("remo", r"remo"),
    ("curl", r"curl|barra z"),
    ("extension", r"extension"),
    ("posterior", r"posterior|pajaro|vuelos"),
    ("elevacion", r"elevacion"),
    ("trapecio", r"encogimiento"),
    ("pull_face", r"pull face|face pull"),
    ("sentadilla", r"sentadilla|hack|goblet|sissy"),
    ("gemelo", r"gemelo|talon|soleo"),
    ("prensa", r"prensa"),
    ("zancada", r"zancada|bulgara|desplante"),
    ("peso_muerto", r"peso muerto|buenos dias"),
    ("cadera", r"hip thrust|puente"),
    ("abductor", r"abductor|gluteo medio"),
    ("aductor", r"aductor|adductor"),
    ("subida", r"subida|step"),
    ("femoral", r"femoral|isquio"),
    ("abdominal", r"crunch|abdominal|plancha|rueda"),
    ("lateral", r"lateral"),
    ("frontal", r"frontal"),
]

REGLAS_EQUIPO = [
    ("mancuerna", r"mancuerna"),
    ("multipower", r"multipower"),
    ("kettlebell", r"kettlebell|pesa rusa"),
    ("maquina", r"maquina|contractora"),
    ("polea", r"polea|cuerda|cable|crossover|cruce|gironda|jalon|katana"),
    ("barra", r"barra"),
    ("corporal", r"flexion|dominada|fondo en banco"),
]


def clasificar_ejercicio(nombre):
    """Devuelve (tipo, variante, equipo). Dos ejercicios con el mismo tipo y variante
    trabajan casi lo mismo (por ejemplo, dos press planos)."""
    t = _sin_tildes(nombre)
    tipo = next((k for k, pat in REGLAS_TIPO if re.search(pat, t)), None)
    if tipo is None:
        tipo = (t.split() or ["otro"])[0]
    equipo = next((k for k, pat in REGLAS_EQUIPO if re.search(pat, t)), "")
    if re.search(r"crossover invertido|de abajo", t):
        variante = "bajo"
    elif re.search(r"crossover|cruce", t):
        variante = "alto"
    elif re.search(r"\bplan[oa]s?\b", t):
        variante = "plano"
    elif re.search(r"inclinad|superior", t):
        variante = "inclinado"
    elif re.search(r"declinad", t):
        variante = "declinado"
    elif re.search(r"sumo|zumo", t):
        variante = "sumo"
    elif re.search(r"goblet|globet", t):
        variante = "goblet"
    elif re.search(r"sissy|sisi", t):
        variante = "sissy"
    elif re.search(r"hack|jaca", t):
        variante = "hack"
    elif re.search(r"estatic", t):
        variante = "estatica"
    elif re.search(r"hacia atras", t):
        variante = "atras"
    elif re.search(r"hacia delante", t):
        variante = "delante"
    elif re.search(r"tumbado", t):
        variante = "tumbado"
    elif re.search(r"de pie", t):
        variante = "de pie"
    elif tipo == "jalon":
        variante = next((v for v in ("supino", "cerrado", "abierto", "unilateral", "cuerda", "dominada", "traccion")
                         if v in t), equipo or "base")
    else:
        variante = equipo or "base"
    return tipo, variante, equipo


def _penalizacion(ej, elegidos):
    """Dentro de un mismo tipo de ejercicio: cuanto más se parezca `ej` a lo ya elegido, peor.
    Un poco de azar para que la rutina cambie cada vez."""
    tipo, variante, equipo = clasificar_ejercicio(ej["nombre"])
    p = random.random() * 1.5
    for otro in elegidos:
        t2, v2, e2 = clasificar_ejercicio(otro["nombre"])
        if t2 == tipo and v2 == variante:
            p += 10      # mismo movimiento y mismo ángulo: lo que queremos evitar
        if e2 == equipo and equipo:
            p += 0.7     # mismo material
    return p


def choca_con(ej, otros):
    """True si `ej` repite el mismo movimiento y ángulo que alguno de `otros`."""
    clave = clasificar_ejercicio(ej["nombre"])[:2]
    return any(clasificar_ejercicio(o["nombre"])[:2] == clave for o in otros)


def elegir_variado(candidatos, n, ya=()):
    """Elige n ejercicios distintos entre sí. `ya` son los que ya están en la rutina.
    Primero se elige el tipo de ejercicio (press, apertura, jalón…): los tipos con más ejercicios salen
    más, pero todos tienen opciones y un tipo ya elegido pierde peso. Después se elige el ejercicio
    concreto, evitando repetir movimiento y ángulo."""
    elegidos = list(ya)
    restantes = list(candidatos)
    tam = {}
    for e in restantes + elegidos:
        t = clasificar_ejercicio(e["nombre"])[0]
        tam[t] = tam.get(t, 0) + 1
    nuevos = []
    while restantes and len(nuevos) < n:
        libres = [e for e in restantes if not choca_con(e, elegidos)] or restantes
        grupos = {}
        for e in libres:
            grupos.setdefault(clasificar_ejercicio(e["nombre"])[0], []).append(e)
        usados = {}
        for e in elegidos:
            t = clasificar_ejercicio(e["nombre"])[0]
            usados[t] = usados.get(t, 0) + 1
        tipos = list(grupos)
        pesos = [tam[t] / (1 + usados.get(t, 0)) for t in tipos]
        tipo = random.choices(tipos, weights=pesos)[0]
        mejor = min(grupos[tipo], key=lambda e: _penalizacion(e, elegidos))
        restantes.remove(mejor)
        elegidos.append(mejor)
        nuevos.append(mejor)
    return nuevos


def sustituir_ejercicio(musculo, i):
    """Cambia el ejercicio nº i de la rutina por otro del mismo músculo.
    Evita los que ya están en la rutina y los que acabas de descartar (salvo que no quede otra opción).
    Elige el que menos se parezca al resto de la rutina."""
    s = st.session_state
    actual = s["rutina"][musculo]
    pool = s["rutina_pool"][musculo]
    s["rutina_descartados"].setdefault(musculo, []).append(actual[i]["nombre"])
    en_rutina = {e["nombre"] for e in actual}
    descartados = set(s["rutina_descartados"][musculo])
    nuevos = [e for e in pool if e["nombre"] not in en_rutina and e["nombre"] not in descartados]
    if not nuevos:
        nuevos = [e for e in pool if e["nombre"] not in en_rutina]
    if nuevos:
        resto = [e for j, e in enumerate(actual) if j != i]
        # Mejor uno que no repita movimiento y ángulo; si solo quedan descartados que lo cumplan, se usan.
        libres = [e for e in nuevos if not choca_con(e, resto)]
        if not libres:
            libres = [e for e in pool if e["nombre"] not in en_rutina and not choca_con(e, resto)]
        actual[i] = elegir_variado(libres or nuevos, 1, ya=resto)[0]


def _pos(lista, nombre):
    return next((k for k, e in enumerate(lista) if e["nombre"] == nombre), None)


def quitar_ejercicio(musculo, nombre):
    """Quita un ejercicio de la rutina. Si el músculo se queda vacío, desaparece de la rutina."""
    r = st.session_state["rutina"]
    k = _pos(r.get(musculo, []), nombre)
    if k is not None:
        r[musculo].pop(k)
        if not r[musculo]:
            del r[musculo]


def mover_ejercicio(musculo, nombre, delta):
    """Sube (-1) o baja (+1) un ejercicio dentro de su músculo."""
    lista = st.session_state["rutina"].get(musculo, [])
    k = _pos(lista, nombre)
    if k is not None and 0 <= k + delta < len(lista):
        lista[k], lista[k + delta] = lista[k + delta], lista[k]


ELEGIR_CONCRETO = "Elegir uno concreto…"


def cambiar_ejercicio(musculo, nombre, clave):
    """Cambia un ejercicio por el que hayas elegido en el desplegable."""
    s = st.session_state
    elegido = s.get(clave)
    lista = s["rutina"].get(musculo, [])
    k = _pos(lista, nombre)
    nuevo = next((e for e in s["rutina_pool"].get(musculo, []) if e["nombre"] == elegido), None)
    if k is not None and nuevo is not None and _pos(lista, elegido) is None:
        lista[k] = nuevo


def anadir_ejercicio():
    """Añade a la rutina el ejercicio elegido en «Añadir un ejercicio» (de cualquier músculo)."""
    s = st.session_state
    musculo, nombre = s.get("add_musculo"), s.get("add_ejercicio")
    bd_actual, _ = cargar_bd()
    nuevo = next((e for e in bd_actual.get(musculo, []) if e["nombre"] == nombre), None)
    if nuevo is None:
        return
    s.setdefault("rutina", {})
    s.setdefault("rutina_pool", {})
    s.setdefault("rutina_descartados", {})
    if _pos(s["rutina"].get(musculo, []), nombre) is None:
        s["rutina"].setdefault(musculo, []).append(nuevo)
        s["rutina_pool"].setdefault(musculo, list(bd_actual[musculo]))


def fecha_hoy(formato="%Y-%m-%d"):
    try:
        from datetime import datetime
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("Europe/Madrid")).strftime(formato)
    except Exception:
        return time.strftime(formato)


PDF_ANCHO, PDF_ALTO = 1240, 1754  # A4 a 150 puntos por pulgada
PDF_COLOR_ACENTO = (214, 40, 57)
PDF_COLOR_TEXTO = (28, 28, 28)
PDF_COLOR_GRIS = (120, 120, 120)
PDF_COLOR_FONDO_FOTO = (233, 239, 239)


def _fuente(tam, negrita=False):
    nombre = "DejaVuSans-Bold.ttf" if negrita else "DejaVuSans.ttf"
    try:
        base = os.path.dirname(os.path.abspath(__file__))
    except NameError:
        base = os.getcwd()
    for ruta in (
        os.path.join(base, "fuentes", nombre),
        f"/usr/share/fonts/truetype/dejavu/{nombre}",
        f"/usr/share/fonts/dejavu/{nombre}",
    ):
        if os.path.exists(ruta):
            try:
                return ImageFont.truetype(ruta, tam)
            except OSError:
                pass
    return ImageFont.load_default(size=tam)


@st.cache_data(ttl=3600, show_spinner=False)
def bytes_imagen(ruta):
    """Descarga los bytes de la foto de un ejercicio (None si no se puede)."""
    if not ruta:
        return None
    try:
        if os.path.exists(ruta):
            with open(ruta, "rb") as f:
                return f.read()
        headers = {"User-Agent": "GymFit-App"}
        if ruta.startswith("http"):
            url = ruta
        elif GITHUB_TOKEN:
            url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{urllib.parse.quote(ruta)}?ref={DATA_BRANCH}"
            headers.update({"Authorization": f"Bearer {GITHUB_TOKEN}", "Accept": "application/vnd.github.raw+json"})
        else:
            url = f"https://raw.githubusercontent.com/{GITHUB_REPO}/{DATA_BRANCH}/{urllib.parse.quote(ruta)}"
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=20) as r:
            return r.read()
    except Exception:
        return None


def _partir_texto(texto, fuente, ancho_max, max_lineas=2):
    palabras, lineas, actual = texto.split(), [], ""
    for p in palabras:
        prueba = f"{actual} {p}".strip()
        if fuente.getlength(prueba) <= ancho_max or not actual:
            actual = prueba
        else:
            lineas.append(actual)
            actual = p
    lineas.append(actual)
    if len(lineas) > max_lineas:
        lineas = lineas[:max_lineas]
        while lineas[-1] and fuente.getlength(lineas[-1] + "…") > ancho_max:
            lineas[-1] = lineas[-1][:-1]
        lineas[-1] += "…"
    return lineas


def generar_pdf(rutina):
    """Crea un PDF (A4) con la rutina: músculo, nombre del ejercicio y su foto. Devuelve los bytes."""
    M, SEP = 70, 40
    ANCHO_CELDA = (PDF_ANCHO - 2 * M - SEP) // 2
    ALTO_FOTO = round(ANCHO_CELDA * 768 / 1408)
    ALTO_TITULO = 78
    ALTO_CELDA = ALTO_TITULO + ALTO_FOTO + 36
    ALTO_CABECERA_MUSCULO = 84
    LIMITE = PDF_ALTO - M - 30

    f_titulo, f_fecha = _fuente(54, True), _fuente(26)
    f_musculo, f_ej, f_peq = _fuente(34, True), _fuente(27, True), _fuente(22)

    paginas = []

    def nueva_pagina():
        im = Image.new("RGB", (PDF_ANCHO, PDF_ALTO), (255, 255, 255))
        paginas.append(im)
        return im, ImageDraw.Draw(im)

    pag, d = nueva_pagina()
    d.text((M, M), "Mi rutina de gimnasio", font=f_titulo, fill=PDF_COLOR_TEXTO)
    d.text((M, M + 74), fecha_hoy("%d/%m/%Y"), font=f_fecha, fill=PDF_COLOR_GRIS)
    d.rectangle((M, M + 118, PDF_ANCHO - M, M + 123), fill=PDF_COLOR_ACENTO)
    y = M + 160

    def cabecera_musculo(texto):
        d.rounded_rectangle((M, y, PDF_ANCHO - M, y + 64), radius=10, fill=PDF_COLOR_ACENTO)
        d.text((M + 24, y + 12), texto.upper(), font=f_musculo, fill=(255, 255, 255))

    for musculo, ejs in rutina.items():
        filas = [ejs[i:i + 2] for i in range(0, len(ejs), 2)]
        for r, fila in enumerate(filas):
            nueva = False
            necesario = ALTO_CELDA + (ALTO_CABECERA_MUSCULO if r == 0 else 0)
            if y + necesario > LIMITE and y > M + 200:
                pag, d = nueva_pagina()
                y, nueva = M, True
            if r == 0:
                cabecera_musculo(musculo)
                y += ALTO_CABECERA_MUSCULO
            elif nueva:
                cabecera_musculo(f"{musculo} (continuación)")
                y += ALTO_CABECERA_MUSCULO
            for c, ej in enumerate(fila):
                x = M + c * (ANCHO_CELDA + SEP)
                n = r * 2 + c + 1
                lineas = _partir_texto(f"{n}. {ej['nombre']}", f_ej, ANCHO_CELDA)
                for k, linea in enumerate(lineas):
                    d.text((x, y + k * 34), linea, font=f_ej, fill=PDF_COLOR_TEXTO)
                yf = y + ALTO_TITULO
                datos = bytes_imagen(ej.get("imagen", ""))
                foto = None
                if datos:
                    try:
                        foto = ImageOps.exif_transpose(Image.open(io.BytesIO(datos))).convert("RGB")
                    except Exception:
                        foto = None
                caja = Image.new("RGB", (ANCHO_CELDA, ALTO_FOTO), PDF_COLOR_FONDO_FOTO)
                if foto:
                    foto.thumbnail((ANCHO_CELDA, ALTO_FOTO), Image.LANCZOS)
                    caja.paste(foto, ((ANCHO_CELDA - foto.width) // 2, (ALTO_FOTO - foto.height) // 2))
                pag.paste(caja, (x, yf))
                if not foto:
                    txt = "(sin foto)"
                    d.text((x + (ANCHO_CELDA - f_peq.getlength(txt)) / 2, yf + ALTO_FOTO / 2 - 12), txt, font=f_peq, fill=PDF_COLOR_GRIS)
                d.rectangle((x, yf, x + ANCHO_CELDA - 1, yf + ALTO_FOTO - 1), outline=(205, 210, 210), width=2)
            y += ALTO_CELDA
        y += 14

    total = len(paginas)
    for i, p in enumerate(paginas, 1):
        txt = f"Página {i} de {total}"
        ImageDraw.Draw(p).text((PDF_ANCHO - M - f_peq.getlength(txt), PDF_ALTO - M + 10), txt, font=f_peq, fill=PDF_COLOR_GRIS)

    buf = io.BytesIO()
    paginas[0].save(buf, format="PDF", resolution=150.0, save_all=True, append_images=paginas[1:], quality=90)
    return buf.getvalue()


st.set_page_config(page_title="Mi Biblioteca de Gimnasio", page_icon="🏋️", layout="wide")

# --- IMAGEN DE FONDO ---
# La imagen está en imagenes/fondo.jpg y se ve ENTERA, pegada a la derecha de la pantalla.
# Oscuridad de la capa (0 = nada, 1 = negro total). Sube o baja para ajustar.
OSCURIDAD_FONDO = 0.30
OSCURIDAD_FONDO_MOVIL = 0.60
URL_FONDO = f"https://raw.githubusercontent.com/{GITHUB_REPO}/{GITHUB_BRANCH}/imagenes/fondo.jpg"

st.markdown(
    f"""
    <style>
    .stApp {{
        background-color: #0b0b0b;
        background-image:
            linear-gradient(rgba(0,0,0,{OSCURIDAD_FONDO}), rgba(0,0,0,{OSCURIDAD_FONDO})),
            linear-gradient(to right, #0b0b0b, rgba(11,11,11,0)),
            url("{URL_FONDO}");
        background-size: cover, 20vh 100%, contain;
        background-position: center, right 63.4vh top, right center;
        background-repeat: no-repeat;
        background-attachment: fixed;
    }}
    @media (max-width: 800px) {{
        .stApp {{
            background-image:
                linear-gradient(rgba(0,0,0,{OSCURIDAD_FONDO_MOVIL}), rgba(0,0,0,{OSCURIDAD_FONDO_MOVIL})),
                url("{URL_FONDO}");
            background-size: cover, contain;
            background-position: center, center top;
        }}
    }}
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("Mi Biblioteca de Gimnasio")

bd, bd_ok = cargar_bd()
if not bd_ok:
    st.warning("No se ha podido leer la biblioteca actualizada desde GitHub. Se muestra una copia que puede estar desactualizada.")

tab_ver, tab_rutina, tab_admin = st.tabs([
    "📋 Ver biblioteca",
    "🎯 Generar rutina",
    "➕ Administrar ejercicios",
])

with tab_ver:
    st.subheader("Biblioteca de Ejercicios")
    if not bd:
        st.info("No hay ejercicios registrados todavía.")
    else:
        busqueda = st.text_input("🔍 Buscar ejercicio", placeholder="Ej: press, polea, flexiones...").strip().lower()
        encontrados = 0
        for musculo, ejercicios in bd.items():
            visibles = [e for e in ejercicios if busqueda in e["nombre"].lower()]
            if not visibles:
                continue
            encontrados += len(visibles)
            with st.expander(f"{musculo.upper()} — ({len(visibles)} ejercicios)", expanded=bool(busqueda)):
                for i, ej in enumerate(visibles):
                    if i > 0:
                        st.divider()
                    st.markdown(f"### {ej['nombre']}")
                    url = obtener_url_imagen(ej.get("imagen", ""))
                    if url:
                        st.image(url, width=ANCHO_FOTO)
                    mostrar_info(ej)
        if busqueda and encontrados == 0:
            st.info("No se ha encontrado ningún ejercicio con ese nombre.")

with tab_rutina:
    st.subheader("Generador de Rutina")
    if not bd:
        st.warning("Añade ejercicios primero para generar una rutina.")
    else:
        seleccion = {}
        for musculo, ejercicios in bd.items():
            if ejercicios:
                seleccion[musculo] = st.slider(
                    f"Ejercicios de {musculo}", 0, len(ejercicios), min(2, len(ejercicios))
                )
        col_gen, col_vacia, _ = st.columns([1, 1, 2])
        if col_gen.button("Generar rutina"):
            st.session_state["rutina"] = {
                m: elegir_variado(bd[m], c) for m, c in seleccion.items() if c > 0
            }
            st.session_state["rutina_pool"] = {m: list(bd[m]) for m in st.session_state["rutina"]}
            st.session_state["rutina_descartados"] = {}
        if col_vacia.button("Rutina vacía", help="Empieza sin ejercicios y añade los que quieras a mano."):
            st.session_state["rutina"] = {}
            st.session_state["rutina_pool"] = {}
            st.session_state["rutina_descartados"] = {}

        rutina = st.session_state.get("rutina")
        if rutina is not None:
            with st.expander("➕ Añadir un ejercicio", expanded=True):
                musculo_add = st.selectbox("Músculo", list(bd.keys()), key="add_musculo")
                en_rut = {e["nombre"] for e in rutina.get(musculo_add, [])}
                disponibles = [e["nombre"] for e in bd[musculo_add] if e["nombre"] not in en_rut]
                if disponibles:
                    st.selectbox("Ejercicio (escribe para buscar)", disponibles, key="add_ejercicio")
                    st.button("Añadir a la rutina", key="add_btn", on_click=anadir_ejercicio)
                else:
                    st.caption("Ya has añadido todos los ejercicios de este músculo.")

        if rutina:
            st.caption(
                "Con los botones de cada ejercicio puedes subirlo, bajarlo o quitarlo. "
                "«Sustituir por otro» elige uno al azar del mismo músculo, o puedes elegir uno concreto."
            )
            firma = json.dumps({m: [e["nombre"] for e in ejs] for m, ejs in rutina.items()}, ensure_ascii=False)
            if st.button("📄 Crear PDF de la rutina"):
                with st.spinner("Creando el PDF con las fotos…"):
                    try:
                        st.session_state["pdf_rutina"] = {"firma": firma, "datos": generar_pdf(rutina)}
                    except Exception:
                        st.session_state.pop("pdf_rutina", None)
                        st.error("No se pudo crear el PDF. Inténtalo de nuevo.")
            pdf_r = st.session_state.get("pdf_rutina")
            if pdf_r and pdf_r["firma"] == firma:
                st.download_button(
                    "⬇️ Descargar PDF",
                    data=pdf_r["datos"],
                    file_name=f"rutina-{fecha_hoy()}.pdf",
                    mime="application/pdf",
                )
            elif pdf_r:
                st.caption("Has cambiado la rutina: vuelve a pulsar «Crear PDF» para que incluya los cambios.")
            for musculo, ejercicios_rutina in rutina.items():
                st.markdown(f"### {musculo}")
                pool = st.session_state["rutina_pool"].setdefault(musculo, list(bd.get(musculo, [])))
                en_rutina = {e["nombre"] for e in ejercicios_rutina}
                for i, ej in enumerate(ejercicios_rutina):
                    if i > 0:
                        st.divider()
                    st.markdown(f"#### {i + 1}. {ej['nombre']}")
                    url = obtener_url_imagen(ej.get("imagen", ""))
                    if url:
                        st.image(url, width=ANCHO_FOTO)
                    mostrar_info(ej)
                    k = f"{musculo}_{ej['nombre']}"
                    c_sube, c_baja, c_quita, c_sust = st.columns([1, 1, 1, 3])
                    c_sube.button("⬆️", key=f"sube_{k}", on_click=mover_ejercicio, args=(musculo, ej["nombre"], -1),
                                  disabled=i == 0, help="Subir")
                    c_baja.button("⬇️", key=f"baja_{k}", on_click=mover_ejercicio, args=(musculo, ej["nombre"], 1),
                                  disabled=i == len(ejercicios_rutina) - 1, help="Bajar")
                    c_quita.button("🗑️", key=f"quita_{k}", on_click=quitar_ejercicio, args=(musculo, ej["nombre"]),
                                   help="Quitar de la rutina")
                    otros = [e["nombre"] for e in pool if e["nombre"] not in en_rutina]
                    c_sust.button(
                        "🔄 Sustituir por otro",
                        key=f"sust_{k}",
                        on_click=sustituir_ejercicio,
                        args=(musculo, i),
                        disabled=not otros,
                        help=None if otros else "No quedan más ejercicios de este músculo para cambiar.",
                    )
                    if otros:
                        clave = f"cam_{k}"
                        st.selectbox(
                            "Cambiar por uno concreto", [ELEGIR_CONCRETO] + otros, key=clave,
                            label_visibility="collapsed", on_change=cambiar_ejercicio,
                            args=(musculo, ej["nombre"], clave),
                        )
        elif rutina is not None:
            st.info("Tu rutina está vacía. Añade ejercicios con «➕ Añadir un ejercicio».")

with tab_admin:
    st.subheader("Panel de Administración")
    pwd = st.text_input("Contraseña de administrador", type="password")
    if PASSWORD_ADMIN and pwd == PASSWORD_ADMIN:
        mostrar_aviso("general")

        bd, bd_ok = cargar_bd(forzar=True)  # el administrador siempre trabaja con los datos más recientes
        if not GITHUB_TOKEN:
            st.error(
                "Falta GITHUB_TOKEN en los Secrets de Streamlit. Sin él, los cambios no se guardarían "
                "de forma permanente, así que el panel está bloqueado."
            )
        elif not bd_ok:
            st.error(
                "No se ha podido leer la biblioteca desde GitHub (¿token caducado o sin permisos, o falta la rama "
                f"'{DATA_BRANCH}'?). Para no perder datos, el panel está bloqueado."
            )
        else:
            accion = st.radio(
                "¿Qué quieres hacer?",
                ["Añadir ejercicio", "Editar ejercicio", "Borrar ejercicio"],
                horizontal=True,
            )

            # ---------------- AÑADIR ----------------
            if accion == "Añadir ejercicio":
                musculos_existentes = list(bd.keys())
                opcion_musculo = st.selectbox("Grupo muscular", musculos_existentes + ["+ Crear nuevo grupo"])
                if opcion_musculo == "+ Crear nuevo grupo":
                    musculo = st.text_input("Nombre del nuevo grupo muscular (ej: Espalda)").strip()
                    musculo = musculo[:1].upper() + musculo[1:]
                    for existente in musculos_existentes:
                        if existente.lower() == musculo.lower():
                            musculo = existente
                else:
                    musculo = opcion_musculo

                with st.form("form_anadir", clear_on_submit=True):
                    nombre = st.text_input("Nombre del ejercicio")
                    imagen_subida = st.file_uploader("Imagen o GIF del ejercicio", type=["png", "jpg", "jpeg", "webp", "gif"])
                    info_sirve = st.text_area("ℹ️ Para qué sirve (opcional)", height=80).strip()
                    info_como = st.text_area("ℹ️ Cómo se hace (opcional)", height=100).strip()
                    enviar = st.form_submit_button("Guardar ejercicio")
                    mostrar_aviso("anadir")

                if enviar:
                    nombre = nombre.strip()
                    if not musculo or not nombre:
                        st.error("Rellena el grupo muscular y el nombre del ejercicio.")
                    elif existe_ejercicio(bd, musculo, nombre):
                        st.warning(f"'{nombre}' ya existe en {musculo}. No se ha añadido.")
                    else:
                        ruta_img = ""
                        if imagen_subida is not None:
                            ruta_img = guardar_imagen(imagen_subida)
                        if ruta_img is None:
                            st.error("No se pudo subir la imagen a GitHub. No se ha guardado nada.")
                        else:
                            nuevo = {"nombre": nombre, "imagen": ruta_img}
                            if info_sirve:
                                nuevo["sirve"] = info_sirve
                            if info_como:
                                nuevo["como"] = info_como
                            bd.setdefault(musculo, []).append(nuevo)
                            if guardar_bd(bd, f"Añadir ejercicio: {nombre}"):
                                aviso("success", f"✅ '{nombre}' guardado permanentemente en GitHub.", "anadir")
                                st.rerun()
                            else:
                                st.error("No se pudo guardar en GitHub. Inténtalo de nuevo.")

            # ---------------- EDITAR ----------------
            elif accion == "Editar ejercicio":
                if not bd:
                    st.info("No hay ejercicios para editar.")
                else:
                    musculo_ed = st.selectbox("Grupo muscular a editar", list(bd.keys()))
                    nombres_ed = [e["nombre"] for e in bd[musculo_ed]]
                    idx_ed = st.selectbox(
                        "Selecciona el ejercicio", range(len(nombres_ed)), format_func=lambda i: nombres_ed[i]
                    )
                    ej_actual = bd[musculo_ed][idx_ed]
                    clave = f"{musculo_ed}_{idx_ed}_{ej_actual['nombre']}"

                    nuevo_nombre = st.text_input("Nuevo nombre", value=ej_actual["nombre"], key=f"n_{clave}").strip()
                    nuevo_musculo = st.text_input("Grupo muscular", value=musculo_ed, key=f"m_{clave}").strip()
                    nueva_img = st.file_uploader(
                        "Cambiar imagen o GIF (opcional)", type=["png", "jpg", "jpeg", "webp", "gif"], key=f"i_{clave}"
                    )
                    nuevo_sirve = st.text_area(
                        "ℹ️ Para qué sirve", value=ej_actual.get("sirve", ""), height=80, key=f"s_{clave}"
                    ).strip()
                    nuevo_como = st.text_area(
                        "ℹ️ Cómo se hace", value=ej_actual.get("como", ""), height=100, key=f"c_{clave}"
                    ).strip()

                    guardar_cambios = st.button("Guardar cambios")
                    mostrar_aviso("editar")
                    if guardar_cambios:
                        mismo_grupo = nuevo_musculo == musculo_ed
                        if not nuevo_nombre or not nuevo_musculo:
                            st.error("El nombre y el grupo muscular no pueden estar vacíos.")
                        elif existe_ejercicio(bd, nuevo_musculo, nuevo_nombre, idx_ed if mismo_grupo else None):
                            st.warning(f"'{nuevo_nombre}' ya existe en {nuevo_musculo}.")
                        else:
                            ruta_antigua = ej_actual.get("imagen", "")
                            ruta_img = ruta_antigua
                            if nueva_img is not None:
                                ruta_img = guardar_imagen(nueva_img)
                            if ruta_img is None:
                                st.error("No se pudo subir la imagen a GitHub. No se ha guardado nada.")
                            else:
                                item = {**ej_actual, "nombre": nuevo_nombre, "imagen": ruta_img}
                                for campo, valor in (("sirve", nuevo_sirve), ("como", nuevo_como)):
                                    if valor:
                                        item[campo] = valor
                                    else:
                                        item.pop(campo, None)
                                if mismo_grupo:
                                    bd[musculo_ed][idx_ed] = item
                                else:
                                    bd[musculo_ed].pop(idx_ed)
                                    if not bd[musculo_ed]:
                                        del bd[musculo_ed]
                                    bd.setdefault(nuevo_musculo, []).append(item)
                                if guardar_bd(bd, f"Editar ejercicio: {nuevo_nombre}"):
                                    if ruta_img != ruta_antigua:
                                        borrar_imagen_si_sobra(bd, ruta_antigua)
                                    aviso("success", "✅ Cambios guardados permanentemente en GitHub.", "editar")
                                    st.rerun()
                                else:
                                    st.error("No se pudo guardar en GitHub. Inténtalo de nuevo.")

            # ---------------- BORRAR ----------------
            elif accion == "Borrar ejercicio":
                if not bd:
                    st.info("No hay ejercicios para borrar.")
                else:
                    musculo_del = st.selectbox("Grupo muscular", list(bd.keys()))
                    nombres_del = [e["nombre"] for e in bd[musculo_del]]
                    idx_del = st.selectbox(
                        "Ejercicio a eliminar", range(len(nombres_del)), format_func=lambda i: nombres_del[i]
                    )
                    seguro = st.checkbox("Sí, quiero eliminarlo definitivamente")
                    eliminar = st.button("Eliminar definitivamente", disabled=not seguro)
                    mostrar_aviso("borrar")
                    if eliminar:
                        ej_borrado = bd[musculo_del].pop(idx_del)
                        if not bd[musculo_del]:
                            del bd[musculo_del]
                        if guardar_bd(bd, f"Borrar ejercicio: {ej_borrado['nombre']}"):
                            borrar_imagen_si_sobra(bd, ej_borrado.get("imagen", ""))
                            aviso("success", f"✅ '{ej_borrado['nombre']}' eliminado de GitHub.", "borrar")
                            st.rerun()
                        else:
                            st.error("No se pudo guardar en GitHub. Inténtalo de nuevo.")
    elif pwd:
        st.error("Contraseña incorrecta.")
