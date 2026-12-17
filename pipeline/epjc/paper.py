"""Generate the standalone paper note from verified full-flavour tables."""
import csv
import subprocess
from pathlib import Path

LABEL = {'421':r'$D^0$', '4122':r'$\Lambda_c^+$',
         '521':r'$B^+$', '5122':r'$\Lambda_b^0$'}


def value(row, key):
    if row[key+'_status'] != 'valid':
        raise ValueError('Missing uncertainty for summary table: '+key)
    return r'$%.5f\pm %.5f$' % (float(row[key]), float(row[key+'_se']))


def table(header, rows):
    lines = [r'\begin{center}\small\setlength{\tabcolsep}{4pt}',
             r'\begin{tabular}{'+'l'*len(header)+r'}\toprule',
             ' & '.join(header)+r'\\\midrule']
    lines.extend(' & '.join(row)+r'\\' for row in rows)
    return '\n'.join(lines+[r'\bottomrule\end{tabular}\end{center}'])


def build(directory):
    root = Path(directory)

    def read(name):
        with (root/'tables'/(name+'.csv')).open() as stream:
            return list(csv.DictReader(stream))

    closure = read('closure')
    integrated = [r for r in closure if r['class_id']=='0']
    corrections = read('corrections')
    ratios = read('ratios')
    if (len(closure), len(integrated), len(corrections), len(ratios)) != (144,12,72,4320):
        raise ValueError('Incomplete EPJC tables')
    minimum = min(float(r['epsilon_simultaneous_lower95']) for r in closure)
    lambdas = [r for r in ratios if r['class_id']=='0' and
               abs(int(r['os_lambda_pdg'])) in (4122,5122)]
    if minimum <= 0 or len(lambdas)!=6 or any(float(r['K_corrected'])<=1 for r in lambdas):
        raise ValueError('Reassess the conclusions before producing paper text')
    text = r"""We summed the signed balancing yields over eligible open-heavy species,
including excited states and mixed charm--beauty hadrons in each applicable
flavour sector. We count each hadron once per sector. The deficit
$\epsilon_t=1-\sum_a Y_{t,a}$ is positive in all 144 tune, trigger and
multiplicity selections. The smallest simultaneous lower bound is
""" + f'{minimum:.4f}' + r""" using a one-sided 95\% Bonferroni construction with
a Student reference distribution with nine degrees of freedom.
The deficit depends on selection and on counting multiply heavy hadrons
once. Its interpretation as a pure acceptance loss requires additional controls.

For $D^0$ and $B^+$ triggers the baryonic share is larger in the highest
activity class than in the lowest for SJ and CP. After normalization by
the full balancing yield, the integrated Lambda associate ratios between
baryon and meson triggers exceed unity in all three configurations.
The uncertainties describe finite Monte Carlo statistics only.
"""
    (root/'suggested-results.tex').write_text(text)
    pages = [r"""\documentclass[10pt]{article}
\usepackage{amsmath,graphicx,booktabs}
\setlength{\textwidth}{18cm}\setlength{\oddsidemargin}{-0.75cm}
\setlength{\textheight}{24cm}\setlength{\topmargin}{-1.8cm}
\begin{document}
\section*{Heavy-flavour balancing in PYTHIA 8.317}
Proton--proton collisions at 13.6 TeV. Each tune contains 100 million
successful events enriched in hard charm and beauty production.
Heavy-hadron decays are disabled. Both particles satisfy $|\eta|\le4$
without a hadron transverse momentum threshold. Triggers include all
origins. Associates are distinct final hadrons with status 81--89.
Opposite and same signs refer to the relevant heavy flavour.
For a fixed tune and activity interval,
\[
Y_{t,a}=\frac{N_{t,a}^{\rm OS}-N_{t,\bar a}^{\rm SS}}{N_t},
\quad S_t=\sum_aY_{t,a},\quad b_{t,a}=Y_{t,a}/S_t.
\]
Triggers without associates contribute to $N_t$. The full lists contain
61 charm and 59 beauty candidates. The displayed sums $D_t$ use the
seven charm or eight beauty species in Figs.~4--7.
\subsection*{Integrated yields and displayed coverage}""",
             table(['Tune','Trigger',r'$S_t$',r'$\epsilon_t$',r'$D_t$',r'$D_t/S_t$'],
                   [[r['tune'],LABEL[r['trigger_pdg']]] +
                    [value(r,k) for k in ('S','epsilon','shown','coverage')] for r in integrated]),
             r"""\includegraphics[width=\linewidth]{plots/integrated.pdf}
\input{suggested-results}
\clearpage\section*{Baryonic and mesonic shares}
The shares sum the signed $b_{t,a}$ for the respective hadron classes.
The integrated shares below are dimensionless.""",
             table(['Tune','Trigger','Baryons','Mesons'],
                   [[r['tune'],LABEL[r['trigger_pdg']],value(r,'baryon'),value(r,'meson')]
                    for r in integrated]),
             r"""\includegraphics[width=\linewidth]{plots/baryon-evolution.pdf}
The highest multiplicity is on the left. Percentiles are determined
separately for each tune using final charged non-heavy particles with
$p_T>0.15$ GeV/$c$ and $|\eta|\le4$. Whole ties enter the lower-activity
class. The integrated result pools counts before normalization.
\subsection*{Statistical prescription}
For each tune we omit each of ten original blocks of ten million events
in turn. We recompute boundaries, denominators and nonlinear functions
jointly for both triggers. With deletion mean $\bar x$ the covariance is
$\frac9{10}\sum_i(x_{-i}-\bar x)(x_{-i}-\bar x)^T$.
The central values use the complete sample. Independent tunes use
separate blocks. No model or detector uncertainty is included.
\clearpage\section*{Dependence on trigger species}
Let $L$ and $M$ denote Lambda and meson triggers.
For charm $a'=a$; for beauty $a'=\bar a$ because the triggers have
opposite beauty signs. The plot labels refer to $M$.
\[
K^{\rm raw}_a=Y_{L,a}/Y_{M,a'},\qquad C=S_L/S_M,\qquad
K^{\rm corr}_a=b_{L,a}/b_{M,a'}=K^{\rm raw}_a/C.
\]
\includegraphics[width=\linewidth]{plots/trigger-ratio.pdf}
\subsection*{Correction factors}"""]
    lookup = {(r['class_id'],r['sector'],r['tune']):r for r in corrections}
    pages.append(table(['Percentile','Sector','Monash','SJ','CP'],
        [[lookup[j,s,'SJ']['percentile'].replace('-','--'),s] +
         [value(lookup[j,s,u],'C') for u in ('Monash','SJ','CP')]
         for j in ('0','1','6','10') for s in ('charm','beauty')]))
    pages.append(r"""The machine-readable tables contain all classes and channels.
Undefined ratios have no pooled denominator. Unstable ratios have a
central estimate but no accepted uncertainty. A zero net yield can arise
from cancellation or absence of observed pairs. See the support column
in \texttt{partners.csv}.""")
    def ratio_cell(row, field):
        status = row[field+'_status']
        if status == 'undefined':
            return '---'
        if status == 'unstable':
            return r'$%.3f^{\dagger}$' % float(row[field])
        return value(row, field)

    for j in ('0','1','6','10'):
        rows = [r for r in ratios if r['class_id']==j and r['displayed']=='True']
        if len(rows) != 45:
            raise ValueError('Incomplete displayed comparison')
        interval = rows[0]['percentile'].replace('-','--')
        pages.append(r'\clearpage\section*{Displayed trigger ratios, '+interval+r'\%}')
        pages.append(r"""Signed PDG identifiers specify the opposite-flavour associates
        for the Lambda and meson triggers, respectively. A dagger marks a
        finite value without a reliable error. A dash indicates an undefined
        ratio. The correction is common to each tune and sector.""")
        pages.append(table(['Tune',r'$a$',r"$a'$",r'$K^{\rm raw}$',r'$K^{\rm corr}$'],
            [[r['tune'], r['os_lambda_pdg'], r['os_meson_pdg'],
              ratio_cell(r,'K_raw'),ratio_cell(r,'K_corrected')] for r in rows]))
    pages.append(r'\end{document}')
    (root/'supplement.tex').write_text('\n'.join(pages))
    for _ in range(2):
        subprocess.run(['pdflatex','-no-shell-escape','-halt-on-error',
                        '-interaction=nonstopmode','supplement.tex'], cwd=root, check=True)
    for ext in ('aux','log'):
        (root/('supplement.'+ext)).unlink()
