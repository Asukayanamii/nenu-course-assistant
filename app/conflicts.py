"""只读课表预判。编号定位教学任务，星期和节次用于发现潜在冲突。"""
import re
import unicodedata

from .pagination import POOLS

NUMBERS = r'\d{1,2}(?:-\d{1,2})?(?:,\d{1,2}(?:-\d{1,2})?)*'
SLOT = re.compile(
    rf'(?:星期|周|礼拜)([一二三四五六日天1-7])第?({NUMBERS})节'
    rf'(?:\((?:第)?({NUMBERS})?周?([单双])?周?\))?'
)
DAYS = dict(zip('一二三四五六日天', '12345677'))


def numbers(spec):
    values = set()
    for part in spec.split(','):
        bounds = part.split('-')
        low, high = int(bounds[0]), int(bounds[-1])
        if not 1 <= low <= high:
            return set()
        values.update(range(low, high + 1))
    return values


def schedule(value):
    if not isinstance(value, str) or not value.strip():
        return None
    text = unicodedata.normalize('NFKC', value).replace('、', ',')
    text = re.sub(r'[~至—–]', '-', text)
    result = {}
    for part in re.split(r';|\n|<br\s*/?>', text.strip(' ;\n'), flags=re.I):
        if not part.strip():
            continue
        match = SLOT.fullmatch(re.sub(r'\s+', '', part))
        if not match:
            return None
        day, periods, weeks, parity = match.groups()
        slots = numbers(periods)
        span = numbers(weeks or '1-99')
        if parity:
            span = {w for w in span if w % 2 == int(parity == '单')}
        if not slots or not span:
            return None
        for slot in slots:
            result.setdefault((DAYS.get(day, day), slot), set()).update(span)
    return result or None


def preview(target, selected):
    key = target.get('kcrwdm')
    if any(c.get('kcrwdm') == key for c in selected):
        return dict(status='already', matches=[])
    times = schedule(target.get('xqjc'))
    if not times:
        return dict(status='unknown', matches=[])
    matches = []
    incomplete = False
    for course in selected:
        other = schedule(course.get('xqjc'))
        if not other:
            incomplete = True
        elif any(times[k] & other[k] for k in times.keys() & other.keys()):
            matches.append({k: course.get(k) for k in
                            ('kcrwdm', 'kcmc', 'jxbmc', 'teaxms', 'jxbdm', '_xklxdm')})
    status = 'unknown' if incomplete else 'none'
    if len(matches) > 1:
        status = 'multiple'
    elif len(matches) == 1 and not incomplete:
        old = matches[0]
        if (isinstance(old['kcrwdm'], str) and old['kcrwdm'].strip() and old['kcmc']
                and old['jxbdm'] and old['_xklxdm'] in POOLS and target.get('kcptdm')):
            status = 'matched'
        else:
            status = 'unknown'
    return dict(status=status, matches=matches)
