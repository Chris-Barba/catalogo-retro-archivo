#!/usr/bin/env python3
"""
ARCHIVO ATHLETIC — Interfaz Visual Dual (Nano Banana 3 Batch -50% + Local 0 Créditos)
======================================================================================
Abre en Visual Studio Code y presiona F5 (o el botón ▶ Run).

Modos incluidos:
  1. IA Fotorrealista (Google Batch API -50% · ~$0.35 MXN por foto):
     Usa tu propia API Key de Google AI Studio y `gemini-nano-banana-3`.
     Calcula el costo exacto en MXN antes de enviar y guarda el estado
     en `batch_state.json` para descargar después sin pagar doble.
  2. Motor Local v2 (0 créditos · 100% offline):
     Procesamiento masivo gratuito en tu computadora.
"""

import os
import subprocess
import sys
import threading
import tkinter as tk
import zipfile
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

BASE_DIR = Path(__file__).resolve().parent
BATCH_AI_SCRIPT = BASE_DIR / "archivo_batch_ai_editor.py"
LOCAL_SCRIPT = BASE_DIR / "archivo_local_mass_editor.py"
CLEAN_SCRIPT = BASE_DIR / "limpiar_metadatos.py"
DEFAULT_TEMPLATE = BASE_DIR / "plantilla_maestra.png"
DEFAULT_STATE = BASE_DIR / "batch_state.json"

VALID_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
EST_USD_PER_IMG = 0.0171
MXN_PER_USD = 20.0

BG_OBSIDIAN = "#121417"
BG_SURFACE = "#1A1D22"
FG_IVORY = "#F4F2ED"
FG_MUTED = "#9CA3AF"
ACCENT_GOLD = "#C5A059"
BORDER_DARK = "#262A30"


class ArchivoVisualApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("ARCHIVO ATHLETIC — Studio Editor Masivo (Batch IA -50% + Local)")
        self.geometry("820x700")
        self.configure(bg=BG_OBSIDIAN)
        self.resizable(True, True)

        self.mode_var = tk.StringVar(value="batch_ai")
        self.product_type_var = tk.StringVar(value="jersey")
        self.api_key_var = tk.StringVar(value=os.environ.get("GEMINI_API_KEY", ""))
        self.input_var = tk.StringVar()
        self.output_var = tk.StringVar()
        self.template_var = tk.StringVar(value=str(DEFAULT_TEMPLATE) if DEFAULT_TEMPLATE.exists() else "")
        self.format_var = tk.StringVar(value="webp")
        self.max_imgs_var = tk.StringVar(value="")  # Vacío = todas las fotos del ZIP
        self.cost_var = tk.StringVar(value="Selecciona un .ZIP para calcular el costo exacto en MXN antes de enviar.")
        self.running = False

        self._build_ui()

    def _build_ui(self) -> None:
        header = tk.Frame(self, bg=BG_OBSIDIAN, padx=24, pady=14)
        header.pack(fill="x")
        tk.Label(
            header,
            text="ARCHIVO ATHLETIC · STUDIO MASS EDITOR",
            font=("Segoe UI", 15, "bold"),
            fg=FG_IVORY,
            bg=BG_OBSIDIAN,
        ).pack(anchor="w")
        tk.Label(
            header,
            text="Nano Banana 3 Batch API (-50% · ~$0.35 MXN/foto)  |  Motor Local v2 (0 créditos)",
            font=("Segoe UI", 9),
            fg=ACCENT_GOLD,
            bg=BG_OBSIDIAN,
        ).pack(anchor="w", pady=(2, 0))

        # Selector de modo
        mode_bar = tk.Frame(self, bg=BG_SURFACE, padx=16, pady=10, highlightbackground=BORDER_DARK, highlightthickness=1)
        mode_bar.pack(fill="x", padx=24, pady=(0, 10))
        tk.Radiobutton(
            mode_bar,
            text="IA Fotorrealista — Nano Banana 3 Batch (-50% · ~$35 MXN / 100 fotos)",
            variable=self.mode_var,
            value="batch_ai",
            command=self._update_cost_estimate,
            bg=BG_SURFACE,
            fg=FG_IVORY,
            selectcolor=BG_OBSIDIAN,
            activebackground=BG_SURFACE,
            activeforeground=ACCENT_GOLD,
            font=("Segoe UI", 9, "bold"),
        ).pack(anchor="w")
        tk.Radiobutton(
            mode_bar,
            text="Motor Local v2 (0 créditos · 100% offline en tu PC)",
            variable=self.mode_var,
            value="local_v2",
            command=self._update_cost_estimate,
            bg=BG_SURFACE,
            fg=FG_MUTED,
            selectcolor=BG_OBSIDIAN,
            activebackground=BG_SURFACE,
            activeforeground=FG_IVORY,
            font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(4, 0))

        # Tarjeta principal
        card = tk.Frame(self, bg=BG_SURFACE, padx=20, pady=14, highlightbackground=BORDER_DARK, highlightthickness=1)
        card.pack(fill="x", padx=24)

        # API Key
        tk.Label(card, text="API Key Google AI Studio:", fg=ACCENT_GOLD, bg=BG_SURFACE, font=("Segoe UI", 9, "bold")).grid(
            row=0, column=0, sticky="w", pady=5
        )
        tk.Entry(
            card,
            textvariable=self.api_key_var,
            show="*",
            bg=BG_OBSIDIAN,
            fg=FG_IVORY,
            insertbackground=FG_IVORY,
            relief="flat",
        ).grid(row=0, column=1, columnspan=2, sticky="ew", padx=(10, 0), pady=5)

        self._add_path_row(card, "1. Archivo .ZIP con fotos:", self.input_var, self._pick_input, 1)
        self._add_path_row(card, "2. Archivo .ZIP de salida:", self.output_var, self._pick_output, 2)
        self._add_path_row(card, "3. Plantilla Maestra:", self.template_var, self._pick_template, 3)

        # Opciones
        opts = tk.Frame(card, bg=BG_SURFACE)
        opts.grid(row=4, column=0, columnspan=3, sticky="ew", pady=(10, 4))

        tk.Label(opts, text="Tipo:", fg=FG_MUTED, bg=BG_SURFACE, font=("Segoe UI", 9)).pack(side="left")
        ttk.Combobox(
            opts, textvariable=self.product_type_var, values=["jersey", "calzado"], width=9, state="readonly"
        ).pack(side="left", padx=(6, 14))

        tk.Label(opts, text="Formato:", fg=FG_MUTED, bg=BG_SURFACE, font=("Segoe UI", 9)).pack(side="left")
        ttk.Combobox(opts, textvariable=self.format_var, values=["webp", "jpg"], width=7, state="readonly").pack(
            side="left", padx=(6, 14)
        )

        tk.Label(
            opts, text="Límite (vacío=todas, ej. 5):", fg=FG_MUTED, bg=BG_SURFACE, font=("Segoe UI", 9)
        ).pack(side="left")
        lim_entry = tk.Entry(
            opts, textvariable=self.max_imgs_var, width=7, bg=BG_OBSIDIAN, fg=FG_IVORY, insertbackground=FG_IVORY, relief="flat"
        )
        lim_entry.pack(side="left", padx=(6, 0))
        lim_entry.bind("<KeyRelease>", lambda _e: self._update_cost_estimate())

        # Estimador de costo en vivo
        cost_box = tk.Frame(self, bg="#16191D", padx=16, pady=8, highlightbackground=ACCENT_GOLD, highlightthickness=1)
        cost_box.pack(fill="x", padx=24, pady=(10, 10))
        tk.Label(cost_box, textvariable=self.cost_var, fg=ACCENT_GOLD, bg="#16191D", font=("Consolas", 9, "bold")).pack(
            anchor="w"
        )

        # Botones de acción
        btns = tk.Frame(self, bg=BG_OBSIDIAN)
        btns.pack(fill="x", padx=24, pady=(0, 8))

        self.run_btn = tk.Button(
            btns,
            text="▶  ENVIAR Y PROCESAR LOTE",
            command=self._start_process,
            bg=ACCENT_GOLD,
            fg=BG_OBSIDIAN,
            activebackground="#D4B36E",
            font=("Segoe UI", 10, "bold"),
            relief="flat",
            cursor="hand2",
            pady=11,
        )
        self.run_btn.pack(side="left", fill="x", expand=True, padx=(0, 8))

        self.collect_btn = tk.Button(
            btns,
            text="⬇  DESCARGAR LOTE BATCH PENDIENTE",
            command=self._collect_pending,
            bg=BORDER_DARK,
            fg=FG_IVORY,
            activebackground="#363C45",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            cursor="hand2",
            pady=11,
            padx=14,
        )
        self.collect_btn.pack(side="right")

        clean_bar = tk.Frame(self, bg=BG_OBSIDIAN)
        clean_bar.pack(fill="x", padx=24, pady=(0, 8))
        self.clean_btn = tk.Button(
            clean_bar,
            text="LIMPIAR METADATOS (EXIF / XMP / C2PA) DE UN .ZIP  ·  0 CRÉDITOS",
            command=self._clean_existing_zip,
            bg=BG_SURFACE,
            fg=ACCENT_GOLD,
            activebackground=BORDER_DARK,
            activeforeground=FG_IVORY,
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            highlightbackground=BORDER_DARK,
            highlightthickness=1,
            cursor="hand2",
            pady=7,
        )
        self.clean_btn.pack(fill="x")

        self.progress = ttk.Progressbar(self, mode="indeterminate")
        self.progress.pack(fill="x", padx=24, pady=(0, 8))

        self.log_box = scrolledtext.ScrolledText(
            self,
            height=11,
            bg="#0C0E10",
            fg="#E5E7EB",
            font=("Consolas", 9),
            relief="flat",
            borderwidth=0,
        )
        self.log_box.pack(fill="both", expand=True, padx=24, pady=(0, 18))
        self._log("Listo. Pega tu API Key de Google AI Studio (aistudio.google.com), elige tu .ZIP y revisa el costo exacto.")

    def _add_path_row(self, parent: tk.Frame, label: str, var: tk.StringVar, cmd, row: int) -> None:
        tk.Label(parent, text=label, fg=FG_IVORY, bg=BG_SURFACE, font=("Segoe UI", 9, "bold")).grid(
            row=row, column=0, sticky="w", pady=5
        )
        tk.Entry(
            parent,
            textvariable=var,
            bg=BG_OBSIDIAN,
            fg=FG_IVORY,
            insertbackground=FG_IVORY,
            relief="flat",
            width=46,
        ).grid(row=row, column=1, sticky="ew", padx=10, pady=5)
        tk.Button(
            parent,
            text="Elegir...",
            command=cmd,
            bg=BORDER_DARK,
            fg=FG_IVORY,
            relief="flat",
            cursor="hand2",
            padx=12,
        ).grid(row=row, column=2, pady=5)
        parent.columnconfigure(1, weight=1)

    def _count_images_in_input(self) -> int:
        p_str = self.input_var.get().strip()
        if not p_str:
            return 0
        p = Path(p_str)
        if not p.exists():
            return 0
        count = 0
        try:
            if p.suffix.lower() == ".zip":
                with zipfile.ZipFile(p, "r") as zf:
                    for name in zf.namelist():
                        if "__MACOSX" in name or name.endswith("/"):
                            continue
                        if Path(name).suffix.lower() in VALID_EXTS:
                            count += 1
            elif p.is_dir():
                count = sum(1 for f in p.rglob("*") if f.is_file() and f.suffix.lower() in VALID_EXTS)
        except Exception:
            return 0
        return count

    def _update_cost_estimate(self) -> None:
        total = self._count_images_in_input()
        if total == 0:
            self.cost_var.set("Selecciona un .ZIP para calcular el costo exacto en MXN antes de enviar.")
            return
        lim_txt = self.max_imgs_var.get().strip()
        effective = min(total, int(lim_txt)) if lim_txt.isdigit() and int(lim_txt) > 0 else total

        if self.mode_var.get() == "local_v2":
            self.cost_var.set(f"Lote: {effective} fotos (de {total}) | Motor Local v2 -> COSTO: $0.00 MXN (0 créditos)")
        else:
            usd = effective * EST_USD_PER_IMG
            mxn = usd * MXN_PER_USD
            self.cost_var.set(
                f"Lote: {effective} fotos (de {total}) | Nano Banana 3 Batch (-50%) -> ~${usd:.2f} USD (~${mxn:.1f} MXN)"
            )

    def _pick_input(self) -> None:
        path = filedialog.askopenfilename(
            title="Selecciona tu archivo .ZIP con fotos de jerseys",
            filetypes=[("Archivo ZIP", "*.zip"), ("Todos los archivos", "*.*")],
        )
        if path:
            self.input_var.set(path)
            if not self.output_var.get():
                p = Path(path)
                self.output_var.set(str(p.with_name(f"{p.stem}_VITRINA_OSCURA.zip")))
            self._update_cost_estimate()

    def _pick_output(self) -> None:
        path = filedialog.asksaveasfilename(
            title="Guardar archivo .ZIP final",
            defaultextension=".zip",
            filetypes=[("Archivo ZIP", "*.zip")],
        )
        if path:
            self.output_var.set(path)

    def _pick_template(self) -> None:
        path = filedialog.askopenfilename(
            title="Selecciona tu Plantilla Maestra (PNG/JPG)",
            filetypes=[("Imágenes", "*.png *.jpg *.jpeg *.webp")],
        )
        if path:
            self.template_var.set(path)

    def _log(self, text: str) -> None:
        self.log_box.insert("end", text + "\n")
        self.log_box.see("end")

    def _start_process(self) -> None:
        if self.running:
            return
        if not self.input_var.get() or not self.output_var.get():
            messagebox.showwarning("Campos requeridos", "Selecciona el .ZIP de entrada y el .ZIP de salida.")
            return

        if self.mode_var.get() == "batch_ai":
            api_key = self.api_key_var.get().strip()
            if not api_key:
                messagebox.showwarning(
                    "Falta API Key",
                    "Pega tu API Key de Google AI Studio (aistudio.google.com) o cambia a Motor Local v2 (0 créditos).",
                )
                return
            ptype = self.product_type_var.get()
            if ptype == "jersey" and not self.template_var.get():
                messagebox.showwarning("Falta Plantilla", "Para jerseys selecciona plantilla_maestra.png.")
                return

            if not messagebox.askyesno("Confirmar envío Batch (-50%)", f"{self.cost_var.get()}\n\n¿Confirmas enviar este lote?"):
                return

            cmd = [
                sys.executable,
                str(BATCH_AI_SCRIPT),
                "run",
                "--type", ptype,
                "--input", self.input_var.get(),
                "--output", self.output_var.get(),
                "--state", str(DEFAULT_STATE),
                "--format", self.format_var.get(),
                "--api-key", api_key,
                "--yes",
            ]
            if self.template_var.get():
                cmd.extend(["--template", self.template_var.get()])
            lim_txt = self.max_imgs_var.get().strip()
            if lim_txt.isdigit() and int(lim_txt) > 0:
                cmd.extend(["--max-images", lim_txt])
        else:
            cmd = [
                sys.executable,
                str(LOCAL_SCRIPT),
                "--input", self.input_var.get(),
                "--output", self.output_var.get(),
                "--format", self.format_var.get(),
            ]
            if self.template_var.get():
                cmd.extend(["--template", self.template_var.get()])

        self._launch_subprocess(cmd)

    def _collect_pending(self) -> None:
        if self.running:
            return
        if not DEFAULT_STATE.exists():
            messagebox.showinfo("Sin lote pendiente", f"No existe {DEFAULT_STATE.name} todavía. Envía un lote primero.")
            return
        api_key = self.api_key_var.get().strip()
        if not api_key:
            messagebox.showwarning("Falta API Key", "Pega tu API Key de Google AI Studio para descargar el lote.")
            return
        out = self.output_var.get().strip() or str(BASE_DIR / "SALIDA_BATCH_IA.zip")
        cmd = [
            sys.executable,
            str(BATCH_AI_SCRIPT),
            "collect",
            "--state", str(DEFAULT_STATE),
            "--output", out,
            "--format", self.format_var.get(),
            "--api-key", api_key,
            "--wait",
        ]
        self._launch_subprocess(cmd)

    def _clean_existing_zip(self) -> None:
        if self.running:
            return
        src = self.input_var.get().strip()
        if not src or not Path(src).exists():
            src = filedialog.askopenfilename(
                title="Selecciona el .ZIP de fotos ya editadas para limpiar metadatos",
                filetypes=[("Archivo ZIP", "*.zip")],
            )
            if not src:
                return
        p = Path(src)
        dst = filedialog.asksaveasfilename(
            title="Guardar .ZIP con fotos limpias (sin metadatos EXIF/XMP/C2PA)",
            initialfile=f"{p.stem}_SIN_METADATOS.zip",
            defaultextension=".zip",
            filetypes=[("Archivo ZIP", "*.zip")],
        )
        if not dst:
            return
        cmd = [
            sys.executable,
            str(CLEAN_SCRIPT),
            "--input", src,
            "--output", dst,
            "--format", self.format_var.get(),
        ]
        self._launch_subprocess(cmd)

    def _launch_subprocess(self, cmd: list[str]) -> None:
        self.running = True
        self.run_btn.config(state="disabled", text="PROCESANDO...")
        self.collect_btn.config(state="disabled")
        self.clean_btn.config(state="disabled")
        self.progress.start(12)
        safe_cmd = [c if (i == 0 or cmd[i - 1] != "--api-key") else "***API_KEY***" for i, c in enumerate(cmd)]
        self._log("\n> " + " ".join(safe_cmd))
        threading.Thread(target=self._run_worker, args=(cmd,), daemon=True).start()

    def _run_worker(self, cmd: list[str]) -> None:
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            assert proc.stdout is not None
            for line in proc.stdout:
                self.after(0, self._log, line.rstrip())
            code = proc.wait()
            if code == 0:
                self.after(0, lambda: messagebox.showinfo("Listo", "Proceso completado con éxito."))
            else:
                self.after(0, lambda: messagebox.showerror("Error", f"El proceso terminó con código {code}. Revisa el log."))
        except Exception as exc:
            self.after(0, self._log, f"ERROR: {exc}")
        finally:
            self.after(0, self._reset_ui)

    def _reset_ui(self) -> None:
        self.running = False
        self.progress.stop()
        self.run_btn.config(state="normal", text="▶  ENVIAR Y PROCESAR LOTE")
        self.collect_btn.config(state="normal")
        self.clean_btn.config(state="normal")


if __name__ == "__main__":
    app = ArchivoVisualApp()
    app.mainloop()
