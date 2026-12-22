import ctypes
import math
import os
import random
import sys
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, font as tkfont

APP_NOME = "HYDROCENTRIFUGA"
APP_VERSAO = "4.0"

try:
    from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageTk
    AA_OK = True
except Exception:
    AA_OK = False

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

# =========================================================================
#  1. CONSTANTES FÍSICAS E NÚCLEO HIDRODINÂMICO — CENTRÍFUGA RADIAL
# =========================================================================
G = 9.81
RHO = 997.0             # Água a 25 °C [kg/m³]
NU_VISC = 0.893e-6      # Viscosidade cinemática [m²/s]
P_ATM = 101325.0        # Pressão atmosférica [Pa]
P_VAP = 3169.0          # Pressão de vapor a 25 °C [Pa]
H_ATM_LIQ = (P_ATM - P_VAP) / (RHO * G)  # ~ 10.04 m.c.a.
H_MAX_CENT = 150.0      # Limite prático estágio único radial [m]

PADRAO = {
    "Q": 0.120, "H": 45.0, "n": 1750,
    "D1": 0.180, "D2": 0.360, "b1": 0.042, "b2": 0.022,
    "N": 6, "beta1": 22.0, "beta2": 26.0, "t_pa": 0.006,
    "hs": 2.00, "hps": 0.40,
}


def calcular_npshd(hs: float, hps: float) -> float:
    return H_ATM_LIQ + hs - hps


def fator_bloqueio(D: float, N: int, t_pa: float, beta_deg: float) -> float:
    sin_b = max(0.10, math.sin(math.radians(beta_deg)))
    bloqueio = (max(1, int(N)) * t_pa) / max(1e-4, math.pi * D * sin_b)
    return min(0.98, max(0.70, 1.0 - bloqueio))


def fator_escorregamento_wiesner(D1: float, D2: float, beta2_deg: float, N: int) -> tuple:
    sin_b2 = max(0.05, math.sin(math.radians(beta2_deg)))
    N_eff = max(3, int(N))
    sigma_base = 1.0 - (math.sqrt(sin_b2) / (N_eff ** 0.70))
    eps_lim = math.exp(-8.16 * sin_b2 / N_eff)
    razao = D1 / max(1e-4, D2)
    if razao > eps_lim and eps_lim < 0.99:
        f_corr = 1.0 - (((razao - eps_lim) / (1.0 - eps_lim)) ** 3)
        sigma_corr = sigma_base * max(0.50, f_corr)
    else:
        sigma_corr = sigma_base
    return min(0.95, max(0.55, sigma_corr)), eps_lim, razao


def numero_pas_pfleiderer(D1: float, D2: float, beta1: float, beta2: float) -> int:
    if D2 <= D1 + 1e-4:
        return 6
    bm = math.radians(0.5 * (beta1 + beta2))
    n_est = 6.5 * ((D2 + D1) / (D2 - D1)) * math.sin(bm)
    return int(min(10, max(4, round(n_est))))


def calcular_secao_radial(frac: float, D1: float, D2: float, b1: float, b2: float,
                          n: int, N: int, beta1: float, beta2: float, t_pa: float, res: dict) -> dict:
    D = D1 + frac * (D2 - D1)
    b = b1 + frac * (b2 - b1)
    u = math.pi * D * (float(n) / 60.0)
    beta = beta1 + frac * (beta2 - beta1)
    esp_loc = max(0.0025, t_pa * (1.20 - 0.35 * frac))
    tau = fator_bloqueio(D, N, esp_loc, beta)
    A_loc = max(1e-5, math.pi * D * b * tau)
    cm = (res["Q_ref"] / max(0.5, res["eta_v"])) / A_loc
    cu = max(0.0, frac * res["cu2"])
    c_abs = math.hypot(cm, cu)
    w = math.hypot(cm, max(0.1, u - cu))
    alpha = math.degrees(math.atan2(cm, max(1e-3, cu))) if cu > 0.05 else 90.0
    return {
        "D": D, "b": b, "u": u, "cm": cm, "cu": cu, "c_abs": c_abs,
        "w": w, "beta": beta, "alpha": alpha, "passo": math.pi * D / max(1, N),
        "tau": tau, "t_pa": esp_loc,
    }


def calcular_rotor(Q, H_ref, n, D1, D2, b1, b2, N, beta1, beta2, t_pa=0.006, hs=2.00, hps=0.40) -> dict:
    n_rps = float(n) / 60.0
    omega = 2.0 * math.pi * n_rps
    D2 = max(D2, D1 + 0.03)
    R2 = D2 / 2.0
    u1, u2 = math.pi * D1 * n_rps, math.pi * D2 * n_rps

    tau1 = fator_bloqueio(D1, N, max(0.0025, t_pa * 1.20), beta1)
    tau2 = fator_bloqueio(D2, N, max(0.0025, t_pa * 0.85), beta2)
    A1 = max(1e-5, math.pi * D1 * b1 * tau1)
    A2 = max(1e-5, math.pi * D2 * b2 * tau2)

    s_folga = max(0.0002, 0.0012 * D1)
    q_fuga = 0.62 * (math.pi * D1 * s_folga) * math.sqrt(2.0 * G * max(0.5, 0.75 * H_ref))
    eta_v = min(0.985, max(0.75, Q / max(1e-5, Q + q_fuga)))

    Q_rotor = Q / eta_v
    cm1, cm2 = Q_rotor / A1, Q_rotor / A2

    sigma_slip, eps_lim, d1_d2 = fator_escorregamento_wiesner(D1, D2, beta2, N)
    tan_b2 = max(0.08, math.tan(math.radians(beta2)))
    cu2 = max(0.1, sigma_slip * u2 - cm2 / tan_b2)
    H_euler = (u2 * cu2) / G

    w1 = math.hypot(cm1, u1)
    w2 = math.hypot(cm2, max(0.05, u2 - cu2))
    c2 = math.hypot(cm2, cu2)
    beta1_fl = math.degrees(math.atan2(cm1, max(0.05, u1)))
    alpha2 = math.degrees(math.atan2(cm2, max(0.05, cu2)))

    tan_b1 = max(0.08, math.tan(math.radians(beta1)))
    p_choque = 0.58 * ((cm1 / tan_b1 - u1) ** 2) / (2.0 * G)

    L_canal = max(0.03, (D2 - D1) / (2.0 * max(0.25, math.sin(math.radians(0.5 * (beta1 + beta2))))))
    passo1, passo2 = math.pi * D1 / max(1, N), math.pi * D2 / max(1, N)
    Dh1 = (2.0 * b1 * passo1) / max(1e-4, b1 + passo1)
    Dh2 = (2.0 * b2 * passo2) / max(1e-4, b2 + passo2)
    Dh_canal = max(0.005, 0.5 * (Dh1 + Dh2))
    w_m = 0.5 * (w1 + w2)
    re_ch = max(1e4, (w_m * Dh_canal) / NU_VISC)
    cf = 0.074 * (re_ch ** -0.20)
    p_atrito = 4.0 * cf * (L_canal / Dh_canal) * (w_m ** 2) / (2.0 * G)
    p_difusao = 0.25 * (max(0.0, w1 - w2) ** 2) / (2.0 * G)
    p_voluta = 0.14 * (c2 ** 2) / (2.0 * G)

    H_perdas = p_choque + p_atrito + p_difusao + p_voluta
    H_real = max(0.5, H_euler - H_perdas)
    eta_h = min(0.94, max(0.15, H_real / max(H_euler, 0.5)))

    P_hid_kW = (RHO * G * Q * H_real) / 1000.0
    # Daily & Nece (1960): Cm já inclui ambas as faces do disco
    re_d = max(1e5, (omega * (R2 ** 2)) / NU_VISC)
    cm_disco = 0.08 / ((0.04 ** (1.0 / 6.0)) * (re_d ** 0.25))
    P_disco_kW = (0.5 * cm_disco * RHO * (omega ** 3) * (R2 ** 5)) / 1000.0
    P_mec_kW = 0.015 * P_hid_kW + 0.15
    P_eixo_kW = (P_hid_kW / max(0.15, eta_h * eta_v)) + P_disco_kW + P_mec_kW
    eta_t = min(0.92, max(0.05, P_hid_kW / max(0.1, P_eixo_kW)))
    eta_m = min(0.99, max(0.60, (P_hid_kW / max(0.15, eta_h * eta_v)) / max(0.1, P_eixo_kW)))
    torque_kNm = P_eixo_kW / max(0.1, omega)

    nq = float(n) * math.sqrt(max(Q, 1e-4)) / (max(H_real, 0.5) ** 0.75)
    sigma_thoma = 0.0012 * (nq ** (4.0 / 3.0))
    NPSHr = max(0.8, sigma_thoma * H_real)
    NPSHd = calcular_npshd(hs, hps)
    margem_npsh = NPSHd - NPSHr
    cavitando = NPSHr >= NPSHd
    Ss = float(n) * math.sqrt(max(Q, 1e-4)) / (NPSHr ** 0.75)
    F_axial_kN = (RHO * G * H_real * (math.pi / 4.0) * (D1 ** 2) * 0.65) / 1000.0

    return {
        "valido": (H_euler - H_perdas) > 0.5 and 0.005 <= Q <= 2.5,
        "Q_ref": Q, "n_rps": n_rps, "omega": omega,
        "D1": D1, "D2": D2, "b1": b1, "b2": b2, "t_pa": t_pa,
        "tau1": tau1, "tau2": tau2, "A1": A1, "A2": A2,
        "u1": u1, "u2": u2, "cm1": cm1, "cm2": cm2,
        "cu2": cu2, "c2": c2, "w1": w1, "w2": w2,
        "beta1_fl": beta1_fl, "alpha2": alpha2,
        "sigma_slip": sigma_slip, "eps_lim": eps_lim, "d1_d2": d1_d2,
        "s_folga": s_folga, "q_fuga": q_fuga,
        "H_euler": H_euler, "H_real": H_real, "H_perdas": H_perdas,
        "p_choque": p_choque, "p_atrito": p_atrito, "p_voluta": p_voluta, "p_difusao": p_difusao,
        "P_hid_kW": P_hid_kW, "P_disco_kW": P_disco_kW, "P_mec_kW": P_mec_kW, "P_eixo_kW": P_eixo_kW,
        "torque_kNm": torque_kNm,
        "eta_h": eta_h, "eta_v": eta_v, "eta_m": eta_m, "eta_t": eta_t,
        "nq": nq, "Ss": Ss, "phi": cm2 / max(0.1, u2),
        "psi": (2.0 * G * H_real) / max(0.1, u2 ** 2),
        "de_haller": w2 / max(0.1, w1),
        "N_rec": numero_pas_pfleiderer(D1, D2, beta1, beta2),
        "sigma_thoma": sigma_thoma, "NPSHr": NPSHr, "NPSHd": NPSHd,
        "margem_npsh": margem_npsh, "cavitando": cavitando,
        "hs": hs, "hps": hps, "F_axial_kN": F_axial_kN,
        "re_ch": re_ch, "re_d": re_d, "cf": cf, "cm_disco": cm_disco,
    }


FAIXA_Q = 1.45


def ponto_nominal(n, D1, D2, b1, b2, N, beta1, beta2, t_pa=0.006, hs=2.00, hps=0.40) -> dict:
    u1 = math.pi * D1 * (float(n) / 60.0)
    tau1 = fator_bloqueio(D1, N, max(0.0025, t_pa * 1.20), beta1)
    A1 = max(1e-5, math.pi * D1 * b1 * tau1)
    Qn = max(0.01, u1 * math.tan(math.radians(beta1)) * A1 * 0.96)
    H = 40.0
    for _ in range(6):
        r = calcular_rotor(Qn, H, n, D1, D2, b1, b2, N, beta1, beta2, t_pa, hs, hps)
        H = r["H_real"]
        Qn = max(0.01, u1 * math.tan(math.radians(beta1)) * A1 * r["eta_v"])
    r = calcular_rotor(Qn, H, n, D1, D2, b1, b2, N, beta1, beta2, t_pa, hs, hps)
    r["Qn"] = Qn
    return r


def calcular_operacao(Q, n, D1, D2, b1, b2, N, beta1, beta2, nom=None, t_pa=0.006, hs=2.00, hps=0.40) -> dict:
    nom = nom or ponto_nominal(n, D1, D2, b1, b2, N, beta1, beta2, t_pa, hs, hps)
    Qn, Hn = max(1e-4, nom["Qn"]), nom["H_real"]
    q = max(0.0, Q / Qn)

    cm1 = (Q / nom["eta_v"]) / nom["A1"]
    cm2 = (Q / nom["eta_v"]) / nom["A2"]
    cu2 = max(0.05, nom["sigma_slip"] * nom["u2"] - cm2 / max(0.08, math.tan(math.radians(beta2))))
    H_euler = (nom["u2"] * cu2) / G

    k_ch = max(0.18 * Hn, nom["p_choque"] * 2.5)
    p_atrito_op = nom["p_atrito"] * (q ** 2)
    p_voluta_op = nom["p_voluta"] * (q ** 2)
    p_difusao_op = nom["p_difusao"] * (q ** 2)
    p_choque_op = k_ch * ((q - 1.0) ** 2)
    H_perdas = p_atrito_op + p_voluta_op + p_difusao_op + p_choque_op
    H_real = max(0.5, H_euler - H_perdas)

    eta_h = min(0.95, max(0.05, H_real / max(H_euler, 0.5)))
    P_hid = (RHO * G * Q * H_real) / 1000.0
    P_euler_kW = (RHO * G * (Q / nom["eta_v"]) * max(H_euler, 0.1)) / 1000.0
    P_recirc_kW = 0.32 * nom["P_eixo_kW"] * ((max(0.0, 0.65 - q) / 0.65) ** 2.2)
    P_eixo = max(0.2, P_euler_kW + P_recirc_kW + nom["P_disco_kW"] + nom["P_mec_kW"])
    eta_t = min(0.92, max(0.0, P_hid / P_eixo))

    w1 = math.hypot(cm1, nom["u1"])
    w2 = math.hypot(cm2, max(0.05, nom["u2"] - cu2))
    c2 = math.hypot(cm2, cu2)

    nq_op = float(n) * math.sqrt(max(Q, 1e-4)) / (H_real ** 0.75)
    sigma_op = 0.0012 * (nq_op ** (4.0 / 3.0))
    NPSHr_op = max(0.8, sigma_op * H_real)
    NPSHd = calcular_npshd(hs, hps)
    margem = NPSHd - NPSHr_op
    cav = NPSHr_op >= NPSHd
    Ss = float(n) * math.sqrt(max(Q, 1e-4)) / (NPSHr_op ** 0.75)

    r = dict(nom)
    r.update({
        "valido": (0.0 <= q <= FAIXA_Q) and (H_real > 0.5),
        "Q_ref": Q, "cm1": cm1, "cm2": cm2, "cu2": cu2, "c2": c2,
        "w1": w1, "w2": w2, "de_haller": w2 / max(0.1, w1),
        "alpha2": math.degrees(math.atan2(cm2, max(0.05, cu2))),
        "H_real": H_real, "H_euler": max(0.5, H_euler), "H_perdas": H_perdas,
        "p_choque": p_choque_op, "p_atrito": p_atrito_op,
        "p_voluta": p_voluta_op, "p_difusao": p_difusao_op,
        "P_hid_kW": P_hid, "P_eixo_kW": P_eixo, "torque_kNm": P_eixo / max(0.1, nom["omega"]),
        "eta_t": eta_t, "eta_h": eta_h,
        "nq": nq_op, "Ss": Ss, "sigma_thoma": sigma_op,
        "NPSHr": NPSHr_op, "NPSHd": NPSHd, "margem_npsh": margem, "cavitando": cav,
        "hs": hs, "hps": hps,
        "F_axial_kN": (RHO * G * H_real * (math.pi / 4.0) * (D1 ** 2) * 0.65) / 1000.0,
    })
    return r


def sintetizar_projeto_centrifugo(Q: float, H: float, hs: float = 2.00, hps: float = 0.40):
    if H > H_MAX_CENT:
        return None
    n = 1750
    nq = n * math.sqrt(Q) / (H ** 0.75)
    for polos in (2, 4, 6, 8):
        nt = int(7200 // polos)
        nqt = nt * math.sqrt(Q) / (H ** 0.75)
        if 12.0 <= nqt <= 85.0:
            n, nq = nt, nqt
            break

    n_rps = n / 60.0
    psi = 1.04 - 0.0022 * min(60.0, max(10.0, nq))
    u2 = math.sqrt(2.0 * G * H / max(0.55, psi))
    D2 = min(0.90, max(0.14, u2 / (math.pi * n_rps)))
    D1 = min(D2 * 0.68, max(0.06, D2 * (0.34 + 0.0038 * nq)))
    b2 = min(0.12, max(0.008, D2 * (0.045 + 0.0009 * nq)))
    b1 = min(0.18, max(b2 * 1.15, D1 * 0.24))
    beta2 = min(36.0, max(18.0, 22.0 + 0.12 * nq))
    beta1 = min(34.0, max(14.0, beta2 - 4.0))
    N = numero_pas_pfleiderer(D1, D2, beta1, beta2)
    t_pa = max(0.003, min(0.012, 0.016 * D2))

    for _ in range(10):
        res = calcular_rotor(Q, H, n, D1, D2, b1, b2, N, beta1, beta2, t_pa, hs, hps)
        if res["H_real"] > 0.5:
            fator = math.sqrt(H / res["H_real"])
            D2 = min(0.90, max(D1 + 0.04, D2 * (0.65 * fator + 0.35)))
            beta1 = min(40.0, max(12.0, res["beta1_fl"] + 1.5))

    return {
        "Q": round(Q, 3), "H": round(H, 1), "n": int(n),
        "D1": round(D1, 3), "D2": round(D2, 3), "b1": round(b1, 3), "b2": round(b2, 3),
        "N": int(N), "beta1": round(beta1, 1), "beta2": round(beta2, 1),
        "t_pa": round(t_pa, 3), "hs": hs, "hps": hps,
    }


def gerar_caso_openfoam(pasta_destino: str, op: dict, D1: float, D2: float, N: int, n_rpm: int) -> str:
    caso_dir = os.path.join(pasta_destino, f"hydrocentrifuga_OF_N{N}_n{n_rpm}")
    for sub in ("0", "constant", "system"):
        os.makedirs(os.path.join(caso_dir, sub), exist_ok=True)
    cm1, omega, q_m3s = op["cm1"], op["omega"], op["Q_ref"]
    re_d = max(1e4, cm1 * D1 / NU_VISC)
    turb_i = min(0.10, max(0.02, 0.16 * (re_d ** -0.125)))
    k_val = 1.5 * ((cm1 * turb_i) ** 2)
    omega_turb = max(1.0, (k_val ** 0.5) / (0.09 ** 0.25 * max(0.07 * D1, 1e-4)))

    arquivos = {
        os.path.join("0", "U"): f"FoamFile {{ version 2.0; format ascii; class volVectorField; object U; }}\ndimensions [0 1 -1 0 0 0 0];\ninternalField uniform (0 0 {cm1:.4f});\nboundaryField {{\n  inlet {{ type flowRateInletVelocity; volumetricFlowRate constant {q_m3s:.5f}; value uniform (0 0 {cm1:.4f}); }}\n  outlet {{ type inletOutlet; inletValue uniform (0 0 0); value uniform (0 0 0); }}\n  volute {{ type noSlip; }}\n  impeller {{ type rotatingWallVelocity; origin (0 0 0); axis (0 0 1); omega {omega:.4f}; }}\n}}\n",
        os.path.join("0", "p"): "FoamFile { version 2.0; format ascii; class volScalarField; object p; }\ndimensions [0 2 -2 0 0 0 0];\ninternalField uniform 0;\nboundaryField { inlet { type zeroGradient; } outlet { type fixedValue; value uniform 0; } volute { type zeroGradient; } impeller { type zeroGradient; } }\n",
        os.path.join("0", "k"): f"FoamFile {{ version 2.0; format ascii; class volScalarField; object k; }}\ndimensions [0 2 -2 0 0 0 0];\ninternalField uniform {k_val:.6f};\n",
        os.path.join("0", "omega"): f"FoamFile {{ version 2.0; format ascii; class volScalarField; object omega; }}\ndimensions [0 0 -1 0 0 0 0];\ninternalField uniform {omega_turb:.4f};\n",
        os.path.join("constant", "MRFProperties"): f"FoamFile {{ version 2.0; format ascii; class dictionary; object MRFProperties; }}\nMRF1 {{ cellZone rotorZone; active yes; nonRotatingPatches (volute inlet outlet); origin (0 0 0); axis (0 0 1); omega {omega:.4f}; }}\n",
        os.path.join("constant", "transportProperties"): f"FoamFile {{ version 2.0; format ascii; class dictionary; object transportProperties; }}\ntransportModel Newtonian;\nnu [0 2 -1 0 0 0 0] {NU_VISC:.4e};\nrho [1 -3 0 0 0 0 0] {RHO:.1f};\n",
        os.path.join("constant", "turbulenceProperties"): "FoamFile { version 2.0; format ascii; class dictionary; object turbulenceProperties; }\nsimulationType RAS;\nRAS { RASModel kOmegaSST; turbulence on; printCoeffs on; }\n",
        os.path.join("system", "controlDict"): "FoamFile { version 2.0; format ascii; class dictionary; object controlDict; }\napplication simpleFoam;\nstartFrom startTime;\nstartTime 0;\nstopAt endTime;\nendTime 1200;\ndeltaT 1;\nwriteControl timeStep;\nwriteInterval 100;\n",
        os.path.join("system", "fvSchemes"): "FoamFile { version 2.0; format ascii; class dictionary; object fvSchemes; }\nddtSchemes { default steadyState; }\ngradSchemes { default Gauss linear; }\ndivSchemes { default none; div(phi,U) bounded Gauss linearUpwind grad(U); div(phi,k) bounded Gauss upwind; div(phi,omega) bounded Gauss upwind; }\nlaplacianSchemes { default Gauss linear corrected; }\n",
        os.path.join("system", "fvSolution"): "FoamFile { version 2.0; format ascii; class dictionary; object fvSolution; }\nsolvers { p { solver GAMG; tolerance 1e-6; relTol 0.05; } \"(U|k|omega)\" { solver smoothSolver; smoother symGaussSeidel; tolerance 1e-6; relTol 0.05; } }\nSIMPLE { nNonOrthogonalCorrectors 2; consistent yes; }\n",
    }
    for rel, content in arquivos.items():
        with open(os.path.join(caso_dir, rel), "w", encoding="utf-8") as f:
            f.write(content)
    return caso_dir


# =========================================================================
#  2. MOTOR HiDPI + ANTI-ALIASING E WIDGETS
# =========================================================================
UI_SCALE = 1.0


def S(v):
    return int(round(v * UI_SCALE))


def _escala_pad(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return int(round(v * UI_SCALE))
    if isinstance(v, (tuple, list)):
        return tuple(_escala_pad(x) for x in v)
    return v


_pack_original = tk.Pack.pack_configure


def _pack_escalado(self, cnf={}, **kw):
    for chave in ("padx", "pady", "ipadx", "ipady"):
        if chave in kw:
            kw[chave] = _escala_pad(kw[chave])
    return _pack_original(self, cnf, **kw)


tk.Pack.pack_configure = _pack_escalado
tk.Pack.pack = _pack_escalado


def _iniciar_escala(root) -> float:
    global UI_SCALE
    if sys.platform == "darwin":
        UI_SCALE = 1.0
    else:
        try:
            dpi = float(root.winfo_fpixels("1i"))
        except Exception:
            dpi = 96.0
        UI_SCALE = min(4.0, max(1.0, dpi / 96.0))
        try:
            root.tk.call("tk", "scaling", UI_SCALE * 96.0 / 72.0)
        except Exception:
            pass
    return UI_SCALE


_LANCZOS = getattr(getattr(Image, "Resampling", Image), "LANCZOS") if AA_OK else None
_CACHE_PIL = {}


def _rgb(widget, cor):
    if not cor:
        return None
    if isinstance(cor, tuple):
        return cor
    if cor.startswith("#"):
        h = cor[1:]
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        if len(h) == 6:
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    r, g, b = widget.winfo_rgb(cor)
    return (r >> 8, g >> 8, b >> 8)


def _hex(rgb):
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(c))) for c in rgb)


def _mistura(c1, c2, t):
    return tuple(c1[i] + (c2[i] - c1[i]) * t for i in range(3))


def _caminho(w, h, r, n, passos=14):
    r = max(0.0, min(r, w / 2.0, h / 2.0))
    e = 2.0 / n
    pts = []
    for cx, cy, a0 in ((w - r, r, -90.0), (w - r, h - r, 0.0), (r, h - r, 90.0), (r, r, 180.0)):
        for i in range(passos + 1):
            t = math.radians(a0 + 90.0 * i / passos)
            c, s = math.cos(t), math.sin(t)
            pts.append((cx + r * math.copysign(abs(c) ** e, c), cy + r * math.copysign(abs(s) ** e, s)))
    return pts


def renderizar_caixa(w, h, raio, fill, outline, bw, n=4.0):
    w, h = max(2, int(round(w))), max(2, int(round(h)))
    tem_borda = outline is not None and bw > 0
    if fill is None and not tem_borda:
        return None
    ss = 4 if w * h <= 60000 else (3 if w * h <= 250000 else 2)
    W, H = w * ss, h * ss

    def mascara(inset, raio_i):
        m = Image.new("L", (W, H), 0)
        iw, ih = W - 2 * inset, H - 2 * inset
        if iw < 1 or ih < 1:
            return m
        ImageDraw.Draw(m).polygon([(x + inset, y + inset) for x, y in _caminho(iw, ih, raio_i, n)], fill=255)
        return m

    r = raio * ss
    externa = mascara(0, r)
    b = bw * ss if tem_borda else 0.0
    interna = mascara(b, max(0.0, r - b)) if tem_borda else externa
    cor_f = fill if fill is not None else outline
    cor_b = outline if tem_borda else fill
    rgb = Image.composite(Image.new("RGB", (W, H), cor_f), Image.new("RGB", (W, H), cor_b), interna)
    alpha = externa if fill is not None else ImageChops.subtract(externa, interna)
    forma = rgb.convert("RGBA")
    forma.putalpha(alpha)
    return forma.resize((w, h), _LANCZOS)


class ScaledCanvas(tk.Canvas):
    def __init__(self, master=None, cnf=None, **kw):
        for chave in ("width", "height"):
            v = kw.get(chave)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                kw[chave] = S(v)
        super().__init__(master, cnf or {}, **kw)
        self._refs_img = []

    def winfo_width(self):
        return int(round(super().winfo_width() / UI_SCALE))

    def winfo_height(self):
        return int(round(super().winfo_height() / UI_SCALE))

    def delete(self, *args):
        if "all" in args:
            self._refs_img.clear()
        return super().delete(*args)

    def _foto(self, img):
        ph = ImageTk.PhotoImage(img, master=self)
        self._refs_img.append(ph)
        return ph


def _esc_coords(a, k):
    if isinstance(a, bool):
        return a
    if isinstance(a, (int, float)):
        return a * k
    if isinstance(a, (list, tuple)):
        return [_esc_coords(x, k) for x in a]
    return a


def _fabricar_criador(nome):
    base = getattr(tk.Canvas, nome)

    def criador(self, *args, **kw):
        k = UI_SCALE
        if k != 1.0:
            args = _esc_coords(args, k)
            for chave in ("width", "activewidth", "disabledwidth"):
                if isinstance(kw.get(chave), (int, float)) and not isinstance(kw.get(chave), bool):
                    kw[chave] = kw[chave] * k
        return base(self, *args, **kw)

    criador.__name__ = nome
    return criador


for _nome in ("create_line", "create_polygon", "create_oval", "create_rectangle",
              "create_arc", "create_text", "create_image", "create_bitmap"):
    setattr(ScaledCanvas, _nome, _fabricar_criador(_nome))


def draw_rounded_box(canvas, x1, y1, x2, y2, radius=12, **kwargs):
    curva = kwargs.pop("curva", 4.0)
    if AA_OK and isinstance(canvas, ScaledCanvas):
        try:
            k = UI_SCALE
            if x2 < x1:
                x1, x2 = x2, x1
            if y2 < y1:
                y1, y2 = y2, y1
            X1, Y1 = int(round(x1 * k)), int(round(y1 * k))
            w, h = int(round((x2 - x1) * k)), int(round((y2 - y1) * k))
            if 3 <= w and 3 <= h and w * h <= 420000:
                fill = _rgb(canvas, kwargs.get("fill"))
                outline = _rgb(canvas, kwargs.get("outline"))
                bw = float(kwargs.get("width", 1.0)) * k if outline is not None else 0.0
                if fill is not None or outline is not None:
                    r = radius * k * (1.12 if curva > 2.5 else 1.0)
                    chave = (w, h, round(r, 2), fill, outline, round(bw, 2), curva)
                    if chave not in _CACHE_PIL:
                        if len(_CACHE_PIL) > 350:
                            for kx in list(_CACHE_PIL.keys())[:120]:
                                _CACHE_PIL.pop(kx, None)
                        _CACHE_PIL[chave] = renderizar_caixa(w, h, r, fill, outline, bw, curva)
                    img = _CACHE_PIL[chave]
                    if img is not None:
                        return tk.Canvas.create_image(canvas, X1, Y1, image=canvas._foto(img), anchor="nw")
        except Exception:
            pass
    r = max(2.0, min(float(radius), abs(x2 - x1) / 2.0, abs(y2 - y1) / 2.0))
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
           x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return canvas.create_polygon(pts, smooth=True, splinesteps=16, **kwargs)


def draw_aa_circle(canvas, cx, cy, r, **kwargs):
    return draw_rounded_box(canvas, cx - r, cy - r, cx + r, cy + r, radius=r, curva=2.0, **kwargs)


def draw_nav_icon(cv, tipo, cx, cy, cor):
    if tipo == "curvas":
        cv.create_line(cx - 12, cy + 9, cx + 12, cy + 9, fill=cor, width=2, capstyle=tk.ROUND)
        cv.create_line(cx - 12, cy - 10, cx - 12, cy + 9, fill=cor, width=2, capstyle=tk.ROUND)
        cv.create_line(cx - 10, cy + 6, cx - 3, cy - 1, cx + 4, cy + 2, cx + 11, cy - 8,
                       fill=cor, width=2.2, smooth=True, capstyle=tk.ROUND)
    elif tipo == "triangulos":
        cv.create_polygon(cx - 11, cy + 8, cx + 12, cy + 8, cx - 2, cy - 10,
                          fill="", outline=cor, width=2.1, joinstyle=tk.ROUND)
    elif tipo == "estacoes":
        cv.create_rectangle(cx - 11, cy - 9, cx + 11, cy + 9, outline=cor, width=2)
        cv.create_line(cx - 11, cy - 3, cx + 11, cy - 3, fill=cor, width=1.6)
        cv.create_line(cx - 11, cy + 3, cx + 11, cy + 3, fill=cor, width=1.6)
        cv.create_line(cx - 3, cy - 9, cx - 3, cy + 9, fill=cor, width=1.6)
    elif tipo == "memorial":
        cv.create_rectangle(cx - 9, cy - 11, cx + 9, cy + 11, outline=cor, width=2)
        for dy in (-5, 0, 5):
            cv.create_line(cx - 5, cy + dy, cx + 5, cy + dy, fill=cor, width=1.8, capstyle=tk.ROUND)
    elif tipo == "rotor3d":
        pts_top = [cx, cy - 12, cx + 11, cy - 6, cx, cy, cx - 11, cy - 6]
        cv.create_polygon(pts_top, fill="", outline=cor, width=2, joinstyle=tk.ROUND)
        cv.create_line(cx - 11, cy - 6, cx - 11, cy + 6, cx, cy + 12, cx + 11, cy + 6, cx + 11, cy - 6,
                       fill=cor, width=2, joinstyle=tk.ROUND)
        cv.create_line(cx, cy, cx, cy + 12, fill=cor, width=2)
    elif tipo == "cfd":
        cv.create_oval(cx - 11, cy - 11, cx + 11, cy + 11, outline=cor, width=2)
        cv.create_oval(cx - 4, cy - 4, cx + 4, cy + 4, outline=cor, width=1.8)
        cv.create_arc(cx - 8, cy - 8, cx + 8, cy + 8, start=20, extent=130, style=tk.ARC, outline=cor, width=1.8)
        cv.create_arc(cx - 8, cy - 8, cx + 8, cy + 8, start=200, extent=130, style=tk.ARC, outline=cor, width=1.8)


class PillActionButton(ScaledCanvas):
    def __init__(self, parent, text, bg_color, hover_color, fg_color="#ffffff",
                 border_color=None, outer_bg="#14161f", height=34, width=10, radius=11,
                 font=("Segoe UI", 9, "bold"), command=None):
        super().__init__(parent, height=height, width=width, bg=outer_bg, highlightthickness=0, cursor="hand2")
        self.text, self.bg_color, self.hover_color = text, bg_color, hover_color
        self.fg_color, self.border_color = fg_color, border_color or bg_color
        self.radius, self.font, self.command = radius, font, command
        self._hover = self._press = False
        self.bind("<Configure>", lambda e: self.redraw())
        self.bind("<Enter>", lambda e: (setattr(self, "_hover", True), self.redraw()))
        self.bind("<Leave>", lambda e: (setattr(self, "_hover", False), setattr(self, "_press", False), self.redraw()))
        self.bind("<ButtonPress-1>", lambda e: (setattr(self, "_press", True), self.redraw()))
        self.bind("<ButtonRelease-1>", self._on_click)

    def _on_click(self, _):
        estava = self._press
        self._press = False
        self.redraw()
        if estava and self.command:
            self.command()

    def set_theme(self, outer_bg, bg_color=None, hover_color=None, fg_color=None, border_color=None):
        super().configure(bg=outer_bg)
        if bg_color:
            self.bg_color = bg_color
        if hover_color:
            self.hover_color = hover_color
        if fg_color:
            self.fg_color = fg_color
        if border_color:
            self.border_color = border_color
        self.redraw()

    def redraw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 12 or h < 12:
            return
        cor = self.hover_color if self._hover else self.bg_color
        if self._press:
            try:
                cor = _hex(_mistura(_rgb(self, self.bg_color), (0, 0, 0), 0.18))
            except Exception:
                pass
        draw_rounded_box(self, 1.0, 1.0, w - 1.0, h - 1.0, radius=self.radius,
                         fill=cor, outline=self.border_color, width=1.0)
        self.create_text(w / 2.0, h / 2.0 + (0.5 if self._press else 0.0), text=self.text, fill=self.fg_color, font=self.font)


class AppleSlider(ScaledCanvas):
    def __init__(self, parent, var, vmin, vmax, step, is_int, accent_color,
                 bg_color="#14161f", track_bg="#262936", command=None):
        super().__init__(parent, height=24, width=10, bg=bg_color, highlightthickness=0, cursor="hand2")
        self.var, self.vmin, self.vmax, self.step = var, vmin, vmax, step
        self.is_int, self.accent, self.track_bg, self.bg_color = is_int, accent_color, track_bg, bg_color
        self.command = command
        self._hovered = self._dragging = False
        self.bind("<Configure>", lambda e: self.redraw())
        self.bind("<Enter>", lambda e: (setattr(self, "_hovered", True), self.redraw()))
        self.bind("<Leave>", lambda e: (setattr(self, "_hovered", False), self.redraw()))
        self.bind("<Button-1>", lambda e: (setattr(self, "_dragging", True), self._upd(e.x / UI_SCALE)))
        self.bind("<B1-Motion>", lambda e: self._upd(e.x / UI_SCALE))
        self.bind("<ButtonRelease-1>", lambda e: (setattr(self, "_dragging", False), self.redraw()))

    def _upd(self, x):
        w = self.winfo_width()
        ratio = min(1.0, max(0.0, (x - 12) / max(1, w - 24)))
        raw = self.vmin + ratio * (self.vmax - self.vmin)
        snapped = min(self.vmax, max(self.vmin, round(raw / self.step) * self.step))
        self.var.set(int(round(snapped)) if self.is_int else round(snapped, 3))
        self.redraw()
        if self.command:
            self.command()

    def set_theme(self, bg_color, track_bg):
        super().configure(bg=bg_color)
        self.bg_color, self.track_bg = bg_color, track_bg
        self.redraw()

    def redraw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 30:
            return
        try:
            val = float(self.var.get())
        except Exception:
            return
        ratio = min(1.0, max(0.0, (val - self.vmin) / max(1e-9, self.vmax - self.vmin)))
        pad, cy = 12, h / 2.0
        x_pos = pad + ratio * (w - 2 * pad)
        self.create_line(pad, cy, w - pad, cy, fill=self.track_bg, width=4.5, capstyle=tk.ROUND)
        if x_pos > pad + 1:
            self.create_line(pad, cy, x_pos, cy, fill=self.accent, width=4.5, capstyle=tk.ROUND)
        r = 8.5 if (self._hovered or self._dragging) else 7.8
        draw_aa_circle(self, x_pos, cy, r, fill="#ffffff", outline=self.track_bg, width=1.0)


class AppleSwitch(ScaledCanvas):
    def __init__(self, parent, text, variable, command=None, font=("Segoe UI", 8, "bold"),
                 fg="#ffffff", outer_bg="#181c26", track_off="#39393d", accent="#30d158"):
        self.text, self.variable, self.command = text, variable, command
        self.font, self.fg, self.outer_bg, self.track_off, self.accent = font, fg, outer_bg, track_off, accent
        super().__init__(parent, width=int(len(text) * 7.2 + 52), height=28, bg=outer_bg, highlightthickness=0, cursor="hand2")
        self.bind("<Configure>", lambda e: self.redraw())
        self.bind("<ButtonRelease-1>", self._toggle)
        self.variable.trace_add("write", lambda *a: self.redraw())

    def _toggle(self, _):
        self.variable.set(not bool(self.variable.get()))
        if self.command:
            self.command()

    def set_theme(self, outer_bg, fg, track_off):
        self.outer_bg, self.fg, self.track_off = outer_bg, fg, track_off
        super().configure(bg=outer_bg)
        self.redraw()

    def redraw(self):
        self.delete("all")
        h = self.winfo_height()
        if h < 10:
            return
        on = bool(self.variable.get())
        sw_w, sw_h = 36.0, 20.0
        y0 = (h - sw_h) / 2.0
        draw_rounded_box(self, 1.0, y0, 1.0 + sw_w, y0 + sw_h, radius=sw_h / 2.0, curva=2.0,
                         fill=self.accent if on else self.track_off, outline="")
        kx = (1.0 + sw_w - sw_h / 2.0) if on else (1.0 + sw_h / 2.0)
        draw_aa_circle(self, kx, h / 2.0, sw_h / 2.0 - 2.0, fill="#ffffff", outline="")
        self.create_text(1.0 + sw_w + 8.0, h / 2.0, anchor="w", text=self.text, fill=self.fg, font=self.font)


class ChipRadio(ScaledCanvas):
    def __init__(self, parent, text, variable, value, command=None, font=("Segoe UI", 8, "bold"),
                 fg="#ffffff", outer_bg="#181c26", track_off="#2c2c2e", accent="#30d158"):
        self.text, self.variable, self.value, self.command = text, variable, value, command
        self.font, self.fg, self.outer_bg, self.track_off, self.accent = font, fg, outer_bg, track_off, accent
        super().__init__(parent, width=int(len(text) * 7.2 + 26), height=28, bg=outer_bg, highlightthickness=0, cursor="hand2")
        self.bind("<Configure>", lambda e: self.redraw())
        self.bind("<ButtonRelease-1>", self._sel)
        self.variable.trace_add("write", lambda *a: self.redraw())

    def _sel(self, _):
        self.variable.set(self.value)
        if self.command:
            self.command()

    def set_theme(self, outer_bg, fg, track_off):
        self.outer_bg, self.fg, self.track_off = outer_bg, fg, track_off
        super().configure(bg=outer_bg)
        self.redraw()

    def redraw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 16 or h < 10:
            return
        sel = (self.variable.get() == self.value)
        draw_rounded_box(self, 1.0, 2.0, w - 1.0, h - 2.0, radius=(h - 4.0) / 2.0, curva=2.0,
                         fill=self.accent if sel else self.track_off, outline="")
        self.create_text(w / 2.0, h / 2.0, text=self.text, fill="#08120a" if sel else self.fg, font=self.font)


# =========================================================================
#  3. APLICAÇÃO PRINCIPAL — HYDROCENTRIFUGA 4.0
# =========================================================================
class HydroCentrifugalWorkbenchApp(tk.Tk):
    def __init__(self):
        super().__init__()
        _iniciar_escala(self)
        self.title(f"{APP_NOME} {APP_VERSAO}")
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w = int(min(0.94 * sw, max(S(1520), 0.72 * sw)))
        h = int(min(0.92 * sh, max(S(890), 0.72 * sh)))
        self.geometry(f"{w}x{h}+{(sw - w)//2}+{max(0, (sh - h)//2 - S(12))}")
        self.minsize(min(S(1200), int(0.9 * sw)), min(S(720), int(0.88 * sh)))

        familias = set(tkfont.families())
        self.f_ui = "Segoe UI Variable Text" if "Segoe UI Variable Text" in familias else "Segoe UI"
        self.f_display = "Segoe UI Variable Display" if "Segoe UI Variable Display" in familias else self.f_ui

        self.dark_mode = True
        self._aplicar_paleta_tema()
        self.configure(bg=self.c_bg)

        self.vars = {k: (tk.IntVar(value=v) if isinstance(v, int) else tk.DoubleVar(value=v))
                     for k, v in PADRAO.items()}
        self.sliders, self.ctrl_widgets, self.sec_headers = {}, [], []
        self.estacao_sel_idx, self.aba_ativa, self.curva_modo = 3, 0, "H"
        self.btns_curva, self.views, self.nav_buttons = {}, [], []
        self._toggle_rect = (0, 0, 0, 0)
        self._hud_zonas, self._hud_tip_win, self._hud_tip_atual = [], None, None
        self.bep_atual = {"Q_ot": PADRAO["Q"], "H_ot": PADRAO["H"], "eta_ot": 0.80}

        self.cam_yaw, self.cam_pitch, self.cam_zoom, self.spin_angle = -0.58, 0.42, 1.05, 0.0
        self.animando_3d = False
        self.mostrar_malha_3d = tk.BooleanVar(value=False)
        self.mostrar_shroud_3d = tk.BooleanVar(value=True)
        self._drag_last = self._fs_win = self._fs_canvas = None

        self.cfd_modo = tk.StringVar(value="pressao")
        self.cfd_animando = True
        self.cfd_particulas = [
            {"r": random.uniform(0.05, 0.98), "a": random.uniform(0.0, 2 * math.pi), "trail": []}
            for _ in range(80)
        ]

        self.style = ttk.Style(self)
        self.style.theme_use("clam")
        self._configurar_estilos_ttk()
        self._construir_arquitetura()
        self.atualizar_tudo()
        self._loop_cfd()
        self.after(120, self._aplicar_titlebar_tema)

    def _aplicar_paleta_tema(self):
        if self.dark_mode:
            self.c_bg, self.c_topbar, self.c_rail = "#0c0c0e", "#161618", "#111113"
            self.c_panel, self.c_panel_hdr, self.c_card = "#161618", "#1d1d20", "#1a1a1d"
            self.c_canvas_inner, self.c_elev, self.c_border = "#121214", "#2a2a2d", "#333337"
            self.c_text, self.c_sub, self.c_muted, self.c_grid = "#f5f5f7", "#a1a1a6", "#6e6e73", "#26262a"
            self.c_bep_bg, self.c_bep_fg = "#25183e", "#e9d5ff"
            self.c_cyan, self.c_blue, self.c_green = "#32ade6", "#0a84ff", "#30d158"
            self.c_amber, self.c_purple, self.c_red = "#ff9f0a", "#bf5af2", "#ff453a"
        else:
            self.c_bg, self.c_topbar, self.c_rail = "#f5f5f7", "#fbfbfd", "#f5f5f7"
            self.c_panel, self.c_panel_hdr, self.c_card = "#ffffff", "#f5f5f7", "#ffffff"
            self.c_canvas_inner, self.c_elev, self.c_border = "#fafafc", "#e8e8ed", "#d2d2d7"
            self.c_text, self.c_sub, self.c_muted, self.c_grid = "#1d1d1f", "#6e6e73", "#86868b", "#e8e8ed"
            self.c_bep_bg, self.c_bep_fg = "#f3e8ff", "#6b21a8"
            self.c_cyan, self.c_blue, self.c_green = "#007aff", "#007aff", "#28cd41"
            self.c_amber, self.c_purple, self.c_red = "#ff9500", "#af52de", "#ff3b30"

    def _aplicar_titlebar_tema(self):
        if sys.platform != "win32":
            return
        try:
            self.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.winfo_id())
            v = ctypes.c_int(1 if self.dark_mode else 0)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(v), ctypes.sizeof(v))
        except Exception:
            pass

    def _hover_elev(self):
        return "#3a3a3e" if self.dark_mode else "#dcdce1"

    def _configurar_estilos_ttk(self):
        self.style.configure("Dark.Treeview", background=self.c_card, foreground=self.c_text,
                             fieldbackground=self.c_card, bordercolor=self.c_border, rowheight=S(27), font=(self.f_ui, 9))
        self.style.configure("Dark.Treeview.Heading", background=self.c_panel_hdr, foreground=self.c_green,
                             bordercolor=self.c_border, font=(self.f_ui, 9, "bold"))
        self.style.map("Dark.Treeview", background=[("selected", self.c_green)], foreground=[("selected", "#000000")])

    def alternar_tema(self):
        self.dark_mode = not self.dark_mode
        self._aplicar_paleta_tema()
        self._configurar_estilos_ttk()
        self.configure(bg=self.c_bg)
        for w, bg in (
            (self.topbar_cv, self.c_topbar), (self.sep_top, self.c_border), (self.main_body, self.c_bg),
            (self.rail, self.c_rail), (self.sep_rail, self.c_border), (self.inspector, self.c_panel),
            (self.sep_insp, self.c_border), (self.insp_hdr, self.c_panel_hdr), (self.act_box, self.c_panel),
            (self.scroll_wrap, self.c_panel), (self.ctrl_canvas, self.c_panel), (self.ctrl_inner, self.c_panel),
            (self.workspace, self.c_bg), (self.hud_cv, self.c_bg), (self.view_host, self.c_bg),
            (self.bar_curvas, self.c_panel_hdr), (self.canvas_curvas, self.c_card), (self.canvas_cad, self.c_card),
            (self.canvas_meridiano, self.c_card), (self.mem_wrap, self.c_canvas_inner),
            (self.mem_cv, self.c_canvas_inner), (self.mem_inner, self.c_canvas_inner),
            (self.bar3, self.c_panel_hdr), (self.canvas_3d, self.c_canvas_inner),
            (self.barc, self.c_panel_hdr), (self.canvas_cfd, self.c_canvas_inner),
        ):
            w.configure(bg=bg)
        self.lbl_insp_hdr.configure(bg=self.c_panel_hdr, fg=self.c_green)
        self.lbl_3d.configure(bg=self.c_panel_hdr, fg=self.c_sub)
        self.lbl_cfd.configure(bg=self.c_panel_hdr, fg=self.c_green)
        self.btn_otimizar.set_theme(self.c_panel, self.c_green, "#4be070", "#08120a", self.c_green)
        self.btn_reset.set_theme(self.c_panel, self.c_elev, self._hover_elev(), self.c_text, self.c_border)
        self.btn_bep.set_theme(self.c_panel, self.c_bep_bg, "#3b2561" if self.dark_mode else "#e9d5ff", self.c_bep_fg, self.c_purple)
        for sb, lb in self.sec_headers:
            sb.configure(bg=self.c_panel_hdr)
            lb.configure(bg=self.c_panel_hdr, fg=self.c_sub)
        for cw in self.ctrl_widgets:
            cw["box"].configure(bg=self.c_panel)
            cw["top"].configure(bg=self.c_panel)
            cw["lbl"].configure(bg=self.c_panel, fg=self.c_text)
            cw["ctrl_r"].configure(bg=self.c_panel)
            cw["btn_m"].set_theme(self.c_panel, self.c_elev, self._hover_elev(), self.c_text, self.c_border)
            cw["btn_p"].set_theme(self.c_panel, self.c_elev, self._hover_elev(), self.c_text, self.c_border)
            cw["entry"].configure(bg=self.c_canvas_inner, fg=cw["cor"], insertbackground=cw["cor"], highlightbackground=self.c_border)
            cw["unid"].configure(bg=self.c_panel, fg=self.c_muted)
            cw["slider"].set_theme(self.c_panel, self.c_elev)
        for v in self.views:
            v.configure(bg=self.c_card, highlightbackground=self.c_border)
        self.chk_malha_3d.set_theme(self.c_panel_hdr, self.c_text, self.c_elev)
        self.chk_shroud_3d.set_theme(self.c_panel_hdr, self.c_text, self.c_elev)
        self.btn_reset_3d.set_theme(self.c_panel_hdr, self.c_elev, self._hover_elev(), self.c_text, self.c_border)
        self.btn_fs_3d.set_theme(self.c_panel_hdr, self.c_elev, self._hover_elev(), self.c_text, self.c_border)
        self.btn_3d.set_theme(self.c_panel_hdr)
        for rb in self.cfd_radios:
            rb.set_theme(self.c_panel_hdr, self.c_text, self.c_elev)
        self.btn_cfd_play.set_theme(self.c_panel_hdr)
        self.btn_cfd_of.set_theme(self.c_panel_hdr)
        for i in range(len(self.nav_buttons)):
            self._desenhar_nav_btn(i, False)
        self._desenhar_topbar()
        self._aplicar_titlebar_tema()
        self.atualizar_tudo()

    @staticmethod
    def _turbo_colormap(t: float) -> str:
        t = min(1.0, max(0.0, t))
        if t < 0.25:
            u = t / 0.25
            r, g, b = int(18 * (1 - u)), int(45 + 165 * u), int(190 + 65 * u)
        elif t < 0.50:
            u = (t - 0.25) / 0.25
            r, g, b = int(45 * u), int(210 + 25 * u), int(255 - 145 * u)
        elif t < 0.75:
            u = (t - 0.50) / 0.25
            r, g, b = int(45 + 205 * u), int(235 - 20 * u), int(110 - 90 * u)
        else:
            u = (t - 0.75) / 0.25
            r, g, b = int(250 - 20 * u), int(215 - 180 * u), int(20 + 5 * u)
        return f"#{r:02x}{g:02x}{b:02x}"

    def _construir_arquitetura(self):
        self.topbar_cv = ScaledCanvas(self, height=52, bg=self.c_topbar, highlightthickness=0)
        self.topbar_cv.pack(fill="x", side="top")
        self.topbar_cv.bind("<Configure>", lambda e: self._desenhar_topbar())
        self.topbar_cv.bind("<Button-1>", self._on_topbar_click)
        self.topbar_cv.bind("<Motion>", self._on_topbar_motion)
        self.sep_top = tk.Frame(self, bg=self.c_border, height=1)
        self.sep_top.pack(fill="x", side="top")

        self.main_body = tk.Frame(self, bg=self.c_bg)
        self.main_body.pack(fill="both", expand=True)

        self.rail = tk.Frame(self.main_body, bg=self.c_rail, width=S(96))
        self.rail.pack(side="left", fill="y")
        self.rail.pack_propagate(False)
        self.sep_rail = tk.Frame(self.main_body, bg=self.c_border, width=1)
        self.sep_rail.pack(side="left", fill="y")

        for idx, (ico, lbl) in enumerate([
            ("curvas", "Curvas\nH, η & P"), ("triangulos", "Triângulos\n& Rotor"),
            ("estacoes", "Estações\n& Corte"), ("memorial", "Memorial\nCálculo"),
            ("rotor3d", "Rotor\n3D"), ("cfd", "CFD 2D\nVoluta"),
        ]):
            cv_nav = ScaledCanvas(self.rail, width=96, height=78, bg=self.c_rail, highlightthickness=0, cursor="hand2")
            cv_nav.pack(fill="x", pady=2)
            cv_nav.bind("<Button-1>", lambda e, i=idx: self._selecionar_aba(i))
            cv_nav.bind("<Enter>", lambda e, i=idx: self._desenhar_nav_btn(i, True))
            cv_nav.bind("<Leave>", lambda e, i=idx: self._desenhar_nav_btn(i, False))
            self.nav_buttons.append((cv_nav, ico, lbl))

        self.inspector = tk.Frame(self.main_body, bg=self.c_panel, width=S(362))
        self.inspector.pack(side="left", fill="y")
        self.inspector.pack_propagate(False)
        self.sep_insp = tk.Frame(self.main_body, bg=self.c_border, width=1)
        self.sep_insp.pack(side="left", fill="y")

        self.insp_hdr = tk.Frame(self.inspector, bg=self.c_panel_hdr, height=S(40))
        self.insp_hdr.pack(fill="x")
        self.insp_hdr.pack_propagate(False)
        self.lbl_insp_hdr = tk.Label(self.insp_hdr, text="⚙  PARÂMETROS CENTRÍFUGA", bg=self.c_panel_hdr,
                                     fg=self.c_green, font=(self.f_ui, 9, "bold"))
        self.lbl_insp_hdr.pack(side="left", padx=14)

        self.act_box = tk.Frame(self.inspector, bg=self.c_panel)
        self.act_box.pack(fill="x", padx=14, pady=(10, 6))
        self.btn_otimizar = PillActionButton(self.act_box, "⚡ OTIMIZAR (Q, H)", self.c_green, "#4be070", "#08120a",
                                             self.c_green, self.c_panel, 34, 10, 11, (self.f_ui, 9, "bold"),
                                             command=self.acao_otimizar)
        self.btn_otimizar.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.btn_reset = PillActionButton(self.act_box, "↺ RESET", self.c_elev, "#3a3a3e", self.c_text,
                                          self.c_border, self.c_panel, 34, 90, 11, (self.f_ui, 9, "bold"),
                                          command=self.acao_reset)
        self.btn_reset.pack(side="right")

        self.btn_bep = PillActionButton(self.inspector, "🎯 APLICAR PONTO BEP DESTA PÁ", self.c_bep_bg, "#3b2561",
                                        self.c_bep_fg, self.c_purple, self.c_panel, 32, 10, 11, (self.f_ui, 9, "bold"),
                                        command=self.acao_aplicar_bep)
        self.btn_bep.pack(fill="x", padx=14, pady=(0, 6))

        self.scroll_wrap = tk.Frame(self.inspector, bg=self.c_panel)
        self.scroll_wrap.pack(fill="both", expand=True)
        self.ctrl_canvas = tk.Canvas(self.scroll_wrap, bg=self.c_panel, highlightthickness=0)
        sb = ttk.Scrollbar(self.scroll_wrap, orient="vertical", command=self.ctrl_canvas.yview)
        self.ctrl_inner = tk.Frame(self.ctrl_canvas, bg=self.c_panel)
        self.ctrl_inner.bind("<Configure>", lambda e: self.ctrl_canvas.configure(scrollregion=self.ctrl_canvas.bbox("all")))
        win_id = self.ctrl_canvas.create_window((0, 0), window=self.ctrl_inner, anchor="nw")
        self.ctrl_canvas.bind("<Configure>", lambda e: self.ctrl_canvas.itemconfig(win_id, width=max(100, e.width - 2)))
        self.ctrl_canvas.configure(yscrollcommand=sb.set)
        self.ctrl_canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.ctrl_canvas.bind("<MouseWheel>", lambda e: self.ctrl_canvas.yview_scroll(int(-1 * (e.delta / 120)), "units"))

        for tit_g, itens in [
            ("01 · OPERAÇÃO & SUCÇÃO", [
                ("Vazão Q", "m³/s", "Q", 0.01, 0.80, 0.005, False, self.c_cyan),
                ("Altura H (Meta)", "m", "H", 5.0, H_MAX_CENT, 1.0, False, self.c_amber),
                ("Submergência hs", "m", "hs", -3.0, 8.0, 0.1, False, self.c_red),
                ("Perda Sucção hps", "m", "hps", 0.0, 3.0, 0.05, False, self.c_red),
            ]),
            ("02 · GEOMETRIA DO ROTOR RADIAL", [
                ("Rotação n", "rpm", "n", 600, 3600, 50, True, self.c_green),
                ("Diâm. Entrada D₁", "m", "D1", 0.06, 0.45, 0.005, False, self.c_blue),
                ("Diâm. Saída D₂", "m", "D2", 0.14, 0.90, 0.005, False, self.c_blue),
                ("Largura Entrada b₁", "m", "b1", 0.010, 0.16, 0.002, False, self.c_cyan),
                ("Largura Saída b₂", "m", "b2", 0.006, 0.10, 0.002, False, self.c_cyan),
                ("Número de Pás N", "pás", "N", 4, 10, 1, True, self.c_green),
                ("Espessura Pá t", "m", "t_pa", 0.003, 0.014, 0.001, False, self.c_amber),
            ]),
            ("03 · ÂNGULOS DAS PÁS", [
                ("Ângulo Entrada β₁", "°", "beta1", 10.0, 45.0, 0.5, False, self.c_purple),
                ("Ângulo Saída β₂", "°", "beta2", 14.0, 50.0, 0.5, False, self.c_purple),
            ]),
        ]:
            sb_f = tk.Frame(self.ctrl_inner, bg=self.c_panel_hdr)
            sb_f.pack(fill="x", padx=12, pady=(8, 4))
            lb_s = tk.Label(sb_f, text=tit_g, bg=self.c_panel_hdr, fg=self.c_sub,
                            font=(self.f_ui, 8, "bold"), anchor="w", padx=S(8), pady=S(4))
            lb_s.pack(fill="x")
            self.sec_headers.append((sb_f, lb_s))
            for tit, unid, ch, vmin, vmax, passo, is_int, cor in itens:
                self._criar_stepper(self.ctrl_inner, tit, unid, ch, vmin, vmax, passo, is_int, cor)

        self.workspace = tk.Frame(self.main_body, bg=self.c_bg)
        self.workspace.pack(side="left", fill="both", expand=True, padx=14, pady=12)

        self.hud_cv = ScaledCanvas(self.workspace, height=116, bg=self.c_bg, highlightthickness=0)
        self.hud_cv.pack(fill="x", pady=(0, 12))
        self.hud_cv.bind("<Configure>", lambda e: self._desenhar_hud())
        self.hud_cv.bind("<Motion>", self._on_hud_hover)
        self.hud_cv.bind("<Leave>", lambda e: self._ocultar_hud_tooltip())
        self.hud_state = {"badge": "--", "badge_col": self.c_green, "eta_val": "--",
                          "h_val": "--", "pot_val": "--", "npsh_val": "--"}

        self.view_host = tk.Frame(self.workspace, bg=self.c_bg)
        self.view_host.pack(fill="both", expand=True)

        # Aba 0: Curvas
        self.v_curvas = tk.Frame(self.view_host, bg=self.c_card, highlightbackground=self.c_border, highlightthickness=1)
        self.bar_curvas = tk.Frame(self.v_curvas, bg=self.c_panel_hdr, height=S(44))
        self.bar_curvas.pack(fill="x")
        self.bar_curvas.pack_propagate(False)
        for modo, rotulo in (("H", "H × Q (Altura)"), ("eta", "ηₜ × Q (Rendimento)"),
                             ("P", "P × Q (Potência)"), ("npsh", "NPSHr × Q (Cavitação)")):
            btn = PillActionButton(self.bar_curvas, rotulo, self.c_elev, "#3a3a3e", self.c_text,
                                   self.c_border, self.c_panel_hdr, 28, 152, 10, (self.f_ui, 8, "bold"),
                                   command=lambda m=modo: self._selecionar_curva(m))
            btn.pack(side="left", padx=4, pady=8)
            self.btns_curva[modo] = btn
        self.canvas_curvas = ScaledCanvas(self.v_curvas, bg=self.c_card, highlightthickness=0)
        self.canvas_curvas.pack(fill="both", expand=True, padx=8, pady=8)
        self.canvas_curvas.bind("<Configure>", lambda e: self.atualizar_tudo())

        # Aba 1: Triângulos & Rotor
        self.v_cad = tk.Frame(self.view_host, bg=self.c_card, highlightbackground=self.c_border, highlightthickness=1)
        self.canvas_cad = ScaledCanvas(self.v_cad, bg=self.c_card, highlightthickness=0)
        self.canvas_cad.pack(fill="both", expand=True, padx=8, pady=8)
        self.canvas_cad.bind("<Configure>", lambda e: self.atualizar_tudo())

        # Aba 2: Estações & Corte
        self.v_radial = tk.Frame(self.view_host, bg=self.c_card, highlightbackground=self.c_border, highlightthickness=1)
        cols = ("est", "D", "b", "u", "cm", "cu", "w", "beta", "alpha", "tau", "tpa")
        self.tree = ttk.Treeview(self.v_radial, columns=cols, show="headings", height=7, style="Dark.Treeview")
        for cid, txt, cw in [
            ("est", "Estação", 96), ("D", "Ø [mm]", 76), ("b", "Larg. b [mm]", 86),
            ("u", "u [m/s]", 72), ("cm", "cm [m/s]", 78), ("cu", "cu [m/s]", 78),
            ("w", "w [m/s]", 72), ("beta", "β [°]", 68), ("alpha", "α [°]", 68),
            ("tau", "Bloqueio τ", 78), ("tpa", "Espess. [mm]", 86),
        ]:
            self.tree.heading(cid, text=txt)
            self.tree.column(cid, width=S(int(cw * 0.85)), anchor="center")
        self.tree.pack(fill="x", padx=12, pady=(12, 8))
        self.tree.bind("<<TreeviewSelect>>", self._on_sel_estacao)
        self.canvas_meridiano = ScaledCanvas(self.v_radial, bg=self.c_card, highlightthickness=0)
        self.canvas_meridiano.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.canvas_meridiano.bind("<Configure>", lambda e: self._desenhar_meridiano())

        # Aba 3: Memorial
        self.v_mem = tk.Frame(self.view_host, bg=self.c_card, highlightbackground=self.c_border, highlightthickness=1)
        self.mem_wrap = tk.Frame(self.v_mem, bg=self.c_canvas_inner)
        self.mem_wrap.pack(fill="both", expand=True, padx=10, pady=10)
        self.mem_cv = tk.Canvas(self.mem_wrap, bg=self.c_canvas_inner, highlightthickness=0)
        mem_sb = ttk.Scrollbar(self.mem_wrap, orient="vertical", command=self.mem_cv.yview)
        self.mem_inner = tk.Frame(self.mem_cv, bg=self.c_canvas_inner)
        self.mem_inner.bind("<Configure>", lambda e: self.mem_cv.configure(scrollregion=self.mem_cv.bbox("all")))
        self.mem_win_id = self.mem_cv.create_window((0, 0), window=self.mem_inner, anchor="nw")
        self.mem_cv.bind("<Configure>", lambda e: self.mem_cv.itemconfig(self.mem_win_id, width=max(300, e.width - 4)))
        self.mem_cv.configure(yscrollcommand=mem_sb.set)
        self.mem_cv.pack(side="left", fill="both", expand=True)
        mem_sb.pack(side="right", fill="y")
        self.mem_cv.bind("<MouseWheel>", lambda e: self.mem_cv.yview_scroll(int(-1 * (e.delta / 120)), "units"))

        # Aba 4: Rotor 3D
        self.v_3d = tk.Frame(self.view_host, bg=self.c_canvas_inner, highlightbackground=self.c_border, highlightthickness=1)
        self.bar3 = tk.Frame(self.v_3d, bg=self.c_panel_hdr, height=S(44))
        self.bar3.pack(fill="x")
        self.bar3.pack_propagate(False)
        self.lbl_3d = tk.Label(self.bar3, text="🖱 Arraste: Orbitar  •  Scroll: Zoom  •  Rotor Radial 3D",
                               bg=self.c_panel_hdr, fg=self.c_sub, font=(self.f_ui, 8, "bold"))
        self.lbl_3d.pack(side="left", padx=12)
        self.btn_fs_3d = PillActionButton(self.bar3, "⛶ Tela Cheia", self.c_elev, self._hover_elev(), self.c_text,
                                          self.c_border, self.c_panel_hdr, 28, 98, 10, (self.f_ui, 8, "bold"),
                                          command=self.abrir_3d_tela_cheia)
        self.btn_fs_3d.pack(side="right", padx=(4, 12), pady=8)
        self.btn_3d = PillActionButton(self.bar3, "▶ Girar Rotor", "#059669", "#10b981", "#ffffff",
                                       None, self.c_panel_hdr, 28, 110, 10, (self.f_ui, 8, "bold"),
                                       command=self._toggle_3d)
        self.btn_3d.pack(side="right", padx=4, pady=8)
        self.btn_reset_3d = PillActionButton(self.bar3, "⟲ Resetar", self.c_elev, self._hover_elev(), self.c_text,
                                             self.c_border, self.c_panel_hdr, 28, 80, 10, (self.f_ui, 8, "bold"),
                                             command=self.resetar_camera_3d)
        self.btn_reset_3d.pack(side="right", padx=4, pady=8)
        self.chk_malha_3d = AppleSwitch(self.bar3, "Malha FEM", self.mostrar_malha_3d, self.desenhar_rotor_3d,
                                        (self.f_ui, 8, "bold"), self.c_text, self.c_panel_hdr, self.c_elev, self.c_green)
        self.chk_malha_3d.pack(side="right", padx=6)
        self.chk_shroud_3d = AppleSwitch(self.bar3, "Shroud", self.mostrar_shroud_3d, self.desenhar_rotor_3d,
                                         (self.f_ui, 8, "bold"), self.c_text, self.c_panel_hdr, self.c_elev, self.c_green)
        self.chk_shroud_3d.pack(side="right", padx=6)
        self.canvas_3d = ScaledCanvas(self.v_3d, bg=self.c_canvas_inner, highlightthickness=0, cursor="fleur")
        self.canvas_3d.pack(fill="both", expand=True)
        self.canvas_3d.bind("<Configure>", lambda e: self.desenhar_rotor_3d())
        self.canvas_3d.bind("<ButtonPress-1>", lambda e: setattr(self, "_drag_last", (e.x, e.y)))
        self.canvas_3d.bind("<B1-Motion>", self._3d_drag)
        self.canvas_3d.bind("<MouseWheel>", self._3d_zoom)

        # Aba 5: CFD 2D Voluta
        self.v_cfd = tk.Frame(self.view_host, bg=self.c_canvas_inner, highlightbackground=self.c_border, highlightthickness=1)
        self.barc = tk.Frame(self.v_cfd, bg=self.c_panel_hdr, height=S(44))
        self.barc.pack(fill="x")
        self.barc.pack_propagate(False)
        self.lbl_cfd = tk.Label(self.barc, text="CFD 2D VOLUTA  •  Campo:", bg=self.c_panel_hdr,
                                fg=self.c_green, font=(self.f_ui, 8, "bold"))
        self.lbl_cfd.pack(side="left", padx=(12, 6))
        self.cfd_radios = []
        for txt_m, val_m in (("Pressão P", "pressao"), ("Velocidade c", "velocidade")):
            rb = ChipRadio(self.barc, txt_m, self.cfd_modo, val_m, self.desenhar_cfd,
                           (self.f_ui, 8, "bold"), self.c_text, self.c_panel_hdr, self.c_elev, self.c_green)
            rb.pack(side="left", padx=3)
            self.cfd_radios.append(rb)
        self.btn_cfd_of = PillActionButton(self.barc, "📦 OpenFOAM", "#1d4ed8", "#2563eb", "#ffffff",
                                           "#3b82f6", self.c_panel_hdr, 28, 118, 10, (self.f_ui, 8, "bold"),
                                           command=self.acao_exportar_of)
        self.btn_cfd_of.pack(side="right", padx=(4, 12), pady=8)
        self.btn_cfd_play = PillActionButton(self.barc, "⏸ Pausar", "#0284c7", "#0ea5e9", "#ffffff",
                                             None, self.c_panel_hdr, 28, 92, 10, (self.f_ui, 8, "bold"),
                                             command=self._toggle_cfd)
        self.btn_cfd_play.pack(side="right", padx=4, pady=8)
        self.canvas_cfd = ScaledCanvas(self.v_cfd, bg=self.c_canvas_inner, highlightthickness=0)
        self.canvas_cfd.pack(fill="both", expand=True, padx=10, pady=10)
        self.canvas_cfd.bind("<Configure>", lambda e: self.desenhar_cfd())

        self.views = [self.v_curvas, self.v_cad, self.v_radial, self.v_mem, self.v_3d, self.v_cfd]
        self._selecionar_aba(0)

    def _on_topbar_click(self, event):
        x0, y0, x1, y1 = self._toggle_rect
        ex, ey = event.x / UI_SCALE, event.y / UI_SCALE
        if x0 <= ex <= x1 and y0 <= ey <= y1:
            self.alternar_tema()

    def _on_topbar_motion(self, event):
        x0, y0, x1, y1 = self._toggle_rect
        ex, ey = event.x / UI_SCALE, event.y / UI_SCALE
        self.topbar_cv.configure(cursor="hand2" if (x0 <= ex <= x1 and y0 <= ey <= y1) else "")

    def _desenhar_topbar(self):
        cv = self.topbar_cv
        cv.delete("all")
        W, H = cv.winfo_width(), cv.winfo_height()
        if W < 200:
            return
        cy = H / 2.0
        draw_rounded_box(cv, 16, cy - 17, 50, cy + 17, radius=10, fill=self.c_green, outline="")
        cv.create_oval(25, cy - 8, 41, cy + 8, outline="#08120a", width=2.2)
        cv.create_text(62, cy, anchor="w", text=f"{APP_NOME}  v{APP_VERSAO}", fill=self.c_text, font=(self.f_display, 14, "bold"))

        sw_w, sw_h = 54, 28
        sx1, sx0 = W - 16, W - 16 - sw_w
        sy0, sy1 = cy - sw_h / 2.0, cy + sw_h / 2.0
        self._toggle_rect = (sx0, sy0, sx1, sy1)
        draw_rounded_box(cv, sx0, sy0, sx1, sy1, radius=sw_h / 2.0, curva=2.0,
                         fill=self.c_green if self.dark_mode else "#d1d1d6", outline="")
        kr = sw_h / 2.0 - 2.5
        kx = (sx0 + 2.5 + kr) if self.dark_mode else (sx1 - 2.5 - kr)
        draw_aa_circle(cv, kx, cy, kr, fill="#ffffff", outline="")
        cv.create_text(kx, cy, text="☾" if self.dark_mode else "☀",
                       fill="#059669" if self.dark_mode else "#ff9500", font=(self.f_ui, 8, "bold"))
        cv.create_text(sx0 - 16, cy, anchor="e",
                       text="Água 25°C  •  60 Hz  •  Wiesner · Daily & Nece · Pfleiderer · Stepanoff · Gülich",
                       fill=self.c_sub, font=(self.f_ui, 8, "bold"))

    def _criar_stepper(self, parent, titulo, unid, chave, vmin, vmax, passo, is_int, cor):
        box = tk.Frame(parent, bg=self.c_panel)
        box.pack(fill="x", padx=14, pady=3)
        top = tk.Frame(box, bg=self.c_panel)
        top.pack(fill="x")
        lbl_t = tk.Label(top, text=titulo, bg=self.c_panel, fg=self.c_text, font=(self.f_ui, 9, "bold"))
        lbl_t.pack(side="left")
        ctrl_r = tk.Frame(top, bg=self.c_panel)
        ctrl_r.pack(side="right")
        var = self.vars[chave]

        def adj(d):
            nv = min(vmax, max(vmin, round((float(var.get()) + d) / passo) * passo))
            var.set(int(round(nv)) if is_int else round(nv, 3))
            self.atualizar_tudo()

        btn_m = PillActionButton(ctrl_r, "−", self.c_elev, self._hover_elev(), self.c_text, self.c_border,
                                 self.c_panel, 25, 26, 8, (self.f_ui, 10, "bold"), lambda: adj(-passo))
        btn_m.pack(side="left", padx=(0, 3))
        ent = tk.Entry(ctrl_r, textvariable=var, width=6, font=(self.f_ui, 9, "bold"), justify="center",
                       bg=self.c_canvas_inner, fg=cor, insertbackground=cor,
                       highlightbackground=self.c_border, highlightthickness=1, relief="flat")
        ent.pack(side="left", ipady=2)
        ent.bind("<Return>", lambda e: self.atualizar_tudo())
        ent.bind("<FocusOut>", lambda e: self.atualizar_tudo())
        btn_p = PillActionButton(ctrl_r, "+", self.c_elev, self._hover_elev(), self.c_text, self.c_border,
                                 self.c_panel, 25, 26, 8, (self.f_ui, 10, "bold"), lambda: adj(passo))
        btn_p.pack(side="left", padx=(3, 5))
        lbl_u = tk.Label(ctrl_r, text=unid, bg=self.c_panel, fg=self.c_muted, width=5, anchor="w",
                         font=(self.f_ui, 8, "bold"))
        lbl_u.pack(side="left")
        sl = AppleSlider(box, var, vmin, vmax, passo, is_int, cor, self.c_panel, self.c_elev, self.atualizar_tudo)
        sl.pack(fill="x", pady=(2, 0))
        self.sliders[chave] = sl
        self.ctrl_widgets.append({
            "box": box, "top": top, "lbl": lbl_t, "ctrl_r": ctrl_r,
            "btn_m": btn_m, "btn_p": btn_p, "entry": ent, "unid": lbl_u, "slider": sl, "cor": cor,
        })

    def _selecionar_aba(self, idx: int):
        self.aba_ativa = idx
        for i, v in enumerate(self.views):
            v.pack(fill="both", expand=True) if i == idx else v.pack_forget()
        for i in range(len(self.nav_buttons)):
            self._desenhar_nav_btn(i, False)
        self.after(20, self.atualizar_tudo)

    def _selecionar_curva(self, modo: str):
        self.curva_modo = modo
        self.atualizar_tudo()

    def _atualizar_botoes_curva(self):
        cores = {"H": self.c_cyan, "eta": self.c_green, "P": self.c_amber, "npsh": self.c_purple}
        for modo, btn in self.btns_curva.items():
            if modo == self.curva_modo:
                btn.set_theme(self.c_panel_hdr, cores[modo], cores[modo], "#08120a", cores[modo])
            else:
                btn.set_theme(self.c_panel_hdr, self.c_elev, self._hover_elev(), self.c_text, self.c_border)

    def _desenhar_nav_btn(self, idx: int, hover=False):
        cv, tipo, lbl = self.nav_buttons[idx]
        cv.configure(bg=self.c_rail)
        cv.delete("all")
        ativo = (idx == self.aba_ativa)
        if ativo:
            draw_rounded_box(cv, 10, 6, 86, 72, radius=14,
                             fill=self.c_elev if self.dark_mode else "#e8f8ee", outline=self.c_green, width=1.4)
        elif hover:
            draw_rounded_box(cv, 10, 6, 86, 72, radius=14, fill=self.c_panel_hdr, outline=self.c_border, width=1)
        cor = self.c_green if ativo else (self.c_text if hover else self.c_sub)
        draw_nav_icon(cv, tipo, 48, 26, cor)
        cv.create_text(48, 54, text=lbl, fill=cor, font=(self.f_ui, 8, "bold"), justify="center")

    def _classificar_nq(self, nq: float) -> str:
        if nq < 25:
            return "Radial Lento"
        elif nq <= 45:
            return "Radial Médio"
        elif nq <= 85:
            return "Radial Rápido"
        return "Fluxo Misto"

    def _on_hud_hover(self, event):
        ex, ey = event.x / UI_SCALE, event.y / UI_SCALE
        for (x0, y0, x1, y1, titulo, texto) in self._hud_zonas:
            if x0 <= ex <= x1 and y0 <= ey <= y1:
                if self._hud_tip_atual != titulo:
                    self._mostrar_hud_tooltip(event.x_root + 14, event.y_root + 18, titulo, texto)
                    self._hud_tip_atual = titulo
                return
        self._ocultar_hud_tooltip()

    def _mostrar_hud_tooltip(self, x, y, titulo, texto):
        self._ocultar_hud_tooltip()
        win = tk.Toplevel(self)
        win.wm_overrideredirect(True)
        win.wm_geometry(f"+{x}+{y}")
        win.configure(bg=self.c_border)
        frm = tk.Frame(win, bg=self.c_panel_hdr, padx=S(12), pady=S(8))
        frm.pack(padx=1, pady=1)
        tk.Label(frm, text=titulo, bg=self.c_panel_hdr, fg=self.c_green,
                 font=(self.f_ui, 9, "bold"), anchor="w").pack(fill="x")
        tk.Label(frm, text=texto, bg=self.c_panel_hdr, fg=self.c_text,
                 font=(self.f_ui, 8), justify="left", wraplength=S(320), anchor="w").pack(fill="x", pady=(4, 0))
        self._hud_tip_win = win

    def _ocultar_hud_tooltip(self):
        if self._hud_tip_win is not None:
            try:
                self._hud_tip_win.destroy()
            except Exception:
                pass
            self._hud_tip_win = None
        self._hud_tip_atual = None

    def _desenhar_hud(self):
        cv = self.hud_cv
        cv.delete("all")
        self._hud_zonas = []
        W, H = cv.winfo_width(), cv.winfo_height()
        if W < 300:
            return
        st = self.hud_state
        nom, op = self._calc_atual()
        tipo_rotor = self._classificar_nq(op["nq"])

        draw_rounded_box(cv, 1, 1, W - 2, 34, radius=12, fill=self.c_panel, outline=self.c_border, width=1)
        bw = 165
        draw_rounded_box(cv, 5, 4, 5 + bw, 30, radius=10, fill=self.c_canvas_inner, outline=st["badge_col"], width=1.2)
        cv.create_text(5 + bw / 2.0, 17, text=st["badge"], fill=st["badge_col"], font=(self.f_ui, 8, "bold"))
        resumo = f"Rotor: {tipo_rotor} (nq={op['nq']:.1f})   •   Escorregamento: {op['sigma_slip']:.2f}   •   Empuxo: {op['F_axial_kN']:.1f} kN"
        cv.create_text(5 + bw + 14, 17, anchor="w", text=resumo, fill=self.c_text, font=(self.f_ui, 9, "bold"))

        self._hud_zonas.append((
            5, 4, W - 290, 32, "Resumo Hidráulico do Rotor",
            f"• Rotação Específica (nq = {op['nq']:.1f}): define o formato do rotor ({tipo_rotor}).\n"
            f"• Escorregamento de Wiesner (σ = {op['sigma_slip']:.3f}): fração da energia transferida pelas {int(self.vars['N'].get())} pás.\n"
            f"• Empuxo Axial ({op['F_axial_kN']:.1f} kN): força axial resultante no eixo."
        ))

        bep_txt = f"Ponto Ótimo (BEP): Q={nom['Qn']:.3f} m³/s • H={nom['H_real']:.1f} m"
        bep_w = max(280, len(bep_txt) * 6.3 + 22)
        if W - bep_w - 8 > 5 + bw + 260:
            draw_rounded_box(cv, W - bep_w - 5, 4, W - 5, 30, radius=10, fill=self.c_bep_bg, outline=self.c_purple, width=1)
            cv.create_text(W - 5 - bep_w / 2.0, 17, text=bep_txt, fill=self.c_bep_fg, font=(self.f_ui, 8, "bold"))
            self._hud_zonas.append((
                W - bep_w - 5, 4, W - 5, 30, "BEP — Best Efficiency Point (Ponto Ótimo)",
                "Vazão e altura onde este rotor trabalha com o maior rendimento e menor vibração.\n"
                "Clique em 'Aplicar Ponto BEP' no menu esquerdo para ir direto para ele."
            ))

        eta_ok = op["eta_t"] >= 0.72
        npsh_ok = not op["cavitando"] and op["margem_npsh"] >= 1.0
        cards = [
            ("EFICIÊNCIA DA BOMBA (ηₜ)", st["eta_val"],
             f"Hidráulica: {op['eta_h']*100:.0f}%  •  Volumétrica: {op['eta_v']*100:.0f}%",
             "✔ Ótima" if eta_ok else "⚠ Baixa", self.c_green if eta_ok else self.c_amber, self.c_text,
             "Eficiência Global (ηₜ)",
             f"Percentual da energia do motor que vira energia útil na água.\n• Atrito de disco: {op['P_disco_kW']:.2f} kW"),
            ("ALTURA DE ELEVAÇÃO (H)", st["h_val"],
             f"Teórica (Euler): {op['H_euler']:.1f} m  •  Perdas: {op['H_perdas']:.1f} m",
             f"Perda {(op['H_perdas']/max(op['H_euler'],0.1))*100:.0f}%", self.c_cyan, self.c_text,
             "Altura Manométrica Real (H)",
             "Altura equivalente que a bomba consegue elevar a coluna d'água após descontar atrito, choque e voluta."),
            ("POTÊNCIA NO EIXO (MOTOR)", st["pot_val"],
             f"Equivalente: {op['P_eixo_kW']*1.3596:.0f} cv  •  Torque: {op['torque_kNm']:.2f} kN·m",
             f"{op['P_eixo_kW']*1.3596:.0f} cv", self.c_amber, self.c_text,
             "Potência Mecânica Requerida",
             f"Potência que o motor precisa entregar no eixo.\n• Potência útil na água: {op['P_hid_kW']:.1f} kW\n• Recomenda-se motor com 10% a 15% de folga."),
            ("SEGURANÇA CONTRA CAVITAÇÃO", st["npsh_val"],
             f"Exigido: {op['NPSHr']:.2f} m  |  Disponível: {op['NPSHd']:.2f} m",
             "✔ Seguro" if npsh_ok else ("✖ Cavitando" if op["cavitando"] else "⚠ Folga Baixa"),
             self.c_green if npsh_ok else (self.c_red if op["cavitando"] else self.c_amber),
             self.c_red if op["cavitando"] else self.c_green,
             "Margem de Cavitação (NPSHd − NPSHr)",
             "Indica se há pressão suficiente na sucção para a água não ferver.\n• Positivo (> +1,0 m): seguro.\n• Negativo: risco de cavitação."),
        ]

        gap = 10
        cw = (W - 3.0 - 3.0 * gap) / 4.0
        y0, y1 = 42, H - 2
        for i, (tit, val, sub, tag_txt, tag_col, val_col, tip_tit, tip_txt) in enumerate(cards):
            x0, x1 = 1.0 + i * (cw + gap), 1.0 + i * (cw + gap) + cw
            draw_rounded_box(cv, x0, y0, x1, y1, radius=14, fill=self.c_card, outline=self.c_border, width=1.1)
            cv.create_text(x0 + 13, y0 + 14, anchor="w", text=tit, fill=self.c_sub, font=(self.f_ui, 8, "bold"))
            tw = max(58, len(tag_txt) * 6.5 + 14)
            draw_rounded_box(cv, x1 - tw - 10, y0 + 5, x1 - 10, y0 + 23, radius=8,
                             fill=self.c_canvas_inner, outline=tag_col, width=1.0)
            cv.create_text(x1 - tw / 2.0 - 10, y0 + 14, text=tag_txt, fill=tag_col, font=(self.f_ui, 7, "bold"))
            cv.create_text(x0 + 13, y0 + 40, anchor="w", text=val, fill=val_col, font=(self.f_display, 15, "bold"))
            cv.create_text(x0 + 13, y1 - 13, anchor="w", text=sub, fill=self.c_muted, font=(self.f_ui, 8))
            self._hud_zonas.append((x0, y0, x1, y1, tip_tit, tip_txt))

    def _on_sel_estacao(self, _):
        sel = self.tree.selection()
        if sel:
            self.estacao_sel_idx = self.tree.index(sel[0])
            self._desenhar_meridiano()

    def acao_otimizar(self):
        ot = sintetizar_projeto_centrifugo(float(self.vars["Q"].get()), float(self.vars["H"].get()),
                                           float(self.vars["hs"].get()), float(self.vars["hps"].get()))
        if ot:
            for k, v in ot.items():
                self.vars[k].set(v)
            self.atualizar_tudo()

    def acao_aplicar_bep(self):
        self.vars["Q"].set(round(self.bep_atual["Q_ot"], 3))
        self.vars["H"].set(round(self.bep_atual["H_ot"], 1))
        self.atualizar_tudo()

    def acao_reset(self):
        for k, v in PADRAO.items():
            self.vars[k].set(v)
        self.atualizar_tudo()

    def acao_exportar_of(self):
        pasta = filedialog.askdirectory(title="Selecione a pasta para salvar o caso OpenFOAM")
        if not pasta:
            return
        nom, op = self._calc_atual()
        caso = gerar_caso_openfoam(pasta, op, nom["D1"], nom["D2"], int(self.vars["N"].get()), int(self.vars["n"].get()))
        messagebox.showinfo("OpenFOAM Exportado", f"Caso completo (simpleFoam + MRF + kOmegaSST) gerado em:\n{caso}")

    def _calc_atual(self):
        Q, n = float(self.vars["Q"].get()), int(self.vars["n"].get())
        D1, D2 = float(self.vars["D1"].get()), max(float(self.vars["D1"].get()) + 0.03, float(self.vars["D2"].get()))
        b1, b2, N = float(self.vars["b1"].get()), float(self.vars["b2"].get()), int(self.vars["N"].get())
        bt1, bt2 = float(self.vars["beta1"].get()), float(self.vars["beta2"].get())
        t_pa, hs, hps = float(self.vars["t_pa"].get()), float(self.vars["hs"].get()), float(self.vars["hps"].get())
        nom = ponto_nominal(n, D1, D2, b1, b2, N, bt1, bt2, t_pa, hs, hps)
        op = calcular_operacao(Q, n, D1, D2, b1, b2, N, bt1, bt2, nom, t_pa, hs, hps)
        return nom, op

    def atualizar_tudo(self):
        try:
            nom, op = self._calc_atual()
        except Exception:
            return
        for sl in self.sliders.values():
            sl.redraw()
        self.bep_atual = {"Q_ot": nom["Qn"], "H_ot": nom["H_real"], "eta_ot": nom["eta_t"]}
        cav = op["cavitando"]
        self.hud_state.update({
            "badge": "⚠ RISCO CAVITAÇÃO" if cav else "✔ PROJETO VÁLIDO",
            "badge_col": self.c_red if cav else self.c_green,
            "eta_val": f"{op['eta_t']*100:.1f}%",
            "h_val": f"{op['H_real']:.2f} m",
            "pot_val": f"{op['P_eixo_kW']:.1f} kW",
            "npsh_val": f"{op['margem_npsh']:+.2f} m",
        })
        self._desenhar_hud()
        self._desenhar_curvas(nom, op)
        self._desenhar_cad(nom, op)
        self._atualizar_tabela(nom)
        self._desenhar_meridiano()
        self._atualizar_memorial(nom, op)
        if self.aba_ativa == 4:
            self.desenhar_rotor_3d()
        if self.aba_ativa == 5:
            self.desenhar_cfd()

    def _desenhar_curvas(self, nom, op):
        self._atualizar_botoes_curva()
        cv = self.canvas_curvas
        cv.delete("all")
        W, H = cv.winfo_width(), cv.winfo_height()
        if W < 280 or H < 220:
            return
        modo = self.curva_modo
        pl, pr, pt, pb = 78, 42, 54, 54
        gw, gh = W - pl - pr, H - pt - pb
        q_max = max(0.10, nom["Qn"] * 1.45)
        n, D1, D2 = int(self.vars["n"].get()), float(self.vars["D1"].get()), float(self.vars["D2"].get())
        b1, b2, N = float(self.vars["b1"].get()), float(self.vars["b2"].get()), int(self.vars["N"].get())
        bt1, bt2, t_pa = float(self.vars["beta1"].get()), float(self.vars["beta2"].get()), float(self.vars["t_pa"].get())
        hs, hps = float(self.vars["hs"].get()), float(self.vars["hps"].get())

        cfg = {
            "H": {"titulo": "CURVA DE ALTURA MANOMÉTRICA — H(Q) [m]", "cor": self.c_cyan,
                  "ymax": max(10.0, nom["H_real"] * 1.50), "fmt": lambda v: f"{v:.0f} m",
                  "val": lambda r: r["H_real"], "val_txt": f"Atual: {op['H_real']:.2f} m", "bep_txt": f"BEP: {nom['H_real']:.2f} m"},
            "eta": {"titulo": "CURVA DE RENDIMENTO GLOBAL — ηₜ(Q) [%]", "cor": self.c_green,
                    "ymax": 100.0, "fmt": lambda v: f"{v:.0f}%",
                    "val": lambda r: r["eta_t"] * 100.0, "val_txt": f"Atual: {op['eta_t']*100:.1f}%", "bep_txt": f"BEP: {nom['eta_t']*100:.1f}%"},
            "P": {"titulo": "CURVA DE POTÊNCIA NO EIXO — P(Q) [kW]", "cor": self.c_amber,
                  "ymax": max(5.0, nom["P_eixo_kW"] * 1.50), "fmt": lambda v: f"{v:.0f} kW",
                  "val": lambda r: r["P_eixo_kW"], "val_txt": f"Atual: {op['P_eixo_kW']:.1f} kW", "bep_txt": f"BEP: {nom['P_eixo_kW']:.1f} kW"},
            "npsh": {"titulo": "CURVA DE CAVITAÇÃO — NPSHr(Q) vs NPSHd [m]", "cor": self.c_purple,
                     "ymax": max(12.0, op["NPSHd"] * 1.35, op["NPSHr"] * 1.5), "fmt": lambda v: f"{v:.1f} m",
                     "val": lambda r: r["NPSHr"], "val_txt": f"NPSHr: {op['NPSHr']:.2f} m", "bep_txt": f"NPSHd: {op['NPSHd']:.2f} m"},
        }[modo]

        cv.create_text(pl, 22, anchor="w", text=cfg["titulo"], fill=self.c_text, font=(self.f_ui, 10, "bold"))
        cv.create_text(W - pr, 22, anchor="e", text=f"● Ponto Atual ({cfg['val_txt']})    ● {cfg['bep_txt']}",
                       fill=self.c_sub, font=(self.f_ui, 8, "bold"))
        draw_rounded_box(cv, pl, pt, pl + gw, pt + gh, radius=14, fill=self.c_canvas_inner, outline=self.c_border, width=1.1)

        for i in range(6):
            y = pt + (i / 5.0) * gh
            if 0 < i < 5:
                cv.create_line(pl + 6, y, pl + gw - 6, y, fill=self.c_grid, dash=(3, 4))
            cv.create_text(pl - 12, y, text=cfg["fmt"](cfg["ymax"] * (1.0 - i / 5.0)),
                           anchor="e", fill=cfg["cor"], font=(self.f_ui, 8, "bold"))
        for i in range(7):
            qv = (i / 6.0) * q_max
            cv.create_text(pl + (i / 6.0) * gw, pt + gh + 16, text=f"{qv:.2f}", fill=self.c_sub, font=(self.f_ui, 8, "bold"))
        cv.create_text(pl + gw / 2, H - 14, text="Vazão Q [m³/s]", fill=self.c_text, font=(self.f_ui, 9, "bold"))

        if modo == "npsh":
            yn_d = pt + gh - min(1.0, max(0.0, op["NPSHd"] / cfg["ymax"])) * gh
            cv.create_line(pl + 6, yn_d, pl + gw - 6, yn_d, fill=self.c_red, width=2.0, dash=(6, 4))
            cv.create_text(pl + gw - 10, yn_d - 10, anchor="e",
                           text=f"NPSHd Disponível = {op['NPSHd']:.2f} m", fill=self.c_red, font=(self.f_ui, 8, "bold"))

        pts = []
        for i in range(65):
            qv = (i / 64.0) * q_max
            r = calcular_operacao(qv, n, D1, D2, b1, b2, N, bt1, bt2, nom, t_pa, hs, hps)
            pts += [pl + (qv / q_max) * gw, pt + gh - min(1.0, max(0.0, cfg["val"](r) / cfg["ymax"])) * gh]
        cv.create_line(pts, fill=cfg["cor"], width=3.2, smooth=True)

        xb = pl + min(1.0, nom["Qn"] / q_max) * gw
        yb = pt + gh - min(1.0, max(0.0, cfg["val"](nom) / cfg["ymax"])) * gh
        cv.create_oval(xb - 5, yb - 5, xb + 5, yb + 5, fill=self.c_purple, outline="#fff", width=1.5)

        xa = pl + min(1.0, op["Q_ref"] / q_max) * gw
        ya = pt + gh - min(1.0, max(0.0, cfg["val"](op) / cfg["ymax"])) * gh
        cv.create_line(xa, pt + 6, xa, pt + gh - 6, fill=self.c_purple, width=1.2, dash=(4, 4))
        cv.create_oval(xa - 6, ya - 6, xa + 6, ya + 6, fill=cfg["cor"], outline="#fff", width=1.8)
        cv.create_text(xa, max(pt + 16, ya - 16), text=cfg["val_txt"], fill=self.c_text, font=(self.f_ui, 8, "bold"))

    def _desenhar_cad(self, nom, op):
        cv = self.canvas_cad
        cv.delete("all")
        W, H = cv.winfo_width(), cv.winfo_height()
        if W < 300 or H < 220:
            return
        pl, pt, pb = 62, 50, 52
        aw, ah = W * 0.44, H - pt - pb
        cv.create_text(pl + aw / 2, 22, text="TRIÂNGULO DE VELOCIDADES — SAÍDA (D₂)", fill=self.c_green, font=(self.f_ui, 9, "bold"))
        draw_rounded_box(cv, pl, pt, pl + aw, pt + ah, radius=14, fill=self.c_canvas_inner, outline=self.c_border, width=1.1)

        vmax_x, vmax_y = max(10.0, op["u2"] * 1.18), max(5.0, op["cm2"] * 2.2)
        x0, y0 = pl + 16, pt + ah - 22
        xu = pl + 16 + (op["u2"] / vmax_x) * (aw - 32)
        xcu = pl + 16 + (op["cu2"] / vmax_x) * (aw - 32)
        ycm = pt + ah - 22 - (op["cm2"] / vmax_y) * (ah - 44)

        cv.create_line(x0, y0, xu, y0, fill=self.c_text, width=3, arrow=tk.LAST)
        cv.create_text((x0 + xu) / 2, y0 + 14, text=f"u₂ = {op['u2']:.1f} m/s", fill=self.c_text, font=(self.f_ui, 8, "bold"))
        cv.create_line(x0, y0, xcu, ycm, fill=self.c_red, width=3, arrow=tk.LAST)
        cv.create_text(xcu, ycm - 14, text=f"c₂={op['c2']:.1f} (α₂={op['alpha2']:.1f}°)", fill=self.c_red, font=(self.f_ui, 8, "bold"))
        cv.create_line(xu, y0, xcu, ycm, fill=self.c_amber, width=2.5, arrow=tk.LAST)
        cv.create_text((xu + xcu) / 2 + 12, (y0 + ycm) / 2, text=f"w₂={op['w2']:.1f}", anchor="w", fill=self.c_amber, font=(self.f_ui, 8, "bold"))
        cv.create_line(xcu, y0, xcu, ycm, fill=self.c_cyan, width=1.6, dash=(4, 3))
        cv.create_text(xcu - 6, (y0 + ycm) / 2, text=f"cm₂={op['cm2']:.1f}", anchor="e", fill=self.c_cyan, font=(self.f_ui, 8))

        cx, cy = W * 0.74, H * 0.52
        r2 = min(W * 0.18, H * 0.34)
        r1 = r2 * (op["D1"] / op["D2"])
        N = int(self.vars["N"].get())
        cv.create_text(cx, 22, text=f"ROTOR RADIAL + VOLUTA ({N} PÁS)", fill=self.c_green, font=(self.f_ui, 9, "bold"))

        pts_vol = [c for i in range(61) for c in (
            cx + r2 * (1.06 + 0.24 * (i / 60.0)) * math.cos((i / 60.0) * 2.0 * math.pi),
            cy + r2 * (1.06 + 0.24 * (i / 60.0)) * math.sin((i / 60.0) * 2.0 * math.pi),
        )]
        cv.create_line(pts_vol, fill=self.c_sub, width=3.0, smooth=True)
        cv.create_oval(cx - r2, cy - r2, cx + r2, cy + r2, fill="#1a2430", outline=self.c_green, width=1.8)
        for k in range(N):
            a0 = k * (2.0 * math.pi / N)
            pts_p = [c for s in range(12) for c in (
                cx + (r1 + (s / 11.0) * (r2 * 0.98 - r1)) * math.cos(a0 - 0.78 * ((s / 11.0) ** 1.15)),
                cy + (r1 + (s / 11.0) * (r2 * 0.98 - r1)) * math.sin(a0 - 0.78 * ((s / 11.0) ** 1.15)),
            )]
            cv.create_line(pts_p, fill="#38bdf8", width=4.0, capstyle=tk.ROUND, smooth=True)
        cv.create_oval(cx - r1, cy - r1, cx + r1, cy + r1, fill=self.c_bg, outline=self.c_text, width=2.0)
        cv.create_text(cx, cy, text=f"ØD₁\n{op['D1']*1000:.0f}mm", fill=self.c_text, font=(self.f_ui, 8, "bold"), justify="center")
        cv.create_text(cx, cy + r2 + 26, text=f"D₂ = {op['D2']*1000:.0f} mm  •  b₂ = {op['b2']*1000:.0f} mm  •  τ₂ = {op['tau2']:.2f}",
                       fill=self.c_sub, font=(self.f_ui, 8, "bold"))

    def _atualizar_tabela(self, nom):
        for row in self.tree.get_children():
            self.tree.delete(row)
        itens = []
        for i in range(7):
            s = calcular_secao_radial(i / 6.0, nom["D1"], nom["D2"], nom["b1"], nom["b2"],
                                      int(self.vars["n"].get()), int(self.vars["N"].get()),
                                      float(self.vars["beta1"].get()), float(self.vars["beta2"].get()), nom["t_pa"], nom)
            nome = "Entrada (1)" if i == 0 else ("Saída (7)" if i == 6 else f"Estação {i+1}")
            itens.append(self.tree.insert("", "end", values=(
                nome, f"{s['D']*1000:.1f}", f"{s['b']*1000:.1f}", f"{s['u']:.2f}",
                f"{s['cm']:.2f}", f"{s['cu']:.2f}", f"{s['w']:.2f}", f"{s['beta']:.1f}",
                f"{s['alpha']:.1f}", f"{s['tau']:.3f}", f"{s['t_pa']*1000:.1f}",
            )))
        if 0 <= self.estacao_sel_idx < len(itens):
            self.tree.selection_set(itens[self.estacao_sel_idx])

    def _desenhar_meridiano(self):
        cv = self.canvas_meridiano
        cv.delete("all")
        W, H = cv.winfo_width(), cv.winfo_height()
        if W < 300 or H < 180:
            return
        draw_rounded_box(cv, 0, 0, W - 1, H - 1, radius=14, fill=self.c_canvas_inner, outline=self.c_border, width=1.1)
        D1, D2 = float(self.vars["D1"].get()), max(float(self.vars["D1"].get()) + 0.03, float(self.vars["D2"].get()))
        b1, b2 = float(self.vars["b1"].get()), float(self.vars["b2"].get())
        cv.create_text(W / 2, 22, text=f"CORTE MERIDIANO DO ROTOR FECHADO  —  D₁={D1*1000:.0f} mm  |  D₂={D2*1000:.0f} mm  |  b₁={b1*1000:.0f} mm  |  b₂={b2*1000:.0f} mm",
                       fill=self.c_green, font=(self.f_ui, 9, "bold"))

        cx, cy = W * 0.50, H * 0.56
        r2 = min(H * 0.34, W * 0.24)
        esc = r2 / (D2 / 2.0)
        r1 = (D1 / 2.0) * esc
        r_eixo, b1_px, b2_px, esp = max(14.0, r1 * 0.34), max(24.0, b1 * esc * 1.15), max(14.0, b2 * esc * 1.15), max(6.0, r2 * 0.055)
        x_back = cx + b1_px * 0.55

        cv.create_line(cx - r2 * 1.35, cy, cx + r2 * 1.35, cy, fill=self.c_muted, width=1.2, dash=(10, 4, 2, 4))
        for sgn in (-1, 1):
            canal = [cx - b1_px * 0.65, cy + sgn * r_eixo * 1.05, cx - b1_px * 0.65, cy + sgn * r1,
                     x_back - b2_px, cy + sgn * r2, x_back, cy + sgn * r2, x_back, cy + sgn * r_eixo * 1.05]
            cv.create_polygon(canal, fill="#16324f", outline="#38bdf8", width=1.4)
            cv.create_rectangle(x_back, cy + sgn * r_eixo, x_back + esp, cy + sgn * r2, fill="#4b5563", outline="#9ca3af", width=1.2)
            shroud = [cx - b1_px * 0.65 - esp, cy + sgn * r1, cx - b1_px * 0.65, cy + sgn * r1,
                      x_back - b2_px, cy + sgn * r2, x_back - b2_px - esp, cy + sgn * r2]
            cv.create_polygon(shroud, fill="#4b5563", outline="#9ca3af", width=1.2)

        cv.create_rectangle(cx - b1_px * 0.78, cy - r_eixo, x_back + esp * 2.2, cy + r_eixo, fill="#374151", outline="#d1d5db", width=1.4)
        cv.create_line(cx - b1_px * 0.65 - esp - 18, cy - r1, cx - b1_px * 0.65 - esp - 18, cy + r1, fill=self.c_cyan, width=1.4, arrow=tk.BOTH)
        cv.create_text(cx - b1_px * 0.65 - esp - 24, cy, anchor="e", text=f"D₁\n{D1*1000:.0f}", fill=self.c_cyan, font=(self.f_ui, 8, "bold"), justify="right")
        cv.create_line(x_back + esp + 22, cy - r2, x_back + esp + 22, cy + r2, fill=self.c_amber, width=1.4, arrow=tk.BOTH)
        cv.create_text(x_back + esp + 28, cy, anchor="w", text=f"D₂\n{D2*1000:.0f}", fill=self.c_amber, font=(self.f_ui, 8, "bold"))

        fr = self.estacao_sel_idx / 6.0
        r_sel = r1 + fr * (r2 - r1)
        cv.create_line(cx - b1_px * 0.9, cy - r_sel, x_back + esp + 10, cy - r_sel, fill=self.c_red, width=2.0, dash=(5, 3))
        cv.create_text(x_back + esp + 18, cy - r_sel, anchor="w",
                       text=f"Estação {self.estacao_sel_idx+1} (Ø {(D1 + fr*(D2-D1))*1000:.0f} mm)", fill=self.c_red, font=(self.f_ui, 8, "bold"))

    def _criar_formula_card(self, parent, formula: str, cor: str, legenda: list):
        outer = tk.Frame(parent, bg=self.c_card, highlightbackground=self.c_border, highlightthickness=1)
        outer.pack(fill="x", padx=16, pady=(0, 8))
        bg_eq = "#0e141b" if self.dark_mode else "#f0f4f8"
        f_box = tk.Frame(outer, bg=bg_eq, padx=S(14), pady=S(8))
        f_box.pack(fill="x")
        tk.Label(f_box, text=formula, bg=bg_eq, fg=cor, font=("Consolas", 10, "bold"), anchor="w").pack(fill="x")
        leg_box = tk.Frame(outer, bg=self.c_card, padx=S(14), pady=S(6))
        leg_box.pack(fill="x")
        for sym, desc, val_unit in legenda:
            row = tk.Frame(leg_box, bg=self.c_card)
            row.pack(fill="x", pady=1)
            tk.Label(row, text=sym, bg=self.c_card, fg=cor, font=("Consolas", 9, "bold"), width=12, anchor="w").pack(side="left")
            tk.Label(row, text=desc, bg=self.c_card, fg=self.c_sub, font=(self.f_ui, 9), anchor="w").pack(side="left", fill="x", expand=True)
            tk.Label(row, text=val_unit, bg=self.c_card, fg=self.c_text, font=(self.f_ui, 9, "bold"), anchor="e").pack(side="right")

    def _atualizar_memorial(self, nom, op):
        for w in self.mem_inner.winfo_children():
            w.destroy()
        hdr = tk.Frame(self.mem_inner, bg=self.c_canvas_inner, padx=S(16), pady=S(12))
        hdr.pack(fill="x")
        tk.Label(hdr, text="MEMORIAL DE CÁLCULO — BOMBA CENTRÍFUGA RADIAL",
                 bg=self.c_canvas_inner, fg=self.c_text, font=(self.f_display, 13, "bold"), anchor="w").pack(fill="x")
        tk.Label(hdr, text=f"Q = {op['Q_ref']:.3f} m³/s  •  H = {op['H_real']:.2f} m  •  n = {int(self.vars['n'].get())} rpm  •  N = {int(self.vars['N'].get())} pás  •  Água 25 °C",
                 bg=self.c_canvas_inner, fg=self.c_sub, font=(self.f_ui, 9), anchor="w").pack(fill="x", pady=(2, 0))

        def sec(titulo):
            tk.Label(self.mem_inner, text=titulo, bg=self.c_canvas_inner, fg=self.c_green,
                     font=(self.f_ui, 10, "bold"), anchor="w", padx=S(16), pady=S(6)).pack(fill="x", pady=(6, 2))

        sec("1. GEOMETRIA, FATOR DE BLOQUEIO E ROTAÇÃO ESPECÍFICA")
        self._criar_formula_card(self.mem_inner, "τ = 1 − (N · t_pá) / (π · D · sin β)     |     nq = n · √Q / H^0.75", self.c_cyan, [
            ("τ₁ / τ₂", "Fator de bloqueio real das pás (entrada / saída)", f"{op['tau1']:.3f}  /  {op['tau2']:.3f}  [adim.]"),
            ("A₁ / A₂", "Área útil de passagem (π · D · b · τ)", f"{op['A1']:.4f}  /  {op['A2']:.4f}  [m²]"),
            ("nq / φ / ψ", "Rotação específica, coef. vazão e coef. altura", f"{op['nq']:.1f}  |  {op['phi']:.3f}  |  {op['psi']:.3f}"),
            ("N", "Número de pás do rotor", f"{int(self.vars['N'].get())} pás  (rec. Pfleiderer: {op['N_rec']})"),
        ])
        sec("2. ESCORREGAMENTO DE WIESNER (1967) E EQUAÇÃO DE EULER")
        self._criar_formula_card(self.mem_inner, "σ = 1 − √(sin β₂) / N^0.7     |     H_Euler = (u₂ · cu₂) / g", self.c_purple, [
            ("σ", "Fator de escorregamento final de Wiesner", f"{op['sigma_slip']:.4f}  (ε_lim = {op['eps_lim']:.3f})"),
            ("u₁ / u₂", "Velocidade periférica (π · D · n / 60)", f"{op['u1']:.2f}  /  {op['u2']:.2f}  [m/s]"),
            ("cm₁ / cm₂", "Velocidade meridional de escoamento", f"{op['cm1']:.2f}  /  {op['cm2']:.2f}  [m/s]"),
            ("cu₂ / H_Euler", "Componente tangencial na saída e altura teórica", f"{op['cu2']:.2f} m/s  |  {op['H_euler']:.2f} m"),
        ])
        sec("3. BALANÇO DE PERDAS, POTÊNCIA E RENDIMENTOS (DAILY & NECE / GÜLICH)")
        self._criar_formula_card(self.mem_inner, "H_real = H_Euler − Σh_perdas   |   P_disco = 0.5 · Cm · ρ · ω³ · R₂⁵", self.c_amber, [
            ("Perdas", "Choque / Atrito / Voluta / Difusão", f"{op['p_choque']:.2f} / {op['p_atrito']:.2f} / {op['p_voluta']:.2f} / {op['p_difusao']:.2f} m"),
            ("H_real", "Altura manométrica líquida da bomba", f"{op['H_real']:.2f}  [m]"),
            ("P_hid / P_disco", "Potência hidráulica e atrito de disco (ambas faces)", f"{op['P_hid_kW']:.2f} kW  /  {op['P_disco_kW']:.2f} kW"),
            ("P_eixo / T", "Potência mecânica no eixo e torque", f"{op['P_eixo_kW']:.2f} kW ({op['P_eixo_kW']*1.3596:.1f} cv)  |  {op['torque_kNm']:.2f} kN·m"),
            ("ηt / ηh / ηv", "Rendimentos global, hidráulico e volumétrico", f"{op['eta_t']*100:.1f}%  /  {op['eta_h']*100:.1f}%  /  {op['eta_v']*100:.1f}%"),
        ])
        sec("4. CAVITAÇÃO (THOMA / STEPANOFF) E EMPUXO AXIAL")
        self._criar_formula_card(self.mem_inner, "NPSHr = σ_Thoma · H_real   |   NPSHd = (Patm−Pv)/(ρ·g) + hs − hps",
                                 self.c_red if op["cavitando"] else self.c_green, [
            ("NPSHr / NPSHd", "NPSH requerido vs disponível na instalação", f"{op['NPSHr']:.2f} m  /  {op['NPSHd']:.2f} m"),
            ("Margem / Ss", "Folga contra cavitação e vel. esp. de sucção", f"{op['margem_npsh']:+.2f} m  |  Ss = {op['Ss']:.1f}"),
            ("F_axial", "Empuxo axial estimado (0.65 · ρ · g · H · A_olho)", f"{op['F_axial_kN']:.2f}  [kN]"),
        ])

    def _3d_drag(self, event):
        if self._drag_last:
            self.cam_yaw += ((event.x - self._drag_last[0]) / UI_SCALE) * 0.008
            self.cam_pitch = min(1.45, max(-1.45, self.cam_pitch + ((event.y - self._drag_last[1]) / UI_SCALE) * 0.008))
            self._drag_last = (event.x, event.y)
            self.desenhar_rotor_3d()
            if self._fs_canvas is not None and self._fs_canvas.winfo_exists():
                self.desenhar_rotor_3d(target_canvas=self._fs_canvas)

    def _3d_zoom(self, event):
        self.cam_zoom = min(2.3, self.cam_zoom * 1.1) if event.delta > 0 else max(0.45, self.cam_zoom / 1.1)
        self.desenhar_rotor_3d()
        if self._fs_canvas is not None and self._fs_canvas.winfo_exists():
            self.desenhar_rotor_3d(target_canvas=self._fs_canvas)

    def resetar_camera_3d(self):
        self.cam_yaw, self.cam_pitch, self.cam_zoom, self.spin_angle = -0.58, 0.42, 1.05, 0.0
        self.desenhar_rotor_3d()
        if self._fs_canvas is not None and self._fs_canvas.winfo_exists():
            self.desenhar_rotor_3d(target_canvas=self._fs_canvas)

    def abrir_3d_tela_cheia(self):
        if self._fs_win is not None and self._fs_win.winfo_exists():
            self._fs_win.lift()
            return
        win = tk.Toplevel(self)
        win.title(f"{APP_NOME} — Rotor 3D (Tela Cheia)")
        win.configure(bg=self.c_canvas_inner)
        win.attributes("-fullscreen", True)
        win.focus_force()
        cv_fs = ScaledCanvas(win, bg=self.c_canvas_inner, highlightthickness=0, cursor="fleur")
        cv_fs.pack(fill="both", expand=True)
        cv_fs.bind("<Configure>", lambda e: self.desenhar_rotor_3d(target_canvas=cv_fs))
        cv_fs.bind("<ButtonPress-1>", lambda e: setattr(self, "_drag_last", (e.x, e.y)))
        cv_fs.bind("<B1-Motion>", self._3d_drag)
        cv_fs.bind("<MouseWheel>", self._3d_zoom)

        def fechar(_=None):
            if self._fs_win is not None and self._fs_win.winfo_exists():
                self._fs_win.destroy()
            self._fs_win = self._fs_canvas = None

        tk.Button(win, text="✕  ESC", command=fechar, bg=self.c_elev, fg=self.c_text,
                  relief="flat", bd=0, padx=12, pady=6, cursor="hand2", font=(self.f_ui, 9, "bold")
                  ).place(relx=0.985, rely=0.025, anchor="ne")
        win.bind("<Escape>", fechar)
        win.protocol("WM_DELETE_WINDOW", fechar)
        self._fs_win, self._fs_canvas = win, cv_fs
        self.after(20, lambda: self.desenhar_rotor_3d(target_canvas=cv_fs))

    def _toggle_3d(self):
        self.animando_3d = not self.animando_3d
        self.btn_3d.text = "⏸ Pausar" if self.animando_3d else "▶ Girar Rotor"
        self.btn_3d.bg_color = "#dc2626" if self.animando_3d else "#059669"
        self.btn_3d.redraw()
        if self.animando_3d:
            self._loop_3d()

    def _loop_3d(self):
        if not self.animando_3d:
            return
        self.spin_angle = (self.spin_angle + 0.05) % (2.0 * math.pi)
        self.desenhar_rotor_3d()
        if self._fs_canvas is not None and self._fs_canvas.winfo_exists():
            self.desenhar_rotor_3d(target_canvas=self._fs_canvas)
        self.after(28, self._loop_3d)

    def desenhar_rotor_3d(self, target_canvas=None):
        cv = target_canvas if target_canvas is not None else self.canvas_3d
        cv.delete("all")
        W, H = cv.winfo_width(), cv.winfo_height()
        if W < 200 or H < 200:
            return
        D1, D2 = float(self.vars["D1"].get()), max(float(self.vars["D1"].get()) + 0.03, float(self.vars["D2"].get()))
        b1, b2, N = float(self.vars["b1"].get()), float(self.vars["b2"].get()), int(self.vars["N"].get())
        r1, r2 = D1 / 2.0, D2 / 2.0
        cx, cy = W / 2.0, H / 2.0
        esc = min(W, H) * 0.72 * self.cam_zoom / max(D2, 0.1)
        cyw, syw = math.cos(self.cam_yaw), math.sin(self.cam_yaw)
        cpt, spt = math.cos(self.cam_pitch), math.sin(self.cam_pitch)
        d_cam = D2 * 3.8

        def proj(x, y, z):
            x1 = x * cyw + z * syw
            z1 = -x * syw + z * cyw
            y2 = y * cpt - z1 * spt
            z2 = y * spt + z1 * cpt
            f = d_cam / max(0.3, d_cam - z2)
            return cx + x1 * esc * f, cy - y2 * esc * f, z2

        lx, ly, lz = 0.42, 0.70, 0.58
        faces = []
        mesh_col = "#38bdf8" if self.mostrar_malha_3d.get() else ""

        def add_quad(p0, p1, p2, p3, rgb):
            q0, q1, q2, q3 = proj(*p0), proj(*p1), proj(*p2), proj(*p3)
            z_avg = (q0[2] + q1[2] + q2[2] + q3[2]) / 4.0
            ux, uy, uz = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
            vx, vy, vz = p3[0] - p0[0], p3[1] - p0[1], p3[2] - p0[2]
            nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
            nl = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
            nx, ny, nz = nx / nl, ny / nl, nz / nl
            nx1 = nx * cyw + nz * syw
            nz1 = -nx * syw + nz * cyw
            ny2 = ny * cpt - nz1 * spt
            nz2 = ny * spt + nz1 * cpt
            inten = min(1.0, 0.25 + 0.72 * abs(nx1 * lx + ny2 * ly + nz2 * lz))
            fill = f"#{int(rgb[0]*inten):02x}{int(rgb[1]*inten):02x}{int(rgb[2]*inten):02x}"
            faces.append((z_avg, [q0[0], q0[1], q1[0], q1[1], q2[0], q2[1], q3[0], q3[1]], fill, mesh_col or fill))

        n_seg, z0 = 28, -b2 * 0.5
        for i in range(n_seg):
            a0, a1 = (i / n_seg) * 2.0 * math.pi + self.spin_angle, ((i + 1) / n_seg) * 2.0 * math.pi + self.spin_angle
            add_quad((r1 * 0.35 * math.cos(a0), r1 * 0.35 * math.sin(a0), z0), (r2 * math.cos(a0), r2 * math.sin(a0), z0),
                     (r2 * math.cos(a1), r2 * math.sin(a1), z0), (r1 * 0.35 * math.cos(a1), r1 * 0.35 * math.sin(a1), z0), (95, 108, 125))

        for k in range(N):
            a_base = k * (2.0 * math.pi / N) + self.spin_angle
            for s in range(9):
                f0, f1 = s / 9.0, (s + 1) / 9.0
                rl0, rl1 = r1 + f0 * (r2 - r1), r1 + f1 * (r2 - r1)
                bl0, bl1 = b1 + f0 * (b2 - b1), b1 + f1 * (b2 - b1)
                ang0, ang1 = a_base - 0.80 * (f0 ** 1.15), a_base - 0.80 * (f1 ** 1.15)
                add_quad((rl0 * math.cos(ang0), rl0 * math.sin(ang0), z0), (rl1 * math.cos(ang1), rl1 * math.sin(ang1), z0),
                         (rl1 * math.cos(ang1), rl1 * math.sin(ang1), z0 + bl1), (rl0 * math.cos(ang0), rl0 * math.sin(ang0), z0 + bl0), (24, 148, 230))

        faces.sort(key=lambda f: f[0])
        for _, poly, fill, out in faces:
            cv.create_polygon(poly, fill=fill, outline=out, width=0.6 if self.mostrar_malha_3d.get() else 0.3)

        if self.mostrar_shroud_3d.get():
            ring_out = [c for i in range(37) for c in proj(r2 * math.cos(i / 36 * 2 * math.pi), r2 * math.sin(i / 36 * 2 * math.pi), z0 + b2)[:2]]
            ring_in = [c for i in range(29) for c in proj(r1 * math.cos(i / 28 * 2 * math.pi), r1 * math.sin(i / 28 * 2 * math.pi), z0 + b1)[:2]]
            cv.create_line(ring_out, fill=self.c_green, width=1.6, dash=(6, 4))
            cv.create_line(ring_in, fill=self.c_cyan, width=2.0)

    def _toggle_cfd(self):
        self.cfd_animando = not self.cfd_animando
        self.btn_cfd_play.text = "⏸ Pausar" if self.cfd_animando else "▶ Simular"
        self.btn_cfd_play.bg_color = "#0284c7" if self.cfd_animando else "#059669"
        self.btn_cfd_play.redraw()

    def _loop_cfd(self):
        if self.cfd_animando and self.aba_ativa == 5:
            for p in self.cfd_particulas:
                p["trail"].append((p["r"], p["a"]))
                if len(p["trail"]) > 7:
                    p["trail"].pop(0)
                p["r"] += 0.020
                p["a"] += 0.13
                if p["r"] > 1.0:
                    p["r"], p["a"], p["trail"] = 0.04, random.uniform(0.0, 2 * math.pi), []
            self.desenhar_cfd()
        self.after(35, self._loop_cfd)

    def desenhar_cfd(self):
        cv = self.canvas_cfd
        cv.delete("all")
        W, H = cv.winfo_width(), cv.winfo_height()
        if W < 280 or H < 220:
            return
        nom, op = self._calc_atual()
        N, modo = int(self.vars["N"].get()), self.cfd_modo.get()
        cx, cy = W * 0.45, H * 0.50
        r_max = min(W * 0.34, H * 0.40)
        r_eye = r_max * (op["D1"] / op["D2"])

        pts_vol = [c for i in range(61) for c in (
            cx + r_max * (1.06 + 0.22 * (i / 60.0)) * math.cos((i / 60.0) * 2.0 * math.pi),
            cy + r_max * (1.06 + 0.22 * (i / 60.0)) * math.sin((i / 60.0) * 2.0 * math.pi),
        )]
        cv.create_polygon(pts_vol, fill="#1f2937", outline="#6e6e73", width=2.0, smooth=True)

        for i in range(28, 0, -1):
            f = i / 28.0
            rv = r_eye + f * (r_max - r_eye)
            val_cor = f if modo == "pressao" else min(1.0, 0.25 + 0.75 * (f ** 0.7))
            cv.create_oval(cx - rv, cy - rv, cx + rv, cy + rv, fill=self._turbo_colormap(val_cor), outline="")

        for k in range(N):
            a0 = k * (2.0 * math.pi / N)
            pts_p = [c for s in range(12) for c in (
                cx + (r_eye + (s / 11.0) * (r_max * 0.99 - r_eye)) * math.cos(a0 - 0.78 * ((s / 11.0) ** 1.15)),
                cy + (r_eye + (s / 11.0) * (r_max * 0.99 - r_eye)) * math.sin(a0 - 0.78 * ((s / 11.0) ** 1.15)),
            )]
            cv.create_line(pts_p, fill="#111827", width=5.5, capstyle=tk.ROUND, smooth=True)
            cv.create_line(pts_p, fill="#e5e7eb", width=1.6, capstyle=tk.ROUND, smooth=True)

        cv.create_oval(cx - r_eye, cy - r_eye, cx + r_eye, cy + r_eye, fill="#0c4a6e", outline="#38bdf8", width=2)
        cv.create_text(cx, cy, text="SUCÇÃO", fill="#bae6fd", font=(self.f_ui, 7, "bold"))

        for p in self.cfd_particulas:
            if len(p["trail"]) > 1:
                pts_t = [c for rr, aa in p["trail"] for c in (
                    cx + (r_eye + rr * (r_max - r_eye)) * math.cos(aa),
                    cy + (r_eye + rr * (r_max - r_eye)) * math.sin(aa),
                )]
                cv.create_line(pts_t, fill="#ffffff", width=1.5, smooth=True)
            rv = r_eye + p["r"] * (r_max - r_eye)
            px, py = cx + rv * math.cos(p["a"]), cy + rv * math.sin(p["a"])
            cv.create_oval(px - 2.0, py - 2.0, px + 2.0, py + 2.0, fill="#ffffff", outline="")

        bx = min(W - 95, cx + r_max * 1.38)
        by0, by1 = cy - r_max * 0.85, cy + r_max * 0.85
        for i in range(40):
            f = 1.0 - i / 39.0
            cv.create_rectangle(bx, by0 + (i / 40.0) * (by1 - by0), bx + 18, by0 + ((i + 1) / 40.0) * (by1 - by0),
                                fill=self._turbo_colormap(f), outline="")
        cv.create_rectangle(bx, by0, bx + 18, by1, outline=self.c_border, width=1.2)
        if modo == "pressao":
            vmax_lbl, vmid_lbl, vmin_lbl, tit_b = f"{(RHO*G*op['H_real'])/1000.0:.0f} kPa", f"{(RHO*G*op['H_real'])/2000.0:.0f} kPa", "0 kPa", "PRESSÃO"
        else:
            vmax_lbl, vmid_lbl, vmin_lbl, tit_b = f"{op['c2']:.1f} m/s", f"{op['c2']*0.5:.1f} m/s", f"{op['cm1']:.1f} m/s", "VELOCIDADE"
        cv.create_text(bx + 24, by0, anchor="w", text=vmax_lbl, fill=self.c_text, font=(self.f_ui, 8, "bold"))
        cv.create_text(bx + 24, (by0 + by1) / 2, anchor="w", text=vmid_lbl, fill=self.c_sub, font=(self.f_ui, 8))
        cv.create_text(bx + 24, by1, anchor="w", text=vmin_lbl, fill=self.c_cyan, font=(self.f_ui, 8, "bold"))
        cv.create_text(bx + 9, by0 - 16, text=tit_b, fill=self.c_sub, font=(self.f_ui, 7, "bold"))


if __name__ == "__main__":
    HydroCentrifugalWorkbenchApp().mainloop()