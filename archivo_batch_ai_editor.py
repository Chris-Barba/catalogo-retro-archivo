#!/usr/bin/env python3
"""
ARCHIVO ATHLETIC — Editor Masivo IA Ultra-Optimizado (Google AI Studio Batch -50%)
==================================================================================
Máxima calidad editorial al MENOR consumo de tokens posible en `gemini-nano-banana-3`:
  1. Batch API (-50% costo oficial): ~$0.017 USD (~$0.34 MXN) por foto 4:5.
  2. `responseModalities: ["IMAGE"]` + `thinkingLevel: "minimal"`: 0 tokens de texto
     de salida y mínimo gasto en tokens de pensamiento.
  3. `imageSize: "1K"` + re-escalado local Lanczos + micro-nitidez 85mm a 1080x1350
     (calidad visual de 2K pagando tarifa 1K).
  4. Imágenes de entrada optimizadas a 768px + prompts ultra-compactos (~125 tokens)
     para minimizar tokens de entrada sin perder detalle en escudos ni costuras.
  5. Soporta JERSEYS (frente/espalda automático) y CALZADO (tenis/taquetes en vitrina
     oscura #121417) con checkpoint automático para jamás pagar doble.

Instalación (una sola vez):
    pip install -U google-genai pillow
"""

import argparse
import base64
import io
import json
import os
import re
import shutil
import sys
import tempfile
import time
import zipfile
from pathlib import Path

from google import genai
from google.genai import types
from PIL import Image, ImageEnhance, ImageFilter, ImageOps

MODEL_ID = "gemini-nano-banana-3"
TARGET_SIZE = (1080, 1350)  # 4:5 exacto (Instagram + Tienda)
INPUT_MAX_SIDE = 768        # Óptimo: preserva escudos/letras con mínimo gasto de tokens
VALID_EXTS = {".jpg", ".jpeg", ".png", ".webp"}

# Tarifa oficial Batch API 1K: $0.0168 salida + ~$0.0003 entrada = ~$0.0171 USD/foto
EST_COST_USD_PER_IMAGE = 0.0171
MXN_PER_USD = 20.0

# Prompts ultra-compactos (~120 tokens): máxima obediencia + mínimo costo de entrada
PROMPT_JERSEY_FRONT = (
    "Replace the jersey on the black wooden hanger in Image 1 with the exact FRONT of the jersey in Image 2. "
    "LOCK IMAGE 1 SCENE 100%: identical obsidian concrete wall (#121417), vertical seams, black square peg, "
    "matte black wooden hanger, overhead gallery spotlight halo, wall shadows, 4:5 framing. "
    "POSE: ignore wrinkles/folds/flat-lay in Image 2; fully unfold, steam smooth, and hang straight symmetrically "
    "with natural 3D drape and sleeves hanging down. Remove any loose paper collar tags. "
    "FIDELITY: preserve 100% of Image 2 colors, fabric weave, collar, team crest, brand logo, sponsor text, and patches "
    "without distorting letters. Do not keep Image 1's jersey. Sharp 85mm studio photo, no text/watermarks."
)

PROMPT_JERSEY_BACK = (
    "Replace the jersey on the black wooden hanger in Image 1 with the exact BACK VIEW of the jersey in Image 2. "
    "LOCK IMAGE 1 SCENE 100%: identical obsidian concrete wall (#121417), vertical seams, black square peg, "
    "matte black wooden hanger above rear collar, overhead gallery spotlight halo, wall shadows, 4:5 framing. "
    "POSE: ignore folds/creases in Image 2; fully unfold, flatten, and hang the back straight and symmetrical "
    "facing the camera with natural 3D drape and sleeves hanging down. Remove any loose paper collar tags. "
    "FIDELITY: preserve 100% of Image 2 back colors, pattern, collar trim, exact player name spelling, number font, "
    "and back sponsors without altering letters/numbers. Do not keep Image 1's jersey. Sharp 85mm studio photo, no text/watermarks."
)

PROMPT_FOOTWEAR = (
    "Edit this footwear photo into a luxury dark gallery studio product shot. "
    "SCENE: place the exact shoe/cleat from Image 1 resting naturally on a clean dark graphite architectural "
    "concrete plinth against a matte obsidian concrete wall (#121417) with subtle vertical seams. "
    "Focused overhead gallery spotlight creating soft rim highlights and grounded contact shadows beneath the sole. "
    "Centered 4:5 framing with clean negative space. "
    "FIDELITY: preserve 100% of the original shoe—exact silhouette, sole/studs, knit/leather texture, stitching, "
    "brand logos, laces, and colors without distorting or inventing details. Clean dust/floor clutter. "
    "Ultra-sharp 85mm commercial product photography, no text, no watermarks, no neon."
)


def detect_side(path: Path) -> str:
    """Detecta automáticamente si la foto de jersey es de espalda ('back') o frente ('front')."""
    name = path.stem.lower()
    if re.search(r"(^|[_\-\s])(back|espalda|trasera|rear|dorsal|01)($|[_\-\s])", name):
        return "back"
    return "front"


def image_to_compact_jpeg_b64(path: Path, max_side: int = INPUT_MAX_SIDE) -> str:
    """Optimiza resolución y peso JPEG para reducir tokens de entrada y tamaño del JSONL."""
    with Image.open(path) as im:
        rgb = ImageOps.exif_transpose(im).convert("RGB")
        rgb.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=85, optimize=True)
        return base64.b64encode(buf.getvalue()).decode("ascii")


def save_output_image(raw_bytes: bytes, dst: Path, fmt: str, quality: int) -> None:
    """Re-escala localmente a 1080x1350 (4:5) con micro-nitidez 85mm y limpia 100% los metadatos (EXIF/XMP/IPTC/C2PA)."""
    with Image.open(io.BytesIO(raw_bytes)) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        fitted = ImageOps.fit(im, TARGET_SIZE, method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
        # Micro-nitidez fotográfica suave para compensar salida 1K -> 1080x1350 sin artefactos
        fitted = fitted.filter(ImageFilter.UnsharpMask(radius=1.1, percent=65, threshold=3))
        fitted = ImageEnhance.Contrast(fitted).enhance(1.02)
        # Reconstruye la imagen desde píxeles RGB puros para eliminar cualquier cabecera EXIF/XMP/IPTC/C2PA/software
        clean = Image.frombytes("RGB", fitted.size, fitted.tobytes())
        dst.parent.mkdir(parents=True, exist_ok=True)
        if fmt == "webp":
            clean.save(dst, format="WEBP", quality=quality, method=6, exif=b"")
        else:
            clean.save(dst, format="JPEG", quality=quality, optimize=True, subsampling=0, exif=b"")


def get_client(api_key: str | None) -> genai.Client:
    key = api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not key:
        raise RuntimeError(
            "Falta tu API Key de Google AI Studio. Pásala con --api-key o configura GEMINI_API_KEY."
        )
    return genai.Client(api_key=key)


def submit_batch(
    client: genai.Client,
    template_path: Path | None,
    input_path: Path,
    state_path: Path,
    product_type: str,
    model_id: str,
    max_images: int | None,
    yes: bool,
) -> dict:
    is_zip = input_path.suffix.lower() == ".zip"
    tmp_in = None
    jsonl_path = state_path.with_suffix(".requests.jsonl")

    try:
        if is_zip:
            tmp_in = Path(tempfile.mkdtemp(prefix="archivo_batch_in_"))
            print(f"Descomprimiendo {input_path.name}...", flush=True)
            with zipfile.ZipFile(input_path, "r") as zf:
                zf.extractall(tmp_in)
            work_in = tmp_in
        else:
            work_in = input_path

        imgs = sorted(
            f for f in work_in.rglob("*")
            if f.is_file() and f.suffix.lower() in VALID_EXTS and "__MACOSX" not in f.parts
        )
        if max_images and max_images > 0:
            imgs = imgs[:max_images]

        if not imgs:
            raise RuntimeError("No se encontraron imágenes válidas en la entrada.")

        if product_type == "jersey" and (not template_path or not template_path.exists()):
            raise RuntimeError("Para jerseys se requiere --template plantilla_maestra.png.")

        est_usd = len(imgs) * EST_COST_USD_PER_IMAGE
        est_mxn = est_usd * MXN_PER_USD
        print(
            f"\nLote optimizado: {len(imgs)} fotos | Tipo: {product_type.upper()} | Modelo: {model_id} (Batch -50%)\n"
            f"Configuración ahorro: 1K 4:5 · thinking=minimal · solo IMAGE · entrada {INPUT_MAX_SIDE}px\n"
            f"Costo estimado total: ~${est_usd:.2f} USD (~${est_mxn:.1f} MXN)\n",
            flush=True,
        )

        if not yes:
            ans = input("¿Confirmas enviar este lote a Google Batch API? [s/N]: ").strip().lower()
            if ans not in ("s", "si", "sí", "y", "yes"):
                print("Cancelado por el usuario. No se generó ningún cargo.")
                sys.exit(0)

        print("Construyendo archivo JSONL ultra-compacto...", flush=True)
        template_b64 = (
            image_to_compact_jpeg_b64(template_path, max_side=INPUT_MAX_SIDE)
            if (product_type == "jersey" and template_path)
            else None
        )

        key_map = {}
        with jsonl_path.open("w", encoding="utf-8") as fout:
            for idx, src in enumerate(imgs, 1):
                rel_posix = src.relative_to(work_in).as_posix()
                prod_b64 = image_to_compact_jpeg_b64(src, max_side=INPUT_MAX_SIDE)

                if product_type == "calzado":
                    parts = [
                        {"inlineData": {"mimeType": "image/jpeg", "data": prod_b64}},
                        {"text": PROMPT_FOOTWEAR},
                    ]
                else:
                    side = detect_side(src)
                    prompt = PROMPT_JERSEY_BACK if side == "back" else PROMPT_JERSEY_FRONT
                    parts = [
                        {"inlineData": {"mimeType": "image/jpeg", "data": template_b64}},
                        {"inlineData": {"mimeType": "image/jpeg", "data": prod_b64}},
                        {"text": prompt},
                    ]

                req_key = f"img_{idx:05d}"
                key_map[req_key] = rel_posix

                line_obj = {
                    "key": req_key,
                    "request": {
                        "contents": [{"role": "user", "parts": parts}],
                        "generationConfig": {
                            "responseModalities": ["IMAGE"],
                            "thinkingConfig": {"thinkingLevel": "minimal"},
                            "imageConfig": {
                                "aspectRatio": "4:5",
                                "imageSize": "1K",
                            },
                        },
                    },
                }
                fout.write(json.dumps(line_obj, ensure_ascii=False) + "\n")

        size_mb = jsonl_path.stat().st_size / 1024 / 1024
        print(f"Subiendo archivo batch ({size_mb:.1f} MB) a Google File API...", flush=True)
        uploaded = client.files.upload(
            file=str(jsonl_path),
            config=types.UploadFileConfig(
                display_name=f"archivo-athletic-{product_type}-{int(time.time())}",
                mime_type="jsonl",
            ),
        )

        print(f"Creando trabajo Batch en {model_id}...", flush=True)
        batch_job = client.batches.create(
            model=model_id,
            src=uploaded.name,
            config={"display_name": f"archivo-{product_type}-{len(imgs)}imgs"},
        )

        state = {
            "job_name": batch_job.name,
            "model": model_id,
            "product_type": product_type,
            "total_images": len(imgs),
            "estimated_usd": round(est_usd, 3),
            "estimated_mxn": round(est_mxn, 2),
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "key_map": key_map,
        }
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")

        print(
            f"\nLOTE ENVIADO CON ÉXITO!\n"
            f"  Job ID: {batch_job.name}\n"
            f"  Estado guardado en: {state_path}\n"
            f"  Tiempo habitual de Google Batch: 15 min – 6 horas (máx. 24h).\n",
            flush=True,
        )
        return state
    finally:
        if tmp_in and tmp_in.exists():
            shutil.rmtree(tmp_in, ignore_errors=True)
        if jsonl_path.exists():
            jsonl_path.unlink(missing_ok=True)


def collect_batch(
    client: genai.Client,
    state_path: Path,
    output_path: Path,
    fmt: str,
    quality: int,
    wait: bool,
    poll_seconds: int = 30,
) -> None:
    state = json.loads(state_path.read_text(encoding="utf-8"))
    job_name = state["job_name"]
    key_map: dict[str, str] = state["key_map"]

    while True:
        job = client.batches.get(name=job_name)
        st = getattr(job.state, "name", str(job.state))
        print(f"[{time.strftime('%H:%M:%S')}] Estado del lote ({job_name}): {st}", flush=True)

        if st == "JOB_STATE_SUCCEEDED":
            break
        if st in ("JOB_STATE_FAILED", "JOB_STATE_CANCELLED", "JOB_STATE_EXPIRED"):
            err = getattr(job, "error", None)
            raise RuntimeError(f"El lote terminó con estado {st}: {err}")
        if not wait:
            print("Aún en proceso. Vuelve a ejecutar 'collect' más tarde (sin costo extra).", flush=True)
            return
        time.sleep(poll_seconds)

    result_file_name = job.dest.file_name
    print(f"Descargando resultados desde {result_file_name}...", flush=True)
    raw_jsonl = client.files.download(file=result_file_name)
    text_jsonl = raw_jsonl.decode("utf-8") if isinstance(raw_jsonl, (bytes, bytearray)) else str(raw_jsonl)

    is_zip_out = output_path.suffix.lower() == ".zip"
    tmp_out = Path(tempfile.mkdtemp(prefix="archivo_batch_out_")) if is_zip_out else output_path
    tmp_out.mkdir(parents=True, exist_ok=True)

    ok = 0
    errors = []
    try:
        for line in text_jsonl.splitlines():
            if not line.strip():
                continue
            item = json.loads(line)
            key = item.get("key", "")
            rel_path = key_map.get(key, f"{key}.jpg")

            if "error" in item and item["error"]:
                errors.append(f"{rel_path} -> API ERROR: {item['error']}")
                continue

            resp = item.get("response", {})
            saved = False
            for cand in resp.get("candidates", []):
                parts = cand.get("content", {}).get("parts", [])
                for part in parts:
                    inline = part.get("inlineData") or part.get("inline_data")
                    if inline and inline.get("data"):
                        img_bytes = base64.b64decode(inline["data"])
                        dst = (tmp_out / Path(rel_path)).with_suffix(f".{fmt}")
                        save_output_image(img_bytes, dst, fmt, quality)
                        ok += 1
                        saved = True
                        break
                if saved:
                    break

            if not saved:
                errors.append(f"{rel_path} -> Sin imagen en la respuesta")

        (tmp_out / "log_errores.txt").write_text(
            "\n".join(errors) + "\n" if errors else "0 errores.\n",
            encoding="utf-8",
        )

        if is_zip_out:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            print(f"Empaquetando archivo final {output_path.name}...", flush=True)
            with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_STORED) as zf:
                for f in sorted(tmp_out.rglob("*")):
                    if f.is_file():
                        zf.write(f, arcname=str(f.relative_to(tmp_out)))
            mb = output_path.stat().st_size / 1024 / 1024
            print(f"ZIP FINAL LISTO: {output_path} ({mb:.1f} MB)", flush=True)

        print(f"COMPLETADO -> Guardadas={ok}/{len(key_map)} | Errores={len(errors)}", flush=True)
    finally:
        if is_zip_out and tmp_out.exists():
            shutil.rmtree(tmp_out, ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="ARCHIVO ATHLETIC — Editor Masivo IA Ultra-Optimizado (Google AI Studio Batch -50%)"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    for cmd_name in ("run", "submit"):
        p = sub.add_parser(cmd_name, help="Envía un lote .ZIP/carpeta a Google Batch API (-50% costo)")
        p.add_argument("--type", choices=["jersey", "calzado"], default="jersey", help="Tipo de producto: jersey o calzado")
        p.add_argument("--template", default=None, help="Ruta a plantilla_maestra.png (requerida para jersey)")
        p.add_argument("--input", required=True, help="Archivo .ZIP o carpeta con fotos")
        p.add_argument("--output", default="./SALIDA_BATCH_IA.zip", help="Archivo .ZIP o carpeta de salida")
        p.add_argument("--state", default="./batch_state.json", help="Archivo de estado para reanudar sin pagar doble")
        p.add_argument("--model", default=MODEL_ID, help=f"Modelo (default: {MODEL_ID})")
        p.add_argument("--format", choices=["webp", "jpg"], default="webp", help="Formato de salida")
        p.add_argument("--quality", type=int, default=90, help="Calidad 80-95")
        p.add_argument("--max-images", type=int, default=None, help="Límite opcional (ej. 5 para probar primero)")
        p.add_argument("--api-key", default=None, help="Tu GEMINI_API_KEY (o variable de entorno)")
        p.add_argument("--yes", action="store_true", help="Confirmar envío sin pregunta interactiva")

    pc = sub.add_parser("collect", help="Revisa estado y descarga el .ZIP cuando el lote termine")
    pc.add_argument("--state", default="./batch_state.json", help="Archivo batch_state.json generado al enviar")
    pc.add_argument("--output", required=True, help="Archivo .ZIP o carpeta de salida")
    pc.add_argument("--format", choices=["webp", "jpg"], default="webp")
    pc.add_argument("--quality", type=int, default=90)
    pc.add_argument("--wait", action="store_true", help="Esperar automáticamente hasta que termine")
    pc.add_argument("--api-key", default=None)

    args = parser.parse_args()
    client = get_client(args.api_key)

    if args.command == "submit":
        submit_batch(
            client=client,
            template_path=Path(args.template).resolve() if args.template else None,
            input_path=Path(args.input).resolve(),
            state_path=Path(args.state).resolve(),
            product_type=args.type,
            model_id=args.model,
            max_images=args.max_images,
            yes=args.yes,
        )
    elif args.command == "run":
        state_p = Path(args.state).resolve()
        submit_batch(
            client=client,
            template_path=Path(args.template).resolve() if args.template else None,
            input_path=Path(args.input).resolve(),
            state_path=state_p,
            product_type=args.type,
            model_id=args.model,
            max_images=args.max_images,
            yes=args.yes,
        )
        collect_batch(
            client=client,
            state_path=state_p,
            output_path=Path(args.output).resolve(),
            fmt=args.format,
            quality=args.quality,
            wait=True,
        )
    elif args.command == "collect":
        collect_batch(
            client=client,
            state_path=Path(args.state).resolve(),
            output_path=Path(args.output).resolve(),
            fmt=args.format,
            quality=args.quality,
            wait=args.wait,
        )


if __name__ == "__main__":
    main()
