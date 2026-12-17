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


def ratio_cell(row, field, support):
    status = row[field+'_status']
    if status == 'undefined':
        return '---'
    key = row['tune'], row['class_id'], row['lambda_pdg'], row['os_lambda_pdg']
    if support[key] == 'no_pairs':
        if float(row[field]) != 0:
            raise ValueError('Nonzero ratio without numerator pairs')
        return r'$0^{\dagger\ddagger}$' if status == 'unstable' else r'$0^{\ddagger}$'
    if status == 'unstable':
        return r'$%.3f^{\dagger}$' % float(row[field])
    return value(row, field)


def build(directory):
    root = Path(directory)

    def read(name):
        with (root/'tables'/(name+'.csv')).open() as stream:
            return list(csv.DictReader(stream))

    closure = read('closure')
    integrated = [r for r in closure if r['class_id']=='0']
    corrections = read('corrections')
    ratios = read('ratios')
    support = {(r['tune'], r['class_id'], r['trigger_pdg'], r['os_pdg']): r['support']
               for r in read('partners')}
    if len(support) != 8640:
        raise ValueError('Incomplete partner support')
    if (len(closure), len(integrated), len(corrections), len(ratios)) != (144,12,72,4320):
        raise ValueError('Incomplete EPJC tables')
    minimum = min(float(r['epsilon_simultaneous_lower95']) for r in closure)
    lambdas = [r for r in ratios if r['class_id']=='0' and
               abs(int(r['os_lambda_pdg'])) in (4122,5122)]
    if minimum <= 0 or len(lambdas)!=6 or any(float(r['K_corrected'])<=1 for r in lambdas):
        raise ValueError('Reassess the conclusions before producing paper text')
    # Bonferroni Student-t(9) critical values for the two exploratory families.
    beauty = [r for r in lambdas if r['tune']=='Monash' and r['sector']=='beauty']
    if len(beauty) != 1 or beauty[0]['K_corrected_status'] != 'valid':
        raise ValueError('Missing resolved Monash beauty estimate')
    center, se = (float(beauty[0][field]) for field in ('K_corrected', 'K_corrected_se'))
    if not center - 4.705767377790803 * se <= 1 < center - 3.36420343243999 * se:
        raise ValueError('Reassess the family-size sensitivity')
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
the full balancing yield, the six integrated $\Lambda$ partner ratios
between baryon and meson triggers have central values above unity.
These comparisons are exploratory. For Monash beauty the two-sided
95\% Bonferroni interval includes unity when the family comprises
all 45 displayed integrated ratios instead of the six $\Lambda$ ratios.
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
seven charm or eight beauty channels shown in the original integrated
and activity panels.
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
For charm $a'=a$. For beauty $a'=\bar a$ because the triggers have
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
    for j in ('0','1','6','10'):
        rows = [r for r in ratios if r['class_id']==j and r['displayed']=='True']
        if len(rows) != 45:
            raise ValueError('Incomplete displayed comparison')
        interval = rows[0]['percentile'].replace('-','--')
        pages.append(r'\clearpage\section*{Displayed trigger ratios, '+interval+r'\%}')
        pages.append(r"""Signed PDG identifiers specify the opposite-flavour associates
        for the Lambda and meson triggers, respectively. A dagger marks a
        finite value with a withheld error. A double dagger means no numerator
        pairs were observed. Zero dispersion then gives no precision estimate.
        A dash indicates an undefined ratio.""")
        pages.append(table(['Tune',r'$a$',r"$a'$",r'$K^{\rm raw}$',r'$K^{\rm corr}$'],
            [[r['tune'], r['os_lambda_pdg'], r['os_meson_pdg'],
              ratio_cell(r,'K_raw',support),ratio_cell(r,'K_corrected',support)] for r in rows]))
    from .presentation import ALIASES
    common = read('standardized')

    def measured(row, k, scale):
        return r'$%.3f\pm %.3f$' % (scale*float(row[k]), scale*float(row[k+'_se']))

    def comparison(labels, keys, scale=1):
        return table(['Tune', 'Sector', *labels],
                     [[ALIASES[r['tune']], r['sector']] +
                      [measured(r, k, scale) for k in keys] for r in common])

    pages.extend([r"""\clearpage\section*{Activity composition and trigger dependence}
Write $F_{tm}=\sum_{a\,\mathrm{baryon}} b^{(m)}_{t,a}$ for the signed
baryon share. A trigger's integrated share is an average of the eleven
class shares weighted by its net pair counts $W_{tm}=N_{tm} S_{tm}$.
We compare the triggers under a common distribution of net pair counts,
separately for each tune and flavour,
\[
 w_{tm}=W_{tm}/\sum_j W_{tj},\qquad u_m=(w_{Lm}+w_{Mm})/2,
 \quad \Delta_{\rm common}=\sum_m u_m(F_{Lm}-F_{Mm}).
\]
All weights are positive in these data. The pooled difference
$\Delta=F_L-F_M$ and both terms in its decomposition below are in
percentage points. The remainder is $\Delta-\Delta_{\rm common}$.""",
        comparison([r'$100\Delta$',r'$100\Delta_{\rm common}$','Remainder'],
                   ('gap_pooled','gap_common','gap_composition'),100),
        r"""The common-weight $K$ divides the two $u_m$-weighted means of the
$\Lambda$ partner shares. The last column divides the pooled
$K^{\rm corr}_{\Lambda}$ by $F_L/F_M$ and therefore compares the
$\Lambda$ share within the baryonic component.""",
        comparison([r'$K^{\rm corr}_{\Lambda}$','Common weights','Within baryons'],
                   ('k_pooled','k_common','k_within_baryons')),
        r"""These exploratory comparisons use the same joint deletions for the
class weights and the shares. Standardization removes differences in the
mixture of the eleven recorded classes. Differences within a class can
remain, as can differences in the trigger kinematics. The beauty comparison
also reverses the trigger flavour sign. These complete tune comparisons
cannot isolate an individual hadronisation mechanism.
\subsection*{Scope of the signed sums}
Several particles may accompany a trigger. Subtraction of the same-sign
yield leaves a signed excess that can be negative. The fractions do not
identify a unique partner or measure light-sector baryon-number compensation.
The set of displayed channels accounts for only a subset of the sum.
The generator-level species include undecayed excitations. Combining spin
states or including feed-down can change a comparison of individual states."""])
    if (root/'tables/inference.csv').exists():
        levels = read('inference')
        recovery = [float(r['center']) for r in levels if r['metric']=='recovered_fraction']
        if len(recovery) != 144:
            raise ValueError('Incomplete profile inference')
        pages.extend([r"""\clearpage\section*{Coverage in pseudorapidity}
\includegraphics[width=\linewidth]{plots/acceptance-controls.pdf}
The three selections retain both $|\eta|\le4$ cuts, release the associate
cut, and release both cuts, respectively. All keep the original activity
definition, including its finite $|\eta|\le4$ requirement. Opening the
trigger interval changes the population of triggers.
\subsection*{Closure check}
Let $q_a$ be the net number of heavy quarks of the chosen flavour in
the associate. When the associate acceptance is unrestricted we find
$\sum_a|q_a|Y_{t,a}=1$ in each of the ten blocks for each tune, class and
trigger. Thus $1-S_t=\sum_a(|q_a|-1)Y_{t,a}$ for these selections.
The check applies to aggregated pair counts. It cannot exclude
event-level cancellations.

At fixed trigger acceptance we compute
$(S_{t,\mathrm{open}}-S_{t,\mathrm{finite}})/(1-S_{t,\mathrm{finite}})$.
The central estimates range from """,
            r'$%.5f$ to $%.5f$.' % (min(recovery), max(recovery)),
            r"""Signed subtraction permits values above unity. The matched
deletions, standard errors, shifts between windows and nominal two-sided
95\% Bonferroni intervals with their family sizes are supplied in
\texttt{tables/inference.csv}. The one-sided limits on the first page
address positivity. The tests use a Student reference with nine degrees of
freedom. The plotted uncertainties show one jackknife standard error."""])
    pages.append(r'\end{document}')
    (root/'supplement.tex').write_text('\n'.join(pages))
    for _ in range(2):
        subprocess.run(['pdflatex','-no-shell-escape','-halt-on-error',
                        '-interaction=nonstopmode','supplement.tex'], cwd=root, check=True)
    for ext in ('aux','log'):
        (root/('supplement.'+ext)).unlink()
