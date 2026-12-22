import ctypes
import math
import os
import random
import sys
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, font as tkfont

APP_NOME = "HYDROAXIAL"
APP_VERSAO = "2.2"

# Pillow (opcional): liga o desenho anti-serrilhado de alta qualidade (pip install pillow)
try:
    from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageTk
    AA_OK = True
except Exception:
    AA_OK = False

# =========================================================================
#  0. ATIVAÇÃO DE ALTA DEFINIÇÃO (DPI AWARENESS) ANTES DO TKINTER
# =========================================================================
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

# =========================================================================
#  1. CONSTANTES FÍSICAS E NÚCLEO HIDRODINÂMICO RIGOROSO
#     Referências: Henn (2012), Pfleiderer & Petermann (1979),
#     Stepanoff (1957), Gülich (2020), Lieblein (1959), De Haller (1953)
# =========================================================================
G = 9.81
RHO = 997.0             # Massa específica da água a 25 °C [kg/m³]
NU_VISC = 0.893e-6      # Viscosidade cinemática da água a 25 °C [m²/s]
P_ATM = 101325.0        # Pressão atmosférica padrão ao nível do mar [Pa]
P_VAP = 3169.0          # Pressão de vapor saturado da água a 25 °C [Pa]
H_ATM_LIQ = (P_ATM - P_VAP) / (RHO * G)  # ~ 10.04 m.c.a.
H_MAX_AXIAL = 15.0      # Limite físico prático para bomba axial de estágio único [m]
YMAX_L = 0.0825

PADRAO = {
    "Q": 2.50,
    "H": 6.4,
    "n": 514,
    "De": 0.798,
    "nu": 0.40,
    "N": 5,
    "b1": 20.3,
    "b2": 28.0,
    "hs": 1.50,
    "hps": 0.25,
}


def calcular_npshd(hs: float, hps: float) -> float:
    return H_ATM_LIQ + hs - hps


def numero_pas_henn(nqA: float) -> int:
    if nqA <= 350.0:
        return 8
    elif nqA <= 450.0:
        return 7
    elif nqA <= 550.0:
        return 6
    elif nqA <= 650.0:
        return 5
    elif nqA <= 800.0:
        return 4
    else:
        return 3


def calcular_secao(D: float, De: float, nu: float, n: int, N: int, res: dict) -> dict:
    Y_pa = (G * res["H_real"]) / res["eta_h"]
    u = math.pi * D * (n / 60.0)
    dcu = Y_pa / u
    cm = res["cm"]
    w1_loc = math.hypot(cm, u)
    w2_loc = math.hypot(cm, max(0.1, u - dcu))
    w_inf = math.hypot(u - dcu / 2.0, cm)

    b1 = math.degrees(math.atan2(cm, u))
    b2 = math.degrees(math.atan2(cm, max(0.1, u - dcu)))
    a2 = math.degrees(math.atan2(cm, dcu))
    b_inf = math.degrees(math.atan2(cm, u - dcu / 2.0))

    passo = math.pi * D / N
    lt_e = 70.0 / (res["nqA"] ** (2.0 / 3.0))
    lt = ((1.0 - nu * (D / De)) / (1.0 - nu)) * lt_e
    corda = lt * passo

    frac_r = min(1.0, max(0.0, (D - res["Di"]) / max(1e-6, De - res["Di"])))
    t_sobre_L = 0.115 - 0.070 * frac_r
    espessura = t_sobre_L * corda

    cs = (2.0 * dcu) / (w_inf * lt)

    t_L = 1.0 / lt
    k_grade = 1.0
    if t_L < 1.3:
        arg = 55.131 - 0.29 * b_inf - 0.0881 * b_inf**2 + 0.00122 * b_inf**3
        k_grade = max(0.2, 1.0 + (1.34 - t_L) * math.tan(math.radians(arg)))
    cs_isolado = cs / k_grade

    ataque = (cs_isolado - 4.8 * YMAX_L) / 0.092
    d_lieblein = (1.0 - (w2_loc / max(0.1, w1_loc))) + (dcu / max(0.1, 2.0 * lt * w1_loc))

    return {
        "u": u, "dcu": dcu, "b1": b1, "b2": b2, "a2": a2, "b_inf": b_inf,
        "passo": passo, "corda": corda, "lt": lt,
        "espessura": espessura, "t_sobre_L": t_sobre_L,
        "cs": cs, "k_grade": k_grade,
        "ataque": ataque, "b_pa": b_inf + ataque, "w_inf": w_inf,
        "w1": w1_loc, "w2": w2_loc, "d_lieblein": d_lieblein,
    }


def calcular_rotor(
    Q: float,
    H_ref: float,
    n: int,
    De: float,
    nu: float,
    N: int,
    b1: float,
    b2: float,
    hs: float = 1.50,
    hps: float = 0.25,
) -> dict:
    n_rps = float(n) / 60.0
    Di = nu * De
    re_r = De / 2.0
    ri_r = Di / 2.0
    Dm = math.sqrt((De**2 + Di**2) / 2.0)
    A_an = (math.pi / 4.0) * (De**2 - Di**2)
    u_m = math.pi * Dm * n_rps
    u_e = math.pi * De * n_rps
    omega = 2.0 * math.pi * n_rps

    s_folga = 0.0015 * De
    mu_folga = 0.68
    q_fuga = mu_folga * (math.pi * De * s_folga) * math.sqrt(2.0 * G * max(H_ref, 0.5))
    eta_v = Q / (Q + q_fuga)
    cm = (Q / eta_v) / A_an

    S_stat = 0.5 * (re_r**2 - ri_r**2)
    psi_p = 0.65 * (1.0 + math.sin(math.radians(b2)))
    p_pfleid = (psi_p * (re_r**2)) / max(1e-6, int(N) * S_stat)
    sig_e = 1.0 / (1.0 + p_pfleid)

    tan_b2 = max(0.05, math.tan(math.radians(b2)))
    cu2_m = max(0.01, sig_e * (u_m - cm / tan_b2))
    H_euler = (u_m * cu2_m) / G

    w1_m = math.hypot(cm, u_m)
    w2_m = math.hypot(cm, max(0.01, u_m - cu2_m))
    w_inf_m = math.hypot(u_m - cu2_m / 2.0, cm)
    de_haller = w2_m / w1_m

    Y_est = G * max(H_ref, 0.5)
    nqA_est = max(250.0, 1000.0 * n_rps * math.sqrt(max(Q, 0.05)) / (Y_est**0.75))
    lt_e_est = 70.0 / (nqA_est ** (2.0 / 3.0))
    lt_m = ((1.0 - nu * (Dm / De)) / (1.0 - nu)) * lt_e_est
    passo_m = math.pi * Dm / max(int(N), 1)
    corda_m = lt_m * passo_m
    d_lieblein_m = (1.0 - de_haller) + (cu2_m / max(0.1, 2.0 * lt_m * w1_m))

    tan_b1 = max(0.05, math.tan(math.radians(b1)))
    dcu_choque = u_m - cm / tan_b1
    p_choque = 0.85 * (dcu_choque**2) / (2.0 * G)

    re_corda = max(1e4, (w_inf_m * corda_m) / NU_VISC)
    cf_blasius = 0.074 * (re_corda ** (-0.20))
    p_atrito = 2.0 * cf_blasius * lt_m * (w_inf_m**2) / (2.0 * G * max(0.25, math.sin(math.radians(0.5 * (b1 + b2)))))

    p_difusao = 3.8 * (max(0.0, 0.72 - de_haller) ** 2) * (w1_m**2) / (2.0 * G)
    p_giro = 0.22 * (cu2_m**2) / (2.0 * G)

    H_perdas = p_choque + p_atrito + p_difusao + p_giro
    valido = (H_euler - H_perdas) > 0.1
    H_real = max(0.1, H_euler - H_perdas)
    eta_h = min(0.95, max(0.05, H_real / max(H_euler, 0.1)))

    P_hid_kW = (RHO * G * Q * H_real) / 1000.0
    eta_m = min(0.985, max(0.93, 1.0 - 0.025 * ((100.0 / max(P_hid_kW, 10.0)) ** 0.25)))
    eta_t = eta_h * eta_v * eta_m
    P_eixo_kW = P_hid_kW / eta_t
    torque_kNm = P_eixo_kW / omega

    Y_real = G * H_real
    nqA = 1000.0 * n_rps * math.sqrt(Q) / (Y_real**0.75)
    sigma_thoma = 2.9e-4 * (nqA ** (4.0 / 3.0))
    NPSHr = sigma_thoma * H_real

    NPSHd = calcular_npshd(hs, hps)
    margem_npsh = NPSHd - NPSHr
    cavitando = NPSHr >= NPSHd

    phi = cm / max(0.1, u_e)
    psi = (2.0 * Y_real) / max(0.1, u_e**2)
    omega_s = (omega * math.sqrt(Q)) / (Y_real**0.75)
    delta_s = (De * (Y_real**0.25)) / math.sqrt(max(Q, 1e-4))
    delta_cordier_ot = 2.34 * (max(omega_s, 0.5) ** (-0.485))

    F_axial_kN = (RHO * G * H_real * A_an) / 1000.0
    alpha2_m = math.degrees(math.atan2(cm, cu2_m))

    return {
        "valido": valido, "n_rps": n_rps, "Di": Di, "Dm": Dm, "A_an": A_an,
        "s_folga": s_folga, "q_fuga": q_fuga, "sig_e": sig_e, "p_pfleid": p_pfleid,
        "cm": cm, "u_m": u_m, "u_e": u_e, "cu2_m": cu2_m, "w1_m": w1_m, "w2_m": w2_m,
        "w_inf_m": w_inf_m, "re_corda": re_corda, "cf_blasius": cf_blasius,
        "lt_m": lt_m, "d_lieblein_m": d_lieblein_m, "omega": omega, "H_euler": H_euler,
        "H_real": H_real, "H_perdas": H_perdas, "p_choque": p_choque,
        "p_atrito": p_atrito, "p_giro": p_giro, "p_difusao": p_difusao,
        "eta_h": eta_h, "eta_v": eta_v, "eta_m": eta_m, "eta_t": eta_t,
        "P_hid_kW": P_hid_kW, "P_eixo_kW": P_eixo_kW, "torque_kNm": torque_kNm,
        "Y_real": Y_real, "nqA": nqA, "de_haller": de_haller,
        "sigma_thoma": sigma_thoma, "NPSHr": NPSHr, "NPSHd": NPSHd,
        "margem_npsh": margem_npsh, "cavitando": cavitando, "hs": hs, "hps": hps,
        "alpha2_m": alpha2_m, "N_rec": numero_pas_henn(nqA), "phi": phi, "psi": psi,
        "omega_s": omega_s, "delta_s": delta_s, "delta_cordier_ot": delta_cordier_ot,
        "F_axial_kN": F_axial_kN,
    }


H0_SOBRE_HN = 2.8
P0_SOBRE_PN = 2.1
FAIXA_Q = 1.30


def ponto_nominal(n, De, nu, N, b1, b2, hs=1.50, hps=0.25) -> dict:
    Di = nu * De
    Dm = math.sqrt((De**2 + Di**2) / 2.0)
    A_an = (math.pi / 4.0) * (De**2 - Di**2)
    u_m = math.pi * Dm * n / 60.0
    Qn = u_m * math.tan(math.radians(b1)) * A_an * 0.99
    H = 6.4
    for _ in range(6):
        r = calcular_rotor(Qn, H, n, De, nu, N, b1, b2, hs, hps)
        H = r["H_real"]
        Qn = u_m * math.tan(math.radians(b1)) * A_an * r["eta_v"]
    r = calcular_rotor(Qn, H, n, De, nu, N, b1, b2, hs, hps)
    r["Qn"] = Qn
    return r


def calcular_operacao(Q, n, De, nu, N, b1, b2, nom=None, hs=1.50, hps=0.25) -> dict:
    nom = nom or ponto_nominal(n, De, nu, N, b1, b2, hs, hps)
    Qn, Hn, u = nom["Qn"], nom["H_real"], nom["u_m"]
    q = Q / Qn
    mu = nom["sig_e"]
    Hpa_n = nom["H_euler"]
    Hpa0 = mu * u * u / G
    Hpa = Hpa0 - (Hpa0 - Hpa_n) * q
    Ep = (1.0 - Hn / Hpa_n) * Hpa_n * q**2
    base = (u * u + (mu * u) ** 2) / G
    K_pc = max(0.0, (Hpa0 - H0_SOBRE_HN * Hn) / base)
    Epc = K_pc * base * (1.0 - q) ** 2
    H = Hpa - Ep - Epc

    dh = (-(Hpa0 - Hpa_n) - 2.0 * (Hpa_n - Hn)) / Hn
    dp = 1.0 + dh
    c = dp - (1.0 - P0_SOBRE_PN)
    b = dp - 2.0 * c
    p = P0_SOBRE_PN + b * q + c * q * q
    valido = 0.0 <= q <= FAIXA_Q and H > 0.1 and p > 0.05

    r = dict(nom)
    H_ok = max(H, 0.1)
    P_eixo = nom["P_eixo_kW"] * max(p, 0.05)
    eta_t = (RHO * G * Q * H_ok / 1000.0) / P_eixo
    cm = (Q / nom["eta_v"]) / nom["A_an"]
    cu2 = max(0.01, Hpa * G / u)

    Y_ok = G * H_ok
    nqA_op = 1000.0 * nom["n_rps"] * math.sqrt(max(Q, 0.01)) / (Y_ok**0.75)
    sigma_op = 2.9e-4 * (nqA_op ** (4.0 / 3.0))
    NPSHr_op = sigma_op * H_ok
    NPSHd = calcular_npshd(hs, hps)
    margem_npsh = NPSHd - NPSHr_op
    cavitando = NPSHr_op >= NPSHd
    F_axial_kN = (RHO * G * H_ok * nom["A_an"]) / 1000.0

    w1_op = math.hypot(cm, u)
    w2_op = math.hypot(cm, u - cu2)
    dh_op = w2_op / w1_op
    d_lieblein_op = (1.0 - dh_op) + (cu2 / max(0.1, 2.0 * nom["lt_m"] * w1_op))

    r.update({
        "valido": valido, "cm": cm, "H_real": H_ok, "H_euler": max(Hpa, 0.1),
        "H_perdas": max(Hpa, 0.1) - H_ok, "cu2_m": cu2,
        "w1_m": w1_op, "w2_m": w2_op, "de_haller": dh_op,
        "d_lieblein_m": d_lieblein_op,
        "alpha2_m": math.degrees(math.atan2(cm, cu2)),
        "eta_t": eta_t, "eta_h": min(1.0, eta_t / (nom["eta_v"] * nom["eta_m"])),
        "P_hid_kW": RHO * G * Q * H_ok / 1000.0, "P_eixo_kW": P_eixo,
        "torque_kNm": P_eixo / nom["omega"], "Y_real": Y_ok,
        "nqA": nqA_op, "sigma_thoma": sigma_op,
        "NPSHr": NPSHr_op, "NPSHd": NPSHd, "margem_npsh": margem_npsh,
        "cavitando": cavitando, "hs": hs, "hps": hps, "F_axial_kN": F_axial_kN,
    })
    return r


def encontrar_melhor_QH_para_geometria(
    n: int, De: float, nu: float, N: int, b1: float, b2: float
) -> dict:
    nom = ponto_nominal(n, De, nu, N, b1, b2)
    return {
        "Q_ot": round(nom["Qn"], 2),
        "H_ot": round(nom["H_real"], 2),
        "eta_ot": nom["eta_t"],
        "nqA_ot": nom["nqA"],
    }


def sintetizar_projeto_henn(Q: float, H: float, hs: float = 1.50, hps: float = 0.25):
    if H > H_MAX_AXIAL:
        return None
    npshd = calcular_npshd(hs, hps)
    Y = G * H
    polos = [6, 8, 10, 12, 14, 16, 18, 20, 24, 30, 36]
    melhor = None
    melhor_score = -1e9

    for p in polos:
        n = int(7200 // p)
        n_rps = n / 60.0
        nqA = 1000.0 * n_rps * math.sqrt(Q) / (Y**0.75)

        if not (450.0 <= nqA <= 1000.0):
            continue

        nu = round(min(0.62, max(0.32, 7e-7 * nqA**2 - 0.0012 * nqA + 0.8686)), 2)
        Kcm = 7.1328e-3 * ((nqA / math.sqrt(1.0 - nu**2)) ** (2.0 / 3.0))
        cm_est = Kcm * math.sqrt(2.0 * Y)
        De_henn = math.sqrt(4.0 * Q / (0.98 * math.pi * (1.0 - nu**2) * cm_est))
        N_henn = numero_pas_henn(nqA)

        for f_de in (0.95, 0.98, 1.00, 1.03, 1.06):
            De = round(min(1.400, max(0.350, De_henn * f_de)), 3)
            Di = nu * De
            Dm = math.sqrt((De**2 + Di**2) / 2.0)
            A_an = (math.pi / 4.0) * (De**2 - Di**2)
            cm = (Q / 0.982) / A_an
            u_m = math.pi * Dm * n_rps
            b1_nom = round(min(60.0, max(5.0, math.degrees(math.atan2(cm, u_m)))), 1)

            for b2_test in [x * 0.5 for x in range(16, 130)]:
                res = calcular_rotor(Q, H, n, De, nu, N_henn, b1_nom, b2_test, hs, hps)
                erro_h = abs(res["H_real"] - H) / H
                if res["valido"] and res["H_real"] <= H_MAX_AXIAL and erro_h <= 0.03 and res["de_haller"] >= 0.72 and res["NPSHr"] < npshd:
                    score = res["eta_t"] - 0.5 * erro_h - abs(nqA - 650.0) * 1e-5
                    if melhor is None or (int(n), score) > (melhor["n"], melhor_score):
                        melhor_score = score
                        melhor = {
                            "Q": round(Q, 2),
                            "H": round(H, 1),
                            "n": int(n),
                            "De": De,
                            "nu": nu,
                            "N": int(N_henn),
                            "b1": b1_nom,
                            "b2": round(b2_test, 1),
                            "hs": hs,
                            "hps": hps,
                        }
    return melhor


# =========================================================================
#  1B. EXPORTADOR DE CASO OPENFOAM (simpleFoam + MRF + kOmegaSST)
# =========================================================================
def gerar_caso_openfoam(pasta_destino: str, op: dict, De: float, nu: float, N: int, n_rpm: int) -> str:
    caso_dir = os.path.join(pasta_destino, f"hydroaxial_OF_N{N}_n{n_rpm}")
    for sub in ("0", "constant", "system"):
        os.makedirs(os.path.join(caso_dir, sub), exist_ok=True)

    cm = op["cm"]
    omega = op["omega"]
    Di = nu * De
    dh = De - Di
    re_dh = max(1e4, cm * dh / NU_VISC)
    turb_i = min(0.10, max(0.02, 0.16 * (re_dh ** -0.125)))
    k_val = 1.5 * ((cm * turb_i) ** 2)
    l_mix = 0.07 * dh
    omega_turb = max(1.0, (k_val ** 0.5) / (0.09 ** 0.25 * max(l_mix, 1e-4)))
    q_m3s = cm * op["A_an"]

    u_txt = f"""/*--------------------------------*- C++ -*----------------------------------*\\
| =========                 |                                                 |
| \\\\      /  F ield         | OpenFOAM: The Open Source CFD Toolbox           |
|  \\\\    /   O peration     | HydroAxial {APP_VERSAO} - MRF Axial Pump Case        |
\\*---------------------------------------------------------------------------*/
FoamFile
{{
    version     2.0;
    format      ascii;
    class       volVectorField;
    object      U;
}}
dimensions      [0 1 -1 0 0 0 0];
internalField   uniform (0 0 {cm:.4f});

boundaryField
{{
    inlet
    {{
        type            flowRateInletVelocity;
        volumetricFlowRate constant {q_m3s:.5f};
        value           uniform (0 0 {cm:.4f});
    }}
    outlet
    {{
        type            inletOutlet;
        inletValue      uniform (0 0 {cm:.4f});
        value           uniform (0 0 {cm:.4f});
    }}
    shroud
    {{
        type            noSlip;
    }}
    hub
    {{
        type            rotatingWallVelocity;
        origin          (0 0 0);
        axis            (0 0 1);
        omega           {omega:.4f};
    }}
    blades
    {{
        type            rotatingWallVelocity;
        origin          (0 0 0);
        axis            (0 0 1);
        omega           {omega:.4f};
    }}
}}
"""
    p_txt = """FoamFile
{
    version     2.0;
    format      ascii;
    class       volScalarField;
    object      p;
}
dimensions      [0 2 -2 0 0 0 0];
internalField   uniform 0;

boundaryField
{
    inlet   { type zeroGradient; }
    outlet  { type fixedValue; value uniform 0; }
    shroud  { type zeroGradient; }
    hub     { type zeroGradient; }
    blades  { type zeroGradient; }
}
"""
    k_txt = f"""FoamFile
{{
    version     2.0;
    format      ascii;
    class       volScalarField;
    object      k;
}}
dimensions      [0 2 -2 0 0 0 0];
internalField   uniform {k_val:.6f};
boundaryField
{{
    inlet   {{ type fixedValue; value uniform {k_val:.6f}; }}
    outlet  {{ type inletOutlet; inletValue uniform {k_val:.6f}; value uniform {k_val:.6f}; }}
    shroud  {{ type kqRWallFunction; value uniform {k_val:.6f}; }}
    hub     {{ type kqRWallFunction; value uniform {k_val:.6f}; }}
    blades  {{ type kqRWallFunction; value uniform {k_val:.6f}; }}
}}
"""
    omega_txt = f"""FoamFile
{{
    version     2.0;
    format      ascii;
    class       volScalarField;
    object      omega;
}}
dimensions      [0 0 -1 0 0 0 0];
internalField   uniform {omega_turb:.4f};
boundaryField
{{
    inlet   {{ type fixedValue; value uniform {omega_turb:.4f}; }}
    outlet  {{ type inletOutlet; inletValue uniform {omega_turb:.4f}; value uniform {omega_turb:.4f}; }}
    shroud  {{ type omegaWallFunction; value uniform {omega_turb:.4f}; }}
    hub     {{ type omegaWallFunction; value uniform {omega_turb:.4f}; }}
    blades  {{ type omegaWallFunction; value uniform {omega_turb:.4f}; }}
}}
"""
    mrf_txt = f"""FoamFile
{{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      MRFProperties;
}}
MRF1
{{
    cellZone    rotorZone;
    active      yes;

    nonRotatingPatches (shroud inlet outlet);

    origin      (0 0 0);
    axis        (0 0 1);
    omega       {omega:.4f};
}}
"""
    trans_txt = f"""FoamFile
{{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      transportProperties;
}}
transportModel  Newtonian;
nu              [0 2 -1 0 0 0 0] {NU_VISC:.4e};
rho             [1 -3 0 0 0 0 0] {RHO:.1f};
"""
    turb_txt = """FoamFile
{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      turbulenceProperties;
}
simulationType  RAS;
RAS
{
    RASModel        kOmegaSST;
    turbulence      on;
    printCoeffs     on;
}
"""
    control_txt = f"""FoamFile
{{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      controlDict;
}}
application     simpleFoam;
startFrom       startTime;
startTime       0;
stopAt          endTime;
endTime         1200;
deltaT          1;
writeControl    timeStep;
writeInterval   100;
purgeWrite      2;
writeFormat     ascii;
writePrecision  6;
timeFormat      general;
timePrecision   6;
runTimeModifiable true;

functions
{{
    rotorForces
    {{
        type            forces;
        libs            ("libforces.so");
        writeControl    timeStep;
        writeInterval   10;
        patches         (blades hub);
        rho             rhoInf;
        rhoInf          {RHO:.1f};
        CofR            (0 0 0);
    }}
}}
"""
    schemes_txt = """FoamFile
{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      fvSchemes;
}
ddtSchemes      { default steadyState; }
gradSchemes     { default Gauss linear; }
divSchemes
{
    default                         none;
    div(phi,U)                      bounded Gauss linearUpwind grad(U);
    div(phi,k)                      bounded Gauss upwind;
    div(phi,omega)                  bounded Gauss upwind;
    div((nuEff*dev2(T(grad(U)))))   Gauss linear;
}
laplacianSchemes { default Gauss linear corrected; }
interpolationSchemes { default linear; }
snGradSchemes   { default corrected; }
"""
    sol_txt = """FoamFile
{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      fvSolution;
}
solvers
{
    p
    {
        solver          GAMG;
        tolerance       1e-06;
        relTol          0.05;
        smoother        GaussSeidel;
    }
    "(U|k|omega)"
    {
        solver          smoothSolver;
        smoother        symGaussSeidel;
        tolerance       1e-06;
        relTol          0.05;
    }
}
SIMPLE
{
    nNonOrthogonalCorrectors 2;
    consistent      yes;
    residualControl
    {
        p       1e-4;
        U       1e-5;
        "(k|omega)" 1e-4;
    }
}
relaxationFactors
{
    fields { p 0.3; }
    equations { U 0.7; k 0.7; omega 0.7; }
}
"""
    arquivos = {
        os.path.join("0", "U"): u_txt,
        os.path.join("0", "p"): p_txt,
        os.path.join("0", "k"): k_txt,
        os.path.join("0", "omega"): omega_txt,
        os.path.join("constant", "MRFProperties"): mrf_txt,
        os.path.join("constant", "transportProperties"): trans_txt,
        os.path.join("constant", "turbulenceProperties"): turb_txt,
        os.path.join("system", "controlDict"): control_txt,
        os.path.join("system", "fvSchemes"): schemes_txt,
        os.path.join("system", "fvSolution"): sol_txt,
    }
    for rel, content in arquivos.items():
        with open(os.path.join(caso_dir, rel), "w", encoding="utf-8") as f:
            f.write(content)
    return caso_dir


# =========================================================================
#  2. MOTOR DE ALTA RESOLUÇÃO (HiDPI / 4K) E WIDGETS VETORIAIS ESTILO APPLE
# =========================================================================
UI_SCALE = 1.0


def S(v):
    """Converte pixels lógicos (96 dpi) em pixels físicos da tela atual."""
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


def _detectar_escala(root) -> float:
    env = os.environ.get("HYDROAXIAL_ESCALA")
    if env:
        try:
            return min(4.0, max(0.75, float(env.replace(",", "."))))
        except ValueError:
            pass
    if sys.platform == "darwin":
        return 1.0
    try:
        dpi = float(root.winfo_fpixels("1i"))
    except Exception:
        dpi = 96.0
    return min(4.0, max(1.0, dpi / 96.0))


def _iniciar_escala(root) -> float:
    global UI_SCALE
    UI_SCALE = _detectar_escala(root)
    if sys.platform != "darwin":
        try:
            root.tk.call("tk", "scaling", UI_SCALE * 96.0 / 72.0)
        except Exception:
            pass
    return UI_SCALE


_LANCZOS = None
if AA_OK:
    _LANCZOS = getattr(getattr(Image, "Resampling", Image), "LANCZOS")


def _rgb(widget, cor):
    if cor is None or cor == "":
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


def _caminho(w, h, r, n, passos=18):
    r = max(0.0, min(r, w / 2.0, h / 2.0))
    e = 2.0 / n
    pts = []
    for cx, cy, a0 in ((w - r, r, -90.0), (w - r, h - r, 0.0), (r, h - r, 90.0), (r, r, 180.0)):
        for i in range(passos + 1):
            t = math.radians(a0 + 90.0 * i / passos)
            c, s = math.cos(t), math.sin(t)
            pts.append((cx + r * math.copysign(abs(c) ** e, c), cy + r * math.copysign(abs(s) ** e, s)))
    return pts


def _ss_para(area):
    if area <= 60000:
        return 4
    if area <= 250000:
        return 3
    return 2


def renderizar_caixa(w, h, raio, fill, outline, bw, n=4.0, sombra=None):
    w = max(2, int(round(w)))
    h = max(2, int(round(h)))
    tem_borda = outline is not None and bw > 0
    if fill is None and not tem_borda:
        return None
    ss = _ss_para(w * h)
    pad = 0
    if sombra:
        pad = int(math.ceil(sombra[1] * 3.0 + abs(sombra[0])))
    W, H = (w + 2 * pad) * ss, (h + 2 * pad) * ss

    def mascara(inset, raio_i):
        m = Image.new("L", (W, H), 0)
        iw, ih = w * ss - 2 * inset, h * ss - 2 * inset
        if iw < 1 or ih < 1:
            return m
        ox = pad * ss + inset
        pts = _caminho(iw, ih, raio_i, n)
        ImageDraw.Draw(m).polygon([(x + ox, y + ox) for x, y in pts], fill=255)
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

    if sombra:
        dy, blur, op = sombra
        sm = ImageChops.offset(externa, 0, int(round(dy * ss)))
        sm = sm.filter(ImageFilter.GaussianBlur(max(0.1, blur * ss)))
        sm = sm.point(lambda v: int(v * op))
        base = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        base.putalpha(sm)
        forma = Image.alpha_composite(base, forma)

    return forma.resize((w + 2 * pad, h + 2 * pad), _LANCZOS), pad


_ICONES_CACHE = {}


def renderizar_icone(nome, tam, cor, esp=1.7):
    chave = (nome, tam, cor, round(esp, 2))
    if chave in _ICONES_CACHE:
        return _ICONES_CACHE[chave]
    ss = 8
    N = tam * ss
    u = N / 24.0
    m = Image.new("L", (N, N), 0)
    d = ImageDraw.Draw(m)
    lw = max(1, int(esp * u))

    def P(pts):
        return [(x * u, y * u) for x, y in pts]

    def linha(pts, fechar=False):
        q = P(pts) + ([P(pts)[0]] if fechar else [])
        d.line(q, fill=255, width=lw, joint="curve")
        rr = lw / 2.0
        for x, y in q:
            d.ellipse((x - rr, y - rr, x + rr, y + rr), fill=255)

    def circulo(cx, cy, r):
        d.ellipse(((cx - r) * u, (cy - r) * u, (cx + r) * u, (cy + r) * u), outline=255, width=lw)

    def onda(y0, amp, x0=3.0, x1=21.0):
        pts = []
        for i in range(0, 61):
            t = i / 60.0
            pts.append((x0 + (x1 - x0) * t, y0 + amp * math.sin(t * 2.0 * math.pi * 1.25)))
        linha(pts)

    if nome == "grafico":
        linha([(4, 3.5), (4, 20), (20.5, 20)])
        linha([(7.5, 15.5), (11, 11), (14, 13.5), (19, 6.5)])
    elif nome == "bussola":
        circulo(12, 12, 9)
        linha([(15.8, 8.2), (13.3, 13.3), (8.2, 15.8), (10.7, 10.7)], fechar=True)
    elif nome == "regua":
        linha([(4, 4), (4, 20), (20, 20)], fechar=True)
        linha([(4, 9), (7, 9)])
        linha([(4, 14), (8, 14)])
        linha([(9, 20), (9, 17.5)])
        linha([(14, 20), (14, 17)])
    elif nome == "livro":
        linha([(5, 4), (19, 4), (19, 20), (5, 20)], fechar=True)
        linha([(8.5, 4), (8.5, 20)])
        linha([(11.5, 9), (16, 9)])
        linha([(11.5, 13), (16, 13)])
    elif nome == "cubo":
        linha([(12, 3), (20, 7.5), (20, 16.5), (12, 21), (4, 16.5), (4, 7.5)], fechar=True)
        linha([(4, 7.5), (12, 12), (20, 7.5)])
        linha([(12, 12), (12, 21)])
    elif nome == "ondas":
        onda(7.0, 2.0)
        onda(12.0, 2.0)
        onda(17.0, 2.0)
    elif nome == "turbina":
        circulo(12, 12, 9.5)
        circulo(12, 12, 2.2)
        for ang in (0, 120, 240):
            a = math.radians(ang - 90)
            b = a + math.radians(38)
            linha([
                (12 + 2.6 * math.cos(a), 12 + 2.6 * math.sin(a)),
                (12 + 8.0 * math.cos(b), 12 + 8.0 * math.sin(b)),
            ])
    alpha = m.resize((tam, tam), _LANCZOS)
    img = Image.new("RGBA", (tam, tam), tuple(int(c) for c in cor) + (0,))
    img.putalpha(alpha)
    if len(_ICONES_CACHE) > 200:
        _ICONES_CACHE.clear()
    _ICONES_CACHE[chave] = img
    return img


def renderizar_slider(w, h, ratio, accent, trilho, fundo, destaque, k):
    ss = 4 if w * h < 160000 else 3
    W, H = int(w * ss), int(h * ss)
    img = Image.new("RGB", (W, H), fundo)

    def pintar(mask, cor, op=1.0):
        if op < 1.0:
            mask = mask.point(lambda v: int(v * op))
        img.paste(Image.new("RGB", (W, H), cor), (0, 0), mask)

    pad = 12.0 * k * ss
    cy = H / 2.0
    esp = 4.5 * k * ss
    x_pos = pad + ratio * max(1.0, (W - 2 * pad))

    m = Image.new("L", (W, H), 0)
    ImageDraw.Draw(m).rounded_rectangle((pad, cy - esp / 2, W - pad, cy + esp / 2), radius=esp / 2, fill=255)
    pintar(m, trilho)
    if x_pos > pad + 1:
        m = Image.new("L", (W, H), 0)
        ImageDraw.Draw(m).rounded_rectangle((pad, cy - esp / 2, x_pos, cy + esp / 2), radius=esp / 2, fill=255)
        pintar(m, accent)

    r = (9.5 if destaque else 8.5) * k * ss
    m = Image.new("L", (W, H), 0)
    ImageDraw.Draw(m).ellipse((x_pos - r, cy - r + 1.6 * k * ss, x_pos + r, cy + r + 1.6 * k * ss), fill=255)
    m = m.filter(ImageFilter.GaussianBlur(2.2 * k * ss))
    pintar(m, (0, 0, 0), 0.38)
    m = Image.new("L", (W, H), 0)
    ImageDraw.Draw(m).ellipse((x_pos - r - 0.7 * k * ss, cy - r - 0.7 * k * ss, x_pos + r + 0.7 * k * ss, cy + r + 0.7 * k * ss), fill=255)
    pintar(m, (0, 0, 0), 0.16)
    m = Image.new("L", (W, H), 0)
    ImageDraw.Draw(m).ellipse((x_pos - r, cy - r, x_pos + r, cy + r), fill=255)
    pintar(m, (255, 255, 255))
    return img.resize((int(w), int(h)), _LANCZOS)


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
            d = kw.get("dash")
            if isinstance(d, (tuple, list)):
                kw["dash"] = tuple(max(1, int(round(x * k))) for x in d)
            elif isinstance(d, (int, float)) and d:
                kw["dash"] = max(1, int(round(d * k)))
            if kw.get("arrow") and "arrowshape" not in kw:
                kw["arrowshape"] = (8.0 * k, 10.0 * k, 3.5 * k)
        return base(self, *args, **kw)

    criador.__name__ = nome
    return criador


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


for _nome in ("create_line", "create_polygon", "create_oval", "create_rectangle",
              "create_arc", "create_text", "create_image", "create_bitmap"):
    setattr(ScaledCanvas, _nome, _fabricar_criador(_nome))


_CACHE_PIL = {}
_LIMITE_AA = 420000


def _cache_pil(chave, fabricar):
    if chave in _CACHE_PIL:
        return _CACHE_PIL[chave]
    v = fabricar()
    if len(_CACHE_PIL) > 400:
        for kx in list(_CACHE_PIL.keys())[:150]:
            _CACHE_PIL.pop(kx, None)
    _CACHE_PIL[chave] = v
    return v


def _caixa_aa(canvas, x1, y1, x2, y2, radius, kwargs, curva, sombra):
    k = UI_SCALE
    if x2 < x1:
        x1, x2 = x2, x1
    if y2 < y1:
        y1, y2 = y2, y1
    X1, Y1 = int(round(x1 * k)), int(round(y1 * k))
    w, h = int(round((x2 - x1) * k)), int(round((y2 - y1) * k))
    if w < 3 or h < 3 or w * h > _LIMITE_AA:
        return None
    fill = _rgb(canvas, kwargs.get("fill"))
    outline = _rgb(canvas, kwargs.get("outline"))
    bw = float(kwargs.get("width", 1.0)) * k if outline is not None else 0.0
    if fill is None and outline is None:
        return None
    r = radius * k * (1.12 if curva > 2.5 else 1.0)
    sb = (sombra[0] * k, sombra[1] * k, sombra[2]) if sombra else None
    chave = (w, h, round(r, 2), fill, outline, round(bw, 2), curva, sb)
    res = _cache_pil(chave, lambda: renderizar_caixa(w, h, r, fill, outline, bw, curva, sb))
    if res is None:
        return None
    img, pad = res
    ph = canvas._foto(img)
    return tk.Canvas.create_image(canvas, X1 - pad, Y1 - pad, image=ph, anchor="nw", tags=kwargs.get("tags", ""))


def draw_rounded_box(canvas, x1, y1, x2, y2, radius=12, **kwargs):
    curva = kwargs.pop("curva", 4.0)
    sombra = kwargs.pop("sombra", None)
    if AA_OK and isinstance(canvas, ScaledCanvas):
        try:
            item = _caixa_aa(canvas, x1, y1, x2, y2, radius, kwargs, curva, sombra)
        except Exception:
            item = None
        if item is not None:
            return item
    r = max(2.0, min(float(radius), abs(x2 - x1) / 2.0, abs(y2 - y1) / 2.0))
    pts = [
        x1 + r, y1,
        x2 - r, y1,
        x2, y1,
        x2, y1 + r,
        x2, y2 - r,
        x2, y2,
        x2 - r, y2,
        x1 + r, y2,
        x1, y2,
        x1, y2 - r,
        x1, y1 + r,
        x1, y1,
    ]
    return canvas.create_polygon(pts, smooth=True, splinesteps=18, **kwargs)


def draw_aa_circle(canvas, cx, cy, r, **kwargs):
    return draw_rounded_box(canvas, cx - r, cy - r, cx + r, cy + r, radius=r, curva=2.0, **kwargs)


def draw_icon(canvas, nome, cx, cy, tam, cor, esp=1.7, emoji=""):
    if AA_OK and isinstance(canvas, ScaledCanvas):
        try:
            rgb = _rgb(canvas, cor)
            t = max(8, int(round(tam * UI_SCALE)))
            ph = canvas._foto(renderizar_icone(nome, t, rgb, esp))
            return tk.Canvas.create_image(canvas, int(round(cx * UI_SCALE)), int(round(cy * UI_SCALE)), image=ph, anchor="center")
        except Exception:
            pass
    return canvas.create_text(cx, cy, text=emoji, fill=cor, font=("Segoe UI Emoji", int(tam * 0.62)))


class PillActionButton(ScaledCanvas):
    def __init__(
        self, parent, text, bg_color, hover_color, fg_color="#ffffff",
        border_color=None, outer_bg="#14161f", height=34, width=10, radius=11,
        font=("Segoe UI", 9, "bold"), command=None
    ):
        super().__init__(
            parent, height=height, width=width, bg=outer_bg,
            highlightthickness=0, cursor="hand2"
        )
        self.text = text
        self.bg_color = bg_color
        self.hover_color = hover_color
        self.fg_color = fg_color
        self.border_color = border_color or bg_color
        self.radius = radius
        self.font = font
        self.command = command
        self._hover = False
        self._press = False

        self.bind("<Configure>", lambda e: self.redraw())
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<ButtonPress-1>", lambda e: self._set_press(True))
        self.bind("<ButtonRelease-1>", self._on_click)

    def _set_hover(self, state):
        self._hover = state
        if not state:
            self._press = False
        self.redraw()

    def _set_press(self, state):
        self._press = state
        self.redraw()

    def _on_click(self, event):
        estava = self._press
        self._press = False
        self.redraw()
        dentro = 0 <= event.x <= tk.Canvas.winfo_width(self) and 0 <= event.y <= tk.Canvas.winfo_height(self)
        if estava and dentro and self.command:
            self.command()

    def configure(self, cnf=None, **kw):
        if cnf:
            kw = {**cnf, **kw}
        mudou = False
        for chave, attr in (("text", "text"), ("bg", "bg_color"), ("background", "bg_color"),
                            ("fg", "fg_color"), ("foreground", "fg_color"), ("font", "font")):
            if chave in kw:
                v = kw.pop(chave)
                if attr == "bg_color":
                    try:
                        base = _rgb(self, v)
                        self.hover_color = _hex(_mistura(base, (255, 255, 255), 0.14))
                        if self.border_color == self.bg_color:
                            self.border_color = v
                    except Exception:
                        pass
                setattr(self, attr, v)
                mudou = True
        if "command" in kw:
            self.command = kw.pop("command")
        for descartar in ("selectcolor", "activebackground", "activeforeground", "relief"):
            kw.pop(descartar, None)
        if kw:
            super().configure(**kw)
        if mudou:
            self.redraw()

    config = configure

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
        w = self.winfo_width()
        h = self.winfo_height()
        if w < 12 or h < 12:
            return
        cor = self.hover_color if self._hover else self.bg_color
        if self._press:
            try:
                cor = _hex(_mistura(_rgb(self, self.bg_color), (0, 0, 0), 0.18))
            except Exception:
                pass
        draw_rounded_box(
            self, 1.0, 1.0, w - 1.0, h - 1.0,
            radius=self.radius, fill=cor, outline=self.border_color, width=1.0
        )
        self.create_text(w / 2.0, h / 2.0 + (0.5 if self._press else 0.0), text=self.text, fill=self.fg_color, font=self.font)


class AppleSlider(ScaledCanvas):
    def __init__(
        self, parent, var, vmin, vmax, step, is_int, accent_color,
        bg_color="#14161f", track_bg="#262936", thumb_fill="#ffffff", command=None
    ):
        super().__init__(parent, height=24, width=10, bg=bg_color, highlightthickness=0, cursor="hand2")
        self.var = var
        self.vmin = vmin
        self.vmax = vmax
        self.step = step
        self.is_int = is_int
        self.accent = accent_color
        self.track_bg = track_bg
        self.thumb_fill = thumb_fill
        self.bg_color = bg_color
        self.command = command
        self._hovered = False
        self._dragging = False

        self.bind("<Configure>", lambda e: self.redraw())
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<Button-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)

    def _set_hover(self, st):
        self._hovered = st
        self.redraw()

    def _on_press(self, event):
        self._dragging = True
        self._update_from_x(event.x / UI_SCALE)

    def _on_drag(self, event):
        self._update_from_x(event.x / UI_SCALE)

    def _on_release(self, _):
        self._dragging = False
        self.redraw()

    def _update_from_x(self, x):
        w = self.winfo_width()
        pad = 12
        usable = max(1, w - 2 * pad)
        ratio = min(1.0, max(0.0, (x - pad) / usable))
        raw = self.vmin + ratio * (self.vmax - self.vmin)
        snapped = round(raw / self.step) * self.step
        snapped = min(self.vmax, max(self.vmin, snapped))
        if self.is_int:
            self.var.set(int(round(snapped)))
        else:
            self.var.set(round(snapped, 3))
        self.redraw()
        if self.command:
            self.command()

    def set_theme(self, bg_color, track_bg, thumb_fill="#ffffff"):
        super().configure(bg=bg_color)
        self.bg_color = bg_color
        self.track_bg = track_bg
        self.thumb_fill = thumb_fill
        self.redraw()

    def redraw(self):
        self.delete("all")
        w = self.winfo_width()
        h = self.winfo_height()
        if w < 30:
            return
        try:
            val = float(self.var.get())
        except Exception:
            return
        ratio = min(1.0, max(0.0, (val - self.vmin) / max(1e-9, self.vmax - self.vmin)))
        destaque = self._hovered or self._dragging

        if AA_OK:
            try:
                wp, hp = tk.Canvas.winfo_width(self), tk.Canvas.winfo_height(self)
                img = renderizar_slider(
                    wp, hp, ratio, _rgb(self, self.accent), _rgb(self, self.track_bg),
                    _rgb(self, self.bg_color), destaque, UI_SCALE
                )
                tk.Canvas.create_image(self, 0, 0, image=self._foto(img), anchor="nw")
                return
            except Exception:
                self.delete("all")

        pad = 12
        cy = h / 2.0
        x_pos = pad + ratio * (w - 2 * pad)
        self.create_line(pad, cy, w - pad, cy, fill=self.track_bg, width=4.5, capstyle=tk.ROUND)
        if x_pos > pad + 1:
            self.create_line(pad, cy, x_pos, cy, fill=self.accent, width=4.5, capstyle=tk.ROUND)
        r = 9.0 if destaque else 8.0
        self.create_oval(x_pos - r, cy - r + 1.5, x_pos + r, cy + r + 1.5, fill="#000000", outline="")
        self.create_oval(x_pos - r, cy - r, x_pos + r, cy + r, fill="#ffffff", outline=self.track_bg, width=1)


class _ControleRotulado(ScaledCanvas):
    def __init__(self, parent, text, variable, command, font, fg, outer_bg, track_off, accent, largura_extra, altura):
        self.text = text
        self.variable = variable
        self.command = command
        self.font = font
        self.fg = fg
        self.outer_bg = outer_bg
        self.track_off = track_off
        self.accent = accent
        self._hover = False
        try:
            larg = tkfont.Font(font=font).measure(text) / max(UI_SCALE, 0.1)
        except Exception:
            larg = len(text) * 7.0
        super().__init__(
            parent, width=int(larg + largura_extra), height=altura,
            bg=outer_bg, highlightthickness=0, cursor="hand2"
        )
        self.bind("<Configure>", lambda e: self.redraw())
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<ButtonRelease-1>", self._on_click)
        try:
            self.variable.trace_add("write", lambda *a: self.redraw())
        except Exception:
            pass

    def _set_hover(self, st):
        self._hover = st
        self.redraw()

    def _on_click(self, event):
        if 0 <= event.x <= tk.Canvas.winfo_width(self) and 0 <= event.y <= tk.Canvas.winfo_height(self):
            self._acionar()

    def _acionar(self):
        raise NotImplementedError

    def configure(self, cnf=None, **kw):
        if cnf:
            kw = {**cnf, **kw}
        mudou = False
        novo_bg = kw.pop("bg", None) or kw.pop("background", None)
        kw.pop("background", None)
        if novo_bg:
            self.outer_bg = novo_bg
            super().configure(bg=novo_bg)
            mudou = True
        for chave in ("fg", "foreground"):
            if chave in kw:
                self.fg = kw.pop(chave)
                mudou = True
        if "selectcolor" in kw:
            self.track_off = kw.pop("selectcolor")
            mudou = True
        for descartar in ("activebackground", "activeforeground", "relief"):
            kw.pop(descartar, None)
        if "text" in kw:
            self.text = kw.pop("text")
            mudou = True
        if "command" in kw:
            self.command = kw.pop("command")
        if kw:
            super().configure(**kw)
        if mudou:
            self.redraw()

    config = configure


class AppleSwitch(_ControleRotulado):
    def __init__(self, parent, text, variable, command=None, font=("Segoe UI", 8, "bold"),
                 fg="#ffffff", outer_bg="#181c26", track_off="#39393d", accent="#30d158"):
        super().__init__(parent, text, variable, command, font, fg, outer_bg, track_off, accent, 52, 28)

    def _acionar(self):
        self.variable.set(not bool(self.variable.get()))
        if self.command:
            self.command()

    def redraw(self):
        self.delete("all")
        h = self.winfo_height()
        if h < 10:
            return
        on = bool(self.variable.get())
        sw_w, sw_h = 38.0, 22.0
        y0 = (h - sw_h) / 2.0
        draw_rounded_box(self, 1.0, y0, 1.0 + sw_w, y0 + sw_h, radius=sw_h / 2.0, curva=2.0,
                         fill=self.accent if on else self.track_off, outline="")
        kx = (1.0 + sw_w - sw_h / 2.0) if on else (1.0 + sw_h / 2.0)
        draw_aa_circle(self, kx, h / 2.0, sw_h / 2.0 - 2.0, fill="#ffffff", outline="", sombra=(1.0, 1.3, 0.35))
        self.create_text(1.0 + sw_w + 9.0, h / 2.0, anchor="w", text=self.text, fill=self.fg, font=self.font)


class ChipRadio(_ControleRotulado):
    def __init__(self, parent, text, variable, value, command=None, font=("Segoe UI", 8, "bold"),
                 fg="#ffffff", outer_bg="#181c26", track_off="#2c2c2e", accent="#0a84ff"):
        self.value = value
        super().__init__(parent, text, variable, command, font, fg, outer_bg, track_off, accent, 26, 28)

    def _acionar(self):
        self.variable.set(self.value)
        if self.command:
            self.command()

    def redraw(self):
        self.delete("all")
        w = self.winfo_width()
        h = self.winfo_height()
        if w < 20 or h < 10:
            return
        sel = (self.variable.get() == self.value)
        if sel:
            fill, txt = self.accent, "#ffffff"
        else:
            fill = self.track_off
            try:
                fill = _hex(_mistura(_rgb(self, self.track_off), (255, 255, 255), 0.07)) if self._hover else self.track_off
            except Exception:
                pass
            txt = self.fg
        draw_rounded_box(self, 1.0, 2.0, w - 1.0, h - 2.0, radius=(h - 4.0) / 2.0, curva=2.0, fill=fill, outline="")
        self.create_text(w / 2.0, h / 2.0, text=self.text, fill=txt, font=self.font)


# =========================================================================
#  3. APLICAÇÃO PRINCIPAL — HYDROAXIAL (APPLE FUTURISTIC EDITION)
# =========================================================================
class HydroAxialWorkbenchApp(tk.Tk):
    def __init__(self):
        super().__init__()
        _iniciar_escala(self)
        self.title(f"{APP_NOME} {APP_VERSAO}")
        self._definir_geometria_inicial()

        familias = set(tkfont.families())
        self.f_ui = (
            "Segoe UI Variable Text"
            if "Segoe UI Variable Text" in familias
            else ("SF Pro Text" if "SF Pro Text" in familias else ("Segoe UI" if "Segoe UI" in familias else "Arial"))
        )
        self.f_display = (
            "Segoe UI Variable Display"
            if "Segoe UI Variable Display" in familias
            else ("SF Pro Display" if "SF Pro Display" in familias else self.f_ui)
        )

        self.dark_mode = True
        self._aplicar_paleta_tema()
        self.configure(bg=self.c_bg)

        inicial = sintetizar_projeto_henn(PADRAO["Q"], PADRAO["H"], PADRAO["hs"], PADRAO["hps"]) or PADRAO
        self.bep_atual = {"Q_ot": inicial["Q"], "H_ot": inicial["H"], "eta_ot": 0.85, "nqA_ot": 616.5}

        self.vars = {
            "Q": tk.DoubleVar(value=inicial["Q"]),
            "H": tk.DoubleVar(value=inicial["H"]),
            "n": tk.IntVar(value=inicial["n"]),
            "De": tk.DoubleVar(value=inicial["De"]),
            "nu": tk.DoubleVar(value=inicial["nu"]),
            "N": tk.IntVar(value=inicial["N"]),
            "b1": tk.DoubleVar(value=inicial["b1"]),
            "b2": tk.DoubleVar(value=inicial["b2"]),
            "hs": tk.DoubleVar(value=inicial.get("hs", PADRAO["hs"])),
            "hps": tk.DoubleVar(value=inicial.get("hps", PADRAO["hps"])),
        }
        self.sliders = {}
        self.ctrl_widgets = []
        self.sec_headers = []
        self.mem_widgets = []

        self.cam_yaw = -0.68
        self.cam_pitch = 0.36
        self.cam_zoom = 1.08
        self.spin_angle = 0.0
        self.animando_3d = False
        self.mostrar_malha_3d = tk.BooleanVar(value=False)
        self.mostrar_carcaca_3d = tk.BooleanVar(value=True)
        self._drag_last = None
        self._fs_win = None
        self._fs_canvas = None

        self.estacao_selecionada_idx = 3

        self.cfd_visao = tk.StringVar(value="ambos")
        self.cfd_modo = tk.StringVar(value="pressao")
        self.cfd_vetores = tk.BooleanVar(value=True)
        self.cfd_animando = True

        self.cfd_particulas_bomba = [
            {"z": random.uniform(0.0, 1.0), "r": random.uniform(-0.90, 0.90), "trail": []}
            for _ in range(85)
        ]
        self.cfd_particulas_pas = [
            {"u": random.uniform(0.0, 1.0), "v": random.uniform(0.08, 0.92), "trail": []}
            for _ in range(75)
        ]

        self.aba_ativa = 0
        self.views = []
        self.nav_buttons = []

        self.style = ttk.Style(self)
        self.style.theme_use("clam")
        self._configurar_estilos_ttk()
        self._construir_arquitetura()
        self.atualizar_tudo()
        self._loop_cfd()
        self.after(120, self._aplicar_titlebar_tema)

    def _definir_geometria_inicial(self):
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w = int(min(0.94 * sw, max(S(1520), 0.72 * sw)))
        h = int(min(0.92 * sh, max(S(890), 0.72 * sh)))
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 2 - S(12))
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.minsize(min(S(1240), int(0.9 * sw)), min(S(720), int(0.88 * sh)))

    def _aplicar_titlebar_tema(self):
        if sys.platform != "win32":
            return
        try:
            self.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.winfo_id())
            dwm = ctypes.windll.dwmapi

            def attr(codigo, valor):
                v = ctypes.c_int(valor)
                return dwm.DwmSetWindowAttribute(hwnd, codigo, ctypes.byref(v), ctypes.sizeof(v))

            if attr(20, 1 if self.dark_mode else 0) != 0:
                attr(19, 1 if self.dark_mode else 0)

            def colorref(hexcor):
                r, g, b = (int(hexcor[i:i + 2], 16) for i in (1, 3, 5))
                return r | (g << 8) | (b << 16)

            attr(35, colorref(self.c_topbar))
            attr(34, colorref(self.c_border))
            attr(36, colorref(self.c_text))
        except Exception:
            pass

    def _larg_txt(self, texto, fonte):
        try:
            return tkfont.Font(font=fonte).measure(texto) / max(UI_SCALE, 0.1)
        except Exception:
            return len(texto) * 7.0

    def _hover_elev(self):
        return "#3a3a3e" if self.dark_mode else "#dcdce1"

    def _restilizar_widgets_v2(self):
        self.btn_anim_3d.set_theme(outer_bg=self.c_panel_hdr)
        self.btn_fs_3d.set_theme(
            outer_bg=self.c_panel_hdr, bg_color=self.c_elev, hover_color=self._hover_elev(),
            fg_color=self.c_text, border_color=self.c_border,
        )
        self.btn_cfd_play.set_theme(outer_bg=self.c_panel_hdr)
        self.btn_cfd_of.set_theme(
            outer_bg=self.c_panel_hdr, bg_color="#1d4ed8", hover_color="#2563eb",
            fg_color="#ffffff", border_color="#3b82f6",
        )
        self.btn_reset_3d.set_theme(
            outer_bg=self.c_panel_hdr, bg_color=self.c_elev, hover_color=self._hover_elev(),
            fg_color=self.c_text, border_color=self.c_border,
        )

    def _aplicar_paleta_tema(self):
        if self.dark_mode:
            self.c_bg = "#0c0c0e"
            self.c_topbar = "#161618"
            self.c_rail = "#111113"
            self.c_panel = "#161618"
            self.c_panel_hdr = "#1d1d20"
            self.c_card = "#1a1a1d"
            self.c_canvas_inner = "#121214"
            self.c_elev = "#2a2a2d"
            self.c_border = "#333337"
            self.c_text = "#f5f5f7"
            self.c_sub = "#a1a1a6"
            self.c_muted = "#6e6e73"
            self.c_grid = "#26262a"
            self.c_bep_bg = "#25183e"
            self.c_bep_fg = "#e9d5ff"

            self.c_cyan = "#32ade6"
            self.c_blue = "#0a84ff"
            self.c_green = "#30d158"
            self.c_amber = "#ff9f0a"
            self.c_purple = "#bf5af2"
            self.c_red = "#ff453a"
        else:
            self.c_bg = "#f5f5f7"
            self.c_topbar = "#fbfbfd"
            self.c_rail = "#f5f5f7"
            self.c_panel = "#ffffff"
            self.c_panel_hdr = "#f5f5f7"
            self.c_card = "#ffffff"
            self.c_canvas_inner = "#fafafc"
            self.c_elev = "#e8e8ed"
            self.c_border = "#d2d2d7"
            self.c_text = "#1d1d1f"
            self.c_sub = "#6e6e73"
            self.c_muted = "#86868b"
            self.c_grid = "#e8e8ed"
            self.c_bep_bg = "#f3e8ff"
            self.c_bep_fg = "#6b21a8"

            self.c_cyan = "#007aff"
            self.c_blue = "#007aff"
            self.c_green = "#28cd41"
            self.c_amber = "#ff9500"
            self.c_purple = "#af52de"
            self.c_red = "#ff3b30"

    def alternar_tema(self):
        self.dark_mode = not self.dark_mode
        self._aplicar_paleta_tema()
        self._configurar_estilos_ttk()

        self.configure(bg=self.c_bg)
        self.topbar_cv.configure(bg=self.c_topbar)
        self.sep_top.configure(bg=self.c_border)
        self.main_body.configure(bg=self.c_bg)
        self.rail.configure(bg=self.c_rail)
        self.sep_rail.configure(bg=self.c_border)
        self.inspector.configure(bg=self.c_panel)
        self.sep_insp.configure(bg=self.c_border)
        self.insp_hdr.configure(bg=self.c_panel_hdr)
        self.lbl_insp_hdr.configure(bg=self.c_panel_hdr, fg=self.c_blue)
        self.act_box.configure(bg=self.c_panel)
        self.sep_act.configure(bg=self.c_border)
        self.scroll_wrap.configure(bg=self.c_panel)
        self.ctrl_canvas.configure(bg=self.c_panel)
        self.ctrl_inner.configure(bg=self.c_panel)

        self.btn_otimizar.set_theme(
            outer_bg=self.c_panel,
            bg_color=self.c_blue,
            hover_color="#3395ff" if self.dark_mode else "#0062cc",
            fg_color="#ffffff",
            border_color=self.c_blue,
        )
        self.btn_reset.set_theme(
            outer_bg=self.c_panel,
            bg_color=self.c_elev,
            hover_color=self._hover_elev(),
            fg_color=self.c_text,
            border_color=self.c_border,
        )
        self.btn_bep.set_theme(
            outer_bg=self.c_panel,
            bg_color="#291a42" if self.dark_mode else "#f3e8ff",
            hover_color="#3b2561" if self.dark_mode else "#e9d5ff",
            fg_color="#e9d5ff" if self.dark_mode else "#6b21a8",
            border_color=self.c_purple,
        )

        for sec_bar, lbl_sec in self.sec_headers:
            sec_bar.configure(bg=self.c_panel_hdr)
            lbl_sec.configure(bg=self.c_panel_hdr, fg=self.c_sub)

        for cw in self.ctrl_widgets:
            cw["box"].configure(bg=self.c_panel)
            cw["top"].configure(bg=self.c_panel)
            cw["lbl"].configure(bg=self.c_panel, fg=self.c_text)
            cw["ctrl_r"].configure(bg=self.c_panel)
            for _b in (cw["btn_m"], cw["btn_p"]):
                _b.set_theme(
                    outer_bg=self.c_panel, bg_color=self.c_elev, hover_color=self._hover_elev(),
                    fg_color=self.c_text, border_color=self.c_border,
                )
            cw["entry"].configure(
                bg=self.c_canvas_inner,
                fg=cw["cor"],
                insertbackground=cw["cor"],
                highlightbackground=self.c_border,
            )
            cw["unid"].configure(bg=self.c_panel, fg=self.c_muted)
            cw["slider"].set_theme(
                bg_color=self.c_panel,
                track_bg=self.c_elev,
                thumb_fill="#ffffff",
            )

        self.workspace.configure(bg=self.c_bg)
        self.hud_cv.configure(bg=self.c_bg)
        self.view_host.configure(bg=self.c_bg)

        for v in self.views:
            v.configure(bg=self.c_card, highlightbackground=self.c_border)

        self.canvas_curvas.configure(bg=self.c_card)
        self.canvas_cad.configure(bg=self.c_card)

        self.rad_wrap.configure(bg=self.c_card)
        self.rad_scroll_cv.configure(bg=self.c_card)
        self.rad_inner.configure(bg=self.c_card)
        self.top_tbl.configure(bg=self.c_card)
        self.lbl_rad_tbl.configure(bg=self.c_card, fg=self.c_blue)
        self.canvas_radial_info.configure(bg=self.c_card)
        self.canvas_pa_inteira.configure(bg=self.c_card)

        self._reconstruir_conteudo_memorial()

        self.barra_3d.configure(bg=self.c_panel_hdr)
        self.lbl_3d_info.configure(bg=self.c_panel_hdr, fg=self.c_sub)
        self.chk_malha_3d.configure(
            bg=self.c_panel_hdr, fg=self.c_text, selectcolor=self.c_elev,
            activebackground=self.c_panel_hdr, activeforeground=self.c_text
        )
        self.chk_carcaca_3d.configure(
            bg=self.c_panel_hdr, fg=self.c_text, selectcolor=self.c_elev,
            activebackground=self.c_panel_hdr, activeforeground=self.c_text
        )
        self.canvas_3d.configure(bg=self.c_canvas_inner)

        self.barra_cfd.configure(bg=self.c_panel_hdr)
        self.lbl_cfd_vis.configure(bg=self.c_panel_hdr, fg=self.c_blue)
        self.lbl_cfd_cmp.configure(bg=self.c_panel_hdr, fg=self.c_sub)
        self.sep_cfd.configure(bg=self.c_border)
        for rb in self.cfd_radios:
            rb.configure(
                bg=self.c_panel_hdr, fg=self.c_text, selectcolor=self.c_elev,
                activebackground=self.c_panel_hdr, activeforeground=self.c_text
            )
        self.chk_cfd_vet.configure(
            bg=self.c_panel_hdr, fg=self.c_blue, selectcolor=self.c_elev,
            activebackground=self.c_panel_hdr, activeforeground=self.c_blue
        )
        self.cfd_wrap.configure(bg=self.c_canvas_inner)
        self.cfd_scroll_cv.configure(bg=self.c_canvas_inner)
        self.cfd_inner.configure(bg=self.c_canvas_inner)
        self.canvas_cfd_bomba.configure(bg=self.c_canvas_inner)
        self.canvas_cfd_pas.configure(bg=self.c_canvas_inner)

        for i in range(len(self.nav_buttons)):
            self._desenhar_nav_btn(i, hover=False)
        self._desenhar_topbar()
        self._restilizar_widgets_v2()
        self._aplicar_titlebar_tema()
        self.atualizar_tudo()

    def _configurar_estilos_ttk(self):
        self.style.configure(
            "Dark.Treeview",
            background=self.c_card,
            foreground=self.c_text,
            fieldbackground=self.c_card,
            bordercolor=self.c_border,
            rowheight=S(27),
            font=(self.f_ui, 9),
        )
        self.style.configure(
            "Dark.Treeview.Heading",
            background=self.c_panel_hdr,
            foreground=self.c_blue,
            bordercolor=self.c_border,
            font=(self.f_ui, 9, "bold"),
        )
        self.style.map(
            "Dark.Treeview",
            background=[("selected", self.c_blue)],
            foreground=[("selected", "#ffffff")],
        )
        self.style.layout(
            "Vertical.TScrollbar",
            [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
                ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})
            ]})],
        )
        self.style.configure(
            "Vertical.TScrollbar",
            background=self.c_muted,
            troughcolor=self.c_panel,
            bordercolor=self.c_panel,
            lightcolor=self.c_muted,
            darkcolor=self.c_muted,
            relief="flat",
            width=S(9),
        )
        self.style.map(
            "Vertical.TScrollbar",
            background=[("active", self.c_sub), ("pressed", self.c_sub)],
            lightcolor=[("active", self.c_sub), ("pressed", self.c_sub)],
            darkcolor=[("active", self.c_sub), ("pressed", self.c_sub)],
        )

    def _construir_arquitetura(self):
        self.topbar_cv = ScaledCanvas(self, height=52, bg=self.c_topbar, highlightthickness=0)
        self.topbar_cv.pack(fill="x", side="top")
        self.topbar_cv.bind("<Configure>", lambda e: self._desenhar_topbar())
        self.topbar_cv.bind("<Button-1>", self._on_topbar_click)
        self.topbar_cv.bind("<Motion>", self._on_topbar_motion)
        self._toggle_rect = (0, 0, 0, 0)

        self.sep_top = tk.Frame(self, bg=self.c_border, height=1)
        self.sep_top.pack(fill="x", side="top")

        self.main_body = tk.Frame(self, bg=self.c_bg)
        self.main_body.pack(fill="both", expand=True)

        self.rail = tk.Frame(self.main_body, bg=self.c_rail, width=S(94))
        self.rail.pack(side="left", fill="y")
        self.rail.pack_propagate(False)
        self.sep_rail = tk.Frame(self.main_body, bg=self.c_border, width=1)
        self.sep_rail.pack(side="left", fill="y")

        nav_itens = [
            ("📈", "Curvas\nηₜ & Q"),
            ("🧭", "Vetor 2D\n& Rotor"),
            ("📐", "Perfis\nRadiais"),
            ("📖", "Memorial\nCálculo"),
            ("🧊", "Modelo\n3D"),
            ("🌊", "Solver\nCFD 2D"),
        ]
        for idx, (ico, lbl) in enumerate(nav_itens):
            cv_nav = ScaledCanvas(self.rail, width=94, height=78, bg=self.c_rail, highlightthickness=0, cursor="hand2")
            cv_nav.pack(fill="x", pady=2)
            cv_nav.bind("<Button-1>", lambda e, i=idx: self._selecionar_aba(i))
            cv_nav.bind("<Enter>", lambda e, i=idx: self._desenhar_nav_btn(i, hover=True))
            cv_nav.bind("<Leave>", lambda e, i=idx: self._desenhar_nav_btn(i, hover=False))
            self.nav_buttons.append((cv_nav, ico, lbl))

        self.inspector = tk.Frame(self.main_body, bg=self.c_panel, width=S(360))
        self.inspector.pack(side="left", fill="y")
        self.inspector.pack_propagate(False)
        self.sep_insp = tk.Frame(self.main_body, bg=self.c_border, width=1)
        self.sep_insp.pack(side="left", fill="y")

        self.insp_hdr = tk.Frame(self.inspector, bg=self.c_panel_hdr, height=S(40))
        self.insp_hdr.pack(fill="x")
        self.insp_hdr.pack_propagate(False)
        self.lbl_insp_hdr = tk.Label(
            self.insp_hdr,
            text="⚙  PARÂMETROS DO PROJETO",
            bg=self.c_panel_hdr,
            fg=self.c_blue,
            font=(self.f_ui, 9, "bold"),
        )
        self.lbl_insp_hdr.pack(side="left", padx=14)

        self.act_box = tk.Frame(self.inspector, bg=self.c_panel)
        self.act_box.pack(fill="x", padx=14, pady=(10, 6))

        self.btn_otimizar = PillActionButton(
            self.act_box,
            text="⚡ OTIMIZAR",
            bg_color=self.c_blue,
            hover_color="#3395ff",
            fg_color="#ffffff",
            border_color=self.c_blue,
            outer_bg=self.c_panel,
            height=34,
            width=10,
            radius=11,
            font=(self.f_ui, 9, "bold"),
            command=self.acao_dimensionar_henn,
        )
        self.btn_otimizar.pack(side="left", fill="x", expand=True, padx=(0, 8))

        self.btn_reset = PillActionButton(
            self.act_box,
            text="↺ RESET",
            bg_color=self.c_elev,
            hover_color="#3a3a3e",
            fg_color=self.c_text,
            border_color=self.c_border,
            outer_bg=self.c_panel,
            height=34,
            width=96,
            radius=11,
            font=(self.f_ui, 9, "bold"),
            command=self.acao_restaurar,
        )
        self.btn_reset.pack(side="right")

        self.btn_bep = PillActionButton(
            self.inspector,
            text="🎯 APLICAR PONTO BEP DESTA PÁ",
            bg_color="#291a42",
            hover_color="#3b2561",
            fg_color="#e9d5ff",
            border_color=self.c_purple,
            outer_bg=self.c_panel,
            height=32,
            width=10,
            radius=11,
            font=(self.f_ui, 9, "bold"),
            command=self.acao_aplicar_bep,
        )
        self.btn_bep.pack(fill="x", padx=14, pady=(0, 8))

        self.sep_act = tk.Frame(self.inspector, bg=self.c_border, height=1)
        self.sep_act.pack(fill="x", padx=14, pady=(0, 4))

        self.scroll_wrap = tk.Frame(self.inspector, bg=self.c_panel)
        self.scroll_wrap.pack(fill="both", expand=True)

        self.ctrl_canvas = tk.Canvas(self.scroll_wrap, bg=self.c_panel, highlightthickness=0)
        ctrl_scroll = ttk.Scrollbar(self.scroll_wrap, orient="vertical", command=self.ctrl_canvas.yview, style="Vertical.TScrollbar")
        self.ctrl_inner = tk.Frame(self.ctrl_canvas, bg=self.c_panel)

        self.ctrl_inner.bind("<Configure>", lambda e: self.ctrl_canvas.configure(scrollregion=self.ctrl_canvas.bbox("all")))
        win_id = self.ctrl_canvas.create_window((0, 0), window=self.ctrl_inner, anchor="nw")
        self.ctrl_canvas.bind("<Configure>", lambda e: self.ctrl_canvas.itemconfig(win_id, width=max(100, e.width - 2)))
        self.ctrl_canvas.configure(yscrollcommand=ctrl_scroll.set)

        self.ctrl_canvas.pack(side="left", fill="both", expand=True)
        ctrl_scroll.pack(side="right", fill="y")

        def _on_mousewheel_ctrl(event):
            self.ctrl_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        self.ctrl_canvas.bind("<MouseWheel>", _on_mousewheel_ctrl)

        grupos = [
            ("01 · CONDIÇÕES DE OPERAÇÃO", [
                ("Vazão Q", "m³/s", "Q", 0.20, 6.00, 0.05, False, self.c_cyan),
                ("Altura H (Meta)", "m", "H", 1.5, H_MAX_AXIAL, 0.2, False, self.c_amber),
                ("Submergência hs", "m", "hs", -1.0, 6.0, 0.1, False, self.c_red),
                ("Perda Sucção hps", "m", "hps", 0.0, 2.0, 0.05, False, self.c_red),
            ]),
            ("02 · GEOMETRIA DO ROTOR", [
                ("Rotação n", "rpm", "n", 200, 1200, 10, True, self.c_blue),
                ("Diâm. Externo Dₑ", "m", "De", 0.35, 1.40, 0.005, False, self.c_blue),
                ("Relação Cubo ν", "Dᵢ/Dₑ", "nu", 0.30, 0.65, 0.01, False, self.c_blue),
                ("Número de Pás N", "pás", "N", 2, 8, 1, True, self.c_green),
            ]),
            ("03 · HIDRODINÂMICA DAS PÁS", [
                ("Ângulo Entrada β₁", "°", "b1", 5.0, 60.0, 0.5, False, self.c_purple),
                ("Ângulo Saída β₂", "°", "b2", 8.0, 75.0, 0.5, False, self.c_purple),
            ]),
        ]

        for titulo_grupo, itens in grupos:
            sec_bar = tk.Frame(self.ctrl_inner, bg=self.c_panel_hdr)
            sec_bar.pack(fill="x", padx=12, pady=(8, 4))
            lbl_sec = tk.Label(
                sec_bar,
                text=titulo_grupo,
                bg=self.c_panel_hdr,
                fg=self.c_sub,
                font=(self.f_ui, 8, "bold"),
                anchor="w",
                padx=S(8),
                pady=S(4),
            )
            lbl_sec.pack(fill="x")
            self.sec_headers.append((sec_bar, lbl_sec))

            for titulo, unidade, chave, vmin, vmax, passo, is_int, cor in itens:
                self._criar_controle_stepper(
                    self.ctrl_inner, titulo, unidade, chave, vmin, vmax, passo, is_int, cor, _on_mousewheel_ctrl
                )

        self.workspace = tk.Frame(self.main_body, bg=self.c_bg)
        self.workspace.pack(side="left", fill="both", expand=True, padx=14, pady=12)

        self.hud_cv = ScaledCanvas(self.workspace, height=102, bg=self.c_bg, highlightthickness=0)
        self.hud_cv.pack(fill="x", pady=(0, 12))
        self.hud_cv.bind("<Configure>", lambda e: self._desenhar_hud_telemetria())

        self.hud_state = {
            "badge": "PROJETO VÁLIDO",
            "badge_col": self.c_green,
            "diag": "--",
            "bep": "--",
            "eta_val": "--", "eta_pct": 0.0, "eta_sub": "--",
            "h_val": "--", "h_pct": 0.0, "h_sub": "--", "h_err": False,
            "pot_val": "--", "pot_pct": 0.0, "pot_sub": "--",
            "npsh_val": "--", "npsh_pct": 0.0, "npsh_sub": "--", "cav": False,
        }

        self.view_host = tk.Frame(self.workspace, bg=self.c_bg)
        self.view_host.pack(fill="both", expand=True)

        self.v_curvas = tk.Frame(self.view_host, bg=self.c_card, highlightbackground=self.c_border, highlightthickness=1)
        self.canvas_curvas = ScaledCanvas(self.v_curvas, bg=self.c_card, highlightthickness=0)
        self.canvas_curvas.pack(fill="both", expand=True, padx=8, pady=8)
        self.canvas_curvas.bind("<Configure>", lambda e: self.atualizar_tudo())

        self.v_cad = tk.Frame(self.view_host, bg=self.c_card, highlightbackground=self.c_border, highlightthickness=1)
        self.canvas_cad = ScaledCanvas(self.v_cad, bg=self.c_card, highlightthickness=0)
        self.canvas_cad.pack(fill="both", expand=True, padx=8, pady=8)
        self.canvas_cad.bind("<Configure>", lambda e: self.atualizar_tudo())

        self.v_radial = tk.Frame(self.view_host, bg=self.c_card, highlightbackground=self.c_border, highlightthickness=1)
        self._construir_aba_radial()

        self.v_memorial = tk.Frame(self.view_host, bg=self.c_card, highlightbackground=self.c_border, highlightthickness=1)
        self._construir_aba_fundamentos()

        self.v_3d = tk.Frame(self.view_host, bg=self.c_canvas_inner, highlightbackground=self.c_border, highlightthickness=1)
        self._construir_aba_3d()

        self.v_cfd = tk.Frame(self.view_host, bg=self.c_canvas_inner, highlightbackground=self.c_border, highlightthickness=1)
        self._construir_aba_cfd()

        self.views = [
            self.v_curvas,
            self.v_cad,
            self.v_radial,
            self.v_memorial,
            self.v_3d,
            self.v_cfd,
        ]
        self._selecionar_aba(0)

    def _on_topbar_click(self, event):
        x0, y0, x1, y1 = self._toggle_rect
        ex, ey = event.x / UI_SCALE, event.y / UI_SCALE
        if x0 <= ex <= x1 and y0 <= ey <= y1:
            self.alternar_tema()

    def _on_topbar_motion(self, event):
        x0, y0, x1, y1 = self._toggle_rect
        ex, ey = event.x / UI_SCALE, event.y / UI_SCALE
        if x0 <= ex <= x1 and y0 <= ey <= y1:
            self.topbar_cv.configure(cursor="hand2")
        else:
            self.topbar_cv.configure(cursor="")

    def _desenhar_topbar(self):
        cv = self.topbar_cv
        cv.delete("all")
        W = cv.winfo_width()
        H = cv.winfo_height()
        if W < 200:
            return
        cy = H / 2.0

        draw_rounded_box(cv, 16, cy - 17, 50, cy + 17, radius=10, fill=self.c_blue, outline="",
                         sombra=(1.0, 2.0, 0.28 if self.dark_mode else 0.18))
        draw_icon(cv, "turbina", 33, cy, 24, "#ffffff", esp=1.6, emoji="◎")

        f_marca = (self.f_display, 15, "bold")
        cv.create_text(62, cy, anchor="w", text=APP_NOME, fill=self.c_text, font=f_marca)

        f_ver = (self.f_ui, 8, "bold")
        txt_v = f"v{APP_VERSAO}"
        vx = 62 + self._larg_txt(APP_NOME, f_marca) + 12
        vw = self._larg_txt(txt_v, f_ver) + 18
        draw_rounded_box(cv, vx, cy - 10, vx + vw, cy + 10, radius=10, curva=2.0,
                         fill=self.c_elev, outline="")
        cv.create_text(vx + vw / 2.0, cy, text=txt_v, fill=self.c_blue, font=f_ver)

        chips = [
            ("FLUIDO: H₂O 25°C", self.c_sub),
            ("REDE: 60 Hz", self.c_amber),
            ("MODELO: HENN · PFLEIDERER", self.c_green),
        ]
        f_chip = (self.f_ui, 8, "bold")
        rx = W - 16
        for txt_c, cor_c in reversed(chips):
            cw = self._larg_txt(txt_c, f_chip) + 28
            draw_rounded_box(
                cv, rx - cw, cy - 13, rx, cy + 13,
                radius=13, curva=2.0, fill=self.c_panel_hdr, outline=self.c_border, width=1
            )
            cv.create_text(rx - cw / 2.0, cy, text=txt_c, fill=cor_c, font=f_chip)
            rx -= (cw + 8)

        sw_w, sw_h = 54, 30
        sx1 = rx - 4
        sx0 = sx1 - sw_w
        sy0 = cy - sw_h / 2.0
        sy1 = cy + sw_h / 2.0
        self._toggle_rect = (sx0, sy0, sx1, sy1)

        draw_rounded_box(cv, sx0, sy0, sx1, sy1, radius=sw_h / 2.0, curva=2.0,
                         fill=self.c_blue if self.dark_mode else "#d1d1d6", outline="")
        cv.create_text(sx0 + 15, cy, text="☾", fill="#ffffff" if self.dark_mode else "#8e8e93", font=(self.f_ui, 9, "bold"))
        cv.create_text(sx1 - 15, cy, text="☀", fill="#a8cfff" if self.dark_mode else "#ff9500", font=(self.f_ui, 9, "bold"))

        kr = sw_h / 2.0 - 2.5
        kx = (sx0 + 2.5 + kr) if self.dark_mode else (sx1 - 2.5 - kr)
        draw_aa_circle(cv, kx, cy, kr, fill="#ffffff", outline="", sombra=(1.2, 1.5, 0.38))
        cv.create_text(
            kx, cy,
            text="☾" if self.dark_mode else "☀",
            fill="#0a84ff" if self.dark_mode else "#ff9500",
            font=(self.f_ui, 8, "bold")
        )

    def _selecionar_aba(self, idx: int):
        self.aba_ativa = idx
        for i, v in enumerate(self.views):
            if i == idx:
                v.pack(fill="both", expand=True)
            else:
                v.pack_forget()
        for i in range(len(self.nav_buttons)):
            self._desenhar_nav_btn(i, hover=False)
        self.after(20, self.atualizar_tudo)

    def _desenhar_nav_btn(self, idx: int, hover: bool = False):
        cv, ico, lbl = self.nav_buttons[idx]
        cv.configure(bg=self.c_rail)
        cv.delete("all")
        W, H = 94, 78
        ativo = (idx == self.aba_ativa)

        if ativo:
            draw_rounded_box(
                cv, 10, 6, W - 10, H - 6, radius=14,
                fill=self.c_elev if self.dark_mode else "#e8f2ff",
                outline=self.c_blue, width=1.4
            )
        elif hover:
            draw_rounded_box(
                cv, 10, 6, W - 10, H - 6, radius=14,
                fill=self.c_panel_hdr, outline=self.c_border, width=1
            )

        cor_txt = self.c_blue if ativo else (self.c_text if hover else self.c_sub)
        nome_ico = ("grafico", "bussola", "regua", "livro", "cubo", "ondas")[idx % 6]
        draw_icon(cv, nome_ico, W / 2.0, 26, 25, cor_txt, esp=1.7, emoji=ico)
        cv.create_text(W / 2.0, 54, text=lbl, fill=cor_txt, font=(self.f_ui, 8, "bold"), justify="center")

    def _desenhar_hud_telemetria(self):
        cv = self.hud_cv
        cv.delete("all")
        W = cv.winfo_width()
        H = cv.winfo_height()
        if W < 300:
            return

        st = self.hud_state

        draw_rounded_box(cv, 0, 0, W - 1, 30, radius=12, fill=self.c_panel, outline=self.c_border, width=1)
        bw = max(165, len(st["badge"]) * 7.2 + 26)
        draw_rounded_box(
            cv, 4, 3, 4 + bw, 27, radius=10,
            fill=self.c_canvas_inner, outline=st["badge_col"], width=1.2
        )
        cv.create_text(4 + bw / 2.0, 15, text=st["badge"], fill=st["badge_col"], font=(self.f_ui, 8, "bold"))

        cv.create_text(
            4 + bw + 14, 15, anchor="w",
            text=st["diag"], fill=self.c_text, font=(self.f_ui, 9, "bold")
        )

        bep_txt = st["bep"]
        bep_w = max(265, len(bep_txt) * 6.5 + 26)
        if W - bep_w - 6 > 4 + bw + 200:
            draw_rounded_box(
                cv, W - bep_w - 4, 3, W - 4, 27, radius=10,
                fill=self.c_bep_bg, outline=self.c_purple, width=1
            )
            cv.create_text(W - 4 - bep_w / 2.0, 15, text=bep_txt, fill=self.c_bep_fg, font=(self.f_ui, 8, "bold"))

        cards_def = [
            ("RENDIMENTO GLOBAL ηₜ", st["eta_val"], st["eta_sub"], st["eta_pct"], self.c_green, self.c_text),
            ("ALTURA MANOMÉTRICA H", st["h_val"], st["h_sub"], st["h_pct"], self.c_cyan, self.c_red if st["h_err"] else self.c_text),
            ("POTÊNCIA & TORQUE EIXO", st["pot_val"], st["pot_sub"], st["pot_pct"], self.c_amber, self.c_text),
            ("MARGEM CAVITAÇÃO NPSH", st["npsh_val"], st["npsh_sub"], st["npsh_pct"], self.c_red if st["cav"] else self.c_purple, self.c_red if st["cav"] else self.c_green),
        ]
        gap = 10
        cw = (W - 3 * gap) / 4.0
        y0, y1 = 36, H - 1

        for idx, (tit, val, sub, pct, col_bar, col_val) in enumerate(cards_def):
            x0 = idx * (cw + gap)
            x1 = x0 + cw
            draw_rounded_box(cv, x0, y0, x1, y1, radius=14, fill=self.c_card, outline=self.c_border, width=1.1)

            cv.create_text(x0 + 13, y0 + 12, anchor="w", text=tit, fill=self.c_sub, font=(self.f_ui, 8, "bold"))
            cv.create_text(x0 + 13, y0 + 34, anchor="w", text=val, fill=col_val, font=(self.f_display, 15, "bold"))

            bx0, bx1 = x1 - 76, x1 - 13
            by0, by1 = y0 + 30, y0 + 37
            if bx0 > x0 + 125:
                draw_rounded_box(cv, bx0, by0, bx1, by1, radius=3.5, fill=self.c_elev, outline="")
                fill_w = max(6.0, (bx1 - bx0) * min(1.0, max(0.0, pct)))
                draw_rounded_box(cv, bx0, by0, bx0 + fill_w, by1, radius=3.5, fill=col_bar, outline="")

            cv.create_text(x0 + 13, y1 - 12, anchor="w", text=sub, fill=self.c_muted, font=(self.f_ui, 8))

    def _criar_controle_stepper(self, parent, titulo, unidade, chave, vmin, vmax, passo, is_int, cor, wheel_cb=None):
        box = tk.Frame(parent, bg=self.c_panel)
        box.pack(fill="x", padx=14, pady=3)
        if wheel_cb:
            box.bind("<MouseWheel>", wheel_cb)

        top = tk.Frame(box, bg=self.c_panel)
        top.pack(fill="x")
        if wheel_cb:
            top.bind("<MouseWheel>", wheel_cb)

        lbl_t = tk.Label(
            top, text=titulo, bg=self.c_panel, fg=self.c_text, font=(self.f_ui, 9, "bold")
        )
        lbl_t.pack(side="left")
        if wheel_cb:
            lbl_t.bind("<MouseWheel>", wheel_cb)

        ctrl_r = tk.Frame(top, bg=self.c_panel)
        ctrl_r.pack(side="right")

        var = self.vars[chave]

        def ajustar(delta):
            novo = float(var.get()) + delta
            novo = min(vmax, max(vmin, round(novo / passo) * passo))
            if is_int:
                var.set(int(round(novo)))
            else:
                var.set(round(novo, 3))
            self.atualizar_tudo()

        btn_m = PillActionButton(
            ctrl_r, text="−", bg_color=self.c_elev, hover_color=self._hover_elev(), fg_color=self.c_text,
            border_color=self.c_border, outer_bg=self.c_panel, height=26, width=28, radius=9,
            font=(self.f_ui, 10, "bold"), command=lambda: ajustar(-passo),
        )
        btn_m.pack(side="left", padx=(0, 4))

        entry = tk.Entry(
            ctrl_r,
            textvariable=var,
            width=6,
            font=(self.f_ui, 9, "bold"),
            justify="center",
            bg=self.c_canvas_inner,
            fg=cor,
            insertbackground=cor,
            highlightbackground=self.c_border,
            highlightcolor=cor,
            highlightthickness=1,
            relief="flat",
        )
        entry.pack(side="left", ipady=3)
        entry.bind("<Return>", lambda e: self.atualizar_tudo())
        entry.bind("<FocusOut>", lambda e: self.atualizar_tudo())

        btn_p = PillActionButton(
            ctrl_r, text="+", bg_color=self.c_elev, hover_color=self._hover_elev(), fg_color=self.c_text,
            border_color=self.c_border, outer_bg=self.c_panel, height=26, width=28, radius=9,
            font=(self.f_ui, 10, "bold"), command=lambda: ajustar(+passo),
        )
        btn_p.pack(side="left", padx=(4, 6))

        lbl_u = tk.Label(
            ctrl_r,
            text=unidade,
            bg=self.c_panel,
            fg=self.c_muted,
            width=5,
            anchor="w",
            font=(self.f_ui, 8, "bold"),
        )
        lbl_u.pack(side="left")

        sl = AppleSlider(
            box, var, vmin, vmax, passo, is_int, cor,
            bg_color=self.c_panel, track_bg=self.c_elev, command=self.atualizar_tudo
        )
        sl.pack(fill="x", pady=(2, 0))
        if wheel_cb:
            sl.bind("<MouseWheel>", wheel_cb)
        self.sliders[chave] = sl

        self.ctrl_widgets.append({
            "box": box, "top": top, "lbl": lbl_t, "ctrl_r": ctrl_r,
            "btn_m": btn_m, "btn_p": btn_p, "entry": entry,
            "unid": lbl_u, "slider": sl, "cor": cor,
        })

    def _construir_aba_radial(self):
        self.rad_wrap = tk.Frame(self.v_radial, bg=self.c_card)
        self.rad_wrap.pack(fill="both", expand=True)

        self.rad_scroll_cv = tk.Canvas(self.rad_wrap, bg=self.c_card, highlightthickness=0)
        rad_sb = ttk.Scrollbar(self.rad_wrap, orient="vertical", command=self.rad_scroll_cv.yview, style="Vertical.TScrollbar")
        self.rad_inner = tk.Frame(self.rad_scroll_cv, bg=self.c_card)

        self.rad_inner.bind(
            "<Configure>", lambda e: self.rad_scroll_cv.configure(scrollregion=self.rad_scroll_cv.bbox("all"))
        )
        win_id = self.rad_scroll_cv.create_window((0, 0), window=self.rad_inner, anchor="nw")
        self.rad_scroll_cv.bind("<Configure>", lambda e: self.rad_scroll_cv.itemconfig(win_id, width=e.width))
        self.rad_scroll_cv.configure(yscrollcommand=rad_sb.set)

        self.rad_scroll_cv.pack(side="left", fill="both", expand=True)
        rad_sb.pack(side="right", fill="y")

        def _on_mousewheel_rad(event):
            self.rad_scroll_cv.yview_scroll(int(-1 * (event.delta / 120)), "units")

        self.rad_scroll_cv.bind("<MouseWheel>", _on_mousewheel_rad)

        self.top_tbl = tk.Frame(self.rad_inner, bg=self.c_card)
        self.top_tbl.pack(fill="x", padx=12, pady=(8, 8))

        self.lbl_rad_tbl = tk.Label(
            self.top_tbl,
            text="ESTAÇÃO RADIAL SELECIONADA (CLIQUE NA LINHA PARA INSPECIONAR O AEROFÓLIO GÖTTINGEN 428):",
            bg=self.c_card,
            fg=self.c_blue,
            font=(self.f_ui, 9, "bold"),
        )
        self.lbl_rad_tbl.pack(anchor="w", pady=(0, 6))

        cols = (
            "estacao", "D", "u", "dcu", "b1", "b2", "a2",
            "corda", "espessura", "solidez", "cs", "binf", "ataque", "bpa"
        )
        self.tree = ttk.Treeview(self.top_tbl, columns=cols, show="headings", height=7, style="Dark.Treeview")
        cabecalhos = [
            ("estacao", "Estação Radial", 145),
            ("D", "Diâm. [mm]", 82),
            ("u", "u [m/s]", 74),
            ("dcu", "ΔCu [m/s]", 78),
            ("b1", "β₁ [°]", 70),
            ("b2", "β₂ [°]", 70),
            ("a2", "α₂ [°]", 70),
            ("corda", "Corda [mm]", 84),
            ("espessura", "Espess. [mm]", 90),
            ("solidez", "L/t", 64),
            ("cs", "Coef. Cs", 74),
            ("binf", "β∞ [°]", 70),
            ("ataque", "Ataque ∂ [°]", 82),
            ("bpa", "β pá [°]", 74),
        ]
        for cid, ctext, cwidth in cabecalhos:
            self.tree.heading(cid, text=ctext)
            self.tree.column(cid, width=S(int(cwidth * 0.72)), minwidth=S(46), anchor="center")
        self.tree.pack(fill="x")
        self.tree.bind("<<TreeviewSelect>>", self._on_select_estacao)
        self.tree.bind("<MouseWheel>", _on_mousewheel_rad)

        self.canvas_radial_info = ScaledCanvas(
            self.rad_inner,
            height=370,
            bg=self.c_card,
            highlightthickness=0,
        )
        self.canvas_radial_info.pack(fill="x", padx=12, pady=(4, 10))
        self.canvas_radial_info.bind("<Configure>", lambda e: self._desenhar_diagrama_radial())
        self.canvas_radial_info.bind("<MouseWheel>", _on_mousewheel_rad)

        self.canvas_pa_inteira = ScaledCanvas(
            self.rad_inner,
            height=430,
            bg=self.c_card,
            highlightthickness=0,
        )
        self.canvas_pa_inteira.pack(fill="x", padx=12, pady=(2, 18))
        self.canvas_pa_inteira.bind("<Configure>", lambda e: self._desenhar_pa_inteira_anotada())
        self.canvas_pa_inteira.bind("<MouseWheel>", _on_mousewheel_rad)

    def _on_select_estacao(self, _):
        sel = self.tree.selection()
        if sel:
            idx = self.tree.index(sel[0])
            self.estacao_selecionada_idx = idx
            self._desenhar_diagrama_radial()
            self._desenhar_pa_inteira_anotada()

    def _desenhar_diagrama_radial(self):
        cv = self.canvas_radial_info
        cv.delete("all")
        W = cv.winfo_width()
        H = cv.winfo_height()
        if W < 400 or H < 220:
            return

        n = int(self.vars["n"].get())
        De = float(self.vars["De"].get())
        nu = float(self.vars["nu"].get())
        N = int(self.vars["N"].get())
        b1 = float(self.vars["b1"].get())
        b2 = float(self.vars["b2"].get())
        res = ponto_nominal(n, De, nu, N, b1, b2)

        idx_sel = min(6, max(0, self.estacao_selecionada_idx))
        D_sel = res["Di"] + (idx_sel / 6.0) * (De - res["Di"])
        sec_sel = calcular_secao(D_sel, De, nu, n, N, res)

        gap = 12
        w_left = W * 0.58
        w_right = W - w_left - 3 * gap

        x1_0, x1_1 = gap, gap + w_left
        x2_0, x2_1 = x1_1 + gap, W - gap
        y0, y1 = 6, H - 6

        draw_rounded_box(cv, x1_0, y0, x1_1, y1, radius=14, fill=self.c_canvas_inner, outline=self.c_border, width=1.1)
        draw_rounded_box(cv, x2_0, y0, x2_1, y1, radius=14, fill=self.c_canvas_inner, outline=self.c_border, width=1.1)

        cv.create_text(
            (x1_0 + x1_1) / 2, y0 + 20,
            text=f"1. SEÇÃO GÖTTINGEN 428 — ESTAÇÃO {idx_sel+1} (Ø {D_sel*1000:.0f} mm)",
            fill=self.c_purple, font=(self.f_ui, 9, "bold")
        )

        cx_p = (x1_0 + x1_1) * 0.50
        cy_p = y0 + (y1 - y0) * 0.56
        corda_px = min(w_left * 0.62, (y1 - y0) * 0.65)

        b_pa_vis = math.radians(min(66.0, max(12.0, sec_sel["b_pa"])))
        b_inf_vis = math.radians(min(62.0, max(8.0, sec_sel["b_inf"])))

        y_ref_u = cy_p + 0.45 * corda_px * math.sin(b_pa_vis) + 14
        cv.create_line(x1_0 + 28, y_ref_u, x1_1 - 28, y_ref_u, fill=self.c_muted, width=1.5, dash=(6, 3))
        cv.create_text(
            x1_1 - 30, y_ref_u + 14,
            text="Plano de Rotação (Direção Tangencial u)",
            anchor="e", fill=self.c_sub, font=(self.f_ui, 8, "bold")
        )

        len_f = corda_px * 0.68
        xf_a = cx_p - len_f * math.cos(b_inf_vis)
        yf_a = cy_p + len_f * math.sin(b_inf_vis)
        xf_b = cx_p + len_f * math.cos(b_inf_vis)
        yf_b = cy_p - len_f * math.sin(b_inf_vis)
        cv.create_line(xf_a, yf_a, xf_b, yf_b, fill=self.c_green, width=2.5, dash=(6, 3), arrow=tk.LAST)

        fator_esp_vis = sec_sel["t_sobre_L"] * 1.15
        pts_sup, pts_inf = [], []
        pt_t_sup, pt_t_inf = None, None
        for ic in range(37):
            uc = ic / 36.0
            s = uc - 0.5
            camber = YMAX_L * corda_px * (1.0 - (2.0 * s) ** 2)
            thick = fator_esp_vis * corda_px * (
                0.2969 * math.sqrt(max(0.0, uc)) - 0.126 * uc - 0.3516 * uc**2 + 0.2843 * uc**3 - 0.1015 * uc**4
            ) * 2.4
            for sign, lst in ((1.0, pts_sup), (-1.0, pts_inf)):
                noff = camber + sign * thick
                xr = s * corda_px * math.cos(b_pa_vis) - noff * math.sin(b_pa_vis)
                yr = s * corda_px * math.sin(b_pa_vis) + noff * math.cos(b_pa_vis)
                pt = (cx_p + xr, cy_p - yr)
                lst.append(pt)
                if ic == 11:
                    if sign > 0:
                        pt_t_sup = pt
                    else:
                        pt_t_inf = pt

        foil_poly = [c for p in (pts_sup + list(reversed(pts_inf))) for c in p]
        cv.create_polygon(foil_poly, fill="#1e3a8a" if self.dark_mode else "#bfdbfe", outline=self.c_blue, width=2.2)

        if pt_t_sup and pt_t_inf:
            cv.create_line(pt_t_sup[0], pt_t_sup[1], pt_t_inf[0], pt_t_inf[1], fill=self.c_red, width=2.8)
            cv.create_oval(pt_t_sup[0] - 3.5, pt_t_sup[1] - 3.5, pt_t_sup[0] + 3.5, pt_t_sup[1] + 3.5, fill=self.c_red, outline="#ffffff")
            cv.create_oval(pt_t_inf[0] - 3.5, pt_t_inf[1] - 3.5, pt_t_inf[0] + 3.5, pt_t_inf[1] + 3.5, fill=self.c_red, outline="#ffffff")
            cv.create_text(
                pt_t_sup[0] - 12, pt_t_sup[1] - 16, anchor="e",
                text=f"Espessura Máx. t_máx = {sec_sel['espessura']*1000:.1f} mm ({sec_sel['t_sobre_L']*100:.1f}% L)",
                fill=self.c_red, font=(self.f_ui, 8, "bold")
            )

        x_le = cx_p - 0.5 * corda_px * math.cos(b_pa_vis)
        y_le = cy_p + 0.5 * corda_px * math.sin(b_pa_vis)
        x_te = cx_p + 0.5 * corda_px * math.cos(b_pa_vis)
        y_te = cy_p - 0.5 * corda_px * math.sin(b_pa_vis)
        cv.create_line(x_le, y_le, x_te, y_te, fill=self.c_purple, width=2.2)

        cv.create_text(
            x1_0 + 18, y0 + 44, anchor="nw",
            text=f"• Fluxo Médio (β∞): {sec_sel['b_inf']:.2f}°    |    Ângulo de Ataque (∂): {sec_sel['ataque']:+.2f}°\n"
                 f"• Ângulo Final da Pá (β pá): {sec_sel['b_pa']:.2f}°    |    Corda L = {sec_sel['corda']*1000:.1f} mm",
            fill=self.c_text, font=(self.f_ui, 9, "bold")
        )

        cv.create_text(
            x_te + 10, y_te - 4, anchor="w",
            text=f"Bordo de Fuga\n(Saída β₂ = {sec_sel['b2']:.1f}°)",
            fill=self.c_purple, font=(self.f_ui, 8, "bold")
        )
        cv.create_text(
            x_le - 8, y_le - 16, anchor="e",
            text=f"Bordo de Ataque\n(Entrada β₁ = {sec_sel['b1']:.1f}°)",
            fill=self.c_green, font=(self.f_ui, 8, "bold")
        )

        cv.create_text(
            (x1_0 + x1_1) / 2, y1 - 14,
            text=f"Passo t = {sec_sel['passo']*1000:.0f} mm  •  Solidez L/t = {sec_sel['lt']:.2f}  •  Cs = {sec_sel['cs']:.3f}  •  Lieblein D = {sec_sel['d_lieblein']:.2f}",
            fill=self.c_sub, font=(self.f_ui, 8, "bold")
        )

        cv.create_text(
            (x2_0 + x2_1) / 2, y0 + 20,
            text="2. GUIA TÉCNICO DAS ESTAÇÕES",
            fill=self.c_green, font=(self.f_ui, 9, "bold")
        )

        itens_doc = [
            ("Estação & Diâmetro [mm]", "Fatia cilíndrica da pá, indo da raiz presa no cubo (Estação 1) até a ponta livre (Estação 7)."),
            ("u [m/s] e ΔCu [m/s]", "Velocidade tangencial da pá e giro dado à água. Na ponta u é maior, então ΔCu diminui (vórtice livre)."),
            ("Corda L e Espessura [mm]", "Largura do perfil (L) e espessura máxima t_máx (11,5% L no cubo para resistir à flexão → 4,5% L na ponta)."),
            ("Solidez L/t e Coef. Cs", "Razão entre largura e espaçamento entre pás (L/t) e coeficiente de sustentação do aerofólio (Cs)."),
            ("β∞, Ataque ∂ e β pá [°]", "Direção média do fluxo (β∞) + inclinação extra do perfil Göttingen 428 (∂) = ângulo final da pá (β pá)."),
        ]

        area_doc_h = (y1 - (y0 + 42))
        step_doc = area_doc_h / len(itens_doc)
        y_cur = y0 + 44
        wrap_w = max(180, int(w_right - 28))

        for tit_d, txt_d in itens_doc:
            cv.create_text(
                x2_0 + 14, y_cur, anchor="nw",
                text=f"▸ {tit_d}:", fill=self.c_blue, font=(self.f_ui, 8, "bold")
            )
            cv.create_text(
                x2_0 + 22, y_cur + 16, anchor="nw",
                text=txt_d, fill=self.c_sub, font=(self.f_ui, 8), width=wrap_w - 10
            )
            y_cur += step_doc

    def _desenhar_pa_inteira_anotada(self):
        cv = self.canvas_pa_inteira
        cv.delete("all")
        W = cv.winfo_width()
        H = cv.winfo_height()
        if W < 400 or H < 240:
            return

        n = int(self.vars["n"].get())
        De = float(self.vars["De"].get())
        nu = float(self.vars["nu"].get())
        N = int(self.vars["N"].get())
        b1 = float(self.vars["b1"].get())
        b2 = float(self.vars["b2"].get())
        res = ponto_nominal(n, De, nu, N, b1, b2)

        idx_sel = min(6, max(0, self.estacao_selecionada_idx))
        D_sel = res["Di"] + (idx_sel / 6.0) * (De - res["Di"])
        sec_sel = calcular_secao(D_sel, De, nu, n, N, res)
        sec_cubo = calcular_secao(res["Di"], De, nu, n, N, res)
        sec_ponta = calcular_secao(De, De, nu, n, N, res)

        pad = 12
        x0, y0, x1, y1 = pad, 6, W - pad, H - 6
        draw_rounded_box(cv, x0, y0, x1, y1, radius=14, fill=self.c_canvas_inner, outline=self.c_border, width=1.1)

        cv.create_text(
            (x0 + x1) / 2, y0 + 22,
            text="3. ANATOMIA COMPLETA DA PÁ (HÉLICE) — DO CUBO ATÉ A PONTA LIVRE",
            fill=self.c_blue, font=(self.f_ui, 10, "bold")
        )

        cx_hub = x0 + (x1 - x0) * 0.27
        cy_hub = y0 + (y1 - y0) * 0.56
        span_px = min((x1 - x0) * 0.44, (y1 - y0) * 0.85)
        r_hub_px = span_px * 0.24

        cv.create_line(cx_hub - r_hub_px - 35, cy_hub, x1 - 45, cy_hub, fill=self.c_muted, width=1.2, dash=(8, 4))

        hub_w = r_hub_px * 0.95
        hub_h = r_hub_px * 1.45
        cv.create_oval(
            cx_hub - hub_w, cy_hub - hub_h, cx_hub + hub_w, cy_hub + hub_h,
            fill="#334155" if self.dark_mode else "#cbd5e1", outline=self.c_sub, width=2.0
        )
        cv.create_oval(
            cx_hub - hub_w * 0.72, cy_hub - hub_h * 0.78, cx_hub + hub_w * 0.58, cy_hub + hub_h * 0.78,
            fill="#475569" if self.dark_mode else "#e2e8f0", outline="#94a3b8", width=1.4
        )
        cv.create_oval(
            cx_hub - hub_w * 0.30, cy_hub - hub_h * 0.34, cx_hub + hub_w * 0.22, cy_hub + hub_h * 0.34,
            fill=self.c_bg
        )

        secoes = []
        for i in range(7):
            Di_loc = res["Di"] + (i / 6.0) * (De - res["Di"])
            secoes.append(calcular_secao(Di_loc, De, nu, n, N, res))

        max_c = max(s["corda"] for s in secoes) or 0.1

        def ponto_pa(frac_r: float, s_corda: float, beta_deg: float, corda_val: float):
            rad_px = r_hub_px * 0.78 + frac_r * span_px
            c_vis = (corda_val / max_c) * (span_px * 0.48)
            ang = math.radians(min(74.0, max(12.0, beta_deg)))
            x_3d = rad_px
            y_3d = s_corda * c_vis * math.cos(ang)
            z_3d = s_corda * c_vis * math.sin(ang)
            px = cx_hub + x_3d * 0.96 - y_3d * 0.36
            py = cy_hub - x_3d * 0.16 - z_3d * 0.72 + y_3d * 0.24
            return px, py

        shades = ["#1e3a8a", "#1d4ed8", "#2563eb", "#3b82f6", "#0284c7", "#0ea5e9"]
        for i in range(6):
            f0, f1 = i / 6.0, (i + 1) / 6.0
            p00 = ponto_pa(f0, -0.5, secoes[i]["b_pa"], secoes[i]["corda"])
            p01 = ponto_pa(f0, +0.5, secoes[i]["b_pa"], secoes[i]["corda"])
            p11 = ponto_pa(f1, +0.5, secoes[i + 1]["b_pa"], secoes[i + 1]["corda"])
            p10 = ponto_pa(f1, -0.5, secoes[i + 1]["b_pa"], secoes[i + 1]["corda"])
            cv.create_polygon(
                [p00[0], p00[1], p01[0], p01[1], p11[0], p11[1], p10[0], p10[1]],
                fill=shades[i], outline="#93c5fd", width=1.1
            )

        pts_ba, pts_bf = [], []
        for i in range(7):
            fr = i / 6.0
            pa = ponto_pa(fr, -0.5, secoes[i]["b_pa"], secoes[i]["corda"])
            pb = ponto_pa(fr, +0.5, secoes[i]["b_pa"], secoes[i]["corda"])
            pts_ba.extend([pa[0], pa[1]])
            pts_bf.extend([pb[0], pb[1]])
            cv.create_line(pa[0], pa[1], pb[0], pb[1], fill="#bae6fd", width=1, dash=(3, 3))

        cv.create_line(pts_ba, fill=self.c_green, width=3.2)
        cv.create_line(pts_bf, fill=self.c_purple, width=3.0)

        fr_sel = idx_sel / 6.0
        pa_sel = ponto_pa(fr_sel, -0.5, secoes[idx_sel]["b_pa"], secoes[idx_sel]["corda"])
        pb_sel = ponto_pa(fr_sel, +0.5, secoes[idx_sel]["b_pa"], secoes[idx_sel]["corda"])
        cv.create_line(pa_sel[0], pa_sel[1], pb_sel[0], pb_sel[1], fill=self.c_red, width=4.0)
        cv.create_oval(pa_sel[0] - 4.5, pa_sel[1] - 4.5, pa_sel[0] + 4.5, pa_sel[1] + 4.5, fill=self.c_red, outline="#ffffff", width=1.5)
        cv.create_oval(pb_sel[0] - 4.5, pb_sel[1] - 4.5, pb_sel[0] + 4.5, pb_sel[1] + 4.5, fill=self.c_red, outline="#ffffff", width=1.5)

        def draw_callout(pt_alvo, pt_texto, titulo_c, sub_c, cor_c, align="w"):
            cv.create_oval(pt_alvo[0] - 4, pt_alvo[1] - 4, pt_alvo[0] + 4, pt_alvo[1] + 4, fill=cor_c, outline="#ffffff", width=1.5)
            cv.create_line(pt_alvo[0], pt_alvo[1], pt_texto[0], pt_texto[1], fill=cor_c, width=1.8)
            dx_bar = 14 if align == "w" else -14
            cv.create_line(pt_texto[0], pt_texto[1], pt_texto[0] + dx_bar, pt_texto[1], fill=cor_c, width=1.8)
            tx = pt_texto[0] + dx_bar + (5 if align == "w" else -5)
            cv.create_text(tx, pt_texto[1] - 7, text=titulo_c, anchor=align, fill=cor_c, font=(self.f_ui, 8, "bold"))
            cv.create_text(tx, pt_texto[1] + 7, text=sub_c, anchor=align, fill=self.c_sub, font=(self.f_ui, 8))

        draw_callout(
            (cx_hub - hub_w * 0.4, cy_hub + hub_h * 0.72),
            (x0 + 35, y1 - 45),
            f"1. CUBO DO ROTOR (Ø Di = {res['Di']*1000:.0f} mm)",
            f"Suporta o esforço centrífugo e de flexão das {N} pás",
            self.c_text,
            align="w",
        )

        p_raiz = ponto_pa(0.03, -0.35, secoes[0]["b_pa"], secoes[0]["corda"])
        draw_callout(
            p_raiz,
            (x0 + 35, y0 + 68),
            "2. RAIZ DA PÁ (Estação 1 — Cubo)",
            f"Maior ângulo (β = {sec_cubo['b_pa']:.1f}°) e maior espessura (t = {sec_cubo['espessura']*1000:.1f} mm)",
            self.c_blue,
            align="w",
        )

        p_ba_mid = ponto_pa(0.42, -0.5, secoes[2]["b_pa"], secoes[2]["corda"])
        draw_callout(
            p_ba_mid,
            (p_ba_mid[0] - 35, y0 + 68),
            "3. BORDO DE ATAQUE (Entrada β₁)",
            "Borda arredondada onde a água incide no aerofólio",
            self.c_green,
            align="e",
        )

        p_mid_sel = ((pa_sel[0] + pb_sel[0]) / 2, (pa_sel[1] + pb_sel[1]) / 2)
        draw_callout(
            p_mid_sel,
            (p_mid_sel[0] + 40, y0 + 115),
            f"4. ESTAÇÃO {idx_sel+1} SELECIONADA (Ø {D_sel*1000:.0f} mm)",
            f"Corda L = {sec_sel['corda']*1000:.0f} mm  |  Espessura t_máx = {sec_sel['espessura']*1000:.1f} mm",
            self.c_red,
            align="w",
        )

        p_bf_mid = ponto_pa(0.55, +0.5, secoes[3]["b_pa"], secoes[3]["corda"])
        draw_callout(
            p_bf_mid,
            (p_bf_mid[0] + 35, y1 - 92),
            "5. BORDO DE FUGA (Saída β₂)",
            "Borda afilada por onde o fluido deixa a pá com giro ΔCu",
            self.c_purple,
            align="w",
        )

        p_tip = ponto_pa(1.0, 0.0, secoes[6]["b_pa"], secoes[6]["corda"])
        draw_callout(
            p_tip,
            (p_tip[0] + 25, y1 - 42),
            f"6. PONTA LIVRE DA PÁ (Ø De = {De*1000:.0f} mm)",
            f"Menor ângulo (β = {sec_ponta['b_pa']:.1f}°) e perfil esbelto (t = {sec_ponta['espessura']*1000:.1f} mm)",
            self.c_blue,
            align="w",
        )

    def _construir_aba_fundamentos(self):
        container = tk.Frame(self.v_memorial, bg=self.c_card)
        container.pack(fill="both", expand=True)

        scroll_wrap = tk.Frame(container, bg=self.c_card)
        scroll_wrap.pack(fill="both", expand=True, padx=10, pady=8)

        self.mem_canvas = tk.Canvas(scroll_wrap, bg=self.c_card, highlightthickness=0)
        mem_sb = ttk.Scrollbar(scroll_wrap, orient="vertical", command=self.mem_canvas.yview, style="Vertical.TScrollbar")
        self.mem_inner = tk.Frame(self.mem_canvas, bg=self.c_card)

        self.mem_inner.bind(
            "<Configure>", lambda e: self.mem_canvas.configure(scrollregion=self.mem_canvas.bbox("all"))
        )
        win_id = self.mem_canvas.create_window((0, 0), window=self.mem_inner, anchor="nw")
        self.mem_canvas.bind("<Configure>", lambda e: self.mem_canvas.itemconfig(win_id, width=e.width))
        self.mem_canvas.configure(yscrollcommand=mem_sb.set)

        self.mem_canvas.pack(side="left", fill="both", expand=True)
        mem_sb.pack(side="right", fill="y")

        def _on_mousewheel_mem(event):
            self.mem_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        self.mem_canvas.bind("<MouseWheel>", _on_mousewheel_mem)
        self._reconstruir_conteudo_memorial()

    def _reconstruir_conteudo_memorial(self):
        for w in self.mem_inner.winfo_children():
            w.destroy()

        self.mem_canvas.configure(bg=self.c_card)
        self.mem_inner.configure(bg=self.c_card)

        tk.Label(
            self.mem_inner,
            text="PARTE 1 — EQUAÇÕES FUNDAMENTAIS VALIDADAS NA LITERATURA E DEFINIÇÃO DOS TERMOS",
            bg=self.c_panel_hdr,
            fg=self.c_blue,
            font=(self.f_ui, 9, "bold"),
            anchor="w",
            padx=S(12),
            pady=S(6),
        ).pack(fill="x", pady=(2, 8))

        formulas_cards = [
            (
                "1. Similaridade Hidrodinâmica e Diagrama de Cordier (Henn, Cap. 5 & 13; Cordier, 1953; Gülich, Cap. 3)",
                "nqA = (1000 · n_rps · √Q) / Y^(3/4)      |      ωs = (ω · √Q) / Y^(3/4)      |      δs = (De · Y^(1/4)) / √Q      |      H ≤ 15,0 m (Axial)",
                [
                    ("nqA e ωs", "Rotação específica europeia (450–1000 para bombas axiais) e velocidade específica adimensional [rad]."),
                    ("δs", "Diâmetro específico de Cordier; compara-se com a linha ótima δs,ót ≈ 2,34 · ωs^(-0,485)."),
                    ("Y", "Energia específica hidráulica do escoamento (Y = g · H_real) [J/kg]."),
                    ("H ≤ 15,0 m", "Limite físico de altura manométrica para bombas axiais puras de estágio único."),
                ],
                self.c_blue,
            ),
            (
                "2. Equação de Euler e Deflexão Finita Completa de Pfleiderer (Pfleiderer & Petermann, 1979, Cap. 5; Henn, Cap. 6)",
                "S = (r_e² − r_i²) / 2      |      σe = 1 / [1 + (0,65·(1 + sin β₂)·r_e²) / (N·S)]      |      cu₂ = σe·(u_m − cm/tan β₂)      |      H_Euler = (u_m · cu₂) / g",
                [
                    ("S e σe", "Momento estático da seção anular S [m²] e fator de escorregamento de Pfleiderer σe (efeito do número finito N de pás)."),
                    ("u_m e cm", "Velocidade tangencial no diâmetro médio Dm = √((De²+Di²)/2) e velocidade meridiana cm = (Q/ηv)/A_anular [m/s]."),
                    ("cu₂", "Componente tangencial (giro) imprimida ao fluido na saída do rotor [m/s]."),
                    ("H_Euler", "Altura manométrica teórica transferida pelas pás ao fluido antes das perdas internas [m]."),
                ],
                self.c_cyan,
            ),
            (
                "3. Critérios de De Haller, Difusão de Lieblein e Perfil Göttingen 428 (De Haller, 1953; Lieblein, 1959; Henn, Cap. 13)",
                "w₂ / w₁ ≥ 0,72      |      D = (1 − w₂/w₁) + ΔCu / (2·(L/t)·w₁) ≤ 0,60      |      Cs = (2·ΔCu) / (w∞·(L/t))      |      β_pá = β∞ + ∂",
                [
                    ("w₂ / w₁", "Critério clássico de De Haller (≥ 0,72) para evitar desaceleração excessiva no canal entre pás."),
                    ("D (Lieblein)", "Fator de difusão de Lieblein (ASME, 1959; ≤ 0,60 evita separação da camada limite)."),
                    ("Cs e k_grade", "Coeficiente de sustentação (Euler-Kutta-Joukowski) corrigido pelo efeito de grade de Souza (Eq. 13.27)."),
                    ("β_pá e t_máx", "Ângulo construtivo da pá (β∞ + ∂) e espessura estrutural t_máx (11,5% L no cubo → 4,5% L na ponta, Gülich Cap. 7)."),
                ],
                self.c_purple,
            ),
            (
                "4. Balanço de Perdas Hidráulicas, Folga Radial e Cavitação de Thoma (Stepanoff, Cap. 9 & 11; Gülich, Cap. 3; Henn, Cap. 10)",
                "h_atrito = 2·cf·(L/t)·w∞²/(2g·sin βm)    |    q_fuga = 0,68·(π·De·s)·√(2gH)    |    NPSHr = 2,9×10⁻⁴·nqA^(4/3)·H    |    F_ax = ρ·g·H·A_an",
                [
                    ("cf (Blasius)", "Coeficiente de atrito turbulento em aerofólio cf = 0,074 · Re_L^(-0,20), com Re_L = w∞·L / ν_água."),
                    ("q_fuga e ηv", "Vazão de recirculação pela folga radial de ponta (s = 0,15% De) e rendimento volumétrico ηv = Q/(Q + q_fuga)."),
                    ("NPSHr / NPSHd", "Cavitação segundo Thoma/Henn: exige NPSHr < NPSHd = (Patm − Pv)/(ρ·g) + hs − hps."),
                    ("F_ax", "Empuxo hidrodinâmico axial resultante sobre o rotor, dimensionando o mancal de escora (Stepanoff, Cap. 11) [kN]."),
                ],
                self.c_green,
            ),
        ]

        for titulo_c, formula_str, termos, cor_borda in formulas_cards:
            card = tk.Frame(
                self.mem_inner, bg=self.c_canvas_inner, highlightbackground=self.c_border, highlightthickness=1
            )
            card.pack(fill="x", pady=5)

            bar = tk.Frame(card, bg=cor_borda, width=S(4))
            bar.pack(side="left", fill="y")

            body = tk.Frame(card, bg=self.c_canvas_inner)
            body.pack(side="left", fill="both", expand=True, padx=14, pady=8)

            tk.Label(
                body, text=titulo_c, bg=self.c_canvas_inner, fg=self.c_text, font=(self.f_ui, 9, "bold"), anchor="w"
            ).pack(fill="x")

            eq_box = tk.Frame(body, bg=self.c_bg, highlightbackground=self.c_border, highlightthickness=1)
            eq_box.pack(fill="x", pady=(5, 6))
            tk.Label(
                eq_box,
                text=formula_str,
                bg=self.c_bg,
                fg=cor_borda,
                font=(self.f_ui, 9, "bold"),
                padx=S(10),
                pady=S(5),
                anchor="w",
            ).pack(fill="x")

            for simb, desc in termos:
                row_t = tk.Frame(body, bg=self.c_canvas_inner)
                row_t.pack(fill="x", pady=1)
                tk.Label(
                    row_t,
                    text=f"▸ {simb}:",
                    bg=self.c_canvas_inner,
                    fg=self.c_blue,
                    width=15,
                    anchor="w",
                    font=(self.f_ui, 8, "bold"),
                ).pack(side="left")
                tk.Label(
                    row_t,
                    text=desc,
                    bg=self.c_canvas_inner,
                    fg=self.c_sub,
                    anchor="w",
                    font=(self.f_ui, 8),
                ).pack(side="left", fill="x", expand=True)

        tk.Label(
            self.mem_inner,
            text="PARTE 2 — MEMÓRIA DE CÁLCULO NUMÉRICO DO PROJETO ATUAL (PASSO A PASSO)",
            bg="#064e3b" if self.dark_mode else "#dcfce7",
            fg="#a7f3d0" if self.dark_mode else "#166534",
            font=(self.f_ui, 9, "bold"),
            anchor="w",
            padx=S(12),
            pady=S(6),
        ).pack(fill="x", pady=(12, 6))

        calc_card = tk.Frame(
            self.mem_inner, bg=self.c_canvas_inner, highlightbackground=self.c_border, highlightthickness=1
        )
        calc_card.pack(fill="x", pady=(0, 10))

        self.txt_fundamentos = tk.Text(
            calc_card,
            height=24,
            wrap="word",
            bg=self.c_bg,
            fg=self.c_text,
            font=(self.f_ui, 9),
            padx=S(16),
            pady=S(12),
            relief="flat",
        )
        self.txt_fundamentos.pack(fill="both", expand=True)

        self.txt_fundamentos.tag_configure(
            "etapa", font=(self.f_ui, 9, "bold"), foreground=self.c_blue, spacing1=S(6), spacing3=S(2)
        )
        self.txt_fundamentos.tag_configure(
            "linha", font=(self.f_ui, 9), foreground=self.c_sub, lmargin1=S(14), spacing3=S(2)
        )
        self.txt_fundamentos.tag_configure(
            "ok",
            font=(self.f_ui, 9, "bold"),
            foreground="#34d399" if self.dark_mode else "#166534",
            background="#064e3b" if self.dark_mode else "#dcfce7",
            lmargin1=S(14),
            spacing3=S(3),
        )
        self.txt_fundamentos.tag_configure(
            "alerta",
            font=(self.f_ui, 9, "bold"),
            foreground="#fca5a5" if self.dark_mode else "#991b1b",
            background="#7f1d1d" if self.dark_mode else "#fee2e2",
            lmargin1=S(14),
            spacing3=S(3),
        )

        ref_card = tk.Frame(
            self.mem_inner, bg=self.c_canvas_inner, highlightbackground=self.c_border, highlightthickness=1
        )
        ref_card.pack(fill="x", pady=(4, 14))

        tk.Label(
            ref_card,
            text="REFERÊNCIAS BIBLIOGRÁFICAS E NORMATIVAS DO MODELO MATEMÁTICO",
            bg=self.c_panel_hdr,
            fg=self.c_text,
            font=(self.f_ui, 8, "bold"),
            anchor="w",
            padx=S(12),
            pady=S(5),
        ).pack(fill="x")

        refs_texto = (
            "[1] HENN, Érico Antônio Lopes. Máquinas de Fluido. 3. ed. Santa Maria: Editora UFSM, 2012. (Cap. 5, 6, 10 e 13 — Similaridade, Cavitação e Rotores Axiais).\n"
            "[2] PFLEIDERER, Carl; PETERMANN, Hartwig. Máquinas de Fluxo. Rio de Janeiro: Livros Técnicos e Científicos (LTC), 1979. (Cap. 5 — Teoria da Deflexão Finita das Pás).\n"
            "[3] GÜLICH, Johann Friedrich. Centrifugal Pumps. 4. ed. Cham: Springer, 2020. (Cap. 3 e 7 — Cordier, Perdas Hidráulicas, Folga Radial e Projeto Estrutural de Pás).\n"
            "[4] STEPANOFF, Alexey Joakim. Centrifugal and Axial Flow Pumps: Theory, Design, and Application. 2. ed. New York: John Wiley & Sons, 1957. (Cap. 9, 10 e 11).\n"
            "[5] LIEBLEIN, Seymour. Loss and Stall Analysis of Compressor Cascades. Journal of Basic Engineering (ASME), v. 81, p. 387–400, 1959. (Fator de Difusão D).\n"
            "[6] DE HALLER, Pierre. Das Verhalten von Tragflügelgittern in Axialverdichtern und im Windkanal. Brennstoff-Wärme-Kraft (BWK), v. 5, n. 10, p. 333–337, 1953.\n"
            "[7] CORDIER, Otto. Ähnlichkeitsbedingungen für Strömungsmaschinen. Brennstoff-Wärme-Kraft (BWK), v. 5, n. 10, p. 337–340, 1953."
        )
        tk.Label(
            ref_card,
            text=refs_texto,
            bg=self.c_canvas_inner,
            fg=self.c_sub,
            font=(self.f_ui, 8),
            justify="left",
            anchor="w",
            padx=S(12),
            pady=S(8),
        ).pack(fill="x")

    def _atualizar_aba_fundamentos(self, Q, H, n, De, nu, N, b1, b2, res_nom, res_op):
        t = self.txt_fundamentos
        t.configure(state="normal")
        t.delete("1.0", "end")

        s_cubo = calcular_secao(res_nom["Di"], De, nu, n, N, res_nom)
        s_med = calcular_secao(res_nom["Dm"], De, nu, n, N, res_nom)
        s_ponta = calcular_secao(De, De, nu, n, N, res_nom)

        t.insert("end", "ETAPA 1 — Geometria Anular, Similaridade e Diagrama de Cordier (Henn; Cordier)\n", "etapa")
        t.insert(
            "end",
            f"Di = {nu:.2f} × {De*1000:.0f} = {res_nom['Di']*1000:.1f} mm   |   "
            f"Dm = {res_nom['Dm']*1000:.1f} mm   |   "
            f"Área Anular A = {res_nom['A_an']:.4f} m²\n"
            f"nqA = {res_nom['nqA']:.1f}   |   "
            f"Coef. Vazão φ = {res_nom['phi']:.3f}   |   "
            f"Coef. Carga ψ = {res_nom['psi']:.3f}   |   "
            f"ωs = {res_nom['omega_s']:.2f} rad   |   "
            f"Cordier δs = {res_nom['delta_s']:.2f} (Ótimo ≈ {res_nom['delta_cordier_ot']:.2f})\n",
            "linha",
        )

        t.insert("end", "ETAPA 2 — Cinemática, Deflexão Finita de Pfleiderer e Balanço de Perdas (Pfleiderer; Stepanoff; Gülich)\n", "etapa")
        t.insert(
            "end",
            f"u_m = {res_nom['u_m']:.2f} m/s   |   cm = {res_nom['cm']:.2f} m/s   |   "
            f"Fator Pfleiderer σe = {res_nom['sig_e']:.3f}   |   Giro cu₂ = {res_nom['cu2_m']:.2f} m/s\n"
            f"H_Euler = {res_nom['H_euler']:.2f} m   |   Perdas = {res_nom['H_perdas']:.2f} m "
            f"(Choque: {res_nom['p_choque']:.2f}m, Atrito Re={res_nom['re_corda']:.1e}: {res_nom['p_atrito']:.2f}m, "
            f"Giro: {res_nom['p_giro']:.2f}m, Difusão: {res_nom['p_difusao']:.2f}m)   ⇒   H_real = {res_nom['H_real']:.2f} m\n",
            "linha",
        )

        t.insert("end", "ETAPA 3 — Critérios Aerodinâmicos (De Haller, Lieblein) e Perfil Göttingen 428\n", "etapa")
        ok_aero = (res_nom["de_haller"] >= 0.72) and (res_nom["d_lieblein_m"] <= 0.60)
        t.insert(
            "end",
            f"De Haller w₂/w₁ = {res_nom['de_haller']:.3f} (≥ 0,72)   |   "
            f"Difusão de Lieblein D = {res_nom['d_lieblein_m']:.3f} (≤ 0,60)   ⇒   "
            f"{'✔ ESCOAMENTO ESTÁVEL SEM DESCOLAMENTO (SEÇÃO MÉDIA)' if ok_aero else '⚠ RISCO DE SEPARAÇÃO DA CAMADA LIMITE'}\n",
            "ok" if ok_aero else "alerta",
        )
        t.insert(
            "end",
            f"• Cubo  (Ø {res_nom['Di']*1000:.0f} mm): Corda L = {s_cubo['corda']*1000:.1f} mm  |  Espessura t_máx = {s_cubo['espessura']*1000:.1f} mm ({s_cubo['t_sobre_L']*100:.1f}% L)  |  β_pá = {s_cubo['b_pa']:.1f}°  |  D = {s_cubo['d_lieblein']:.2f}\n"
            f"• Média (Ø {res_nom['Dm']*1000:.0f} mm): Corda L = {s_med['corda']*1000:.1f} mm  |  Espessura t_máx = {s_med['espessura']*1000:.1f} mm ({s_med['t_sobre_L']*100:.1f}% L)   |  β_pá = {s_med['b_pa']:.1f}°  |  D = {s_med['d_lieblein']:.2f}\n"
            f"• Ponta (Ø {De*1000:.0f} mm): Corda L = {s_ponta['corda']*1000:.1f} mm  |  Espessura t_máx = {s_ponta['espessura']*1000:.1f} mm ({s_ponta['t_sobre_L']*100:.1f}% L)   |  β_pá = {s_ponta['b_pa']:.1f}°  |  D = {s_ponta['d_lieblein']:.2f}\n",
            "linha",
        )

        t.insert("end", "ETAPA 4 — Cavitação de Thoma, Rendimentos Globais e Empuxo Axial (Ponto de Operação Atual)\n", "etapa")
        t.insert(
            "end",
            f"Coef. Thoma σ = {res_op['sigma_thoma']:.3f}  |  NPSHr = {res_op['NPSHr']:.2f} m  |  "
            f"NPSHd = {res_op['NPSHd']:.2f} m  |  Margem = {res_op['margem_npsh']:+.2f} m "
            f"({'✔ SEM CAVITAÇÃO' if not res_op['cavitando'] else '⚠ CAVITANDO!'})\n",
            "ok" if not res_op["cavitando"] else "alerta",
        )
        t.insert(
            "end",
            f"Rendimentos: ηh = {res_op['eta_h']*100:.1f}%  •  ηv = {res_op['eta_v']*100:.1f}% (Folga s={res_nom['s_folga']*1000:.2f} mm)  •  "
            f"ηm = {res_op['eta_m']*100:.1f}%  ⇒  η_total = {res_op['eta_t']*100:.2f}%\n"
            f"Potência no Eixo = {res_op['P_eixo_kW']:.2f} kW ({res_op['P_eixo_kW']*1.3596:.1f} cv)  |  "
            f"Torque = {res_op['torque_kNm']:.2f} kN·m  |  Empuxo Axial F_ax = {res_op['F_axial_kN']:.2f} kN\n",
            "linha",
        )

        t.configure(state="disabled")

    def _construir_aba_3d(self):
        self.barra_3d = tk.Frame(self.v_3d, bg=self.c_panel_hdr, height=S(44))
        self.barra_3d.pack(fill="x", side="top")
        self.barra_3d.pack_propagate(False)

        self.lbl_3d_info = tk.Label(
            self.barra_3d,
            text="🖱 Arraste: Orbitar  •  Scroll: Zoom  •  Göttingen 428",
            bg=self.c_panel_hdr,
            fg=self.c_sub,
            font=(self.f_ui, 8, "bold"),
        )
        self.lbl_3d_info.pack(side="left", padx=12)

        self.btn_fs_3d = PillActionButton(
            self.barra_3d, text="⛶ Tela Cheia", bg_color=self.c_elev, hover_color=self._hover_elev(),
            fg_color=self.c_text, border_color=self.c_border, outer_bg=self.c_panel_hdr,
            height=28, width=102, radius=10, font=(self.f_ui, 8, "bold"),
            command=self.abrir_3d_tela_cheia,
        )
        self.btn_fs_3d.pack(side="right", padx=(4, 12), pady=8)

        self.btn_anim_3d = PillActionButton(
            self.barra_3d, text="▶ Girar Rotor", bg_color="#059669", hover_color="#10b981",
            fg_color="#ffffff", outer_bg=self.c_panel_hdr, height=28, width=116, radius=10,
            font=(self.f_ui, 8, "bold"), command=self.toggle_animacao_3d,
        )
        self.btn_anim_3d.pack(side="right", padx=4, pady=8)

        self.btn_reset_3d = PillActionButton(
            self.barra_3d, text="⟲ Resetar", bg_color=self.c_elev, hover_color=self._hover_elev(),
            fg_color=self.c_text, border_color=self.c_border, outer_bg=self.c_panel_hdr,
            height=28, width=82, radius=10, font=(self.f_ui, 8, "bold"), command=self.resetar_camera_3d,
        )
        self.btn_reset_3d.pack(side="right", padx=4, pady=8)

        self.chk_malha_3d = AppleSwitch(
            self.barra_3d,
            text="Malha FEM",
            variable=self.mostrar_malha_3d,
            outer_bg=self.c_panel_hdr,
            fg=self.c_text,
            track_off=self.c_elev,
            font=(self.f_ui, 8, "bold"),
            command=self.desenhar_rotor_3d,
        )
        self.chk_malha_3d.pack(side="right", padx=8)

        self.chk_carcaca_3d = AppleSwitch(
            self.barra_3d,
            text="Carcaça",
            variable=self.mostrar_carcaca_3d,
            outer_bg=self.c_panel_hdr,
            fg=self.c_text,
            track_off=self.c_elev,
            font=(self.f_ui, 8, "bold"),
            command=self.desenhar_rotor_3d,
        )
        self.chk_carcaca_3d.pack(side="right", padx=6)

        self.canvas_3d = ScaledCanvas(self.v_3d, bg=self.c_canvas_inner, highlightthickness=0, cursor="fleur")
        self.canvas_3d.pack(fill="both", expand=True)
        self.canvas_3d.bind("<Configure>", lambda e: self.desenhar_rotor_3d())
        self.canvas_3d.bind("<ButtonPress-1>", self._3d_press)
        self.canvas_3d.bind("<B1-Motion>", self._3d_drag)
        self.canvas_3d.bind("<MouseWheel>", self._3d_zoom)

    def abrir_3d_tela_cheia(self):
        if self._fs_win is not None and self._fs_win.winfo_exists():
            self._fs_win.lift()
            return
        win = tk.Toplevel(self)
        win.title("HYDROAXIAL — Modelo 3D (Tela Cheia)")
        win.configure(bg=self.c_canvas_inner)
        win.attributes("-fullscreen", True)
        win.focus_force()

        cv_fs = ScaledCanvas(win, bg=self.c_canvas_inner, highlightthickness=0, cursor="fleur")
        cv_fs.pack(fill="both", expand=True)
        cv_fs.bind("<Configure>", lambda e: self.desenhar_rotor_3d(target_canvas=cv_fs, apenas_modelo=True))
        cv_fs.bind("<ButtonPress-1>", self._3d_press)
        cv_fs.bind("<B1-Motion>", self._3d_drag)
        cv_fs.bind("<MouseWheel>", self._3d_zoom)

        def fechar(_=None):
            if self._fs_win is not None and self._fs_win.winfo_exists():
                self._fs_win.destroy()
            self._fs_win = None
            self._fs_canvas = None

        btn_sair = tk.Button(
            win, text="✕  ESC", command=fechar,
            bg=self.c_elev, fg=self.c_text, activebackground=self.c_red, activeforeground="#ffffff",
            relief="flat", bd=0, padx=12, pady=6, cursor="hand2", font=(self.f_ui, 9, "bold")
        )
        btn_sair.place(relx=0.985, rely=0.025, anchor="ne")

        win.bind("<Escape>", fechar)
        win.protocol("WM_DELETE_WINDOW", fechar)
        self._fs_win = win
        self._fs_canvas = cv_fs
        self.after(20, lambda: self.desenhar_rotor_3d(target_canvas=cv_fs, apenas_modelo=True))

    def _construir_aba_cfd(self):
        self.barra_cfd = tk.Frame(self.v_cfd, bg=self.c_panel_hdr, height=S(44))
        self.barra_cfd.pack(fill="x", side="top")
        self.barra_cfd.pack_propagate(False)

        self.lbl_cfd_vis = tk.Label(
            self.barra_cfd,
            text="Exibição:",
            bg=self.c_panel_hdr,
            fg=self.c_blue,
            font=(self.f_ui, 9, "bold"),
        )
        self.lbl_cfd_vis.pack(side="left", padx=(12, 4))

        self.cfd_radios = []
        visoes = [
            ("Ambas", "ambos"),
            ("1. Bomba", "bomba"),
            ("2. Cascata", "pas"),
        ]
        for txt_v, val_v in visoes:
            rb = ChipRadio(
                self.barra_cfd,
                text=txt_v,
                variable=self.cfd_visao,
                value=val_v,
                outer_bg=self.c_panel_hdr,
                fg=self.c_text,
                track_off=self.c_elev,
                accent=self.c_blue,
                font=(self.f_ui, 8, "bold"),
                command=self._reconfigurar_scroll_cfd,
            )
            rb.pack(side="left", padx=3)
            self.cfd_radios.append(rb)

        self.sep_cfd = tk.Frame(self.barra_cfd, bg=self.c_border, width=1, height=S(22))
        self.sep_cfd.pack(side="left", padx=6, pady=10)

        self.lbl_cfd_cmp = tk.Label(
            self.barra_cfd,
            text="Campo:",
            bg=self.c_panel_hdr,
            fg=self.c_sub,
            font=(self.f_ui, 9, "bold"),
        )
        self.lbl_cfd_cmp.pack(side="left", padx=(2, 4))

        modos = [
            ("Pressão P", "pressao"),
            ("Vel. w / cm", "velocidade"),
            ("Vel. Abs. c", "absoluta"),
        ]
        for txt_m, val_m in modos:
            rb = ChipRadio(
                self.barra_cfd,
                text=txt_m,
                variable=self.cfd_modo,
                value=val_m,
                outer_bg=self.c_panel_hdr,
                fg=self.c_text,
                track_off=self.c_elev,
                accent=self.c_blue,
                font=(self.f_ui, 8, "bold"),
                command=self.desenhar_cfd,
            )
            rb.pack(side="left", padx=3)
            self.cfd_radios.append(rb)

        self.chk_cfd_vet = AppleSwitch(
            self.barra_cfd,
            text="Vetores",
            variable=self.cfd_vetores,
            outer_bg=self.c_panel_hdr,
            fg=self.c_blue,
            track_off=self.c_elev,
            font=(self.f_ui, 8, "bold"),
            command=self.desenhar_cfd,
        )
        self.chk_cfd_vet.pack(side="left", padx=6)

        self.btn_cfd_play = PillActionButton(
            self.barra_cfd, text="⏸ Pausar", bg_color="#0284c7", hover_color="#0ea5e9",
            fg_color="#ffffff", outer_bg=self.c_panel_hdr, height=28, width=92, radius=10,
            font=(self.f_ui, 8, "bold"), command=self._toggle_cfd,
        )
        self.btn_cfd_play.pack(side="right", padx=(4, 12), pady=8)

        self.btn_cfd_of = PillActionButton(
            self.barra_cfd, text="📦 OpenFOAM", bg_color="#1d4ed8", hover_color="#2563eb",
            fg_color="#ffffff", border_color="#3b82f6", outer_bg=self.c_panel_hdr,
            height=28, width=112, radius=10, font=(self.f_ui, 8, "bold"),
            command=self.acao_exportar_openfoam,
        )
        self.btn_cfd_of.pack(side="right", padx=4, pady=8)

        self.cfd_wrap = tk.Frame(self.v_cfd, bg=self.c_canvas_inner)
        self.cfd_wrap.pack(fill="both", expand=True)

        self.cfd_scroll_cv = tk.Canvas(self.cfd_wrap, bg=self.c_canvas_inner, highlightthickness=0)
        cfd_sb = ttk.Scrollbar(self.cfd_wrap, orient="vertical", command=self.cfd_scroll_cv.yview, style="Vertical.TScrollbar")
        self.cfd_inner = tk.Frame(self.cfd_scroll_cv, bg=self.c_canvas_inner)

        self.cfd_inner.bind(
            "<Configure>", lambda e: self.cfd_scroll_cv.configure(scrollregion=self.cfd_scroll_cv.bbox("all"))
        )
        self.cfd_win_id = self.cfd_scroll_cv.create_window((0, 0), window=self.cfd_inner, anchor="nw")
        self.cfd_scroll_cv.bind("<Configure>", lambda e: self.cfd_scroll_cv.itemconfig(self.cfd_win_id, width=e.width))
        self.cfd_scroll_cv.configure(yscrollcommand=cfd_sb.set)

        self.cfd_scroll_cv.pack(side="left", fill="both", expand=True)
        cfd_sb.pack(side="right", fill="y")

        def _on_mousewheel_cfd(event):
            self.cfd_scroll_cv.yview_scroll(int(-1 * (event.delta / 120)), "units")

        self.cfd_scroll_cv.bind("<MouseWheel>", _on_mousewheel_cfd)

        self.canvas_cfd_bomba = ScaledCanvas(self.cfd_inner, height=440, bg=self.c_canvas_inner, highlightthickness=0)
        self.canvas_cfd_bomba.pack(fill="x", padx=12, pady=(10, 6))
        self.canvas_cfd_bomba.bind("<Configure>", lambda e: self.desenhar_cfd())
        self.canvas_cfd_bomba.bind("<MouseWheel>", _on_mousewheel_cfd)

        self.canvas_cfd_pas = ScaledCanvas(self.cfd_inner, height=440, bg=self.c_canvas_inner, highlightthickness=0)
        self.canvas_cfd_pas.pack(fill="x", padx=12, pady=(6, 14))
        self.canvas_cfd_pas.bind("<Configure>", lambda e: self.desenhar_cfd())
        self.canvas_cfd_pas.bind("<MouseWheel>", _on_mousewheel_cfd)

    def acao_exportar_openfoam(self):
        pasta = filedialog.askdirectory(title="Selecione a pasta para salvar o caso OpenFOAM")
        if not pasta:
            return
        Q = float(self.vars["Q"].get())
        n = int(self.vars["n"].get())
        De = float(self.vars["De"].get())
        nu = float(self.vars["nu"].get())
        N = int(self.vars["N"].get())
        b1 = float(self.vars["b1"].get())
        b2 = float(self.vars["b2"].get())
        hs = float(self.vars["hs"].get())
        hps = float(self.vars["hps"].get())
        nom = ponto_nominal(n, De, nu, N, b1, b2, hs, hps)
        op = calcular_operacao(Q, n, De, nu, N, b1, b2, nom, hs, hps)
        try:
            caso = gerar_caso_openfoam(pasta, op, De, nu, N, n)
            messagebox.showinfo(
                "Caso OpenFOAM Exportado",
                f"Estrutura completa gerada com sucesso em:\n{caso}\n\n"
                f"• Solver: simpleFoam (MRF + RAS / kOmegaSST)\n"
                f"• Vazão Q: {Q:.3f} m³/s (cm = {op['cm']:.3f} m/s)\n"
                f"• Rotação ω: {op['omega']:.3f} rad/s\n"
                f"• Pastas: 0/, constant/ (com MRFProperties), system/ (com forces)",
            )
        except Exception as exc:
            messagebox.showerror("Erro ao Exportar", str(exc))

    def _reconfigurar_scroll_cfd(self):
        visao = self.cfd_visao.get()
        if visao == "bomba":
            self.canvas_cfd_bomba.pack(fill="x", padx=12, pady=(10, 12))
            self.canvas_cfd_pas.pack_forget()
        elif visao == "pas":
            self.canvas_cfd_bomba.pack_forget()
            self.canvas_cfd_pas.pack(fill="x", padx=12, pady=(10, 12))
        else:
            self.canvas_cfd_bomba.pack(fill="x", padx=12, pady=(10, 6))
            self.canvas_cfd_pas.pack(fill="x", padx=12, pady=(6, 14))
        self.desenhar_cfd()

    def _toggle_cfd(self):
        self.cfd_animando = not self.cfd_animando
        if self.cfd_animando:
            self.btn_cfd_play.configure(text="⏸ Pausar", bg="#0284c7")
        else:
            self.btn_cfd_play.configure(text="▶ Simular", bg="#059669")

    def _loop_cfd(self):
        if self.cfd_animando:
            try:
                if self.aba_ativa == 5:
                    Q = float(self.vars["Q"].get())
                    vel_f = min(0.024, max(0.006, 0.011 * (Q / 2.50)))

                    for p in self.cfd_particulas_bomba:
                        p["trail"].append((p["z"], p["r"]))
                        if len(p["trail"]) > 6:
                            p["trail"].pop(0)
                        f_acel = 1.35 if (0.24 <= p["z"] <= 0.78) else 0.85
                        p["z"] += vel_f * f_acel
                        if p["z"] > 1.0:
                            p["z"] = 0.0
                            p["r"] = random.uniform(-0.90, 0.90)
                            p["trail"] = []

                    for p in self.cfd_particulas_pas:
                        p["trail"].append((p["u"], p["v"]))
                        if len(p["trail"]) > 6:
                            p["trail"].pop(0)
                        p["u"] += vel_f * 1.15
                        if p["u"] > 1.0:
                            p["u"] = 0.0
                            p["v"] = random.uniform(0.08, 0.92)
                            p["trail"] = []

                    self.desenhar_cfd()
            except Exception:
                pass
        self.after(30, self._loop_cfd)

    @staticmethod
    def _turbo_colormap(t: float) -> str:
        t = min(1.0, max(0.0, t))
        if t < 0.25:
            u = t / 0.25
            r = int(18 * (1 - u) + 0 * u)
            g = int(45 * (1 - u) + 210 * u)
            b = int(190 * (1 - u) + 255 * u)
        elif t < 0.50:
            u = (t - 0.25) / 0.25
            r = int(0 * (1 - u) + 45 * u)
            g = int(210 * (1 - u) + 235 * u)
            b = int(255 * (1 - u) + 110 * u)
        elif t < 0.75:
            u = (t - 0.50) / 0.25
            r = int(45 * (1 - u) + 250 * u)
            g = int(235 * (1 - u) + 215 * u)
            b = int(110 * (1 - u) + 20 * u)
        else:
            u = (t - 0.75) / 0.25
            r = int(250 * (1 - u) + 230 * u)
            g = int(215 * (1 - u) + 35 * u)
            b = int(20 * (1 - u) + 25 * u)
        return f"#{r:02x}{g:02x}{b:02x}"

    def desenhar_cfd(self):
        Q = float(self.vars["Q"].get())
        n = int(self.vars["n"].get())
        De = float(self.vars["De"].get())
        nu = float(self.vars["nu"].get())
        N = int(self.vars["N"].get())
        b1 = float(self.vars["b1"].get())
        b2 = float(self.vars["b2"].get())
        hs = float(self.vars["hs"].get())
        hps = float(self.vars["hps"].get())

        nom = ponto_nominal(n, De, nu, N, b1, b2, hs, hps)
        op = calcular_operacao(Q, n, De, nu, N, b1, b2, nom, hs, hps)
        sec_m = calcular_secao(nom["Dm"], De, nu, n, N, nom)

        visao = self.cfd_visao.get()
        modo = self.cfd_modo.get()

        if visao in ("ambos", "bomba"):
            cv_b = self.canvas_cfd_bomba
            Wb = cv_b.winfo_width()
            Hb = cv_b.winfo_height()
            if Wb >= 360 and Hb >= 220:
                cv_b.delete("all")
                self._render_cfd_bomba_completa(cv_b, 2, 2, Wb - 4, Hb - 4, op, nu, N, modo)

        if visao in ("ambos", "pas"):
            cv_p = self.canvas_cfd_pas
            Wp = cv_p.winfo_width()
            Hp = cv_p.winfo_height()
            if Wp >= 360 and Hp >= 220:
                cv_p.delete("all")
                self._render_cfd_cascata_pas(cv_p, 2, 2, Wp - 4, Hp - 4, op, sec_m, modo)

    def _render_cfd_bomba_completa(self, cv, x_box, y_box, w_box, h_box, op, nu, N, modo):
        draw_rounded_box(cv, x_box, y_box, x_box + w_box, y_box + h_box, radius=14, fill=self.c_card, outline=self.c_border, width=1.2)
        cv.create_text(
            x_box + 16, y_box + 18, anchor="w",
            text="1. CFD MERIDIONAL (BERNOULLI + EULER + EQUILÍBRIO RADIAL: SUCÇÃO → ROTOR → DIFUSOR → RECALQUE)",
            fill=self.c_blue, font=(self.f_ui, 9, "bold")
        )

        pad_l, pad_r, pad_t, pad_b = x_box + 26, x_box + w_box - 26, y_box + 42, y_box + h_box - 46
        dom_w = pad_r - pad_l
        dom_h = pad_b - pad_t
        cy_axis = pad_t + dom_h * 0.50

        r_pipe_px = dom_h * 0.34
        r_hub_px = r_pipe_px * nu

        def parede_ext(zn: float) -> float:
            if zn < 0.16:
                f = (0.16 - zn) / 0.16
                return r_pipe_px * (1.0 + 0.36 * (f ** 1.7))
            elif zn <= 0.76:
                return r_pipe_px
            else:
                f = (zn - 0.76) / 0.24
                return r_pipe_px * (1.0 + 0.14 * f)

        def cubo_int(zn: float) -> float:
            if zn < 0.18:
                return 0.0
            elif zn < 0.32:
                f = (zn - 0.18) / 0.14
                return r_hub_px * math.sqrt(max(0.0, 1.0 - (1.0 - f) ** 2))
            elif zn <= 0.74:
                return r_hub_px
            elif zn <= 0.86:
                f = (zn - 0.74) / 0.12
                return r_hub_px * (1.0 - 0.62 * f)
            else:
                return r_hub_px * 0.38

        # Grandezas físicas reais de referência
        De = float(self.vars["De"].get())
        A_ref = op["A_an"]
        Q_real = op["cm"] * A_ref
        cu2 = op["cu2_m"]
        p_in_abs = P_ATM + RHO * G * (op["hs"] - op["hps"])  # Pressão total na entrada [Pa]
        p_out_est = p_in_abs + RHO * G * op["H_real"]        # Pressão no recalque [Pa]

        # Limites físicos para a barra de cores
        p_min_kpa = (P_VAP - 1000.0) / 1000.0
        p_max_kpa = max(p_min_kpa + 10.0, (p_out_est + 0.15 * RHO * G * op["H_real"]) / 1000.0)
        v_max_abs = max(op["cm"] * 1.4, math.hypot(op["cm"], cu2) * 1.15)
        w_max_rel = max(op["w1_m"] * 1.15, op["cm"] * 1.4)

        nx_c, ny_c = 84, 42
        cw = dom_w / nx_c
        ch = dom_h / ny_c

        for ix in range(nx_c):
            zn = (ix + 0.5) / nx_c
            x0 = pad_l + ix * cw
            re_px = parede_ext(zn)
            ri_px = cubo_int(zn)

            # Área física local [m²] pela conservação da massa
            re_m = (re_px / r_pipe_px) * (De / 2.0)
            ri_m = (ri_px / r_pipe_px) * (De / 2.0)
            A_loc = max(0.05 * A_ref, math.pi * (re_m**2 - ri_m**2))
            cm_loc = Q_real / A_loc

            for iy in range(ny_c):
                y0 = pad_t + iy * ch
                yc = y0 + 0.5 * ch
                r_abs = abs(yc - cy_axis)

                if r_abs > re_px:
                    cor_bg = ("#0e1e36" if self.dark_mode else "#dbeafe") if zn < 0.16 else self.c_card
                    cv.create_rectangle(x0, y0, x0 + cw + 0.7, y0 + ch + 0.7, fill=cor_bg, outline="")
                    continue
                if r_abs < ri_px:
                    continue

                r_chan = (r_abs - ri_px) / max(1.0, re_px - ri_px)
                r_phys = ri_m + r_chan * (re_m - ri_m)

                # Perfil turbulento de camada limite (lei de potência 1/7)
                bl_factor = (min(1.0, 2.0 * r_chan) * min(1.0, 2.0 * (1.0 - r_chan))) ** 0.14
                bl_factor = 0.72 + 0.28 * bl_factor
                cm_cell = cm_loc * bl_factor

                # Evolução física do giro cu(z, r) - Vórtice livre (cu * r = cte)
                if zn < 0.35:
                    cu_cell = 0.0
                elif zn <= 0.47:
                    f_rot = (zn - 0.35) / 0.12
                    cu_cell = f_rot * cu2 * (op["Dm"] / max(0.05, 2.0 * r_phys))
                elif zn <= 0.55:
                    cu_cell = cu2 * (op["Dm"] / max(0.05, 2.0 * r_phys))
                elif zn <= 0.70:
                    f_est = (zn - 0.55) / 0.15
                    cu_cell = (1.0 - f_est) * cu2 * (op["Dm"] / max(0.05, 2.0 * r_phys))
                else:
                    cu_cell = 0.0

                u_cell = op["omega"] * r_phys
                c_abs = math.hypot(cm_cell, cu_cell)
                w_rel = math.hypot(cm_cell, max(0.0, u_cell - cu_cell))

                # Pressão estática real [Pa] via Bernoulli + Euler
                p_est = p_in_abs - 0.5 * RHO * (cm_cell ** 2)
                if zn >= 0.35:
                    if zn <= 0.47:
                        dp_euler = RHO * u_cell * cu_cell * op["eta_h"]
                        p_est += dp_euler - 0.5 * RHO * (cu_cell ** 2)
                    elif zn <= 0.70:
                        cu_ini = cu2 * (op["Dm"] / max(0.05, 2.0 * r_phys))
                        dp_euler = RHO * u_cell * cu_ini * op["eta_h"]
                        recup = 0.85 * 0.5 * RHO * max(0.0, cu_ini**2 - cu_cell**2)
                        p_est += dp_euler - 0.5 * RHO * (cu_ini ** 2) + recup
                    else:
                        cu_ini = cu2 * (op["Dm"] / max(0.05, 2.0 * r_phys))
                        dp_euler = RHO * u_cell * cu_ini * op["eta_h"]
                        p_est += dp_euler - 0.15 * 0.5 * RHO * (cu_ini ** 2)

                # Queda de pressão dinâmica local na entrada da pá (efeito de incidência / ponta)
                if 0.32 <= zn <= 0.38:
                    p_est -= 0.18 * op["sigma_thoma"] * RHO * G * op["H_real"] * (0.4 + 0.6 * r_chan)

                if modo == "pressao":
                    val = (p_est / 1000.0 - p_min_kpa) / (p_max_kpa - p_min_kpa)
                elif modo == "velocidade":
                    val = w_rel / w_max_rel
                else:
                    val = c_abs / v_max_abs

                cor = self._turbo_colormap(val)
                # Destaque visual de cavitação física real (p <= p_vapor)
                if modo == "pressao" and p_est <= P_VAP:
                    cor = "#f8fafc"
                cv.create_rectangle(x0, y0, x0 + cw + 0.7, y0 + ch + 0.7, fill=cor, outline="")

        def map_canal(zn: float, r_signed: float):
            xp = pad_l + zn * dom_w
            re = parede_ext(zn)
            ri = cubo_int(zn)
            sinal = 1.0 if r_signed >= 0 else -1.0
            yp = cy_axis + sinal * (ri + abs(r_signed) * (re - ri))
            return xp, yp

        for r_s in (-0.82, -0.50, 0.50, 0.82):
            pts_sl = [c for k in range(42) for c in map_canal(k / 41.0, r_s)]
            cv.create_line(pts_sl, fill="#f8fafc", width=0.9, dash=(4, 5))

        if self.cfd_vetores.get():
            for iz in range(13):
                zv = (iz + 0.5) / 13.0
                for rs in (-0.68, 0.68):
                    xa, ya = map_canal(max(0.0, zv - 0.018), rs)
                    xb, yb = map_canal(min(1.0, zv + 0.018), rs)
                    cv.create_line(xa, ya, xb, yb, fill="#0f172a", width=1.6, arrow=tk.LAST, arrowshape=(5, 6, 2.5))

        for p in self.cfd_particulas_bomba:
            if len(p["trail"]) >= 2:
                t_pts = [c for tz, tr in p["trail"] for c in map_canal(tz, tr)]
                if len(t_pts) >= 4:
                    cv.create_line(t_pts, fill="#e0f2fe", width=1.6)
            px, py = map_canal(p["z"], p["r"])
            cv.create_oval(px - 2.4, py - 2.4, px + 2.4, py + 2.4, fill="#ffffff", outline="#0f172a", width=1)

        pts_top, pts_bot = [], []
        for k in range(61):
            zk = k / 60.0
            xk = pad_l + zk * dom_w
            re = parede_ext(zk)
            pts_top.extend([xk, cy_axis - re])
            pts_bot.extend([xk, cy_axis + re])
        wall_col = "#e2e8f0" if self.dark_mode else "#334155"
        cv.create_line(pts_top, fill=wall_col, width=2.4)
        cv.create_line(pts_bot, fill=wall_col, width=2.4)

        pts_hub = [(pad_l + (0.18 + (k / 45.0) * 0.82) * dom_w, cy_axis - cubo_int(0.18 + (k / 45.0) * 0.82)) for k in range(46)]
        pts_hub += [(pad_l + (0.18 + (k / 45.0) * 0.82) * dom_w, cy_axis + cubo_int(0.18 + (k / 45.0) * 0.82)) for k in range(45, -1, -1)]
        cv.create_polygon([c for pt in pts_hub for c in pt], fill="#334155", outline="#cbd5e1", width=1.6)
        cv.create_line(pad_l, cy_axis, pad_r, cy_axis, fill="#38bdf8", width=1.1, dash=(7, 4))

        for sinal in (-1.0, 1.0):
            r1, r2, r3, r4 = map_canal(0.35, sinal * 0.02), map_canal(0.37, sinal * 0.98), map_canal(0.47, sinal * 0.98), map_canal(0.45, sinal * 0.02)
            cv.create_polygon([r1[0], r1[1], r2[0], r2[1], r3[0], r3[1], r4[0], r4[1]], fill="#1d4ed8", outline="#93c5fd", width=1.6)
            e1, e2, e3, e4 = map_canal(0.55, sinal * 0.02), map_canal(0.56, sinal * 0.98), map_canal(0.70, sinal * 0.98), map_canal(0.69, sinal * 0.02)
            cv.create_polygon([e1[0], e1[1], e2[0], e2[1], e3[0], e3[1], e4[0], e4[1]], fill="#475569", outline="#cbd5e1", width=1.4)

        cv.create_text(pad_l + dom_w * 0.08, cy_axis - r_pipe_px - 20, text="Sino de Sucção", fill=self.c_sub, font=(self.f_ui, 8, "bold"))
        cv.create_text(pad_l + dom_w * 0.25, cy_axis, text="Ogiva", fill="#f8fafc", font=(self.f_ui, 8, "bold"))
        cv.create_text(pad_l + dom_w * 0.41, cy_axis - r_pipe_px - 14, text=f"Rotor ({N} Pás)", fill=self.c_blue, font=(self.f_ui, 8, "bold"))
        cv.create_text(pad_l + dom_w * 0.63, cy_axis - r_pipe_px - 14, text="Estator / Difusor", fill=self.c_sub, font=(self.f_ui, 8, "bold"))
        cv.create_text(pad_l + dom_w * 0.88, cy_axis - r_pipe_px - 16, text=f"Recalque (+{op['H_real']:.2f} m)", fill=self.c_amber, font=(self.f_ui, 8, "bold"))

        cb_y = pad_b + 14
        cb_w = dom_w * 0.34
        cb_x0 = pad_l + 6
        for i in range(45):
            f0, f1 = i / 45.0, (i + 1) / 45.0
            cv.create_rectangle(cb_x0 + f0 * cb_w, cb_y, cb_x0 + f1 * cb_w, cb_y + 11, fill=self._turbo_colormap(f0), outline="")
        cv.create_rectangle(cb_x0, cb_y, cb_x0 + cb_w, cb_y + 11, outline=self.c_muted)

        if modo == "pressao":
            txt_min, txt_max = f"{p_min_kpa:.1f} kPa (abs)", f"{p_max_kpa:.1f} kPa (abs)"
        elif modo == "velocidade":
            txt_min, txt_max = "0.0 m/s", f"{w_max_rel:.1f} m/s (w)"
        else:
            txt_min, txt_max = "0.0 m/s", f"{v_max_abs:.1f} m/s (c)"

        cv.create_text(cb_x0, cb_y + 19, text=txt_min, anchor="w", fill=self.c_sub, font=(self.f_ui, 7, "bold"))
        cv.create_text(cb_x0 + cb_w, cb_y + 19, text=txt_max, anchor="e", fill=self.c_sub, font=(self.f_ui, 7, "bold"))

        st_txt = (
            f"✔ Sem Cavitação (Folga NPSH: +{op['margem_npsh']:.2f} m)   •   cm = {op['cm']:.2f} m/s   •   Empuxo: {op['F_axial_kN']:.1f} kN"
            if not op["cavitando"]
            else f"⚠ CAVITAÇÃO NA ENTRADA (Branco = p ≤ pv)  •  NPSHr={op['NPSHr']:.2f} m ≥ NPSHd={op['NPSHd']:.2f} m"
        )
        st_cor = self.c_green if not op["cavitando"] else self.c_red
        cv.create_text(pad_r, cb_y + 9, text=st_txt, anchor="e", fill=st_cor, font=(self.f_ui, 8, "bold"))

    def _render_cfd_cascata_pas(self, cv, x_box, y_box, w_box, h_box, op, sec_m, modo):
        draw_rounded_box(cv, x_box, y_box, x_box + w_box, y_box + h_box, radius=14, fill=self.c_card, outline=self.c_border, width=1.2)
        cv.create_text(
            x_box + 16, y_box + 18, anchor="w",
            text=f"2. CFD DA CASCATA (KUTTA-JOUKOWSKI + ESTEIRA DE LIEBLEIN: w₁ = {sec_m['w1']:.1f} → w₂ = {sec_m['w2']:.1f} m/s | D = {sec_m['d_lieblein']:.2f})",
            fill=self.c_blue, font=(self.f_ui, 9, "bold")
        )

        pad_l, pad_r, pad_t, pad_b = x_box + 26, x_box + w_box - 26, y_box + 42, y_box + h_box - 46
        dom_w = pad_r - pad_l
        dom_h = pad_b - pad_t

        b_pa = math.radians(min(75.0, max(10.0, sec_m["b_pa"])))
        cs = sec_m["cs"]
        d_lieb = sec_m["d_lieblein"]
        w1 = max(0.5, sec_m["w1"])
        w2 = max(0.5, sec_m["w2"])

        def linha_media_y(xn: float) -> float:
            y_in = 0.56
            deflexao = 0.22 * math.sin(math.pi * xn) + 0.14 * (xn - 0.5)
            return y_in - deflexao

        nx_c, ny_c = 76, 40
        cw = dom_w / nx_c
        ch = dom_h / ny_c

        for ix in range(nx_c):
            xn = (ix + 0.5) / nx_c
            x0 = pad_l + ix * cw
            ym = linha_media_y(xn)
            x_blade_loc = xn - 0.5

            for iy in range(ny_c):
                yn = (iy + 0.5) / ny_c
                y0 = pad_t + iy * ch
                dy_top = yn - (ym - 0.26)
                dy_bot = yn - (ym + 0.26)
                dy_min = dy_bot if abs(dy_bot) < abs(dy_top) else dy_top
                d_blade = abs(dy_min)
                sinal_lado = 1.0 if dy_min > 0 else -1.0

                # Distribuição de carregamento tipo aerofólio (pico perto do bordo de ataque)
                if -0.26 <= x_blade_loc <= 0.26:
                    uc = (x_blade_loc + 0.26) / 0.52
                    perfil_carga = 2.4 * math.sqrt(max(0.0, uc)) * ((1.0 - uc) ** 1.15)
                else:
                    perfil_carga = 0.0

                # Efeito de circulação decaindo transversalmente (Kutta-Joukowski)
                fator_y = math.exp(-((d_blade / 0.16) ** 2))
                delta_cp = 0.52 * min(1.6, max(0.15, cs)) * perfil_carga * fator_y * sinal_lado

                # Esteira viscosa atrás do bordo de fuga (x > 0.24) proporcional ao Fator de Lieblein D
                wake_loss = 0.0
                if x_blade_loc > 0.24:
                    dx_w = x_blade_loc - 0.24
                    larg_w = 0.035 + 0.18 * dx_w * max(0.4, d_lieb)
                    wake_loss = 0.38 * min(1.0, max(0.15, d_lieb)) * math.exp(-((d_blade / larg_w) ** 2)) * math.exp(-1.8 * dx_w)

                # Coeficiente de pressão Cp
                cp_base = 1.0 - (w2 / w1) ** 2
                cp_local = cp_base * xn + delta_cp - wake_loss

                if modo == "pressao":
                    val = 0.42 + 0.45 * cp_local
                elif modo == "velocidade":
                    # Bernoulli relativo: w/w1 = sqrt(1 - Cp)
                    w_ratio = math.sqrt(max(0.05, 1.0 - cp_local)) * (1.0 - 0.55 * wake_loss)
                    val = (w_ratio - 0.35) / 1.15
                else:
                    val = 0.30 + 0.52 * xn - 0.45 * delta_cp - 0.35 * wake_loss

                cor = self._turbo_colormap(val)
                if op["cavitando"] and modo == "pressao" and (-0.26 <= x_blade_loc <= 0.15) and sinal_lado < 0 and cp_local < -0.35 and d_blade < 0.09:
                    cor = "#f8fafc"

                cv.create_rectangle(x0, y0, x0 + cw + 0.7, y0 + ch + 0.7, fill=cor, outline="")

        for v_base in (0.14, 0.32, 0.50, 0.68, 0.86):
            pts_sl = []
            for k in range(38):
                uk = k / 37.0
                ym = linha_media_y(uk)
                yk = (v_base + (ym - 0.56)) % 1.0
                if pts_sl and abs(yk * dom_h + pad_t - pts_sl[-1]) > dom_h * 0.4:
                    if len(pts_sl) >= 4:
                        cv.create_line(pts_sl, fill="#f8fafc", width=0.9, dash=(4, 5))
                    pts_sl = []
                pts_sl.extend([pad_l + uk * dom_w, pad_t + yk * dom_h])
            if len(pts_sl) >= 4:
                cv.create_line(pts_sl, fill="#f8fafc", width=0.9, dash=(4, 5))

        if self.cfd_vetores.get():
            for ix in range(11):
                ux = (ix + 0.5) / 11.0
                ym_a = linha_media_y(max(0.0, ux - 0.02))
                ym_b = linha_media_y(min(1.0, ux + 0.02))
                dy_dx = (ym_b - ym_a) / 0.04
                for iy in range(6):
                    vy = (iy + 0.5) / 6.0
                    px = pad_l + ux * dom_w
                    py = pad_t + vy * dom_h
                    ang_v = math.atan2(dy_dx * dom_h, dom_w)
                    vx_p = 17.0 * math.cos(ang_v)
                    vy_p = 17.0 * math.sin(ang_v)
                    cv.create_line(px - vx_p * 0.5, py - vy_p * 0.5, px + vx_p * 0.5, py + vy_p * 0.5, fill="#0f172a", width=1.6, arrow=tk.LAST, arrowshape=(5, 6, 2.5))

        for p in self.cfd_particulas_pas:
            ym_p = linha_media_y(p["u"])
            yk = (p["v"] + (ym_p - 0.56)) % 1.0
            px = pad_l + p["u"] * dom_w
            py = pad_t + yk * dom_h
            if len(p["trail"]) >= 2:
                t_pts = []
                for tu, tv in p["trail"]:
                    tym = linha_media_y(tu)
                    tyk = (tv + (tym - 0.56)) % 1.0
                    if t_pts and abs(pad_t + tyk * dom_h - t_pts[-1]) > dom_h * 0.4:
                        t_pts = []
                    t_pts.extend([pad_l + tu * dom_w, pad_t + tyk * dom_h])
                if len(t_pts) >= 4:
                    cv.create_line(t_pts, fill="#e0f2fe", width=1.6)
            cv.create_oval(px - 2.4, py - 2.4, px + 2.4, py + 2.4, fill="#ffffff", outline="#0f172a", width=1)

        corda_px = min(dom_w * 0.36, 320.0)
        ang_vis = min(0.52, max(0.18, b_pa * 0.65))
        for y_frac in (0.30, 0.80):
            cx_b = pad_l + dom_w * 0.50
            cy_b = pad_t + dom_h * y_frac
            pts_sup, pts_inf = [], []
            for ic in range(29):
                uc = ic / 28.0
                s = uc - 0.5
                camber = YMAX_L * corda_px * (1.0 - (2.0 * s) ** 2)
                thick = 0.085 * corda_px * (
                    0.2969 * math.sqrt(max(0.0, uc)) - 0.126 * uc - 0.3516 * uc**2 + 0.2843 * uc**3 - 0.1015 * uc**4
                )
                for sign, lst in ((1.0, pts_sup), (-1.0, pts_inf)):
                    noff = camber + sign * thick
                    xr = s * corda_px * math.cos(ang_vis) - noff * math.sin(ang_vis)
                    yr = s * corda_px * math.sin(ang_vis) + noff * math.cos(ang_vis)
                    lst.append((cx_b + xr, cy_b - yr))
            poly_b = [c for p in (pts_sup + list(reversed(pts_inf))) for c in p]
            cv.create_polygon(poly_b, fill="#1e293b", outline="#f8fafc", width=2.0)
            cv.create_text(cx_b, cy_b - 24, text="Extradorso (Sucção / Baixa P)", fill="#38bdf8", font=(self.f_ui, 8, "bold"))
            cv.create_text(cx_b, cy_b + 24, text="Intradorso (Pressão / Empuxo)", fill="#fbbf24", font=(self.f_ui, 8, "bold"))

        cb_y = pad_b + 14
        cb_w = dom_w * 0.34
        cb_x0 = pad_l + 6
        for i in range(45):
            f0, f1 = i / 45.0, (i + 1) / 45.0
            cv.create_rectangle(cb_x0 + f0 * cb_w, cb_y, cb_x0 + f1 * cb_w, cb_y + 11, fill=self._turbo_colormap(f0), outline="")
        cv.create_rectangle(cb_x0, cb_y, cb_x0 + cb_w, cb_y + 11, outline=self.c_muted)
        cv.create_text(cb_x0, cb_y + 19, text="Cp mín (Sucção)", anchor="w", fill=self.c_sub, font=(self.f_ui, 7, "bold"))
        cv.create_text(cb_x0 + cb_w, cb_y + 19, text="Cp máx (+1.0)", anchor="e", fill=self.c_sub, font=(self.f_ui, 7, "bold"))

        cv.create_text(
            pad_r, cb_y + 9,
            text=f"De Haller w₂/w₁ = {op['de_haller']:.3f}   •   Lieblein D = {op['d_lieblein_m']:.3f}   •   Sustentação Cs = {sec_m['cs']:.3f}",
            anchor="e", fill=self.c_blue, font=(self.f_ui, 8, "bold")
        )

    def _3d_press(self, event):
        self._drag_last = (event.x, event.y)

    def _3d_drag(self, event):
        if self._drag_last:
            dx = (event.x - self._drag_last[0]) / UI_SCALE
            dy = (event.y - self._drag_last[1]) / UI_SCALE
            self.cam_yaw += dx * 0.008
            self.cam_pitch = min(1.45, max(-1.45, self.cam_pitch + dy * 0.008))
            self._drag_last = (event.x, event.y)
            self.desenhar_rotor_3d()
            if self._fs_canvas is not None and self._fs_canvas.winfo_exists():
                self.desenhar_rotor_3d(target_canvas=self._fs_canvas, apenas_modelo=True)

    def _3d_zoom(self, event):
        if event.delta > 0:
            self.cam_zoom = min(2.3, self.cam_zoom * 1.1)
        else:
            self.cam_zoom = max(0.45, self.cam_zoom / 1.1)
        self.desenhar_rotor_3d()
        if self._fs_canvas is not None and self._fs_canvas.winfo_exists():
            self.desenhar_rotor_3d(target_canvas=self._fs_canvas, apenas_modelo=True)

    def resetar_camera_3d(self):
        self.cam_yaw = -0.68
        self.cam_pitch = 0.36
        self.cam_zoom = 1.08
        self.spin_angle = 0.0
        self.desenhar_rotor_3d()
        if self._fs_canvas is not None and self._fs_canvas.winfo_exists():
            self.desenhar_rotor_3d(target_canvas=self._fs_canvas, apenas_modelo=True)

    def toggle_animacao_3d(self):
        self.animando_3d = not self.animando_3d
        if self.animando_3d:
            self.btn_anim_3d.configure(text="⏸ Pausar Rotação", bg="#dc2626")
            self._loop_animacao_3d()
        else:
            self.btn_anim_3d.configure(text="▶ Girar Rotor", bg="#059669")

    def _loop_animacao_3d(self):
        if not self.animando_3d:
            return
        n_rpm = float(self.vars["n"].get())
        self.spin_angle = (self.spin_angle + 0.045 * (n_rpm / 720.0)) % (2.0 * math.pi)
        self.desenhar_rotor_3d()
        if self._fs_canvas is not None and self._fs_canvas.winfo_exists():
            self.desenhar_rotor_3d(target_canvas=self._fs_canvas, apenas_modelo=True)
        self.after(24, self._loop_animacao_3d)

    def acao_dimensionar_henn(self):
        Q = float(self.vars["Q"].get())
        H = min(H_MAX_AXIAL, float(self.vars["H"].get()))
        self.vars["H"].set(round(H, 1))
        hs = float(self.vars["hs"].get())
        hps = float(self.vars["hps"].get())
        ot = sintetizar_projeto_henn(Q, H, hs, hps)
        if ot:
            for k, v in ot.items():
                self.vars[k].set(v)
            self.atualizar_tudo()
        else:
            messagebox.showwarning(
                "Sem Solução Axial",
                f"Nenhuma rotação atende simultaneamente nqA (450–1000), De Haller, H ≤ {H_MAX_AXIAL:.0f} m e NPSH disponível (aumente hs ou reduza H).",
            )

    def acao_aplicar_bep(self):
        h_ot = self.bep_atual["H_ot"]
        if h_ot > H_MAX_AXIAL:
            messagebox.showwarning(
                "Altura Fora da Faixa Axial",
                f"Com n = {self.vars['n'].get()} rpm e β₂ = {self.vars['b2'].get()}°, o BEP gera H = {h_ot:.2f} m (acima do limite prático de {H_MAX_AXIAL:.0f} m para bombas axiais).\n\nReduza a rotação n ou o ângulo β₂ primeiro.",
            )
            return
        self.vars["Q"].set(self.bep_atual["Q_ot"])
        self.vars["H"].set(h_ot)
        self.atualizar_tudo()

    def acao_restaurar(self):
        ot = sintetizar_projeto_henn(PADRAO["Q"], PADRAO["H"], PADRAO["hs"], PADRAO["hps"]) or PADRAO
        for k, v in ot.items():
            self.vars[k].set(v)
        self.atualizar_tudo()

    def atualizar_tudo(self):
        try:
            Q = float(self.vars["Q"].get())
            H = float(self.vars["H"].get())
            n = int(self.vars["n"].get())
            De = float(self.vars["De"].get())
            nu = float(self.vars["nu"].get())
            N = int(self.vars["N"].get())
            b1 = float(self.vars["b1"].get())
            b2 = float(self.vars["b2"].get())
            hs = float(self.vars["hs"].get())
            hps = float(self.vars["hps"].get())
        except Exception:
            return

        if H > H_MAX_AXIAL:
            H = H_MAX_AXIAL
            self.vars["H"].set(H_MAX_AXIAL)

        for sl in self.sliders.values():
            sl.redraw()

        nom = ponto_nominal(n, De, nu, N, b1, b2, hs, hps)
        res = calcular_operacao(Q, n, De, nu, N, b1, b2, nom, hs, hps)
        self.bep_atual = encontrar_melhor_QH_para_geometria(n, De, nu, N, b1, b2)

        sec_cubo = calcular_secao(nom["Di"], De, nu, n, N, nom)
        dh_cubo = sec_cubo["w2"] / max(0.1, sec_cubo["w1"])
        cubo_critico = (dh_cubo < 0.72) or (sec_cubo["d_lieblein"] > 0.60)

        altura_excessiva = res["H_real"] > H_MAX_AXIAL
        fora_axial = not (450.0 <= res["nqA"] <= 1000.0)
        fora_dh = res["de_haller"] < 0.72
        cavitando = res["cavitando"]

        if altura_excessiva:
            self.hud_state.update({
                "badge": "⚠ ALTURA > 15 m",
                "badge_col": self.c_red,
                "diag": f"H = {res['H_real']:.2f} m ultrapassa o limite axial de 15,0 m — Reduza n ou β₂.",
            })
        elif not res["valido"]:
            self.hud_state.update({
                "badge": "✖ FORA DA FAIXA",
                "badge_col": self.c_red,
                "diag": "Vazão fora da faixa operacional válida (até 1,3 × vazão nominal).",
            })
        elif cavitando:
            self.hud_state.update({
                "badge": "⚠ RISCO CAVITAÇÃO",
                "badge_col": self.c_red,
                "diag": f"NPSHr ({res['NPSHr']:.2f} m) ≥ NPSHd ({res['NPSHd']:.2f} m) • Aumente hs ou reduza a rotação n.",
            })
        elif fora_axial or fora_dh:
            self.hud_state.update({
                "badge": "⚠ REVISAR PROJETO",
                "badge_col": self.c_amber,
                "diag": f"nqA = {res['nqA']:.1f} (faixa 450–1000)  •  De Haller = {res['de_haller']:.2f}  •  Folga NPSH: +{res['margem_npsh']:.2f} m",
            })
        elif cubo_critico:
            self.hud_state.update({
                "badge": "⚠ CUBO CRÍTICO",
                "badge_col": self.c_amber,
                "diag": f"Seção média OK, mas cubo viola limite (DH={dh_cubo:.2f}, D={sec_cubo['d_lieblein']:.2f}) • Aumente ν.",
            })
        else:
            self.hud_state.update({
                "badge": "✔ PROJETO VÁLIDO",
                "badge_col": self.c_green,
                "diag": f"nqA = {res['nqA']:.1f}  •  De Haller = {res['de_haller']:.2f}  •  Lieblein D = {res['d_lieblein_m']:.2f}  •  Folga NPSH: +{res['margem_npsh']:.2f} m",
            })

        self.hud_state["bep"] = (
            f"BEP: Q={self.bep_atual['Q_ot']:.2f} m³/s • H={self.bep_atual['H_ot']:.2f} m • ηₜ={self.bep_atual['eta_ot']*100:.1f}%"
        )

        if res["valido"]:
            self.hud_state["eta_val"] = f"{res['eta_t']*100:.2f}%"
            self.hud_state["eta_pct"] = res["eta_t"]
            self.hud_state["eta_sub"] = f"ηh={res['eta_h']*100:.1f}% • ηv={res['eta_v']*100:.1f}% • ηm={res['eta_m']*100:.1f}%"
        else:
            self.hud_state["eta_val"] = "--"
            self.hud_state["eta_pct"] = 0.0
            self.hud_state["eta_sub"] = "Fora da faixa do modelo"

        self.hud_state["h_val"] = f"{res['H_real']:.2f} m"
        self.hud_state["h_pct"] = min(1.0, res["H_real"] / H_MAX_AXIAL)
        self.hud_state["h_err"] = altura_excessiva
        self.hud_state["h_sub"] = f"Euler: {res['H_euler']:.2f} m  •  Perdas: {res['H_perdas']:.2f} m"

        self.hud_state["pot_val"] = f"{res['P_eixo_kW']:.1f} kW"
        self.hud_state["pot_pct"] = min(1.0, res["P_eixo_kW"] / 600.0)
        self.hud_state["pot_sub"] = f"{res['P_eixo_kW']*1.3596:.0f} cv  •  Torque: {res['torque_kNm']:.2f} kN·m"

        self.hud_state["npsh_val"] = f"{res['margem_npsh']:+.2f} m"
        self.hud_state["npsh_pct"] = min(1.0, max(0.0, (res["margem_npsh"] + 2.0) / 10.0))
        self.hud_state["cav"] = cavitando
        self.hud_state["npsh_sub"] = f"NPSHr = {res['NPSHr']:.2f} m  |  NPSHd = {res['NPSHd']:.2f} m"

        self._desenhar_hud_telemetria()

        self._desenhar_curvas(Q, H, n, De, nu, N, b1, b2, hs, hps)
        self._desenhar_cad(res, De, N, n)
        self._atualizar_tabela(nom, De, nu, n, N)
        self._desenhar_diagrama_radial()
        self._desenhar_pa_inteira_anotada()
        self._atualizar_aba_fundamentos(nom["Qn"], H, n, De, nu, N, b1, b2, nom, res)
        self.desenhar_rotor_3d()
        self.desenhar_cfd()

    def _desenhar_curvas(self, Q_at, H_at, n, De, nu, N, b1, b2, hs, hps):
        cv = self.canvas_curvas
        cv.delete("all")
        W = cv.winfo_width()
        H = cv.winfo_height()
        if W < 250 or H < 200:
            return

        pad_l, pad_r, pad_t, pad_b = 78, 36, 54, 56
        gw = W - pad_l - pad_r
        gh = H - pad_t - pad_b

        cv.create_text(
            pad_l,
            20,
            anchor="w",
            text="CURVA CARACTERÍSTICA DE RENDIMENTO GLOBAL — ηₜ (%) × VAZÃO Q (m³/s)",
            fill=self.c_text,
            font=(self.f_ui, 10, "bold"),
        )

        lx = W - pad_r
        cv.create_text(lx, 20, text="● BEP Ótimo", anchor="e", fill=self.c_purple, font=(self.f_ui, 9, "bold"))
        cv.create_text(lx - 115, 20, text="● Ponto Atual", anchor="e", fill=self.c_green, font=(self.f_ui, 9, "bold"))
        cv.create_text(lx - 230, 20, text="━ Rendimento ηₜ(Q)", anchor="e", fill=self.c_blue, font=(self.f_ui, 9, "bold"))

        draw_rounded_box(cv, pad_l, pad_t, pad_l + gw, pad_t + gh, radius=14, fill=self.c_canvas_inner, outline=self.c_border, width=1.1)

        nom = ponto_nominal(n, De, nu, N, b1, b2, hs, hps)
        res_at = calcular_operacao(Q_at, n, De, nu, N, b1, b2, nom, hs, hps)
        q_min, q_max = 0.20, 6.00

        for i in range(1, 5):
            y = pad_t + (i / 5.0) * gh
            cv.create_line(pad_l + 8, y, pad_l + gw - 8, y, fill=self.c_grid, width=1, dash=(3, 4))

        for i in range(6):
            y = pad_t + (i / 5.0) * gh
            eta_tick = 100 - i * 20
            cv.create_text(pad_l - 12, y, text=f"{eta_tick}%", anchor="e", fill=self.c_blue, font=(self.f_ui, 9, "bold"))

        cv.create_text(
            22, pad_t + gh / 2, text="Rendimento Global ηₜ [%]", angle=90, fill=self.c_blue, font=(self.f_ui, 10, "bold")
        )

        for i in range(1, 6):
            x = pad_l + (i / 6.0) * gw
            cv.create_line(x, pad_t + 8, x, pad_t + gh - 8, fill=self.c_grid, width=1, dash=(3, 4))

        for i in range(7):
            qv = q_min + (i / 6.0) * (q_max - q_min)
            x = pad_l + (i / 6.0) * gw
            cv.create_text(x, pad_t + gh + 18, text=f"{qv:.2f}", fill=self.c_sub, font=(self.f_ui, 9, "bold"))

        cv.create_text(
            pad_l + gw / 2, H - 14, text="Vazão Volumétrica Q [m³/s]", fill=self.c_text, font=(self.f_ui, 10, "bold")
        )

        pts_eta = []
        n_pts = 110
        for i in range(n_pts):
            qv = q_min + (i / (n_pts - 1)) * (q_max - q_min)
            r = calcular_operacao(qv, n, De, nu, N, b1, b2, nom, hs, hps)
            if not r["valido"]:
                continue
            x = pad_l + ((qv - q_min) / (q_max - q_min)) * gw
            y_eta = pad_t + gh - (min(100.0, max(0.0, r["eta_t"] * 100.0)) / 100.0) * gh
            pts_eta.extend([x, y_eta])

        if len(pts_eta) >= 4:
            cv.create_line(pts_eta, fill=self.c_blue, width=3.5, smooth=True)

        x_at = pad_l + ((min(q_max, max(q_min, Q_at)) - q_min) / (q_max - q_min)) * gw
        if res_at["valido"]:
            y_at_eta = pad_t + gh - (min(100.0, max(0.0, res_at["eta_t"] * 100.0)) / 100.0) * gh
            cv.create_line(x_at, pad_t + 6, x_at, pad_t + gh - 6, fill=self.c_green, width=1.4, dash=(4, 4))
            cv.create_oval(x_at - 6, y_at_eta - 6, x_at + 6, y_at_eta + 6, fill=self.c_green, outline="#ffffff", width=2)
            align_at = "e" if x_at > (pad_l + gw * 0.72) else "w"
            dx_at = -10 if align_at == "e" else 10
            cv.create_text(
                x_at + dx_at, y_at_eta + 18,
                text=f"Atual: Q={Q_at:.2f} m³/s | ηₜ={res_at['eta_t']*100:.1f}% | H={res_at['H_real']:.2f} m",
                anchor=align_at, fill=self.c_green, font=(self.f_ui, 9, "bold")
            )

        q_ot = self.bep_atual["Q_ot"]
        h_ot = self.bep_atual["H_ot"]
        x_ot = pad_l + ((min(q_max, max(q_min, q_ot)) - q_min) / (q_max - q_min)) * gw
        y_ot_eta = pad_t + gh - (min(100.0, max(0.0, self.bep_atual["eta_ot"] * 100.0)) / 100.0) * gh

        cv.create_oval(x_ot - 6.5, y_ot_eta - 6.5, x_ot + 6.5, y_ot_eta + 6.5, fill=self.c_purple, outline="#ffffff", width=2)
        align_ot = "e" if x_ot > (pad_l + gw * 0.72) else "w"
        dx_ot = -10 if align_ot == "e" else 10
        cv.create_text(
            x_ot + dx_ot,
            max(pad_t + 18, y_ot_eta - 16),
            text=f"BEP: Q={q_ot:.2f} m³/s | ηₜ={self.bep_atual['eta_ot']*100:.1f}% | H={h_ot:.2f} m",
            anchor=align_ot,
            fill=self.c_purple,
            font=(self.f_ui, 9, "bold"),
        )

    def _desenhar_cad(self, res, De, N, n):
        cv = self.canvas_cad
        cv.delete("all")
        W = cv.winfo_width()
        H = cv.winfo_height()
        if W < 250 or H < 200:
            return

        pad_l, pad_t, pad_b = 70, 50, 55
        area_w = W * 0.44
        area_h = H - pad_t - pad_b

        cv.create_text(
            pad_l + area_w / 2,
            20,
            text=f"TRIÂNGULOS DE VELOCIDADES NO DIÂMETRO MÉDIO (Dm = {res['Dm']*1000:.0f} mm)",
            fill=self.c_blue,
            font=(self.f_ui, 9, "bold"),
        )
        draw_rounded_box(cv, pad_l, pad_t, pad_l + area_w, pad_t + area_h, radius=14, outline=self.c_border, fill=self.c_canvas_inner, width=1.1)

        v_max_x = max(35.0, math.ceil(res["u_m"] / 5.0) * 5.0 + 5.0)
        v_max_y = max(15.0, math.ceil(res["cm"] / 5.0) * 5.0 + 5.0)

        for i in range(6):
            y = pad_t + (i / 5.0) * area_h
            vy = v_max_y * (1.0 - i / 5.0)
            if 0 < i < 5:
                cv.create_line(pad_l + 8, y, pad_l + area_w - 8, y, fill=self.c_grid, dash=(3, 4))
            cv.create_text(pad_l - 8, y, text=f"{vy:.1f}", anchor="e", fill=self.c_sub, font=(self.f_ui, 8))

            x = pad_l + (i / 5.0) * area_w
            vx = v_max_x * (i / 5.0)
            if 0 < i < 5:
                cv.create_line(x, pad_t + 8, x, pad_t + area_h - 8, fill=self.c_grid, dash=(3, 4))
            cv.create_text(x, pad_t + area_h + 15, text=f"{vx:.1f}", fill=self.c_sub, font=(self.f_ui, 8))

        cv.create_text(
            20, pad_t + area_h / 2, text="Eixo Y: Velocidade Meridiana cm [m/s]", angle=90, fill=self.c_text, font=(self.f_ui, 9, "bold")
        )
        cv.create_text(
            pad_l + area_w / 2, H - 15, text="Eixo X: Velocidade Tangencial u e cu [m/s]", fill=self.c_text, font=(self.f_ui, 9, "bold")
        )

        x0 = pad_l + 10
        y0 = pad_t + area_h - 10
        xu = pad_l + (res["u_m"] / v_max_x) * area_w
        xcu2 = pad_l + (res["cu2_m"] / v_max_x) * area_w
        ycm = pad_t + area_h - (res["cm"] / v_max_y) * area_h

        cv.create_line(x0, y0, xu, y0, fill=self.c_text, width=3, arrow=tk.LAST)
        cv.create_text((x0 + xu) / 2, y0 - 12, text=f"u = {res['u_m']:.1f} m/s", fill=self.c_text, font=(self.f_ui, 9, "bold"))

        cv.create_line(x0, y0, x0, ycm, fill=self.c_blue, width=3, arrow=tk.LAST)
        cv.create_text(x0 + 8, (y0 + ycm) / 2, text=f"c₁={res['cm']:.1f}", anchor="w", fill=self.c_blue, font=(self.f_ui, 9, "bold"))

        cv.create_line(xu, y0, x0, ycm, fill=self.c_green, width=2, dash=(4, 3), arrow=tk.LAST)

        cv.create_line(x0, y0, xcu2, ycm, fill=self.c_red, width=3, arrow=tk.LAST)
        cv.create_text(xcu2 + 8, ycm, text=f"c₂ (α₂={res['alpha2_m']:.1f}°)", anchor="w", fill=self.c_red, font=(self.f_ui, 9, "bold"))

        cv.create_line(xu, y0, xcu2, ycm, fill=self.c_amber, width=2.5, arrow=tk.LAST)

        cx2 = W * 0.75
        cy2 = H * 0.52
        r_ext_px = min(W * 0.19, H * 0.36)
        r_int_px = r_ext_px * (res["Di"] / De)
        r_med_px = r_ext_px * (res["Dm"] / De)
        r_cas_px = r_ext_px * 1.06

        cv.create_text(
            cx2,
            20,
            text=f"VISTA FRONTAL 2D DO ROTOR ({N} PÁS • {n} rpm)",
            fill=self.c_blue,
            font=(self.f_ui, 9, "bold"),
        )

        cv.create_oval(
            cx2 - r_cas_px, cy2 - r_cas_px, cx2 + r_cas_px, cy2 + r_cas_px,
            fill="#1e293b" if self.dark_mode else "#cbd5e1", outline=self.c_sub, width=2.0
        )
        cv.create_oval(
            cx2 - r_ext_px * 1.015, cy2 - r_ext_px * 1.015, cx2 + r_ext_px * 1.015, cy2 + r_ext_px * 1.015,
            fill=self.c_canvas_inner, outline=self.c_blue, width=1.2, dash=(4, 3)
        )

        cv.create_oval(
            cx2 - r_med_px, cy2 - r_med_px, cx2 + r_med_px, cy2 + r_med_px,
            outline=self.c_muted, width=1.1, dash=(3, 4)
        )

        for k in range(N):
            ang0 = k * (2.0 * math.pi / N) - math.pi / 2.0
            pts_le = []
            pts_te = []
            n_sub = 12
            for s in range(n_sub + 1):
                f = s / n_sub
                r_loc = r_int_px + f * (r_ext_px - r_int_px)
                sweep = 0.24 * math.sin(f * math.pi * 0.7)
                half_w = (0.34 - 0.08 * f) * (5.0 / max(N, 3))
                a_le = ang0 + sweep - half_w
                a_te = ang0 + sweep + half_w
                pts_le.append((cx2 + r_loc * math.cos(a_le), cy2 + r_loc * math.sin(a_le)))
                pts_te.append((cx2 + r_loc * math.cos(a_te), cy2 + r_loc * math.sin(a_te)))

            poly_pa = [c for pt in (pts_le + list(reversed(pts_te))) for c in pt]
            cv.create_polygon(poly_pa, fill="#0a84ff", outline="#93c5fd", width=1.4, smooth=True)

            le_coords = [c for pt in pts_le for c in pt]
            cv.create_line(le_coords, fill="#38bdf8", width=2.0, smooth=True)

        cv.create_oval(
            cx2 - r_int_px, cy2 - r_int_px, cx2 + r_int_px, cy2 + r_int_px,
            fill="#334155" if self.dark_mode else "#94a3b8", outline=self.c_text, width=2.0
        )
        cv.create_oval(
            cx2 - r_int_px * 0.84, cy2 - r_int_px * 0.84, cx2 + r_int_px * 0.84, cy2 + r_int_px * 0.84,
            fill="#475569" if self.dark_mode else "#cbd5e1", outline="#94a3b8", width=1.2
        )
        r_shaft = r_int_px * 0.36
        cv.create_oval(
            cx2 - r_shaft, cy2 - r_shaft, cx2 + r_shaft, cy2 + r_shaft,
            fill=self.c_bg, outline=self.c_blue, width=1.6
        )
        kw = r_shaft * 0.32
        cv.create_rectangle(
            cx2 - kw, cy2 - r_shaft - kw * 0.65, cx2 + kw, cy2 - r_shaft + kw * 0.3,
            fill=self.c_text, outline=self.c_bg, width=1.0
        )

        cv.create_line(cx2 - r_cas_px - 12, cy2, cx2 + r_cas_px + 12, cy2, fill=self.c_muted, width=1, dash=(8, 3, 2, 3))
        cv.create_line(cx2, cy2 - r_cas_px - 12, cx2, cy2 + r_cas_px + 12, fill=self.c_muted, width=1, dash=(8, 3, 2, 3))

        r_arc = r_cas_px + 14
        pts_rot = []
        for i in range(13):
            a = math.radians(-125 + i * 4.5)
            pts_rot.extend([cx2 + r_arc * math.cos(a), cy2 + r_arc * math.sin(a)])
        cv.create_line(pts_rot, fill=self.c_green, width=2.2, arrow=tk.LAST)
        cv.create_text(
            cx2 - r_arc * 0.72, cy2 - r_arc * 0.80,
            text=f"ω ({n} rpm)", fill=self.c_green, font=(self.f_ui, 8, "bold")
        )

        cv.create_text(
            cx2, cy2 + r_cas_px + 20,
            text=f"Dₑ = {De*1000:.0f} mm   •   Dᵢ = {res['Di']*1000:.0f} mm   •   Folga ponta s = {res['s_folga']*1000:.2f} mm",
            fill=self.c_sub, font=(self.f_ui, 8, "bold"),
        )

    def _atualizar_tabela(self, res, De, nu, n, N):
        idx_anterior = self.estacao_selecionada_idx
        for row in self.tree.get_children():
            self.tree.delete(row)

        Di = res["Di"]
        itens = []
        for i in range(7):
            D = Di + (i / 6.0) * (De - Di)
            nome = "Cubo (1)" if i == 0 else ("Ponta (7)" if i == 6 else ("Média (4)" if i == 3 else f"Estação {i+1}"))
            s = calcular_secao(D, De, nu, n, N, res)
            iid = self.tree.insert(
                "",
                "end",
                values=(
                    nome,
                    f"{D*1000:.0f}",
                    f"{s['u']:.2f}",
                    f"{s['dcu']:.2f}",
                    f"{s['b1']:.2f}",
                    f"{s['b2']:.2f}",
                    f"{s['a2']:.2f}",
                    f"{s['corda']*1000:.1f}",
                    f"{s['espessura']*1000:.1f}",
                    f"{s['lt']:.2f}",
                    f"{s['cs']:.3f}",
                    f"{s['b_inf']:.2f}",
                    f"{s['ataque']:+.2f}",
                    f"{s['b_pa']:.2f}",
                ),
            )
            itens.append(iid)

        if 0 <= idx_anterior < len(itens):
            self.tree.selection_set(itens[idx_anterior])

    def desenhar_rotor_3d(self, target_canvas=None, apenas_modelo=False):
        cv = target_canvas if target_canvas is not None else self.canvas_3d
        cv.delete("all")
        W = cv.winfo_width()
        H = cv.winfo_height()
        if W < 200 or H < 200:
            return

        De = float(self.vars["De"].get())
        nu = float(self.vars["nu"].get())
        N = int(self.vars["N"].get())
        n = int(self.vars["n"].get())
        b1 = float(self.vars["b1"].get())
        b2 = float(self.vars["b2"].get())
        res = ponto_nominal(n, De, nu, N, b1, b2)

        R_ext = De / 2.0
        R_hub = res["Di"] / 2.0
        L_hub = R_ext * 0.88
        cx_s = W * 0.50
        cy_s = H * 0.50
        escala = min(W, H) * 0.68 * self.cam_zoom / max(De, 0.2)

        cyw, syw = math.cos(self.cam_yaw), math.sin(self.cam_yaw)
        cpt, spt = math.cos(self.cam_pitch), math.sin(self.cam_pitch)
        d_cam = De * 3.8

        def proj(x, y, z):
            x1 = x * cyw + z * syw
            z1 = -x * syw + z * cyw
            y2 = y * cpt - z1 * spt
            z2 = y * spt + z1 * cpt
            f = d_cam / max(0.3, d_cam - z2)
            return cx_s + x1 * escala * f, cy_s - y2 * escala * f, z2

        lx, ly, lz = 0.42, 0.72, 0.55
        ln = math.sqrt(lx**2 + ly**2 + lz**2)
        lx, ly, lz = lx / ln, ly / ln, lz / ln

        vx_c, vy_c, vz_c = 0.0, 0.0, 1.0
        hx, hy, hz = lx + vx_c, ly + vy_c, lz + vz_c
        hn = math.sqrt(hx**2 + hy**2 + hz**2)
        hx, hy, hz = hx / hn, hy / hn, hz / hn

        def rot_cam_normal(nx, ny, nz):
            nx1 = nx * cyw + nz * syw
            nz1 = -nx * syw + nz * cyw
            ny2 = ny * cpt - nz1 * spt
            nz2 = ny * spt + nz1 * cpt
            return nx1, ny2, nz2

        def shade_color(base_rgb, nx, ny, nz, spec_pow=28.0, spec_str=0.45):
            rnx, rny, rnz = rot_cam_normal(nx, ny, nz)
            diff = abs(rnx * lx + rny * ly + rnz * lz)
            spec = max(0.0, abs(rnx * hx + rny * hy + rnz * hz)) ** spec_pow
            inten = min(1.0, 0.24 + 0.70 * diff)
            r = int(min(255, base_rgb[0] * inten + 255 * spec_str * spec))
            g = int(min(255, base_rgb[1] * inten + 255 * spec_str * spec))
            b = int(min(255, base_rgb[2] * inten + 255 * spec_str * spec))
            return f"#{r:02x}{g:02x}{b:02x}"

        faces = []

        def add_quad(p0, p1, p2, p3, base_rgb, outline_col="", spec_pow=28.0, spec_str=0.45):
            q0 = proj(*p0)
            q1 = proj(*p1)
            q2 = proj(*p2)
            q3 = proj(*p3)
            z_avg = (q0[2] + q1[2] + q2[2] + q3[2]) / 4.0
            ux, uy, uz = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
            vx, vy, vz = p3[0] - p0[0], p3[1] - p0[1], p3[2] - p0[2]
            nx = uy * vz - uz * vy
            ny = uz * vx - ux * vz
            nz = ux * vy - uy * vx
            nl = math.sqrt(nx**2 + ny**2 + nz**2)
            if nl < 1e-9:
                return
            nx, ny, nz = nx / nl, ny / nl, nz / nl
            fill = shade_color(base_rgb, nx, ny, nz, spec_pow, spec_str)
            out = outline_col if outline_col else fill
            faces.append((z_avg, [q0[0], q0[1], q1[0], q1[1], q2[0], q2[1], q3[0], q3[1]], fill, out))

        mesh_col = "#38bdf8" if self.mostrar_malha_3d.get() else ""
        n_theta = 24
        z_hub_a, z_hub_b = -L_hub * 0.5, L_hub * 0.5
        hub_rgb = (105, 118, 138)
        for i in range(n_theta):
            a0 = (i / n_theta) * 2.0 * math.pi + self.spin_angle
            a1 = ((i + 1) / n_theta) * 2.0 * math.pi + self.spin_angle
            x0, y0 = R_hub * math.cos(a0), R_hub * math.sin(a0)
            x1, y1 = R_hub * math.cos(a1), R_hub * math.sin(a1)
            add_quad((x0, y0, z_hub_a), (x1, y1, z_hub_a), (x1, y1, z_hub_b), (x0, y0, z_hub_b), hub_rgb, mesh_col, 24.0, 0.35)

        n_og_z = 5
        z_nose_len = L_hub * 0.42
        for iz in range(n_og_z):
            t0, t1 = iz / n_og_z, (iz + 1) / n_og_z
            r0 = R_hub * math.sqrt(max(0.0, 1.0 - t0**2))
            r1 = R_hub * math.sqrt(max(0.0, 1.0 - t1**2))
            z0 = z_hub_b + t0 * z_nose_len
            z1 = z_hub_b + t1 * z_nose_len
            for i in range(n_theta):
                a0 = (i / n_theta) * 2.0 * math.pi + self.spin_angle
                a1 = ((i + 1) / n_theta) * 2.0 * math.pi + self.spin_angle
                p0 = (r0 * math.cos(a0), r0 * math.sin(a0), z0)
                p1 = (r0 * math.cos(a1), r0 * math.sin(a1), z0)
                p2 = (r1 * math.cos(a1), r1 * math.sin(a1), z1)
                p3 = (r1 * math.cos(a0), r1 * math.sin(a0), z1)
                add_quad(p0, p1, p2, p3, hub_rgb, mesh_col, 26.0, 0.40)

        for i in range(n_theta):
            a0 = (i / n_theta) * 2.0 * math.pi + self.spin_angle
            a1 = ((i + 1) / n_theta) * 2.0 * math.pi + self.spin_angle
            add_quad(
                (0.0, 0.0, z_hub_a),
                (R_hub * math.cos(a0), R_hub * math.sin(a0), z_hub_a),
                (R_hub * math.cos(a1), R_hub * math.sin(a1), z_hub_a),
                (0.0, 0.0, z_hub_a),
                (82, 92, 108),
                mesh_col,
            )

        blade_rgb = (24, 138, 224)
        n_rad = 8
        n_ch = 10
        estacoes_3d = []
        for ir in range(n_rad + 1):
            frac = ir / n_rad
            r_loc = R_hub + frac * (R_ext * 0.992 - R_hub)
            sec = calcular_secao(2.0 * r_loc, De, nu, n, N, res)
            corda = min(sec["corda"], L_hub * 1.15)
            beta = math.radians(min(72.0, max(12.0, sec["b_pa"])))
            t_max = sec["espessura"]

            pts_u, pts_l = [], []
            for ic in range(n_ch + 1):
                uc = ic / n_ch
                s = (uc - 0.5) * corda
                camber = YMAX_L * corda * (1.0 - (2.0 * (uc - 0.5)) ** 2)
                thick = t_max * 0.55 * (
                    0.2969 * math.sqrt(max(0.0, uc)) - 0.126 * uc - 0.3516 * uc**2 + 0.2843 * uc**3 - 0.1015 * uc**4
                )
                for sign, lst in ((1.0, pts_u), (-1.0, pts_l)):
                    n_off = camber + sign * thick
                    tang = s * math.cos(beta) - n_off * math.sin(beta)
                    ax = s * math.sin(beta) + n_off * math.cos(beta)
                    ang_pt = tang / max(r_loc, 0.05)
                    lst.append((r_loc, ang_pt, ax))
            estacoes_3d.append((pts_u, pts_l))

        for k in range(N):
            phi_b = k * (2.0 * math.pi / N) + self.spin_angle
            for ir in range(n_rad):
                u0, l0 = estacoes_3d[ir]
                u1, l1 = estacoes_3d[ir + 1]
                for ic in range(n_ch):
                    for pts_a, pts_b in ((u0, u1), (l0, l1)):
                        p0 = (pts_a[ic][0] * math.cos(phi_b + pts_a[ic][1]), pts_a[ic][0] * math.sin(phi_b + pts_a[ic][1]), pts_a[ic][2])
                        p1 = (pts_a[ic + 1][0] * math.cos(phi_b + pts_a[ic + 1][1]), pts_a[ic + 1][0] * math.sin(phi_b + pts_a[ic + 1][1]), pts_a[ic + 1][2])
                        p2 = (pts_b[ic + 1][0] * math.cos(phi_b + pts_b[ic + 1][1]), pts_b[ic + 1][0] * math.sin(phi_b + pts_b[ic + 1][1]), pts_b[ic + 1][2])
                        p3 = (pts_b[ic][0] * math.cos(phi_b + pts_b[ic][1]), pts_b[ic][0] * math.sin(phi_b + pts_b[ic][1]), pts_b[ic][2])
                        add_quad(p0, p1, p2, p3, blade_rgb, mesh_col, 38.0, 0.62)

        faces.sort(key=lambda f: f[0])
        for _, poly, fill, out in faces:
            cv.create_polygon(poly, fill=fill, outline=out, width=0.5 if self.mostrar_malha_3d.get() else 0.3)

        if self.mostrar_carcaca_3d.get():
            r_sh = R_ext * 1.035
            z_sh_a, z_sh_b = -L_hub * 0.44, L_hub * 0.44
            ring_col = "#38bdf8" if self.dark_mode else "#0284c7"
            for z_r in (z_sh_a, z_sh_b):
                pts_ring = [c for i in range(41) for c in proj(r_sh * math.cos(i / 40.0 * 2.0 * math.pi), r_sh * math.sin(i / 40.0 * 2.0 * math.pi), z_r)[:2]]
                cv.create_line(pts_ring, fill=ring_col, width=1.6, dash=(6, 4))
            for i in range(8):
                a = i * math.pi / 4.0
                pa = proj(r_sh * math.cos(a), r_sh * math.sin(a), z_sh_a)
                pb = proj(r_sh * math.cos(a), r_sh * math.sin(a), z_sh_b)
                cv.create_line(pa[0], pa[1], pb[0], pb[1], fill=ring_col, width=1.0, dash=(3, 5))

        if not apenas_modelo:
            o = proj(0, 0, -L_hub * 0.5)
            az = proj(0, 0, L_hub * 1.25)
            cv.create_line(o[0], o[1], az[0], az[1], fill=self.c_green, width=2.2, arrow=tk.LAST)
            cv.create_text(az[0] + 10, az[1], text="Fluxo (Z)", fill=self.c_green, anchor="w", font=(self.f_ui, 9, "bold"))

            cv.create_text(
                W - 18,
                H - 18,
                text=f"Dₑ={De*1000:.0f} mm  •  Dᵢ={res['Di']*1000:.0f} mm  •  {N} Pás  •  Göttingen 428  •  De Haller={res['de_haller']:.2f}  •  Empuxo={res['F_axial_kN']:.1f} kN",
                anchor="e",
                fill=self.c_sub,
                font=(self.f_ui, 9, "bold"),
            )


if __name__ == "__main__":
    app = HydroAxialWorkbenchApp()
    app.mainloop()