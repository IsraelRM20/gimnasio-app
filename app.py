import base64
import json
import os
import random
import urllib.error
import urllib.parse
import urllib.request
import streamlit as st

ARCHIVO_BD = "biblioteca.json"
CARPETA_IMAGENES = "imagenes"
PASSWORD_ADMIN = st.secrets.get("ADMIN_PASSWORD", "")

GITHUB_TOKEN = st.secrets.get("GITHUB_TOKEN", "")
GITHUB_REPO = st.secrets.get("GITHUB_REPO", "IsraelRM20/gimnasio-app")
GITHUB_BRANCH = st.secrets.get("GITHUB_BRANCH", "main")


def github_api(ruta, metodo="GET", payload=None):
    if not GITHUB_TOKEN:
        return None
    url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{urllib.parse.quote(ruta)}"
    if metodo == "GET":
        url += f"?ref={GITHUB_BRANCH}"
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
        "branch": GITHUB_BRANCH,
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
        "branch": GITHUB_BRANCH,
    }
    return github_api(ruta_repo, "DELETE", payload) is not None


def cargar_bd():
    if GITHUB_TOKEN:
        datos_gh = github_api(ARCHIVO_BD, "GET")
        if datos_gh and "content" in datos_gh:
            contenido = base64.b64decode(datos_gh["content"]).decode("utf-8")
            return json.loads(contenido)
    if not os.path.exists(ARCHIVO_BD):
        return {}
    with open(ARCHIVO_BD, "r", encoding="utf-8") as f:
        return json.load(f)


def guardar_bd(bd, mensaje="Actualizar biblioteca.json desde la web"):
    contenido_str = json.dumps(bd, indent=4, ensure_ascii=False)
    with open(ARCHIVO_BD, "w", encoding="utf-8") as f:
        f.write(contenido_str)
    if GITHUB_TOKEN:
        return subir_archivo_github(ARCHIVO_BD, contenido_str.encode("utf-8"), mensaje)
    return True


def obtener_url_imagen(ruta_img):
    if not ruta_img:
        return None
    if ruta_img.startswith("http"):
        return ruta_img
    if os.path.exists(ruta_img):
        return ruta_img
    return f"https://raw.githubusercontent.com/{GITHUB_REPO}/{GITHUB_BRANCH}/{urllib.parse.quote(ruta_img)}"


st.set_page_config(page_title="Mi Biblioteca de Gimnasio", page_icon="🏋️", layout="wide")
# --- IMAGEN DE FONDO ---
# La imagen está en imagenes/fondo.jpg
# Oscuridad de la capa (0 = nada, 1 = negro total). Sube o baja para ajustar.
OSCURIDAD_FONDO = 0.55
URL_FONDO = f"https://raw.githubusercontent.com/{GITHUB_REPO}/{GITHUB_BRANCH}/imagenes/fondo.jpg"

st.markdown(
    f"""
    <style>
    .stApp {{
        background-image: linear-gradient(rgba(0,0,0,{OSCURIDAD_FONDO}), rgba(0,0,0,{OSCURIDAD_FONDO})), url("{URL_FONDO}");
        background-size: cover;
        background-position: center 20%;
        background-attachment: fixed;
    }}
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("Mi Biblioteca de Gimnasio")

bd = cargar_bd()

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
        for musculo, ejercicios in bd.items():
            with st.expander(f"{musculo.upper()} — ({len(ejercicios)} ejercicios)"):
                cols = st.columns(3)
                for i, ej in enumerate(ejercicios):
                    with cols[i % 3]:
                        st.markdown(f"**{ej['nombre']}**")
                        url = obtener_url_imagen(ej.get("imagen", ""))
                        if url:
                            st.image(url, use_container_width=True)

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
            for musculo, cantidad in seleccion.items():
                if cantidad > 0:
                    st.markdown(f"### {musculo}")
                    elegidos = random.sample(bd[musculo], cantidad)
                    cols = st.columns(min(3, cantidad))
                    for i, ej in enumerate(elegidos):
                        with cols[i % 3]:
                            st.markdown(f"**{ej['nombre']}**")
                            url = obtener_url_imagen(ej.get("imagen", ""))
                            if url:
                                st.image(url, use_container_width=True)

with tab_admin:
    st.subheader("Panel de Administración")
    pwd = st.text_input("Contraseña de administrador", type="password")
    if PASSWORD_ADMIN and pwd == PASSWORD_ADMIN:
        accion = st.radio("¿Qué quieres hacer?", ["Añadir ejercicio", "Editar ejercicio", "Borrar ejercicio"], horizontal=True)

        if accion == "Añadir ejercicio":
            musculos_existentes = list(bd.keys())
            opcion_musculo = st.selectbox("Grupo muscular", musculos_existentes + ["+ Crear nuevo grupo"])
            if opcion_musculo == "+ Crear nuevo grupo":
                musculo = st.text_input("Nombre del nuevo grupo muscular (ej: Espalda)").strip()
            else:
                musculo = opcion_musculo
            nombre = st.text_input("Nombre del ejercicio").strip()
            imagen_subida = st.file_uploader("Imagen del ejercicio", type=["png", "jpg", "jpeg", "webp"])

            if st.button("Guardar ejercicio"):
                if not musculo or not nombre:
                    st.error("Rellena el grupo muscular y el nombre del ejercicio.")
                else:
                    ruta_img = ""
                    if imagen_subida is not None:
                        os.makedirs(CARPETA_IMAGENES, exist_ok=True)
                        ruta_img = f"{CARPETA_IMAGENES}/{imagen_subida.name}"
                        bytes_img = imagen_subida.getvalue()
                        with open(ruta_img, "wb") as f:
                            f.write(bytes_img)
                        if GITHUB_TOKEN:
                            subir_archivo_github(ruta_img, bytes_img, f"Subir imagen {imagen_subida.name}")
                    bd.setdefault(musculo, []).append({"nombre": nombre, "imagen": ruta_img})
                    if guardar_bd(bd, f"Añadir ejercicio: {nombre}"):
                        st.success(f"Ejercicio '{nombre}' guardado permanentemente en GitHub.")
                        st.rerun()

        elif accion == "Editar ejercicio":
            if not bd:
                st.info("No hay ejercicios para editar.")
            else:
                musculo_ed = st.selectbox("Grupo muscular a editar", list(bd.keys()))
                nombres_ed = [e["nombre"] for e in bd[musculo_ed]]
                idx_ed = st.selectbox("Selecciona el ejercicio", range(len(nombres_ed)), format_func=lambda i: nombres_ed[i])
                ej_actual = bd[musculo_ed][idx_ed]

                nuevo_nombre = st.text_input("Nuevo nombre", value=ej_actual["nombre"]).strip()
                nuevo_musculo = st.text_input("Grupo muscular", value=musculo_ed).strip()
                nueva_img = st.file_uploader("Cambiar imagen (opcional)", type=["png", "jpg", "jpeg", "webp"])

                if st.button("Guardar cambios"):
                    ruta_img = ej_actual.get("imagen", "")
                    if nueva_img is not None:
                        os.makedirs(CARPETA_IMAGENES, exist_ok=True)
                        ruta_img = f"{CARPETA_IMAGENES}/{nueva_img.name}"
                        bytes_img = nueva_img.getvalue()
                        with open(ruta_img, "wb") as f:
                            f.write(bytes_img)
                        if GITHUB_TOKEN:
                            subir_archivo_github(ruta_img, bytes_img, f"Actualizar imagen {nueva_img.name}")
                    bd[musculo_ed].pop(idx_ed)
                    if not bd[musculo_ed]:
                        del bd[musculo_ed]
                    bd.setdefault(nuevo_musculo, []).append({"nombre": nuevo_nombre, "imagen": ruta_img})
                    if guardar_bd(bd, f"Editar ejercicio: {nuevo_nombre}"):
                        st.success("Cambios guardados permanentemente en GitHub.")
                        st.rerun()

        elif accion == "Borrar ejercicio":
            if not bd:
                st.info("No hay ejercicios para borrar.")
            else:
                musculo_del = st.selectbox("Grupo muscular", list(bd.keys()))
                nombres_del = [e["nombre"] for e in bd[musculo_del]]
                idx_del = st.selectbox("Ejercicio a eliminar", range(len(nombres_del)), format_func=lambda i: nombres_del[i])
                if st.button("Eliminar definitivamente"):
                    ej_borrado = bd[musculo_del].pop(idx_del)
                    if not bd[musculo_del]:
                        del bd[musculo_del]
                    ruta_img_del = ej_borrado.get("imagen", "")
                    if ruta_img_del and not ruta_img_del.startswith("http") and GITHUB_TOKEN:
                        borrar_archivo_github(ruta_img_del, f"Borrar imagen {ruta_img_del}")
                    if guardar_bd(bd, f"Borrar ejercicio: {ej_borrado['nombre']}"):
                        st.success(f"Ejercicio '{ej_borrado['nombre']}' eliminado de GitHub.")
                        st.rerun()
    elif pwd:
        st.error("Contraseña incorrecta.")
