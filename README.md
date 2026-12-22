# hydrostudio
Python hydrodynamic design workbench for axial and radial centrifugal pumps featuring an integrated launcher, performance curves (H, η, P, NPSH), velocity triangles, 3D rotor visualization, 2D CFD simulation, and OpenFOAM case export.


Upload inicial dos 3 módulos principais do projeto HydroStudio — Bancada de Projeto Hidrodinâmico em Python (Tkinter + Pillow opcional para anti-aliasing HiDPI):

1. interface.py (HydroLauncher):
- Tela inicial de seleção com cards interativos e ilustrações vetoriais para abrir diretamente a bancada de Bomba Axial ou Bomba Centrífuga.

2. hydro_axial.py (HYDROAXIAL v2.2):
- Dimensionamento de bombas axiais puras (nqA 450–1000, H <= 15 m) baseado em Henn, Pfleiderer & Petermann, Stepanoff, Gülich, De Haller, Lieblein e Cordier.
- Curva característica de rendimento global (ηt x Q) com identificação e aplicação do ponto ótimo (BEP).
- Triângulos de velocidades, vista frontal 2D do rotor e análise de 7 estações radiais com aerofólio Göttingen 428.
- Memorial de cálculo passo a passo, modelo 3D interativo com iluminação e tela cheia, solver CFD 2D (meridional e cascata) e exportação de caso completo para OpenFOAM (simpleFoam + MRF + kOmegaSST).

3. hydro_centrifuga.py (HYDROCENTRIFUGA v4.0):
- Dimensionamento de bombas centrífugas radiais com voluta utilizando fator de bloqueio das pás, escorregamento de Wiesner (1967), número de pás de Pfleiderer, atrito de disco de Daily & Nece (1960), cavitação de Thoma/Stepanoff e perdas em vazões parciais.
- HUD explicativo com selos de status, dicas interativas (tooltips) e botão de aplicação do BEP.
- Curvas características de Altura H(Q), Rendimento ηt(Q), Potência P(Q) e Cavitação NPSHr(Q) vs NPSHd.
- Triângulo de velocidades na saída, tabela de estações radiais com corte meridiano do rotor fechado, memorial de cálculo, rotor radial 3D interativo, CFD 2D na voluta e exportação para OpenFOAM.

Como executar:
- Execute `python interface.py` para abrir o seletor principal (mantenha os 3 arquivos na mesma pasta).
- Dependência opcional: `pip install pillow` para renderização anti-serrilhada.
