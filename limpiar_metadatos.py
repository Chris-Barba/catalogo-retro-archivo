#!/usr/bin/env python3
"""
ARCHIVO ATHLETIC — Limpiador Masivo de Metadatos (EXIF / XMP / IPTC / C2PA)
===========================================================================
Re-codifica cada imagen desde sus píxeles RGB puros eliminando todas las
cabeceras de metadatos (EXIF, XMP, IPTC, C2PA, perfiles y etiquetas de software)
para dejar archivos limpios y ligeros listos para tienda online y redes sociales.

Uso:
    python limpiar_metadatos.py --input FOTOS.zip --output FOTOS_LIMPIO.zip --format jpg
"""

import argparse
import io
import sys
import zipfile
from pathlib import Path

from PIL import Image, ImageOps

VALID_EXTS = {".jpg", ".jpeg", ".png", ".webp"}


def clean_image_bytes(raw_bytes: bytes, fmt: str, quality: int) -> bytes:
    with Image.open(io.BytesIO(raw_bytes)) as im:
        rgb = ImageOps.exif_transpose(im).convert("RGB")
        # Nueva imagen creada solo desde píxeles RGB puros (0 metadatos heredados)
        clean = Image.frombytes("RGB", rgb.size, rgb.tobytes())
        out_buf = io.BytesIO()
        if fmt == "webp":
            clean.save(out_buf, format="WEBP", quality=quality, method=6, exif=b"")
        else:
            clean.save(out_buf, format="JPEG", quality=quality, optimize=True, subsampling=0, exif=b"")
        return out_buf.getvalue()


def process_zip(input_zip: Path, output_zip: Path, fmt: str, quality: int) -> None:
    output_zip.parent.mkdir(parents=True, exist_ok=True)
    ok = 0
    errors = 0
    with zipfile.ZipFile(input_zip, "r") as zin, zipfile.ZipFile(
        output_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=6
    ) as zout:
        entries = [
            info
            for info in zin.infolist()
            if not info.is_dir()
            and "__MACOSX" not in info.filename
            and Path(info.filename).suffix.lower() in VALID_EXTS
        ]
        total = len(entries)
        print(f"Limpiando metadatos de {total} fotos en {input_zip.name}...", flush=True)
        for idx, info in enumerate(entries, 1):
            try:
                raw = zin.read(info.filename)
                cleaned = clean_image_bytes(raw, fmt=fmt, quality=quality)
                new_ext = ".webp" if fmt == "webp" else ".jpg"
                out_name = str(Path(info.filename).with_suffix(new_ext)).replace("\\", "/")
                zout.writestr(out_name, cleaned)
                ok += 1
                if idx % 25 == 0 or idx == total:
                    print(f"  [{idx}/{total}] limpiadas...", flush=True)
            except Exception as exc:
                errors += 1
                print(f"  [ERROR] {info.filename}: {exc}", flush=True)
    size_mb = output_zip.stat().st_size / (1024 * 1024)
    print(f"\nLISTO: {ok} fotos limpias ({errors} errores) -> {output_zip} ({size_mb:.1f} MB)", flush=True)


def process_dir(input_dir: Path, output_dir: Path, fmt: str, quality: int) -> None:
    imgs = sorted(
        f
        for f in input_dir.rglob("*")
        if f.is_file() and f.suffix.lower() in VALID_EXTS and "__MACOSX" not in f.parts
    )
    total = len(imgs)
    ok = 0
    errors = 0
    print(f"Limpiando metadatos de {total} fotos en {input_dir}...", flush=True)
    for idx, src in enumerate(imgs, 1):
        try:
            rel = src.relative_to(input_dir)
            new_ext = ".webp" if fmt == "webp" else ".jpg"
            dst = (output_dir / rel).with_suffix(new_ext)
            dst.parent.mkdir(parents=True, exist_ok=True)
            cleaned = clean_image_bytes(src.read_bytes(), fmt=fmt, quality=quality)
            dst.write_bytes(cleaned)
            ok += 1
            if idx % 25 == 0 or idx == total:
                print(f"  [{idx}/{total}] limpiadas...", flush=True)
        except Exception as exc:
            errors += 1
            print(f"  [ERROR] {src.name}: {exc}", flush=True)
    print(f"\nLISTO: {ok} fotos limpias ({errors} errores) -> {output_dir}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Limpia metadatos EXIF/XMP/IPTC/C2PA de fotos o ZIPs.")
    parser.add_argument("--input", required=True, help="Archivo .ZIP o carpeta de entrada")
    parser.add_argument("--output", required=True, help="Archivo .ZIP o carpeta de salida limpia")
    parser.add_argument("--format", choices=["jpg", "webp"], default="jpg", help="Formato de salida")
    parser.add_argument("--quality", type=int, default=92, help="Calidad de compresión (default 92)")
    args = parser.parse_args()

    inp = Path(args.input)
    out = Path(args.output)
    if not inp.exists():
        print(f"No existe la entrada: {inp}", file=sys.stderr)
        sys.exit(1)

    if inp.suffix.lower() == ".zip":
        process_zip(inp, out, args.format, args.quality)
    else:
        process_dir(inp, out, args.format, args.quality)


if __name__ == "__main__":
    main()
