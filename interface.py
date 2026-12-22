import ctypes
import math
import sys
import tkinter as tk
from tkinter import font as tkfont, messagebox

# Ativa nitidez HiDPI no Windows
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass


def _rounded_rect(canvas, x1, y1, x2, y2, r=18, **kw):
    """Desenha retângulo com cantos arredondados suaves em Canvas."""
    pts = [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    ]
    return canvas.create_polygon(pts, smooth=True, splinesteps=20, **kw)


def _desenhar_icone_axial(canvas, cx, cy, r, cor):
    """Ilustração vetorial minimalista de um rotor axial (hélice)."""
    # Anel externo da carcaça
    canvas.create_oval(cx - r, cy - r, cx + r, cy + r, outline="#2a2d36", width=2)
    canvas.create_oval(cx - r * 0.88, cy - r * 0.88, cx + r * 0.88, cy + r * 0.88, outline=cor, width=1.4, dash=(4, 4))
    # 5 pás axiais
    for k in range(5):
        a0 = k * (2 * math.pi / 5) - math.pi / 2
        pts = []
        for s in range(9):
            f = s / 8.0
            rl = r * (0.28 + 0.56 * f)
            ang = a0 + 0.25 * math.sin(f * math.pi * 0.75) - (0.28 - 0.06 * f)
            pts.append((cx + rl * math.cos(ang), cy + rl * math.sin(ang)))
        for s in range(8, -1, -1):
            f = s / 8.0
            rl = r * (0.28 + 0.56 * f)
            ang = a0 + 0.25 * math.sin(f * math.pi * 0.75) + (0.28 - 0.06 * f)
            pts.append((cx + rl * math.cos(ang), cy + rl * math.sin(ang)))
        canvas.create_polygon([c for p in pts for c in p], fill=cor, outline="#93c5fd", width=1, smooth=True)
    # Cubo central
    rh = r * 0.28
    canvas.create_oval(cx - rh, cy - rh, cx + rh, cy + rh, fill="#161618", outline=cor, width=2)
    canvas.create_oval(cx - rh * 0.4, cy - rh * 0.4, cx + rh * 0.4, cy + rh * 0.4, fill=cor, outline="")


def _desenhar_icone_centrifuga(canvas, cx, cy, r, cor):
    """Ilustração vetorial minimalista de um rotor centrífugo radial (pás curvadas para trás)."""
    # Anel da voluta externa
    canvas.create_oval(cx - r, cy - r, cx + r, cy + r, outline="#2a2d36", width=2)
    canvas.create_oval(cx - r * 0.86, cy - r * 0.86, cx + r * 0.86, cy + r * 0.86, outline=cor, width=1.4, dash=(4, 4))
    # 6 pás curvadas para trás
    for k in range(6):
        a0 = k * (2 * math.pi / 6)
        pts = []
        for s in range(10):
            f = s / 9.0
            rl = r * (0.28 + 0.54 * f)
            ang = a0 - 0.72 * (f ** 1.15)
            pts.append((cx + rl * math.cos(ang), cy + rl * math.sin(ang)))
        canvas.create_line([c for p in pts for c in p], fill=cor, width=4.0, capstyle=tk.ROUND, smooth=True)
    # Olho de sucção
    rh = r * 0.28
    canvas.create_oval(cx - rh, cy - rh, cx + rh, cy + rh, fill="#161618", outline=cor, width=2)
    canvas.create_oval(cx - rh * 0.42, cy - rh * 0.42, cx + rh * 0.42, cy + rh * 0.42, fill="#0c0c0e", outline="#6ee7b7", width=1.2)


class PumpCard(tk.Canvas):
    def __init__(self, parent, titulo, sub, specs, badge, cor, cor_hover, tipo, comando, f_ui, f_disp):
        super().__init__(parent, width=360, height=340, bg="#0c0c0e", highlightthickness=0, cursor="hand2")
        self.titulo = titulo
        self.sub = sub
        self.specs = specs
        self.badge = badge
        self.cor = cor
        self.cor_hover = cor_hover
        self.tipo = tipo
        self.comando = comando
        self.f_ui = f_ui
        self.f_disp = f_disp
        self._hover = False

        self.bind("<Configure>", lambda e: self.redraw())
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<ButtonRelease-1>", lambda e: self.comando())

    def _set_hover(self, st):
        self._hover = st
        self.redraw()

    def redraw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 100 or h < 100:
            return

        bg_card = "#1c1c21" if self._hover else "#151518"
        borda = self.cor if self._hover else "#2a2a30"
        lw = 1.8 if self._hover else 1.2

        # Corpo principal arredondado
        _rounded_rect(self, 4, 4, w - 4, h - 4, r=22, fill=bg_card, outline=borda, width=lw)

        # Ilustração vetorial no topo
        cx, cy = w / 2.0, 92
        # Halo sutil atrás do ícone
        halo = "#112238" if self.tipo == "axial" else "#10281c"
        self.create_oval(cx - 52, cy - 52, cx + 52, cy + 52, fill=halo, outline="")
        if self.tipo == "axial":
            _desenhar_icone_axial(self, cx, cy, 42, self.cor)
        else:
            _desenhar_icone_centrifuga(self, cx, cy, 42, self.cor)

        # Título e subtítulo
        self.create_text(cx, 166, text=self.titulo, fill="#f5f5f7", font=(self.f_disp, 16, "bold"))
        self.create_text(cx, 190, text=self.sub, fill="#a1a1a6", font=(self.f_ui, 9))

        # Pílula de faixa operacional
        bw = 210
        _rounded_rect(self, cx - bw / 2, 212, cx + bw / 2, 238, r=13, fill="#0e0e11", outline="#2a2a30", width=1)
        self.create_text(cx, 225, text=self.badge, fill=self.cor, font=(self.f_ui, 8, "bold"))

        # Linha discreta com especificações
        self.create_text(cx, 260, text=self.specs, fill="#6e6e73", font=(self.f_ui, 8))

        # Botão estilo pílula
        btn_cor = self.cor_hover if self._hover else self.cor
        _rounded_rect(self, 34, h - 62, w - 34, h - 22, r=14, fill=btn_cor, outline="")
        self.create_text(cx, h - 42, text=f"Abrir {self.titulo}   →", fill="#ffffff", font=(self.f_ui, 9, "bold"))


class HydroLauncher(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("HydroStudio — Seletor de Bombas")
        self.configure(bg="#0c0c0e")
        self.resizable(False, False)

        familias = set(tkfont.families())
        self.f_ui = "Segoe UI Variable Text" if "Segoe UI Variable Text" in familias else "Segoe UI"
        self.f_disp = "Segoe UI Variable Display" if "Segoe UI Variable Display" in familias else self.f_ui

        self._centralizar(840, 520)
        self._construir_ui()
        self.after(80, self._titlebar_escura)

    def _centralizar(self, w, h):
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{w}x{h}+{(sw - w)//2}+{(sh - h)//2}")

    def _titlebar_escura(self):
        if sys.platform != "win32":
            return
        try:
            self.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.winfo_id())
            v = ctypes.c_int(1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(v), ctypes.sizeof(v))
        except Exception:
            pass

    def _construir_ui(self):
        # Topo minimalista
        hdr = tk.Frame(self, bg="#0c0c0e")
        hdr.pack(pady=(34, 22))

        tk.Label(
            hdr, text="HYDROSTUDIO", bg="#0c0c0e", fg="#f5f5f7",
            font=(self.f_disp, 24, "bold")
        ).pack()
        tk.Label(
            hdr, text="Selecione a bancada de projeto hidrodinâmico",
            bg="#0c0c0e", fg="#8e8e93", font=(self.f_ui, 10)
        ).pack(pady=(4, 0))

        # Área dos cards
        row = tk.Frame(self, bg="#0c0c0e")
        row.pack(fill="both", expand=True, padx=44)

        card_ax = PumpCard(
            row,
            titulo="Bomba Axial",
            sub="Hélice • Alta Vazão • Baixa Altura",
            badge="nqA: 450 – 1000  |  H ≤ 15 m",
            specs="Göttingen 428  •  3D  •  CFD 2D  •  OpenFOAM",
            cor="#0a84ff",
            cor_hover="#3395ff",
            tipo="axial",
            comando=self._abrir_axial,
            f_ui=self.f_ui,
            f_disp=self.f_disp,
        )
        card_ax.pack(side="left", fill="both", expand=True, padx=(0, 12))

        card_cf = PumpCard(
            row,
            titulo="Bomba Centrífuga",
            sub="Radial / Voluta • Alta Altura • Média Vazão",
            badge="nq: 10 – 80  |  D₁, D₂, b₁, b₂",
            specs="Wiesner  •  Atrito de Disco  •  Voluta",
            cor="#30d158",
            cor_hover="#4be070",
            tipo="centrifuga",
            comando=self._abrir_centrifuga,
            f_ui=self.f_ui,
            f_disp=self.f_disp,
        )
        card_cf.pack(side="right", fill="both", expand=True, padx=(12, 0))

        # Rodapé
        tk.Label(
            self,
            text="Água 25 °C  •  60 Hz  •  Henn · Pfleiderer · Stepanoff · Gülich",
            bg="#0c0c0e", fg="#545458", font=(self.f_ui, 8)
        ).pack(side="bottom", pady=20)

    def _abrir_axial(self):
        self.destroy()
        try:
            from hydro_axial import HydroAxialWorkbenchApp
            HydroAxialWorkbenchApp().mainloop()
        except ImportError:
            messagebox.showerror("Arquivo não encontrado", "Renomeie o seu script axial para 'hydro_axial.py' na mesma pasta.")

    def _abrir_centrifuga(self):
        self.destroy()
        try:
            from hydro_centrifuga import HydroCentrifugalWorkbenchApp
            HydroCentrifugalWorkbenchApp().mainloop()
        except ImportError:
            messagebox.showinfo(
                "Próximo passo",
                "Módulo 'hydro_centrifuga.py' pronto para ser criado.\nQuer que eu gere ele completo agora?"
            )


if __name__ == "__main__":
    HydroLauncher().mainloop()