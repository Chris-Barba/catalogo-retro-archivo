#!/usr/bin/env python3
"""
ARCHIVO ATHLETIC — Motor Local Masivo v2 (Realismo 3D + Física de Estudio · 0 Créditos)
========================================================================================
Procesa cientos o miles de fotos de jerseys desde un archivo .ZIP (o carpeta)
SIN consumir créditos ni APIs externas, con:
  1. Reconstrucción real del muro de concreto obsidiana desde tu Plantilla Maestra (sin costuras).
  2. Detección automática de cuello y hombros para encajar la prenda sobre el gancho negro mate.
  3. Deformación gravitacional suave (cv2.remap) que baja mangas rígidas/horizontales y da caída
     natural de hombros SIN distorsionar escudos, patrocinadores ni dorsales en el pecho/espalda.
  4. Sombreado 3D cilíndrico + pliegues suaves de caída vertical + foco cenital de galería +
     integración de bordes (Fresnel edge wrap) para eliminar efecto "recorte pegado".
  5. Doble sombra direccional cenital proyectada sobre el muro de concreto.

Instalación (una sola vez):
    pip install rembg onnxruntime pillow opencv-python-headless numpy

Uso masivo con archivo .ZIP:
    python3 archivo_local_mass_editor.py \
        --input ./CATALOGO_RETRO_FINAL.zip \
        --output ./SALIDA_VITRINA_OSCURA.zip \
        --template ./plantilla_maestra.png \
        --workers 4
"""

import argparse
import os
import shutil
import tempfile
import time
import zipfile
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageEnhance, ImageFilter, ImageOps
from rembg import new_session, remove

CANVAS_W, CANVAS_H = 1080, 1350  # Formato exacto 4:5 (Instagram + Tienda)
VALID_EXTS = {".jpg", ".jpeg", ".png", ".webp"}

_SESSION = None
_BG_WALL = None
_HANGER_INFO = None


def build_real_master_wall(template_path: Path | None) -> tuple[Image.Image, dict]:
    """
    Reconstruye el fondo completo 1080x1350 directamente a partir de la Plantilla Maestra
    real (conservando el 100% real de las juntas verticales, perno negro, gancho metálico,
    hombros del gancho de madera negro mate y luz cenital) sin ninguna costura horizontal.
    """
    w, h = CANVAS_W, CANVAS_H
    info = {
        "hanger_y": int(h * 0.198),        # Donde se apoyan los hombros sobre el gancho
        "collar_back_y": int(h * 0.186),   # Borde superior del cuello trasero
        "hanger_half_w": int(w * 0.175),
    }

    if template_path and template_path.exists():
        with Image.open(template_path) as tmpl:
            tmpl_rgb = ImageOps.fit(
                tmpl.convert("RGB"), (w, h), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5)
            )
        arr = np.asarray(tmpl_rgb, dtype=np.float32)

        # Extraer muestras reales del muro limpio a la izquierda (x: 0..11%) y derecha (x: 89..100%)
        # y construir un lienzo base 100% fiel a la textura y tono real del concreto de la plantilla
        left_strip = arr[:, : int(w * 0.115), :]
        right_strip = arr[:, int(w * 0.885) :, :]

        # Reconstruir el centro del muro usando columnas reales del muro + degradado cenital real
        wall = arr.copy()
        # Zona del jersey original en la plantilla: y >= 21.5% y x entre 13% y 87%
        y_start = int(h * 0.212)
        x_l = int(w * 0.125)
        x_r = int(w * 0.875)

        # Interpolar horizontalmente el tono real de muro izquierda -> derecha fila por fila
        left_col = np.mean(arr[y_start:, x_l - 22 : x_l - 4, :], axis=1, keepdims=True)
        right_col = np.mean(arr[y_start:, x_r + 4 : x_r + 22, :], axis=1, keepdims=True)
        t = np.linspace(0.0, 1.0, x_r - x_l, dtype=np.float32)[None, :, None]
        base_fill = left_col * (1.0 - t) + right_col * t

        # Añadir la textura real de concreto (alta frecuencia) tomada de las franjas laterales reales
        tile_src = np.concatenate([left_strip, right_strip[:, ::-1, :]], axis=1)
        tile_mean = cv2.GaussianBlur(tile_src, (51, 51), 0)
        tile_detail = tile_src - tile_mean
        reps = int(np.ceil((x_r - x_l) / tile_detail.shape[1])) + 1
        tiled_detail = np.tile(tile_detail, (1, reps, 1))[y_start:, : x_r - x_l, :]

        # Halo de luz cenital suave sobre el centro del muro (coincide con el foco superior real)
        yy, xx = np.mgrid[y_start:h, x_l:x_r].astype(np.float32)
        nx = (xx / w) - 0.5
        ny = (yy / h) - 0.30
        spot = np.exp(-((nx * 1.35) ** 2 + (ny * 1.15) ** 2) * 3.2) * 16.0

        center_wall = np.clip(base_fill + tiled_detail * 0.9 + spot[:, :, None], 0, 255)

        # Mezcla suave en bordes laterales e inferior para cero costuras visibles
        mask = np.ones((h - y_start, x_r - x_l), dtype=np.float32)
        feather_x = 36
        feather_y = 26
        mask[:, :feather_x] *= np.linspace(0, 1, feather_x, dtype=np.float32)[None, :]
        mask[:, -feather_x:] *= np.linspace(1, 0, feather_x, dtype=np.float32)[None, :]
        mask[:feather_y, :] *= np.linspace(0, 1, feather_y, dtype=np.float32)[:, None]

        wall[y_start:, x_l:x_r, :] = (
            center_wall * mask[:, :, None] + wall[y_start:, x_l:x_r, :] * (1.0 - mask[:, :, None])
        )

        # Preservar las juntas arquitectónicas verticales reales en todo el alto
        # Detectamos las 2 juntas principales de la plantilla arriba (y: 0..18%) y las extendemos suavemente
        top_gray = cv2.cvtColor(arr[: int(h * 0.18), :, :].astype(np.uint8), cv2.COLOR_RGB2GRAY)
        col_profile = top_gray.mean(axis=0)
        # Buscar mínimos locales en zona izquierda (10..26%) y derecha (74..90%)
        lx = int(w * 0.10) + int(np.argmin(col_profile[int(w * 0.10) : int(w * 0.26)]))
        rx = int(w * 0.74) + int(np.argmin(col_profile[int(w * 0.74) : int(w * 0.90)]))
        for sx in (lx, rx):
            if x_l <= sx <= x_r:
                wall[y_start:, sx - 1 : sx + 1, :] *= 0.48
                wall[y_start:, sx + 1 : sx + 3, :] = np.clip(wall[y_start:, sx + 1 : sx + 3, :] + 7.0, 0, 255)

        return Image.fromarray(wall.clip(0, 255).astype(np.uint8), mode="RGB"), info

    # Fallback procedural de alta calidad si no se entrega --template
    rng = np.random.default_rng(2026)
    low = rng.normal(0.0, 1.0, (h // 24, w // 24)).astype(np.float32)
    low_arr = (
        np.asarray(
            Image.fromarray(((low * 24 + 128).clip(0, 255)).astype(np.uint8)).resize((w, h), Image.Resampling.BICUBIC),
            dtype=np.float32,
        )
        - 128.0
    ) / 128.0
    grain = rng.normal(0.0, 1.0, (h, w)).astype(np.float32)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    spot = np.exp(-((((xx / w) - 0.5) * 1.2) ** 2 + (((yy / h) - 0.32) * 0.95) ** 2) * 3.6)
    base = np.array([18.0, 20.0, 23.0], dtype=np.float32)
    arr = np.clip(base[None, None, :] + (spot * 28.0 - 5.0 + low_arr * 5.0 + grain * 1.2)[:, :, None], 0, 255)
    return Image.fromarray(arr.astype(np.uint8), mode="RGB"), info


def detect_collar_and_body_geometry(alpha_u8: np.ndarray) -> dict:
    """
    Analiza la silueta del jersey para encontrar:
      - ancho real del torso (mid-section) vs mangas
      - posición exacta del cuello superior (collar_y)
      - relación de aspecto para saber si las mangas están abiertas (flat-lay T-pose)
    """
    h, w = alpha_u8.shape
    mask = alpha_u8 > 128

    # Ancho del torso medido en el tercio inferior-medio (y: 55%..78%), donde no hay mangas
    torso_rows = mask[int(h * 0.55) : int(h * 0.78), :]
    torso_widths = torso_rows.sum(axis=1)
    torso_w = float(np.median(torso_widths[torso_widths > 0])) if np.any(torso_widths > 0) else w * 0.58

    # Centro horizontal del torso
    xs = np.where(torso_rows)[1]
    cx = float(np.median(xs)) if len(xs) > 0 else w * 0.5

    # Altura superior en la zona de los hombros (justo al lado del cuello)
    neck_l = max(0, int(cx - torso_w * 0.24))
    neck_r = min(w - 1, int(cx + torso_w * 0.24))
    neck_strip = mask[: int(h * 0.28), neck_l:neck_r]
    neck_ys = np.where(neck_strip)[0]
    collar_top_y = int(neck_ys.min()) if len(neck_ys) > 0 else 0

    # Detectar si las mangas sobresalen mucho (flat-lay horizontal)
    upper_rows = mask[int(h * 0.12) : int(h * 0.36), :]
    upper_widths = upper_rows.sum(axis=1)
    max_sleeve_w = float(np.max(upper_widths)) if len(upper_widths) > 0 else float(w)
    sleeve_ratio = max_sleeve_w / max(torso_w, 1.0)

    return {
        "cx": cx,
        "torso_w": torso_w,
        "collar_top_y": collar_top_y,
        "sleeve_ratio": sleeve_ratio,
    }


def apply_gravity_hanging_drape(rgba: Image.Image, geom: dict) -> Image.Image:
    """
    Física de caída natural en gancho (cv2.remap):
      - Mantiene el TORSO central (escudo, marca, sponsor, nombre, dorsal) 100% INTACTO sin deformar.
      - Si las mangas están abiertas horizontalmente (flat-lay), aplica una curvatura gravitacional
        suave hacia abajo y ligeramente hacia adentro para que cuelguen como en un gancho real.
      - Da una caída anatómica sutil en los hombros para abrazar el ángulo del gancho de madera.
    """
    arr = np.asarray(rgba, dtype=np.uint8)
    h, w, _ = arr.shape

    # Añadir margen inferior temporal para que las mangas al caer hacia abajo nunca se corten
    pad_bottom = int(h * 0.10)
    pad_top = int(h * 0.03)
    padded = np.zeros((h + pad_top + pad_bottom, w, 4), dtype=np.uint8)
    padded[pad_top : pad_top + h, :, :] = arr
    ph, pw, _ = padded.shape

    cx = geom["cx"]
    torso_half = geom["torso_w"] * 0.49
    sleeve_ratio = geom["sleeve_ratio"]

    # Intensidad de caída proporcional a qué tan extendidas vienen las mangas
    # (si ya venía colgada con sleeve_ratio < 1.32, aplica ajuste mínimo)
    droop_strength = float(np.clip((sleeve_ratio - 1.28) / 0.55, 0.15, 1.0))

    yy, xx = np.mgrid[0:ph, 0:pw].astype(np.float32)
    dx = xx - cx
    abs_dx = np.abs(dx)
    ny = (yy - pad_top) / max(h, 1)

    # 1. Caída suave de mangas fuera del torso (|dx| > torso_half * 0.92)
    sleeve_start = torso_half * 0.90
    beyond = np.clip((abs_dx - sleeve_start) / max(pw * 0.30, 1.0), 0.0, 1.5)
    # Solo afecta la mitad superior-media donde viven las mangas (suavizado en vertical)
    sleeve_vert_weight = np.clip(1.0 - np.clip((ny - 0.52) / 0.28, 0.0, 1.0), 0.0, 1.0)
    # Desplazamiento hacia abajo (en map_y se resta para mover píxeles hacia abajo)
    dy_sleeve = (beyond ** 1.65) * (h * 0.145 * droop_strength) * sleeve_vert_weight
    # Ligera contracción hacia el cuerpo para que la manga caiga con gravedad natural
    dx_pull = np.sign(dx) * (beyond ** 1.55) * (pw * 0.055 * droop_strength) * sleeve_vert_weight

    # 2. Caída sutil de hombros superiores (abraza el gancho sin tocar el pecho ni el escudo)
    shoulder_zone = np.clip((abs_dx - torso_half * 0.35) / max(torso_half * 0.65, 1.0), 0.0, 1.0)
    top_weight = np.exp(-((np.clip(ny, 0.0, 1.0) / 0.22) ** 2))
    dy_shoulder = (shoulder_zone ** 1.4) * (h * 0.032) * top_weight

    map_x = (xx + dx_pull).astype(np.float32)
    map_y = (yy - dy_sleeve - dy_shoulder).astype(np.float32)

    warped = cv2.remap(
        padded,
        map_x,
        map_y,
        interpolation=cv2.INTER_LANCZOS4,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(0, 0, 0, 0),
    )

    out = Image.fromarray(warped, mode="RGBA")
    bbox = out.getbbox()
    return out.crop(bbox) if bbox else out


def enhance_fabric_and_3d_lighting(jersey_rgba: Image.Image) -> Image.Image:
    """
    Eleva el realismo fotográfico del jersey:
      - Suaviza arrugas finas de mesa manteniendo 100% nítidos escudos, parches y tipografías.
      - Aplica volumen 3D cilíndrico + sutiles pliegues de caída vertical + foco cenital real.
      - Integra los bordes con Fresnel edge-wrap oscuro para eliminar aspecto de recorte pegado.
    """
    arr = np.asarray(jersey_rgba, dtype=np.uint8)
    rgb = arr[:, :, :3]
    alpha = arr[:, :, 3]
    h, w = alpha.shape

    # 1. Suavizado bilateral conservador (quita arrugas suaves, respeta bordes de escudos/letras)
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    smooth = cv2.bilateralFilter(bgr, d=7, sigmaColor=22, sigmaSpace=22)
    blended = cv2.addWeighted(bgr, 0.72, smooth, 0.28, 0)

    # Micro-claridad fotográfica 85mm en luminancia (realza tejido y bordados sin sobre-saturar)
    lab = cv2.cvtColor(blended, cv2.COLOR_BGR2LAB)
    l_ch, a_ch, b_ch = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=1.35, tileGridSize=(8, 8))
    l_clahe = clahe.apply(l_ch)
    l_mix = cv2.addWeighted(l_ch, 0.75, l_clahe, 0.25, 0)
    blur_l = cv2.GaussianBlur(l_mix, (0, 0), 1.3)
    l_sharp = cv2.addWeighted(l_mix, 1.22, blur_l, -0.22, 0)
    polished_rgb = cv2.cvtColor(cv2.cvtColor(cv2.merge([l_sharp, a_ch, b_ch]), cv2.COLOR_LAB2BGR), cv2.COLOR_BGR2RGB).astype(
        np.float32
    )

    # 2. Mapa de iluminación 3D de vitrina de galería (foco cenital + volumen cilíndrico + micro-caída)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    ny = yy / max(h - 1, 1)
    nx = (xx / max(w - 1, 1)) - 0.5

    # Foco cenital: hombros y pecho superior iluminados, caída progresiva hacia abajo
    overhead = 1.07 - (ny * 0.17)
    # Volumen cilíndrico 3D: centro ligeramente más brillante, costados y mangas con volumen suave
    cylinder = 1.0 - ((nx * 1.45) ** 2) * 0.14
    # Sombra sutil bajo las axilas / pliegue suave de gravedad desde los hombros
    drape_wave = 1.0 + (np.cos(nx * np.pi * 5.2) * 0.022 * np.clip((ny - 0.18) * 1.4, 0.0, 1.0))

    # 3. Fresnel edge-wrap (oscurece suavemente los 5px exteriores del contorno para fundir con el fondo oscuro)
    dist = cv2.distanceTransform((alpha > 128).astype(np.uint8), cv2.DIST_L2, 5)
    edge_wrap = 0.84 + 0.16 * np.clip(dist / 7.5, 0.0, 1.0)

    light_map = np.clip(overhead * cylinder * drape_wave * edge_wrap, 0.74, 1.09)[:, :, None]
    lit_rgb = polished_rgb * light_map

    # Ligero tinte ambiental obsidiana en las sombras profundas para armonía cromática real
    ambient = np.array([18.0, 20.0, 23.0], dtype=np.float32)
    lit_rgb = lit_rgb * 0.97 + ambient[None, None, :] * 0.03

    # Contraste editorial limpio
    lit_img = Image.fromarray(np.clip(lit_rgb, 0, 255).astype(np.uint8), mode="RGB")
    lit_img = ImageEnhance.Contrast(lit_img).enhance(1.05)

    # Anti-aliasing limpio del borde alfa (sin halo blanco)
    a_blur = cv2.GaussianBlur(alpha, (3, 3), 0.7)
    a_clean = np.clip((a_blur.astype(np.float32) - 16.0) * (255.0 / 228.0), 0, 255).astype(np.uint8)
    # Erosión mínima de 1px para eliminar restos de fondo blanco/gris en el contorno
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    a_eroded = cv2.erode(a_clean, kernel, iterations=1)
    a_final = cv2.GaussianBlur(a_eroded, (3, 3), 0.6)

    out = np.dstack([np.asarray(lit_img, dtype=np.uint8), a_final])
    return Image.fromarray(out, mode="RGBA")


def _worker_init(model_name: str, template_str: str | None) -> None:
    global _SESSION, _BG_WALL, _HANGER_INFO
    _SESSION = new_session(model_name)
    _BG_WALL, _HANGER_INFO = build_real_master_wall(Path(template_str) if template_str else None)


def _process_one_image(task: tuple[str, str, str, int]) -> tuple[str, str]:
    src_str, dst_str, fmt, quality = task
    src_path = Path(src_str)
    dst_path = Path(dst_str)

    try:
        with Image.open(src_path) as im:
            rgb = ImageOps.exif_transpose(im).convert("RGB")
            rgb.thumbnail((1600, 1600), Image.Resampling.LANCZOS)

        # 1. Segmentación neuronal local (100% gratis, offline)
        rgba = remove(rgb, session=_SESSION, post_process_mask=True).convert("RGBA")
        bbox = rgba.getbbox()
        if bbox:
            rgba = rgba.crop(bbox)

        # 2. Análisis geométrico + física de caída gravitacional en gancho
        geom = detect_collar_and_body_geometry(np.asarray(rgba.split()[3], dtype=np.uint8))
        rgba = apply_gravity_hanging_drape(rgba, geom)

        # 3. Mejora de tejido + volumen 3D + foco cenital + integración de bordes
        rgba = enhance_fabric_and_3d_lighting(rgba)

        # 4. Escalado y anclaje exacto sobre el gancho de madera negro mate
        canvas = _BG_WALL.copy().convert("RGBA")
        scale = min((CANVAS_W * 0.78) / rgba.width, (CANVAS_H * 0.685) / rgba.height)
        nw, nh = max(1, int(round(rgba.width * scale))), max(1, int(round(rgba.height * scale)))
        jersey = rgba.resize((nw, nh), Image.Resampling.LANCZOS)

        # Alinear el centro del torso (no el bbox total) con el centro exacto del perno/gancho
        j_geom = detect_collar_and_body_geometry(np.asarray(jersey.split()[3], dtype=np.uint8))
        x = int(round((CANVAS_W * 0.5) - j_geom["cx"]))
        y = int(_HANGER_INFO["collar_back_y"] - j_geom["collar_top_y"] + 8)
        alpha = jersey.split()[3]

        # 5. Doble sombra cenital realista sobre el muro de concreto obsidiana
        # Sombra profunda proyectada hacia abajo por el foco superior
        deep_shadow = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
        d_shape = Image.new("RGBA", (nw, nh), (2, 3, 5, 210))
        d_shape.putalpha(alpha.point(lambda p: int(p * 0.72)))
        deep_shadow.paste(d_shape, (x + 6, y + 36), d_shape)
        deep_shadow = deep_shadow.filter(ImageFilter.GaussianBlur(34))

        # Sombra de contacto cercana detrás de hombros y tela
        ao_shadow = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
        a_shape = Image.new("RGBA", (nw, nh), (2, 3, 5, 220))
        a_shape.putalpha(alpha.point(lambda p: int(p * 0.62)))
        ao_shadow.paste(a_shape, (x + 1, y + 10), a_shape)
        ao_shadow = ao_shadow.filter(ImageFilter.GaussianBlur(10))

        canvas = Image.alpha_composite(canvas, deep_shadow)
        canvas = Image.alpha_composite(canvas, ao_shadow)
        canvas.paste(jersey, (x, y), jersey)

        dst_path.parent.mkdir(parents=True, exist_ok=True)
        final_rgb = canvas.convert("RGB")
        if fmt == "webp":
            final_rgb.save(dst_path, format="WEBP", quality=quality, method=4)
        else:
            final_rgb.save(dst_path, format="JPEG", quality=quality, optimize=True)

        return ("ok", src_path.name)
    except Exception as e:
        return ("failed", f"{src_path} -> {type(e).__name__}: {e}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Editor Masivo Local v2 ZIP-a-ZIP de Jerseys en Vitrina Oscura (0 créditos)"
    )
    parser.add_argument("--input", required=True, help="Archivo .ZIP o carpeta con fotos originales")
    parser.add_argument("--output", required=True, help="Archivo .ZIP o carpeta de salida")
    parser.add_argument("--template", default=None, help="Ruta a tu Plantilla Maestra (muro + gancho real)")
    parser.add_argument("--model", default="isnet-general-use", help="Modelo rembg local: isnet-general-use o u2net")
    parser.add_argument("--format", choices=["webp", "jpg"], default="webp", help="Formato de salida")
    parser.add_argument("--quality", type=int, default=90, help="Calidad 80-95")
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 4) // 2), help="Núcleos CPU en paralelo")
    args = parser.parse_args()

    in_path = Path(args.input).resolve()
    out_path = Path(args.output).resolve()
    is_zip_in = in_path.suffix.lower() == ".zip"
    is_zip_out = out_path.suffix.lower() == ".zip"

    tmp_in_dir = None
    tmp_out_dir = None

    try:
        if is_zip_in:
            tmp_in_dir = Path(tempfile.mkdtemp(prefix="archivo_in_"))
            print(f"Descomprimiendo {in_path.name}...", flush=True)
            with zipfile.ZipFile(in_path, "r") as zf:
                zf.extractall(tmp_in_dir)
            work_in = tmp_in_dir
        else:
            work_in = in_path

        if is_zip_out:
            tmp_out_dir = Path(tempfile.mkdtemp(prefix="archivo_out_"))
            work_out = tmp_out_dir
        else:
            work_out = out_path
            work_out.mkdir(parents=True, exist_ok=True)

        all_imgs = sorted(
            f for f in work_in.rglob("*")
            if f.is_file() and f.suffix.lower() in VALID_EXTS and "__MACOSX" not in f.parts
        )
        print(f"Encontradas {len(all_imgs)} imágenes | Workers: {args.workers} | Motor Local v2 3D (0 créditos)", flush=True)

        jobs = []
        skipped = 0
        for src in all_imgs:
            rel = src.relative_to(work_in)
            dst = (work_out / rel).with_suffix(f".{args.format}")
            if not is_zip_out and dst.exists() and dst.stat().st_size > 5000:
                skipped += 1
                continue
            jobs.append((str(src), str(dst), args.format, args.quality))

        t0 = time.time()
        ok = 0
        errors = []
        template_str = str(Path(args.template).resolve()) if args.template else None

        with ProcessPoolExecutor(
            max_workers=max(1, args.workers),
            initializer=_worker_init,
            initargs=(args.model, template_str),
        ) as pool:
            futs = [pool.submit(_process_one_image, j) for j in jobs]
            for i, fut in enumerate(as_completed(futs), 1):
                status, info = fut.result()
                if status == "ok":
                    ok += 1
                else:
                    errors.append(info)
                if i % 25 == 0 or i == len(futs):
                    elapsed = time.time() - t0
                    eta = (len(futs) - i) / max(i / max(elapsed, 0.1), 0.01)
                    print(f"[{i}/{len(futs)}] OK={ok} ERR={len(errors)} | ETA={eta:.0f}s", flush=True)

        (work_out / "log_errores.txt").write_text(
            "\n".join(errors) + "\n" if errors else "0 errores.\n",
            encoding="utf-8",
        )

        if is_zip_out:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            print(f"Empaquetando archivo final {out_path.name}...", flush=True)
            with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_STORED) as zf:
                for f in sorted(work_out.rglob("*")):
                    if f.is_file():
                        zf.write(f, arcname=str(f.relative_to(work_out)))
            size_mb = out_path.stat().st_size / 1024 / 1024
            print(f"ZIP FINAL LISTO: {out_path} ({size_mb:.1f} MB)", flush=True)

        print(f"COMPLETADO en {time.time() - t0:.1f}s -> Procesadas={ok} | Omitidas={skipped} | Errores={len(errors)}", flush=True)

    finally:
        if tmp_in_dir and tmp_in_dir.exists():
            shutil.rmtree(tmp_in_dir, ignore_errors=True)
        if tmp_out_dir and tmp_out_dir.exists():
            shutil.rmtree(tmp_out_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
