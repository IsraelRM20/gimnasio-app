import base64
import io
import json
import os
import random
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import streamlit as st
from PIL import Image, ImageOps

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


def cargar_bd(forzar=False):
    """Devuelve (bd, ok). ok=False si no se pudo leer la versión real guardada en GitHub."""
    cache = st.session_state.get("bd_cache")
    if cache and not forzar and time.time() - cache["t"] < 60:
        return cache["bd"], cache["ok"]
    if not GITHUB_TOKEN:
        return leer_bd_local(), False
    datos_gh = github_api(ARCHIVO_BD, "GET")
    if datos_gh and "content" in datos_gh:
        bd = json.loads(base64.b64decode(datos_gh["content"]).decode("utf-8"))
        ok = True
    else:
        bd, ok = leer_bd_local(), False
    st.session_state["bd_cache"] = {"bd": bd, "ok": ok, "t": time.time()}
    return bd, ok


def guardar_bd(bd, mensaje="Actualizar biblioteca.json desde la web"):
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


def preparar_imagen(archivo):
    """Reduce la imagen a 1200px máx., la pasa a JPG y le da un nombre único."""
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
    base = re.sub(r"[^a-z0-9]+", "-", os.path.splitext(archivo.name)[0].lower()).strip("-")[:40] or "imagen"
    return f"{CARPETA_IMAGENES}/{base}-{int(time.time())}.jpg", buf.getvalue()


def guardar_imagen(archivo):
    ruta, datos = preparar_imagen(archivo)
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


def aviso(tipo, texto):
    st.session_state["aviso"] = (tipo, texto)


def obtener_url_imagen(ruta_img):
    if not ruta_img:
        return None
    if ruta_img.startswith("http"):
        return ruta_img
    if os.path.exists(ruta_img):
        return ruta_img
    return f"https://raw.githubusercontent.com/{GITHUB_REPO}/{DATA_BRANCH}/{urllib.parse.quote(ruta_img)}"


def sustituir_ejercicio(musculo, i):
    """Cambia el ejercicio nº i de la rutina por otro del mismo músculo.
    Evita los que ya están en la rutina y los que acabas de descartar (salvo que no quede otra opción)."""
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
        actual[i] = random.choice(nuevos)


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
        if st.button("Generar rutina aleatoria"):
            st.session_state["rutina"] = {
                m: random.sample(bd[m], c) for m, c in seleccion.items() if c > 0
            }
            st.session_state["rutina_pool"] = {m: list(bd[m]) for m in st.session_state["rutina"]}
            st.session_state["rutina_descartados"] = {}

        rutina = st.session_state.get("rutina")
        if rutina:
            st.caption("¿Un ejercicio no te convence? Pulsa «Sustituir por otro» y se cambia por otro del mismo músculo.")
            for musculo, ejercicios_rutina in rutina.items():
                st.markdown(f"### {musculo}")
                pool = st.session_state["rutina_pool"][musculo]
                for i, ej in enumerate(ejercicios_rutina):
                    if i > 0:
                        st.divider()
                    st.markdown(f"#### {i + 1}. {ej['nombre']}")
                    url = obtener_url_imagen(ej.get("imagen", ""))
                    if url:
                        st.image(url, width=ANCHO_FOTO)
                    en_rutina = {e["nombre"] for e in ejercicios_rutina}
                    hay_otros = any(e["nombre"] not in en_rutina for e in pool)
                    st.button(
                        "🔄 Sustituir por otro",
                        key=f"sust_{musculo}_{i}",
                        on_click=sustituir_ejercicio,
                        args=(musculo, i),
                        disabled=not hay_otros,
                        help=None if hay_otros else "No quedan más ejercicios de este músculo para cambiar.",
                    )

with tab_admin:
    st.subheader("Panel de Administración")
    pwd = st.text_input("Contraseña de administrador", type="password")
    if PASSWORD_ADMIN and pwd == PASSWORD_ADMIN:
        if "aviso" in st.session_state:
            tipo, texto = st.session_state.pop("aviso")
            getattr(st, tipo)(texto)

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
                    imagen_subida = st.file_uploader("Imagen del ejercicio", type=["png", "jpg", "jpeg", "webp"])
                    enviar = st.form_submit_button("Guardar ejercicio")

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
                            bd.setdefault(musculo, []).append({"nombre": nombre, "imagen": ruta_img})
                            if guardar_bd(bd, f"Añadir ejercicio: {nombre}"):
                                aviso("success", f"✅ '{nombre}' guardado permanentemente en GitHub.")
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
                        "Cambiar imagen (opcional)", type=["png", "jpg", "jpeg", "webp"], key=f"i_{clave}"
                    )

                    if st.button("Guardar cambios"):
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
                                item = {"nombre": nuevo_nombre, "imagen": ruta_img}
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
                                    aviso("success", "✅ Cambios guardados permanentemente en GitHub.")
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
                    if st.button("Eliminar definitivamente", disabled=not seguro):
                        ej_borrado = bd[musculo_del].pop(idx_del)
                        if not bd[musculo_del]:
                            del bd[musculo_del]
                        if guardar_bd(bd, f"Borrar ejercicio: {ej_borrado['nombre']}"):
                            borrar_imagen_si_sobra(bd, ej_borrado.get("imagen", ""))
                            aviso("success", f"✅ '{ej_borrado['nombre']}' eliminado de GitHub.")
                            st.rerun()
                        else:
                            st.error("No se pudo guardar en GitHub. Inténtalo de nuevo.")
    elif pwd:
        st.error("Contraseña incorrecta.")
