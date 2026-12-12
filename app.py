import json
import os
import random
import streamlit as st

ARCHIVO_BD = "biblioteca.json"
CARPETA_IMAGENES = "imagenes"
PASSWORD_ADMIN = "47392954-Mm"

URL_IMAGEN_CR7 = "https://github.com/IsraelRM20/gimnasio-app/blob/main/Zancada%20intensa%20con%20mancuernas.png?raw=true"


def cargar_bd():
    if not os.path.exists(ARCHIVO_BD):
        return {}
    with open(ARCHIVO_BD, "r", encoding="utf-8") as f:
        try:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
        except json.JSONDecodeError:
            return {}


def guardar_bd(bd):
    with open(ARCHIVO_BD, "w", encoding="utf-8") as f:
        json.dump(bd, f, ensure_ascii=False, indent=4)


def normalizar_ejercicio(nombre):
    palabras = sorted(nombre.lower().strip().split())
    return " ".join(palabras)


def obtener_nombre(item):
    return item.get("nombre", "") if isinstance(item, dict) else str(item)


def obtener_imagen(item):
    return item.get("imagen", "") if isinstance(item, dict) else ""


def guardar_imagen_subida(archivo_imagen):
    ruta_archivo = os.path.join(CARPETA_IMAGENES, archivo_imagen.name)
    with open(ruta_archivo, "wb") as f:
        f.write(archivo_imagen.getbuffer())
    return ruta_archivo


os.makedirs(CARPETA_IMAGENES, exist_ok=True)

st.set_page_config(page_title="GymFit - Disciplina > Motivación", layout="wide")

with st.sidebar:
    st.image(URL_IMAGEN_CR7, use_container_width=True)
    st.markdown("<h3 style='text-align: center; color: #ffffff;'>Disciplina > Motivación</h3>", unsafe_allow_html=True)
    st.markdown("---")
    st.markdown("<p style='text-align: center; color: #aaa; font-size: 0.9rem;'>Tu biblioteca privada de entrenamiento.</p>", unsafe_allow_html=True)

st.title("Mi Biblioteca de Gimnasio")

tab1, tab2, tab3 = st.tabs(["📋 Ver biblioteca", "🎯 Generar rutina", "➕ Administrar ejercicios"])
bd = cargar_bd()

with tab1:
    st.markdown("### Biblioteca de Ejercicios")
    if not bd:
        st.info("La biblioteca está vacía. Añade ejercicios desde la administración.")
    else:
        for m, ejs in bd.items():
            with st.expander(f"{m.upper()} — ({len(ejs)} ejercicios)"):
                for e in ejs:
                    nombre = obtener_nombre(e)
                    img_path = obtener_imagen(e)
                    st.markdown(f"**{nombre}**")
                    if img_path:
                        if img_path.startswith("http") or os.path.exists(img_path):
                            st.image(img_path, width=350)
                        else:
                            st.write("(Imagen no encontrada)")
                    st.divider()

with tab2:
    st.markdown("### Generador de Rutinas")
    if not bd:
        st.info("Añade ejercicios primero.")
    else:
        sel = st.multiselect("¿Qué grupos musculares entrenas hoy?", list(bd.keys()))
        if sel:
            max_ej = max(len(bd[m]) for m in sel if len(bd[m]) > 0)
            num = st.slider("Ejercicios por grupo muscular", 1, min(10, max(1, max_ej)), min(3, max(1, max_ej)))
        else:
            num = 3

        if st.button("Generar Rutina Óptima"):
            if sel:
                for m in sel:
                    if not bd[m]:
                        continue
                    st.markdown(f"#### ⚡ {m.upper()}")
                    ej_list = random.sample(bd[m], min(num, len(bd[m])))
                    for i, e in enumerate(ej_list, 1):
                        nombre = obtener_nombre(e)
                        img_path = obtener_imagen(e)
                        st.write(f"**{i}. {nombre}**")
                        if img_path:
                            if img_path.startswith("http") or os.path.exists(img_path):
                                st.image(img_path, width=300)
            else:
                st.warning("Selecciona al menos un músculo.")

with tab3:
    st.markdown("### Zona de Administración")
    password = st.text_input("Introduce la contraseña de administrador:", type="password")

    if password == PASSWORD_ADMIN:
        st.success("Acceso autorizado.")

        # --- 1. AÑADIR EJERCICIOS ---
        st.markdown("#### ➕ Añadir nuevos ejercicios")
        musculo = st.text_input("Grupo Muscular (ej: Pecho, Espalda):").strip().capitalize()
        ejercicios_texto = st.text_area("Ejercicios (uno por línea):")
        archivo_imagen = st.file_uploader(
            "Sube la imagen del ejercicio (opcional):",
            type=["jpg", "png", "jpeg"],
            key="uploader_nuevo"
        )

        if st.button("Guardar en la Base de Datos"):
            if musculo and ejercicios_texto:
                if musculo not in bd:
                    bd[musculo] = []

                ruta_imagen_guardada = ""
                if archivo_imagen is not None:
                    ruta_imagen_guardada = guardar_imagen_subida(archivo_imagen)

                nuevos = [e.strip() for e in ejercicios_texto.split("\n") if e.strip()]
                agregados = 0
                omitidos = 0

                existentes_normalizados = [normalizar_ejercicio(obtener_nombre(e)) for e in bd[musculo]]

                for ej in nuevos:
                    ej_norm = normalizar_ejercicio(ej)
                    if ej_norm not in existentes_normalizados:
                        bd[musculo].append({"nombre": ej, "imagen": ruta_imagen_guardada})
                        existentes_normalizados.append(ej_norm)
                        agregados += 1
                    else:
                        omitidos += 1

                guardar_bd(bd)
                st.success(f"¡Éxito! {agregados} ejercicios añadidos, {omitidos} omitidos por duplicados.")
                st.rerun()
            else:
                st.warning("Por favor, rellena el grupo muscular y los ejercicios.")

        st.divider()

        # --- 2. EDITAR EJERCICIO EXISTENTE ---
        st.markdown("#### ✏️ Editar ejercicio existente")
        musculos_disponibles = [m for m, ejs in bd.items() if ejs]
        if not musculos_disponibles:
            st.info("No hay ejercicios disponibles para editar.")
        else:
            musc_edit = st.selectbox("Selecciona el grupo muscular", musculos_disponibles, key="edit_musc")
            lista_ej_edit = bd[musc_edit]
            indices_edit = list(range(len(lista_ej_edit)))
            idx_edit = st.selectbox(
                "Selecciona el ejercicio a editar",
                indices_edit,
                format_func=lambda i: obtener_nombre(lista_ej_edit[i]),
                key="edit_ej"
            )

            item_actual = lista_ej_edit[idx_edit]
            nombre_actual = obtener_nombre(item_actual)
            imagen_actual = obtener_imagen(item_actual)

            nuevo_nombre = st.text_input("Nuevo nombre del ejercicio", value=nombre_actual, key="edit_nombre").strip()
            nuevo_musculo = st.text_input("Grupo muscular", value=musc_edit, key="edit_nuevo_musc").strip().capitalize()
            nueva_imagen_file = st.file_uploader(
                "Cambiar imagen (opcional; si no subes nada, se mantiene la actual)",
                type=["jpg", "png", "jpeg"],
                key="uploader_editar"
            )

            if imagen_actual:
                st.caption(f"Imagen actual: `{imagen_actual}`")

            if st.button("Guardar cambios del ejercicio"):
                if nuevo_nombre and nuevo_musculo:
                    ruta_final = imagen_actual
                    if nueva_imagen_file is not None:
                        ruta_final = guardar_imagen_subida(nueva_imagen_file)

                    item_actualizado = {"nombre": nuevo_nombre, "imagen": ruta_final}

                    # Quitar de su posición anterior
                    bd[musc_edit].pop(idx_edit)
                    if not bd[musc_edit]:
                        del bd[musc_edit]

                    # Añadir al grupo muscular destino
                    if nuevo_musculo not in bd:
                        bd[nuevo_musculo] = []
                    bd[nuevo_musculo].append(item_actualizado)

                    guardar_bd(bd)
                    st.success("Ejercicio actualizado correctamente.")
                    st.rerun()
                else:
                    st.warning("El nombre y el grupo muscular no pueden estar vacíos.")

        st.divider()

        # --- 3. BORRAR EJERCICIO ---
        st.markdown("#### 🗑️ Borrar ejercicio")
        musculos_borrar = [m for m, ejs in bd.items() if ejs]
        if not musculos_borrar:
            st.info("No hay ejercicios disponibles para borrar.")
        else:
            musc_del = st.selectbox("Selecciona el grupo muscular", musculos_borrar, key="del_musc")
            lista_ej_del = bd[musc_del]
            indices_del = list(range(len(lista_ej_del)))
            idx_del = st.selectbox(
                "Selecciona el ejercicio a eliminar",
                indices_del,
                format_func=lambda i: obtener_nombre(lista_ej_del[i]),
                key="del_ej"
            )
            confirmar_borrado = st.checkbox("Confirmo que quiero eliminar este ejercicio", key="confirm_del")

            if st.button("Eliminar ejercicio"):
                if confirmar_borrado:
                    eliminado = bd[musc_del].pop(idx_del)
                    if not bd[musc_del]:
                        del bd[musc_del]
                    guardar_bd(bd)
                    st.success(f"Ejercicio '{obtener_nombre(eliminado)}' eliminado.")
                    st.rerun()
                else:
                    st.warning("Marca la casilla de confirmación antes de eliminar.")

    elif password:
        st.error("Contraseña incorrecta.")
    else:
        st.info("Introduce tu contraseña para desbloquear el panel de administración.")
