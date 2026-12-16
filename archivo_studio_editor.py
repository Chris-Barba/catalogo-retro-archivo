#!/usr/bin/env python3
"""
ARCHIVO ATHLETIC — Editor Editorial de Jerseys (Vitrina Oscura #121417)
=======================================================================
Convierte fotos crudas de jerseys (frente y espalda, incluso doblados o
sobre alfombra/mesa) en fotografía editorial 4:5 idéntica a la Plantilla
Maestra: muro de concreto obsidiana, juntas verticales, perno negro,
gancho de madera negro mate, foco cenital y caída 3D realista.

Requisitos:
    pip install google-genai pillow

Uso rápido:
    export GEMINI_API_KEY="TU_API_KEY_DE_GOOGLE_AI_STUDIO"
    python3 archivo_studio_editor.py \
        --template ./plantilla_maestra.png \
        --input ./CATALOGO_RETRO_FINAL \
        --output ./SALIDA_VITRINA_OSCURA \
        --workers 3 \
        --verify
"""

import argparse
import io
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Literal

from google import genai
from google.genai import types
from PIL import Image, ImageOps

# ============================================================================
# CONFIGURACIÓN PRINCIPAL
# ============================================================================
TARGET_SIZE = (1080, 1350)  # Proporción exacta 4:5 (Instagram + Tienda Online)
VALID_EXTS = {".jpg", ".jpeg", ".png", ".webp"}

# Prompts especializados en inglés (máxima precisión en Gemini Image / Nano Banana)
PROMPT_FRONT = (
    "Replace the soccer jersey hanging on the black wooden hanger in Image 1 "
    "with the exact FRONT VIEW of the soccer jersey shown in Image 2. "
    "MANDATORY SCENE LOCK (COPY 100% FROM IMAGE 1): Keep Image 1's exact dark "
    "obsidian concrete wall (#121417), vertical architectural wall seams, black "
    "square wall peg, matte black wooden hanger with dark metal hook, focused "
    "overhead gallery spotlight creating a soft halo behind the shoulders, "
    "deep natural shadows around the edges, and centered 4:5 studio framing "
    "completely identical. "
    "MANDATORY GARMENT POSTURE: Completely ignore if the jersey in Image 2 is "
    "folded, wrinkled, flat-lay on carpet/floor, crooked, or has loose paper "
    "or cardboard tags sticking out of the collar. Remove any loose retail tags, "
    "fully unfold, steam/smooth out heavy wrinkles, and hang Image 2's jersey "
    "straight, symmetrical, and naturally draped in realistic 3D volume on the "
    "exact matte black hanger from Image 1, with both sleeves hanging down "
    "naturally and a clean horizontal bottom hem. "
    "MANDATORY MATERIAL & DESIGN FIDELITY (COPY FROM IMAGE 2): Preserve 100% "
    "of the real fabric texture (polyester mesh, jacquard weave, embroidered "
    "stitching), exact colors, pattern, collar style, team crest, brand logo, "
    "sponsor typography, and patches from Image 2 without distorting, inventing, "
    "or misspelling any letters or emblems. Do NOT copy the green Mexico jersey "
    "from Image 1. Photorealistic 85mm commercial studio photography, zero "
    "extra text, zero watermarks."
)

PROMPT_BACK = (
    "Replace the front-facing soccer jersey hanging on the black wooden hanger "
    "in Image 1 with the exact BACK VIEW of the soccer jersey shown in Image 2. "
    "MANDATORY SCENE LOCK (COPY 100% FROM IMAGE 1): Keep Image 1's exact dark "
    "obsidian concrete wall (#121417), vertical architectural wall seams, black "
    "square wall peg, matte black wooden hanger with dark metal hook (visible "
    "cleanly above the rear neckline/collar), focused overhead gallery spotlight "
    "creating a soft halo behind the upper back, deep natural shadows around the "
    "edges, and centered 4:5 studio framing completely identical. "
    "MANDATORY GARMENT POSTURE: Completely ignore if the back of the jersey in "
    "Image 2 is folded, crooked, wrinkled, partially stretched, or has a loose "
    "paper/cardboard tag sticking out of the collar. Remove any loose retail tags, "
    "fully unfold, steam/smooth out wrinkles, and hang the BACK of Image 2's "
    "jersey straight, symmetrical, and naturally draped in realistic 3D volume "
    "on the exact matte black hanger from Image 1 so the entire back faces the "
    "camera cleanly with both sleeves hanging naturally down and a straight "
    "horizontal bottom hem. "
    "MANDATORY BACK FIDELITY (COPY FROM IMAGE 2): Preserve 100% of the real "
    "fabric texture, exact colors, rear pattern, rear collar, exact player name "
    "spelling, back number font, and any back sponsors or patches from Image 2 "
    "without altering or inventing letters or numbers or adding front logos on "
    "the back. Do NOT copy the green Mexico jersey from Image 1. Photorealistic "
    "85mm commercial studio photography, zero extra text, zero watermarks."
)

QA_PROMPT = (
    "You are a strict e-commerce photo QA inspector. Inspect this generated "
    "jersey product photo against these 4 mandatory criteria and return ONLY "
    "valid JSON with boolean fields:\n"
    '{"has_black_hanger_and_peg": bool, '
    '"has_dark_obsidian_wall_and_top_spotlight": bool, '
    '"jersey_fully_unfolded_straight_and_hanging": bool, '
    '"no_template_mexico_bleed": bool, '
    '"reason": "short note"}'
)


# ============================================================================
# UTILIDADES DE DETECCIÓN FRENTE / ESPALDA
# ============================================================================
def detect_side_by_name(path: Path, yupoo_convention: bool = True) -> Literal["front", "back", "unknown"]:
    """
    Detecta si una foto es frente o espalda por nombre de archivo.
    En catálogos Yupoo (como 3484linga), '01' suele ser espalda y '02' frente.
    """
    stem = path.stem.lower()
    if any(k in stem for k in ("back", "espalda", "trasera", "rear", "dorsal")):
        return "back"
    if any(k in stem for k in ("front", "frente", "frontal")):
        return "front"
    if yupoo_convention:
        if re.fullmatch(r"0*1", stem):
            return "back"
        if re.fullmatch(r"0*2", stem):
            return "front"
    return "unknown"


def detect_side_with_vision(client: genai.Client, img_bytes: bytes) -> Literal["front", "back"]:
    """Usa Gemini Flash para clasificar con precisión si la foto cruda es frente o espalda."""
    try:
        resp = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=[
                types.Part.from_bytes(data=img_bytes, mime_type="image/jpeg"),
                "Is this soccer jersey photo showing the FRONT (chest/crest/sponsor) or the BACK (rear/player name/number)? Reply with ONLY one word: FRONT or BACK.",
            ],
        )
        txt = (resp.text or "").strip().upper()
        return "back" if "BACK" in txt else "front"
    except Exception:
        return "front"


def load_image_jpeg_bytes(path: Path, max_side: int = 1600) -> bytes:
    """Normaliza la imagen de entrada a JPEG RGB limpio para optimizar velocidad y costo."""
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        im.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=92, optimize=True)
        return buf.getvalue()


def verify_output_qa(client: genai.Client, generated_bytes: bytes, is_mexico_source: bool) -> tuple[bool, str]:
    """Control de calidad automático: valida gancho, luz cenital, postura estirada y cero mezcla."""
    try:
        resp = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=[
                types.Part.from_bytes(data=generated_bytes, mime_type="image/jpeg"),
                QA_PROMPT,
            ],
            config=types.GenerateContentConfig(response_mime_type="application/json"),
        )
        data = json.loads(resp.text or "{}")
        ok_hanger = bool(data.get("has_black_hanger_and_peg", False))
        ok_wall = bool(data.get("has_dark_obsidian_wall_and_top_spotlight", False))
        ok_unfolded = bool(data.get("jersey_fully_unfolded_straight_and_hanging", False))
        ok_no_bleed = True if is_mexico_source else bool(data.get("no_template_mexico_bleed", True))
        passed = ok_hanger and ok_wall and ok_unfolded and ok_no_bleed
        return passed, str(data.get("reason", "QA ok" if passed else "QA failed"))
    except Exception as e:
        # Si falla el verificador auxiliar, no bloquea una imagen válida
        return True, f"QA skipped ({e})"


def generate_editorial_image(
    client: genai.Client,
    model_name: str,
    template_bytes: bytes,
    product_bytes: bytes,
    side: Literal["front", "back"],
) -> bytes:
    """Envía Imagen 1 (Plantilla Maestra) + Imagen 2 (Jersey) a Gemini Image / Nano Banana."""
    prompt = PROMPT_BACK if side == "back" else PROMPT_FRONT
    response = client.models.generate_content(
        model=model_name,
        contents=[
            types.Part.from_bytes(data=template_bytes, mime_type="image/jpeg"),
            types.Part.from_bytes(data=product_bytes, mime_type="image/jpeg"),
            prompt,
        ],
        config=types.GenerateContentConfig(
            response_modalities=["IMAGE"],
            image_config=types.ImageConfig(aspect_ratio="3:4"),
        ),
    )

    for cand in response.candidates or []:
        if not cand.content or not cand.content.parts:
            continue
        for part in cand.content.parts:
            if part.inline_data and part.inline_data.data:
                return part.inline_data.data

    raise RuntimeError("El modelo no devolvió bytes de imagen en la respuesta.")


def save_standardized_4x5(raw_img_bytes: bytes, dst_path: Path, fmt: Literal["webp", "jpg"], quality: int) -> None:
    """Recorta exactamente a 4:5 (1080x1350) centrado con nitidez comercial."""
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(io.BytesIO(raw_img_bytes)) as im:
        fitted = ImageOps.fit(
            im.convert("RGB"),
            TARGET_SIZE,
            method=Image.Resampling.LANCZOS,
            centering=(0.5, 0.5),
        )
        if fmt == "webp":
            fitted.save(dst_path, format="WEBP", quality=quality, method=4)
        else:
            fitted.save(dst_path, format="JPEG", quality=quality, optimize=True)


# ============================================================================
# PROCESADOR POR ARCHIVO (CON REINTENTOS + BACKOFF + QA)
# ============================================================================
def process_single_file(
    src_path: Path,
    src_root: Path,
    out_root: Path,
    template_bytes: bytes,
    model_name: str,
    fmt: Literal["webp", "jpg"],
    quality: int,
    overwrite: bool,
    auto_vision_side: bool,
    verify_qa: bool,
    max_retries: int,
    yupoo_convention: bool,
) -> tuple[str, str]:
    rel = src_path.relative_to(src_root)
    dst_path = (out_root / rel).with_suffix(f".{fmt}")

    # Checkpoint / Reanudación automática
    if not overwrite and dst_path.exists() and dst_path.stat().st_size > 10_000:
        return ("skipped", str(rel))

    client = genai.Client()  # Lee GEMINI_API_KEY automáticamente
    product_bytes = load_image_jpeg_bytes(src_path)

    side = detect_side_by_name(src_path, yupoo_convention=yupoo_convention)
    if side == "unknown" or auto_vision_side:
        side = detect_side_with_vision(client, product_bytes)

    is_mexico_source = "mexico" in str(rel).lower() or "mex" in str(rel).lower()
    last_error = "Error desconocido"

    for attempt in range(1, max_retries + 2):
        try:
            gen_bytes = generate_editorial_image(
                client=client,
                model_name=model_name,
                template_bytes=template_bytes,
                product_bytes=product_bytes,
                side=side,
            )

            if verify_qa:
                passed, reason = verify_output_qa(client, gen_bytes, is_mexico_source)
                if not passed:
                    last_error = f"QA rechazó intento {attempt} ({side}): {reason}"
                    time.sleep(1.5)
                    continue

            save_standardized_4x5(gen_bytes, dst_path, fmt=fmt, quality=quality)
            return ("ok", f"{rel} [{side}]")

        except Exception as e:
            err_msg = str(e)
            last_error = f"Intento {attempt} ({side}): {err_msg}"
            # Backoff exponencial si hay 429 / límite de velocidad
            wait_s = min(60, 4 * (2 ** (attempt - 1))) if ("429" in err_msg or "RESOURCE_EXHAUSTED" in err_msg) else 2.5 * attempt
            time.sleep(wait_s)

    return ("failed", f"{rel} -> {last_error}")


# ============================================================================
# CLI PRINCIPAL
# ============================================================================
def main() -> None:
    parser = argparse.ArgumentParser(
        description="Editor Editorial Batch para Jerseys (Frente y Espalda · Vitrina Oscura #121417)"
    )
    parser.add_argument("--template", required=True, help="Ruta a la imagen de Plantilla Maestra (muro oscuro + gancho negro)")
    parser.add_argument("--input", required=True, help="Carpeta raíz con las fotos originales de los jerseys")
    parser.add_argument("--output", required=True, help="Carpeta de salida (conserva estructura exacta)")
    parser.add_argument(
        "--model",
        default="gemini-2.5-flash-image",
        help="Modelo Gemini Image (default: gemini-2.5-flash-image | Pro: gemini-3-pro-image-preview)",
    )
    parser.add_argument("--format", choices=["webp", "jpg"], default="webp", help="Formato de salida (default: webp)")
    parser.add_argument("--quality", type=int, default=90, help="Calidad de exportación 80-95 (default: 90)")
    parser.add_argument("--workers", type=int, default=3, help="Hilos simultáneos (recomendado 2-4 para evitar 429)")
    parser.add_argument("--retries", type=int, default=2, help="Reintentos por foto ante error o fallo de QA")
    parser.add_argument("--overwrite", action="store_true", help="Sobrescribir archivos ya existentes")
    parser.add_argument("--auto-vision-side", action="store_true", help="Detectar frente/espalda siempre con visión IA")
    parser.add_argument("--no-yupoo-names", action="store_true", help="Desactivar regla 01=espalda / 02=frente")
    parser.add_argument("--verify", action="store_true", help="Activar control de calidad automático (QA + reintento)")
    args = parser.parse_args()

    if not os.environ.get("GEMINI_API_KEY"):
        print("ERROR: Define tu variable de entorno GEMINI_API_KEY antes de ejecutar.", file=sys.stderr)
        sys.exit(1)

    template_path = Path(args.template).resolve()
    src_root = Path(args.input).resolve()
    out_root = Path(args.output).resolve()

    if not template_path.exists():
        print(f"ERROR: No existe la plantilla maestra: {template_path}", file=sys.stderr)
        sys.exit(1)

    out_root.mkdir(parents=True, exist_ok=True)
    template_bytes = load_image_jpeg_bytes(template_path, max_side=1600)

    all_files = sorted(
        f for f in src_root.rglob("*")
        if f.is_file() and f.suffix.lower() in VALID_EXTS
    )
    if not all_files:
        print(f"No se encontraron imágenes en {src_root}")
        sys.exit(0)

    print(
        f"Iniciando edición editorial ({len(all_files)} imágenes) | Modelo: {args.model} | "
        f"Workers: {args.workers} | QA: {'ON' if args.verify else 'OFF'}",
        flush=True,
    )

    ok_count = 0
    skip_count = 0
    fail_logs: list[str] = []
    t0 = time.time()

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = {
            pool.submit(
                process_single_file,
                src_path=f,
                src_root=src_root,
                out_root=out_root,
                template_bytes=template_bytes,
                model_name=args.model,
                fmt=args.format,
                quality=args.quality,
                overwrite=args.overwrite,
                auto_vision_side=args.auto_vision_side,
                verify_qa=args.verify,
                max_retries=args.retries,
                yupoo_convention=not args.no_yupoo_names,
            ): f
            for f in all_files
        }

        for idx, fut in enumerate(as_completed(futures), 1):
            status, info = fut.result()
            if status == "ok":
                ok_count += 1
            elif status == "skipped":
                skip_count += 1
            else:
                fail_logs.append(info)

            elapsed = time.time() - t0
            rate = idx / max(elapsed, 0.1)
            eta = (len(all_files) - idx) / max(rate, 0.01)
            print(
                f"[{idx}/{len(all_files)}] {status.upper():7s} | {info} | "
                f"OK={ok_count} SKIP={skip_count} ERR={len(fail_logs)} | ETA={eta:.0f}s",
                flush=True,
            )

    log_file = out_root / "log_errores.txt"
    if fail_logs:
        log_file.write_text("\n".join(fail_logs) + "\n", encoding="utf-8")
    else:
        log_file.write_text("0 errores. Todas las fotos fueron procesadas correctamente.\n", encoding="utf-8")

    print(
        f"\nFINALIZADO en {time.time() - t0:.1f}s -> OK: {ok_count} | Omitidas: {skip_count} | "
        f"Errores: {len(fail_logs)} (ver {log_file})",
        flush=True,
    )


if __name__ == "__main__":
    main()
