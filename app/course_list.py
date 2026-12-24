"""课程列表的数据边界，持久化时只保留允许的课程字段。"""


def valid_items(items):
    return isinstance(items, list) and all(
        isinstance(c, dict) and isinstance(c.get('kcrwdm'), str) and c['kcrwdm'].strip()
        for c in items
    )


def clean_items(items):
    cleaned = []
    for item in items:
        cleaned.append({
            'kcrwdm': item.get('kcrwdm', ''),
            'kcmc': item.get('kcmc', ''),
            'jxbmc': item.get('jxbmc', ''),
            'teaxms': item.get('teaxms', ''),
            'pkrs': item.get('pkrs', 0),
            'jxbrs': item.get('jxbrs', 0),
            'xqjc': item.get('xqjc', ''),
            'xklxdm': item.get('xklxdm', ''),
            'kcptdm': item.get('kcptdm', ''),
            'group': str(item.get('group') or '').strip()[:24],
        })
    return cleaned
