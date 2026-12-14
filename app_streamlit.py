import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import streamlit as st
from pdf_color_converter import COLOR_PRESETS, convert_pdf_bytes, hex_to_rgb


st.set_page_config(
    page_title="Conversor de Negro a Color en PDF",
    page_icon="🎨",
    layout="centered",
)

st.title("Conversor de Negro a Color en PDF")
st.write(
    "Reemplaza texto, trazos, anotaciones e **imágenes negras** (firmas, sellos, logos) "
    "por el color que elijas."
)

uploaded_file = st.file_uploader("Sube tu archivo PDF", type=["pdf"])

col1, col2 = st.columns(2)
with col1:
    preset_choice = st.selectbox(
        "Color predefinido",
        list(COLOR_PRESETS.keys()) + ["Personalizado"],
    )

with col2:
    if preset_choice == "Personalizado":
        picked_hex = st.color_picker("Elige tu color", "#0C265C")
        target_rgb = hex_to_rgb(picked_hex)
        color_label = picked_hex.lstrip("#")
    else:
        target_rgb = COLOR_PRESETS[preset_choice]
        default_hex = "#{:02X}{:02X}{:02X}".format(*target_rgb)
        st.color_picker("Vista previa del color", default_hex, disabled=True)
        color_label = preset_choice.lower().replace(" ", "_")

with st.expander("Opciones avanzadas"):
    threshold = st.slider(
        "Sensibilidad para detectar negro/gris oscuro",
        min_value=0.05,
        max_value=0.60,
        value=0.28,
        step=0.02,
    )
    convert_images = st.checkbox("Convertir también imágenes negras incrustadas", value=True)

if uploaded_file is not None:
    if st.button("Convertir PDF", type="primary"):
        with st.spinner("Procesando PDF..."):
            try:
                converted_bytes = convert_pdf_bytes(
                    uploaded_file.getvalue(),
                    target_rgb=target_rgb,
                    threshold=threshold,
                    convert_images=convert_images,
                )
                base_name = os.path.splitext(uploaded_file.name)[0]
                out_name = f"{base_name}_{color_label}.pdf"

                st.success("¡PDF convertido correctamente!")
                st.download_button(
                    label="Descargar PDF convertido",
                    data=converted_bytes,
                    file_name=out_name,
                    mime="application/pdf",
                )
            except Exception as e:
                st.error(f"Ocurrió un error al procesar el PDF: {e}")
