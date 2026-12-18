"""Generate the standalone paper note from verified full-flavour tables."""
import csv
import math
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


def pooled_intervals(ratios):
    """Count nominal two-sided Bonferroni exclusions for the complete pooled family."""
    rows = [r for r in ratios if r['class_id'] == '0' and r['displayed'] == 'True']
    keys = {(r['tune'], r['sector'], r['os_meson_pdg']) for r in rows}
    if len(rows) != 45 or len(keys) != 45:
        raise ValueError('Incomplete displayed integrated ratio family')
    above = below = 0
    for row in rows:
        if row['K_corrected_status'] != 'valid':
            raise ValueError('Unresolved integrated ratio')
        center, se = float(row['K_corrected']), float(row['K_corrected_se'])
        if not (math.isfinite(center) and math.isfinite(se) and se > 0):
            raise ValueError('Unresolved integrated ratio')
        half_width = 4.705767377790803 * se  # t_9(1-0.05/90)
        above += center - half_width > 1
        below += center + half_width < 1
    return above, below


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
    above, below = pooled_intervals(ratios)
    text = r"""All 144 selections have positive closure deficits. The smallest
one-sided 95\% Bonferroni lower bound is """ + f'{minimum:.4f}' + r""" with a
$t_9$ reference. Counting each open-heavy hadron once per sector makes
$\epsilon_t$ sensitive to multiply heavy species as well as acceptance.
A common composition predicts a raw ratio $C=S_L/S_M$ and a normalised
double ratio of unity wherever defined. Among 45 displayed integrated
double ratios, exploratory two-sided 95\% Bonferroni intervals lie above
unity for """ + str(above) + ' and below for ' + str(below) + r""".
The Monash beauty $\Lambda$ interval includes unity in this family.
Errors describe finite simulation statistics only.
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
             r"""Percentiles are determined separately for each tune using final charged
non-heavy particles with $p_{\rm T}>0.15$ GeV/$c$ and $|\eta|\le4$. Whole
ties enter the lower-activity class. The integrated result pools counts
before normalisation.
\subsection*{Factorisation of the signed yields}
Let $L$ and $M$ denote the $\Lambda$ and meson triggers. The opposite-flavour
associate for $L$ is $a$, and for $M$ it is $a'=a$ in charm and $a'=\bar a$
in beauty. At fixed tune, flavour and activity, consider
\[
H_0:\quad Y_{L,a}=(1-\epsilon_L)f_a,\qquad
Y_{M,a'}=(1-\epsilon_M)f_a,\qquad \sum_a f_a=1 .
\]
The hypothesis allows the two triggers to have different overall yields.
In the idealised case of independent fragmentation of a single open
charm pair with species-independent acceptance, $f_a$ represents
$f(\bar c\to a)$. Here it denotes a common signed composition.
The deficit includes the counting convention for multiply heavy hadrons.
\[
 K_a^{\rm raw}=\frac{Y_{L,a}}{Y_{M,a'}},\qquad
 C=\frac{1-\epsilon_L}{1-\epsilon_M}=\frac{S_L}{S_M},\qquad
 K_a^{\rm corr}=\frac{Y_{L,a}/S_L}{Y_{M,a'}/S_M}=\frac{K_a^{\rm raw}}{C}.
\]
Wherever the ratios are defined, $H_0$ predicts $K_a^{\rm raw}=C$ and
$K_a^{\rm corr}=1$. Normalisation alone fixes the sum of shares for each
trigger. It does not enforce equality channel by channel.
Species-dependent acceptance and differences in class weights can survive.
\subsection*{Statistical prescription}
For each tune we omit each of ten original blocks of ten million events
in turn. We recompute boundaries, denominators and nonlinear functions
jointly for both triggers. With deletion mean $\bar x$ the covariance is
$\frac9{10}\sum_i(x_{-i}-\bar x)(x_{-i}-\bar x)^T$.
The central values use the complete sample. For tune-to-Monash ratios,
we vary one tune at a time and add the two variance contributions.
No model or detector uncertainty is included.
\clearpage\section*{Raw and normalised trigger ratios}
\includegraphics[width=\linewidth]{plots/trigger-ratio.pdf}

The upper panels show raw ratios, the lower panels normalised double
ratios. Dotted lines mark unity. The raw prediction is the tune-dependent
$C$. Labels denote associates of $M$. Horizontal lines span a category and
vertical bars indicate one paired jackknife standard error.
\subsection*{Relative normalisations}"""]
    lookup = {(r['class_id'],r['sector'],r['tune']):r for r in corrections}

    def factors(classes):
        return table(['Percentile (\\%)','Sector','Monash','SJ','CP'],
            [[lookup[j,s,'SJ']['percentile'].replace('-','--'),s] +
             [value(lookup[j,s,u],'C') for u in ('Monash','SJ','CP')]
             for j in classes for s in ('charm','beauty')])

    pages.append(factors(['0']))
    for name, title in [('deficit', r'Closure deficit $\epsilon_t$'),
                        ('coverage', r'Displayed fraction $D_t/S_t$'),
                        ('baryon', r'Baryonic share $F_t$')]:
        pages.extend([r'\clearpage\section*{'+title+' by activity}',
                      r'\includegraphics[width=\linewidth]{plots/'+name+'-evolution.pdf}',
                      r"""Activity increases to the right. Upper pairs of panels show meson
triggers and lower pairs show baryon triggers. Each pair gives percentages
above the ratio of each alternative tune to Monash. Horizontal lines
span the categories. Vertical bars show one jackknife standard error,
sometimes smaller than a marker. Dotted lines mark unity.
The lower-panel estimates are in \texttt{tables/activity\_ratios.csv}."""])
    pages.extend([r"""\clearpage\section*{Trigger dependence by activity}
\includegraphics[width=\linewidth]{plots/trigger-activity.pdf}

The upper panels compare normalised $\Lambda$-partner shares in charm
and beauty. The lower panels show the relative normalisation $C$ for
all channels. Dotted lines indicate unity and vertical bars show one
jackknife standard error.""", factors(['1','6','10'])])
    for sector in ('charm','beauty'):
        for kind in ('mesons','baryons'):
            pages.extend([r'\clearpage\section*{'+sector.capitalize()+' '+kind+' by activity}',
                          r'\includegraphics[width=\linewidth]{plots/channels-'+sector+'-'+kind+'.pdf}',
                          r"""Each row corresponds to the indicated associate of the meson trigger.
Raw ratios (left) have a factorisation prediction of $C$. Normalised
double ratios (right) have a prediction of unity. Dotted lines mark unity.
Vertical bars show one paired jackknife standard error."""])
            if (sector,kind)==('beauty','mesons'):
                pages.append(r"""Open markers flag $B_c$ values with an unstable denominator
or zero numerator support. No precision is assigned to those points.
The $B_c$ panel has its own scale.""")
    classes = [str(i) for i in range(1,12)]
    pages.extend([r'\clearpage\section*{Relative normalisations in all classes}',
                  r'The raw prediction under factorisation is $C=S_L/S_M$ for each tune and class.',
                  factors(classes)])
    for pdg, label in LABEL.items():
        rows = [r for r in closure if r['class_id'] != '0' and r['trigger_pdg'] == pdg]
        pages.extend([r'\clearpage\section*{'+label+' triggers by activity}',
                      r"""All entries are dimensionless. Errors are one jackknife standard error.
The mesonic share is $1-F_t$ with the same error as $F_t$.""",
                      table([r'Class (\%)','Tune',r'$S_t$',r'$\epsilon_t$',r'$D_t/S_t$',r'$F_t$'],
                            [[r['percentile'].replace('-','--'),r['tune']] +
                             [value(r,k) for k in ('S','epsilon','coverage','baryon')] for r in rows])])
    for j in ['0', *classes]:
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
