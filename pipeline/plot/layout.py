"""Size comparison axes, inset pads, labels, annotations and legends."""

import math
import sys

from .captions import body_text_pixels


def _padded_range(values, padding, log=False):
    if any(not math.isfinite(v) for v in values):
        raise ValueError('presentation range exceeds finite domain')
    values = [v for v in values if not log or v > 0]
    if not values: return [0.01,1.] if log else [-.5,1.5]
    low,high=min(values),max(values)
    if log:
        factor=math.exp(max(math.log(high)-math.log(low),1.)*max(padding,.04))
        return [max(low/factor,float.fromhex('0x0.0000000000001p-1022')),min(high*factor,sys.float_info.max)]
    if low == high == 0: return [-.5,1.5]
    span=high-low or max(abs(low),1.)
    result=[low-span*max(padding,.04),high+span*max(padding,.04)]
    if not all(math.isfinite(v) for v in result): raise ValueError('presentation range exceeds finite domain')
    return result


def add_correlation_scale_labels(pages, *, require_drawn=False):
    """Label each scaled panel before annotation clearance is resolved."""
    for page in pages:
        if not page['role'].startswith('correlations.'):
            continue
        for panel in page['panels']:
            if require_drawn and not any(point['state'] == 'DRAW' for series in panel['series']
                                         for point in series['points']):
                continue
            factors = {s.get('display_y_scale', 1.) for s in panel['series']}
            if not factors or factors == {1.}:
                continue
            if len(factors) != 1:
                raise ValueError('correlation panel has mixed display scales')
            factor = next(iter(factors))
            font = body_text_pixels(page)
            pw = page['width']*(panel['geometry'][2]-panel['geometry'][0])
            ph = page['height']*(panel['geometry'][3]-panel['geometry'][1])
            panel['annotations'].append({
                'x': panel['margins'][0]+3.*font/pw,
                'y': 1.-panel['margins'][3]-2.465*(font+2)/ph,
                'size': float(font),
                'text': 'All curves #times '+format(factor, '.15g')})


def join_ratio_pads(pages):
    """Make each saved absolute/comparison frame share one physical edge."""
    for page in pages:
        by_id={panel['id']:panel for panel in page['panels']}
        for lower_id, lower in by_id.items():
            if lower_id=='lower.ratio': upper_id='upper.distribution'
            elif lower_id=='g9.ratio': upper_id='g9.absolute'
            elif (lower_id.startswith('correlation.balance.') and
                  lower_id.endswith('.lower')):
                upper_id=lower_id[:-len('.lower')]+'.upper'
            elif (lower_id.startswith('correlation.teaching.') and
                  lower_id.endswith('.subtraction')):
                upper_id=lower_id[:-len('.subtraction')]+'.identified'
            elif lower_id.startswith('lower.'):
                upper_id='upper.'+lower_id[len('lower.'):]
            elif lower_id.startswith('correlation.compare.'):
                upper_id='correlation.main.'+lower_id[len('correlation.compare.'):]
            else: continue
            upper=by_id.get(upper_id)
            if upper is None: continue
            if (upper['geometry'][0] != lower['geometry'][0] or
                    upper['geometry'][2] != lower['geometry'][2] or
                    upper['margins'][0] != lower['margins'][0] or
                    upper['margins'][1] != lower['margins'][1] or
                    upper['x_range'] != lower['x_range']):
                raise ValueError('absolute/ratio horizontal plotting edges differ')
            upper['geometry'][1]=lower['geometry'][3]
            upper['margins'][2]=0.
            lower['margins'][3]=0.
            lower['title']=''
            if (page['role']=='correlations.beauty' and
                    lower_id=='correlation.compare.521.OS_MINUS_SS'):
                # Keep the joined border, but separate the upper 0 and
                # comparison 1.6 y labels at manuscript width.
                lower['y_range'][1]=max(lower['y_range'][1],1.8)
            if page['role'].startswith('balancing.'):
                lower['geometry'][1]=.08


def apply_display_limits(pages):
    """Change frame limits while retaining every saved point and error."""
    for page in pages:
        for panel in page['panels']:
            if (page['role'] == 'multiplicity.composite' and
                    panel['id'] == 'lower.ratio'):
                lower=[q['y']-(q.get('error') or 0.)
                       for z in panel['series'] for q in z['points']
                       if q.get('y') is not None and q['y'] <= 2.5]
                panel['y_range'] = [min([0.]+lower)-.08, 2.5]
            if (page['role'].startswith('correlations.') and panel['log_y']
                    and not panel['id'].startswith('correlation.compare.')):
                positive=[q['y'] for z in panel['series'] for q in z['points']
                          if q.get('y') is not None and q['y']>0.]
                floor=min(1.e-5, min(positive)*.8) if positive else 1.e-5
                panel['y_range'] = [floor, max(panel['y_range'][1], floor*10.)]


def apply_tune_ratio_scale(pages, config):
    """Set ratio display scales; preserve signed values and uncertainty flags."""
    if config['layout'].get('tune_ratio_y_scale', 'linear') != 'log':
        return
    for page in pages:
        for panel in page['panels']:
            if not (panel['id'].startswith(('lower.', 'correlation.compare.'))
                    or panel['id'] == 'g9.ratio'):
                continue
            points = [p for series in panel['series'] for p in series['points']
                      if p['state'] in ('DRAW', 'LOG_NONPOSITIVE')
                      and p['y'] is not None]
            positive = [p for p in points if p['y'] > 0.]
            centers = [1.] + [p['y'] for p in positive]
            high = [1.] + [p['y'] + (p['error'] or 0.) for p in positive]
            low = [1.] + [p['y'] - (p['error'] or 0.) for p in positive
                          if p['y'] - (p['error'] or 0.) > 0.]
            limits = _padded_range(centers + high + low,
                                   config['layout']['axis_padding_fraction'], True)
            # An error band approaching zero must not consume the entire frame.
            # The full signed errors remain in the point and ROOT records.
            limits[0] = max(limits[0], min(centers) / 2.)
            if page['role'] == 'multiplicity.composite':
                limits[1] = 2.5
                limits[0] = min(limits[0], .5)
            panel['log_y'] = True
            panel['y_range'] = limits
            panel['guides'] = [g for g in panel['guides']
                               if g['y_low'] > 0. and g['y_high'] > 0.]
            for point in points:
                point['state'] = 'DRAW' if point['y'] > 0. else 'LOG_NONPOSITIVE'


def synchronize_paired_y_ranges(pages):
    """Give each left/right row one shared y scale without changing its data."""
    for page in pages:
        rows = {}
        for panel in page['panels']:
            if panel.get('reuse'):
                continue
            key = (panel['geometry'][1], panel['geometry'][3])
            rows.setdefault(key, []).append(panel)
        for panels in rows.values():
            if len(panels) != 2:
                continue
            panels.sort(key=lambda panel: panel['geometry'][0])
            if panels[0]['geometry'][2] > panels[1]['geometry'][0]:
                continue
            log_y = all(panel['log_y'] for panel in panels)
            y_range = [min(panel['y_range'][0] for panel in panels),
                       max(panel['y_range'][1] for panel in panels)]
            if log_y and y_range[0] <= 0:
                raise ValueError('paired logarithmic y range is nonpositive')
            for panel in panels:
                panel['log_y'] = log_y
                panel['y_range'] = y_range[:]


def join_paired_columns(pages):
    """Join equal-scale frames and retain one y axis for each paired row."""
    for page in pages:
        rows = {}
        for panel in page['panels']:
            if not panel.get('reuse'):
                rows.setdefault(tuple(panel['geometry'][1::2]), []).append(panel)
        for panels in rows.values():
            if len(panels) != 2:
                continue
            left, right = sorted(panels, key=lambda p: p['geometry'][0])
            if left['geometry'][2] > right['geometry'][0]:
                continue
            if (left['y_range'] != right['y_range'] or
                    left['log_y'] != right['log_y'] or
                    left['margins'][2:] != right['margins'][2:]):
                raise ValueError('paired frames cannot share their y axis')
            start, end = left['geometry'][0], right['geometry'][2]
            outer_left = start + (left['geometry'][2]-start)*left['margins'][0]
            outer_right = end - (end-right['geometry'][0])*right['margins'][1]
            seam = (outer_left+outer_right)/2
            left['geometry'][2] = right['geometry'][0] = seam
            left['margins'][0] = (outer_left-start)/(seam-start)
            left['margins'][1] = right['margins'][0] = 0.
            right['margins'][1] = (end-outer_right)/(end-seam)
            if left['y_title'] != right['y_title']:
                # Different signed baryon/meson ratios share the same scale.
                # Preserve each exact identity beside its trigger title.
                for panel in (left, right):
                    if panel['title']:
                        panel['title'] += ': '+panel['y_title']
                left['y_title'] = 'Balancing yield ratio'
            right['y_title'] = ''


def nested_inset_geometry(relative, parent, width, height):
    """Map a nested TPad to this canvas without stretching it.

    Reference geometry: 1800x1650 canvas, main pad height .69.
    Preserve its physical aspect when the surrounding page is taller.
    """
    x0,y0,x1,y1=relative
    left,bottom,right,top=parent
    inset_bottom=bottom+y0*(top-bottom)
    inset_height=(y1-y0)*.69*(1650./1800.)*width/height*(right-left)
    return [left+x0*(right-left),inset_bottom,
            left+x1*(right-left),inset_bottom+inset_height]


def reserve_spectrum_tune_key(pages):
    """Add display headroom where a spectrum would intersect its tune key."""
    for page in pages:
        if page['role'] != 'spectra.signed_heavy':
            continue
        panel = next(p for p in page['panels'] if p['id'] == 'g9.absolute')
        tunes = {s['tune'] for s in panel['series']}
        if not tunes:
            continue
        font = body_text_pixels(page)
        font += 2 if page['width'] > 1500 else 0
        width = page['width']*(panel['geometry'][2]-panel['geometry'][0])
        height = page['height']*(panel['geometry'][3]-panel['geometry'][1])
        left, right, bottom, top = panel['margins']
        key_width = font*(.62*max(map(len, tunes))+3.)/width
        x_fraction = (1-right-key_width-.975*font/width-left)/(1-left-right)
        xmin, xmax = panel['x_range']
        key_xmin = xmin+(xmax-xmin)*x_fraction
        occupied = []
        for series in panel['series']:
            for point in series['points']:
                if point['state'] != 'DRAW' or point['y'] is None:
                    continue
                xhigh = point.get('bin_high')
                if xhigh is None:
                    xhigh = point['display_x']
                if xhigh is not None and xhigh >= key_xmin:
                    occupied.append(point['y']+(point['error'] or 0.))
        if not occupied:
            continue
        fraction = (1.65*len(tunes)+1.3)*font/(height*(1-bottom-top))
        if fraction >= 1:
            raise ValueError('spectrum tune key exceeds the frame height')
        low, high = panel['y_range']
        required = (low*math.exp(math.log(max(occupied)/low)/(1-fraction))
                    if panel['log_y'] else low+(max(occupied)-low)/(1-fraction))
        panel['y_range'][1] = max(high, required)


def reserve_annotation_headroom(pages):
    """Reserve vertical display space only over the annotated x intervals."""
    for page in pages:
        if not page['role'].startswith(('balancing.', 'correlations.', 'spectra.signed_heavy')):
            continue
        panels=[p for p in page['panels'] if not p.get('reuse')]
        top=max(p['geometry'][3] for p in panels)
        row=[p for p in panels if p['geometry'][3]==top]
        required=max(p['y_range'][1] for p in row)
        for panel in row:
            pw=page['width']*(panel['geometry'][2]-panel['geometry'][0])
            ph=page['height']*(panel['geometry'][3]-panel['geometry'][1])
            font=body_text_pixels(page)
            left,right,bottom,margin_top=panel['margins']
            boxes=[]
            if panel['annotations']:
                boxes.append((min(a['x'] for a in panel['annotations']),
                              min(a['y'] for a in panel['annotations'])-.7*font/ph,
                              1.-right-.02))
            if panel['id'].endswith('.identified') or page['role']=='balancing.baryon_meson.activity' and not panel['annotations']:
                x,y,x2,_=panel['legend'];boxes.append((x,y-.7*font/ph,x2))
            elif panel is max(row,key=lambda p:p['geometry'][0]) and page['role'].startswith(('balancing.','correlations.')):
                keyfont=font+2
                correlation=page['role'].startswith('correlations.')
                x2=1.-right-(1.5 if correlation else .65)*keyfont/pw
                boxes.append((x2-10.44*keyfont/pw,
                    1.-margin_top-(4.95+(1.95 if correlation else 1.35))*keyfont/ph,x2))
            for x,y,x2 in boxes:
                fraction=(y-bottom)/(1.-margin_top-bottom)
                if fraction<=0:
                    raise ValueError('annotation exceeds frame height: '+page['filename'])
                xmin,xmax=panel['x_range']
                lo=xmin+(x-left)/(1.-left-right)*(xmax-xmin)
                hi=xmin+(x2-left)/(1.-left-right)*(xmax-xmin)
                values=[]
                for series in panel['series']:
                    for q in series['points']:
                        if q['state']!='DRAW' or q['y'] is None:continue
                        qlo=q.get('bin_low');qhi=q.get('bin_high')
                        if qlo is None:qlo=q['display_x']-.45
                        if qhi is None:qhi=q['display_x']+.45
                        if qlo<=hi and qhi>=lo:
                            values.append(q['y']+(q['error'] or 0.))
                if not values:continue
                low=panel['y_range'][0];peak=max(values)
                high=(low*math.exp(math.log(peak/low)/fraction)
                      if panel['log_y'] and peak>low else low+(peak-low)/fraction)
                required=max(required,high)
        # Keep equal scientific scales across columns and stacked tune rows.
        for panel in panels:
            if panel in row or (page['role'].startswith('balancing.') and panel['id'].startswith('upper.')):
                panel['y_range'][1]=required


def reserve_correlation_scale_headroom(pages):
    for page in pages:
        if not page['role'].startswith('correlations.'):
            continue
        for panel in page['panels']:
            labels = [item for item in panel['annotations'] if item['text'].startswith('All curves #times ')]
            if not labels:
                continue
            box = annotation_box(page,panel,labels)
            left,right,bottom,top = panel['margins']
            fraction = (box[1]-bottom)/(1.-bottom-top)
            if not 0. < fraction < 1.:
                raise ValueError('scale label exceeds its correlation frame')
            x_low,x_high = panel['x_range']
            x_start = x_low+(box[0]-left)/(1.-left-right)*(x_high-x_low)
            x_stop = x_low+(box[2]-left)/(1.-left-right)*(x_high-x_low)
            occupied = [point['y']+(point['error'] or 0.) for series in panel['series']
                        for point in series['points'] if point['state']=='DRAW'
                        and point['bin_low'] <= x_stop and point['bin_high'] >= x_start]
            if not occupied:
                continue
            peak = max(occupied)
            low,high = panel['y_range']
            if peak > low:
                fraction *= .90
                required = (low*math.exp(math.log(peak/low)/fraction) if panel['log_y'] else
                            low+(peak-low)/fraction)
                panel['y_range'][1] = max(high,required)


def panel_label_pixels(page, panel):
    height = page['height'] * (panel['geometry'][3] - panel['geometry'][1])
    # Match std::lround for the positive physical pixel height used by ROOT.
    return min(body_text_pixels(page) + 1,
               max(24, math.floor(.085 * height + .5)))


def panel_label_left_inset_pixels(page):
    """Clear the longest native y tick and align all page letters."""
    tick_size = (.015 * min(1., 1900. / page['width'])
                 if '.trigger-' in page['filename'] else .03)
    return max(tick_size * (1. - panel['margins'][2] - panel['margins'][3]) *
               page['width'] * (panel['geometry'][2] - panel['geometry'][0]) +
               .15 * panel_label_pixels(page, panel) + 1.
               for panel in page['panels'] if not panel.get('reuse'))


def panel_label_reserved_box(page, panel):
    """Return the renderer's conservative upper-left label envelope."""
    font = panel_label_pixels(page, panel)
    width = page['width'] * (panel['geometry'][2] - panel['geometry'][0])
    height = page['height'] * (panel['geometry'][3] - panel['geometry'][1])
    left, unused_right, unused_bottom, top = panel['margins']
    x_tick = .025 if page['role'] == 'multiplicity.composite' else .03
    x = left + panel_label_left_inset_pixels(page) / width
    y = 1. - top - x_tick - .25 * font / height
    gap_x, gap_y = .12 * font / width, .12 * font / height
    return [x-gap_x, y-font/height-gap_y,
            x+1.2*font/width+gap_x, y+gap_y]


def boxes_overlap(left, right):
    return (left[0] < right[2] and left[2] > right[0] and
            left[1] < right[3] and left[3] > right[1])


def annotation_box(page, panel, annotations):
    """Conservative visible box for one same-x scientific text block."""
    width = page['width'] * (panel['geometry'][2] - panel['geometry'][0])
    height = page['height'] * (panel['geometry'][3] - panel['geometry'][1])
    left = min(item['x'] for item in annotations)
    # ROOT TLatex control words and braces do not occupy one glyph per source
    # character.  Count the visible payload so label/legend placement does not
    # move a clear block merely because its source contains markup.
    text_width = min(.56, max(.62*item['size']*
                              tlatex_visible_units(item['text'])/width
                              for item in annotations))
    bottom = min(item['y']-.30*item['size']/height for item in annotations)
    top = max(item['y']+item['size']/height for item in annotations)
    return [left, bottom, left+text_width, top]


def tlatex_visible_units(text):
    """Return a stable physical-width proxy for ROOT TLatex source."""
    units = 0.
    index = 0
    while index < len(text):
        char = text[index]
        if char == '#':
            index += 1
            start = index
            while index < len(text) and text[index].isalpha():
                index += 1
            # Symbol commands such as #eta and #geq paint one glyph.  Wrapper
            # commands such as #bar{...} paint only their braced payload.
            command = text[start:index]
            if command not in {'bar','hat','tilde','vec','it','bf','font','scale','lower'}:
                units += 1.
            continue
        if char in '{}_^':
            index += 1
            continue
        units += .45 if char.isspace() else 1.
        index += 1
    return max(1., units)


def move_annotation_blocks_from_panel_labels(pages):
    """Translate each panel's complete annotation set clear of its label."""
    for page in pages:
        for panel in page['panels']:
            if panel.get('reuse') or not panel.get('annotations'):
                continue
            label = panel_label_reserved_box(page, panel)
            items = panel['annotations']
            current = annotation_box(page,panel,items)
            if not boxes_overlap(current,label):
                continue
            width = page['width']*(panel['geometry'][2]-panel['geometry'][0])
            height = page['height']*(panel['geometry'][3]-panel['geometry'][1])
            gap_x = .35*(body_text_pixels(page)+1)/width
            gap_y = .35*(body_text_pixels(page)+1)/height
            frame = [panel['margins'][0]+gap_x,panel['margins'][2]+gap_y,
                     1.-panel['margins'][1]-gap_x,1.-panel['margins'][3]-gap_y]
            candidates = [
                (label[2]+gap_x-current[0],0.),
                (0.,label[1]-gap_y-current[3]),
            ]
            feasible=[]
            for dx,dy in candidates:
                box=[current[0]+dx,current[1]+dy,current[2]+dx,current[3]+dy]
                if (box[0] < frame[0] or box[1] < frame[1] or
                        box[2] > frame[2] or box[3] > frame[3] or
                        boxes_overlap(box,label)):
                    continue
                feasible.append((math.hypot(dx*width,dy*height),dx,dy))
            if not feasible:
                raise ValueError('scientific annotation block cannot clear panel label: '
                                 +page['filename']+' '+panel['id'])
            unused,dx,dy=min(feasible)
            for item in items:
                item['x'] += dx
                item['y'] += dy
            if boxes_overlap(annotation_box(page,panel,items),label):
                raise ValueError('scientific annotation block still overlaps panel label: '
                                 +page['filename']+' '+panel['id'])


def verify_common_comparison_y_ranges(pages):
    """Fail closed if a final layout breaks an established comparison scale."""
    for page in pages:
        if not page['role'].startswith('balancing.'):
            continue
        upper = [panel for panel in page['panels']
                 if not panel.get('reuse') and panel['id'].startswith('upper.')]
        if not upper:
            continue
        signatures = {(panel.get('log_y', False), tuple(panel['y_range']))
                      for panel in upper}
        if len(signatures) != 1:
            raise ValueError('stacked comparison panels lost their common y scale: '
                             + page['filename'])


def reserve_panel_label_data_headroom(pages):
    """Clear the immutable corner anchor without moving a scientific point."""
    for page in pages:
        for panel in page['panels']:
            if panel.get('reuse'):
                continue
            label = panel_label_reserved_box(page, panel)
            width = page['width'] * (panel['geometry'][2] - panel['geometry'][0])
            height = page['height'] * (panel['geometry'][3] - panel['geometry'][1])
            left, right, bottom, top = panel['margins']
            frame_width, frame_height = 1.-left-right, 1.-bottom-top
            # Match the native marker/error occupancy: visible ink plus one
            # physical clearance margin below the panel-letter envelope.
            # The renderer reserves .22 em of marker ink plus .12 em of
            # clearance.  Keep one additional physical pixel so a point that
            # lands exactly on the calculated boundary cannot overlap after
            # TSV decimal serialization and ROOT coordinate reconstruction.
            target_fraction = ((label[1]-bottom)/frame_height -
                               (.34*body_text_pixels(page)+1.) /
                               (height*frame_height))
            if not 0. < target_fraction < 1.:
                raise ValueError('panel-label clearance exceeds the frame: '
                                 + page['filename']+' '+panel['id'])
            xmin, xmax = panel['x_range']
            def x_value(ndc):
                fraction = (ndc-left)/frame_width
                if panel.get('log_x'):
                    return xmin*math.exp(math.log(xmax/xmin)*fraction)
                return xmin+(xmax-xmin)*fraction
            # A marker or line can touch the label even when its stored bin
            # stops just outside it. Include the native ink/clearance envelope
            # in the horizontal peak search as well as the vertical reserve.
            ink_x = (.34*body_text_pixels(page)+1.) / width
            label_x_low = x_value(label[0]-ink_x)
            label_x_high = x_value(label[2]+ink_x)
            peaks=[]
            for series in panel['series']:
                for point in series['points']:
                    y = point.get('y')
                    x = point.get('display_x')
                    if (point.get('state') != 'DRAW' or y is None or x is None or
                            not math.isfinite(y) or not math.isfinite(x)):
                        continue
                    bin_low = point.get('bin_low')
                    bin_high = point.get('bin_high')
                    if bin_low is None or bin_high is None:
                        half = .5 if series.get('draw_mode') == 'categories' else 0.
                        bin_low, bin_high = x-half, x+half
                    if (bin_high < xmin or bin_low > xmax or
                            bin_high < label_x_low or bin_low > label_x_high):
                        continue
                    high = y+(point.get('error') or 0.)
                    if not math.isfinite(high) or (panel.get('log_y') and high <= 0.):
                        continue
                    # Match native visibility. A wholly cropped marker must
                    # not undo an intentional display limit such as the
                    # multiplicity ratio cap.
                    if (high < panel['y_range'][0] or
                            y-(point.get('error') or 0.) > panel['y_range'][1]):
                        continue
                    peaks.append(high)
            if not peaks:
                continue
            low, high = panel['y_range']
            peak=max(peaks)
            if panel.get('log_y'):
                if low <= 0. or peak <= low:
                    continue
                displayed = math.log(peak/low)/math.log(high/low)
                required = low*math.exp(math.log(peak/low)/target_fraction)
            else:
                displayed = (peak-low)/(high-low)
                required = low+(peak-low)/target_fraction
            if displayed > target_fraction:
                panel['y_range'][1] = max(high, required)


def synchronize_complete_comparison_y_ranges(pages):
    """Retain one full upper-panel scale for every balancing comparison."""
    for page in pages:
        if not page['role'].startswith('balancing.'):
            continue
        panels = [panel for panel in page['panels']
                  if not panel.get('reuse') and panel['id'].startswith('upper.')]
        if not panels:
            continue
        signatures={(panel.get('log_y',False),panel['y_range'][0])
                    for panel in panels}
        if len(signatures) != 1:
            raise ValueError('balancing upper panels differ before synchronization: '
                             +page['filename'])
        high=max(panel['y_range'][1] for panel in panels)
        for panel in panels:
            panel['y_range'][1]=high
