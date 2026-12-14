import io
import os
import re
import fitz  # PyMuPDF
from PIL import Image


COLOR_PRESETS = {
    "Azul oscuro": (12, 38, 92),
    "Azul rey": (0, 82, 204),
    "Verde": (20, 120, 50),
    "Amarillo": (210, 165, 0),
    "Rojo": (185, 28, 28),
    "Morado": (107, 33, 168),
    "Naranja": (217, 95, 2),
}


def hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    """Convierte un color hexadecimal (#RRGGBB o RRGGBB) a tupla RGB (0-255)."""
    cleaned = hex_color.strip().lstrip("#")
    if len(cleaned) != 6:
        raise ValueError("El color hexadecimal debe tener 6 caracteres, por ejemplo #0C265C.")
    return tuple(int(cleaned[i : i + 2], 16) for i in (0, 2, 4))


def is_dark_color(color_tuple, threshold: float = 0.28) -> bool:
    """Determina si una tupla de color (Gris, RGB o CMYK) representa negro o gris muy oscuro."""
    if not color_tuple:
        return False
    if len(color_tuple) == 1:
        return color_tuple[0] < threshold
    if len(color_tuple) == 3:
        return max(color_tuple) < threshold
    if len(color_tuple) == 4:
        c, m, y, k = color_tuple
        return k > (1.0 - threshold) and max(c, m, y) < 0.35
    return False


def replace_black_in_content_stream(
    stream_bytes: bytes, target_rgb_norm: tuple[float, float, float], threshold: float = 0.28
) -> bytes:
    """Reemplaza operadores de color negro/gris oscuro en el flujo PDF por el color RGB objetivo."""
    target_str = f"{target_rgb_norm[0]:.4f} {target_rgb_norm[1]:.4f} {target_rgb_norm[2]:.4f}"
    text = stream_bytes.decode("latin1")

    def repl_gray(match):
        val = float(match.group(1))
        op = match.group(2)
        if val < threshold:
            new_op = "rg" if op == "g" else "RG"
            return f"{target_str} {new_op}"
        return match.group(0)

    text = re.sub(r"(?<![\d.])([0-9]*\.?[0-9]+)\s+([gG])(?=\s|$)", repl_gray, text)

    def repl_rgb(match):
        r, g, b = float(match.group(1)), float(match.group(2)), float(match.group(3))
        op = match.group(4)
        if max(r, g, b) < threshold:
            return f"{target_str} {op}"
        return match.group(0)

    text = re.sub(
        r"(?<![\d.])([0-9]*\.?[0-9]+)\s+([0-9]*\.?[0-9]+)\s+([0-9]*\.?[0-9]+)\s+(rg|RG)(?=\s|$)",
        repl_rgb,
        text,
    )

    def repl_cmyk(match):
        c, m, y, k = (
            float(match.group(1)),
            float(match.group(2)),
            float(match.group(3)),
            float(match.group(4)),
        )
        op = match.group(5)
        if k > (1.0 - threshold) and max(c, m, y) < 0.35:
            new_op = "rg" if op == "k" else "RG"
            return f"{target_str} {new_op}"
        return match.group(0)

    text = re.sub(
        r"(?<![\d.])([0-9]*\.?[0-9]+)\s+([0-9]*\.?[0-9]+)\s+([0-9]*\.?[0-9]+)\s+([0-9]*\.?[0-9]+)\s+([kK])(?=\s|$)",
        repl_cmyk,
        text,
    )

    return text.encode("latin1")


def _recolor_image_bytes(
    image_bytes: bytes, target_rgb: tuple[int, int, int], threshold_255: int
) -> bytes | None:
    """Reemplaza píxeles negros/oscuros de una imagen por target_rgb conservando transparencia."""
    with Image.open(io.BytesIO(image_bytes)) as img:
        has_alpha = img.mode in ("RGBA", "LA") or ("transparency" in img.info)
        rgba = img.convert("RGBA")
        pixels = rgba.getdata()

        tr, tg, tb = target_rgb
        new_pixels = []
        modified = False

        for r, g, b, a in pixels:
            if a > 0 and max(r, g, b) < threshold_255:
                new_pixels.append((tr, tg, tb, a))
                modified = True
            else:
                new_pixels.append((r, g, b, a))

        if not modified:
            return None

        rgba.putdata(new_pixels)
        out_buf = io.BytesIO()
        if has_alpha:
            rgba.save(out_buf, format="PNG", optimize=True)
        else:
            rgba.convert("RGB").save(out_buf, format="PNG", optimize=True)
        return out_buf.getvalue()


def convert_pdf_bytes(
    pdf_bytes: bytes,
    target_rgb: tuple[int, int, int] = (12, 38, 92),
    threshold: float = 0.28,
    convert_images: bool = True,
) -> bytes:
    """Convierte elementos negros (texto, trazos, anotaciones e imágenes) de un PDF en memoria."""
    target_rgb_norm = (target_rgb[0] / 255.0, target_rgb[1] / 255.0, target_rgb[2] / 255.0)
    threshold_255 = int(max(0, min(255, round(threshold * 255))))

    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    processed_image_xrefs = set()

    for page in doc:
        page.clean_contents()
        for xref in page.get_contents():
            raw_stream = doc.xref_stream(xref)
            if raw_stream:
                updated_stream = replace_black_in_content_stream(
                    raw_stream, target_rgb_norm, threshold=threshold
                )
                doc.update_stream(xref, updated_stream)

        for annot in page.annots() or []:
            colors = annot.colors
            stroke = colors.get("stroke")
            fill = colors.get("fill")
            changed = False
            if is_dark_color(stroke, threshold=threshold):
                stroke = target_rgb_norm
                changed = True
            if is_dark_color(fill, threshold=threshold):
                fill = target_rgb_norm
                changed = True
            if changed:
                annot.set_colors(stroke=stroke, fill=fill)
                annot.update()

        if convert_images:
            for img_info in page.get_images(full=True):
                img_xref = img_info[0]
                if img_xref in processed_image_xrefs:
                    continue
                processed_image_xrefs.add(img_xref)

                try:
                    base_img = doc.extract_image(img_xref)
                    img_bytes = base_img.get("image")
                    if not img_bytes:
                        continue
                    recolored = _recolor_image_bytes(img_bytes, target_rgb, threshold_255)
                    if recolored:
                        page.replace_image(img_xref, stream=recolored)
                except Exception:
                    continue

    out_bytes = doc.tobytes(garbage=4, deflate=True)
    doc.close()
    return out_bytes


def convert_pdf_file(
    input_path: str,
    target_rgb: tuple[int, int, int] = (12, 38, 92),
    color_label: str = "color_personalizado",
    threshold: float = 0.28,
    convert_images: bool = True,
) -> str:
    """Convierte un archivo PDF en disco y guarda el resultado junto al original."""
    with open(input_path, "rb") as f:
        pdf_bytes = f.read()

    converted_bytes = convert_pdf_bytes(
        pdf_bytes,
        target_rgb=target_rgb,
        threshold=threshold,
        convert_images=convert_images,
    )

    safe_label = re.sub(r"[^a-zA-Z0-9_-]+", "_", color_label.strip().lower()).strip("_") or "convertido"
    base, ext = os.path.splitext(input_path)
    output_path = f"{base}_{safe_label}{ext}"

    with open(output_path, "wb") as f:
        f.write(converted_bytes)

    return output_path
