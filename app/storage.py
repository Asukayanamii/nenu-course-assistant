"""JSON 文件持久化存储"""
import json
import os
import tempfile
import threading
import uuid
import sys
import time

if getattr(sys, 'frozen', False):
    _DATA_BASE = os.path.dirname(sys.executable)
else:
    _DATA_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DATA_DIR = os.path.join(_DATA_BASE, 'data')
DATA_FILE = os.path.join(DATA_DIR, 'storage.json')
TEMPLATE_FILE = os.path.join(DATA_DIR, 'storage.template.json')

COOKIE_DOMAIN = 'bkjx.nenu.edu.cn'
SHARED_COOKIE_DOMAIN = '.nenu.edu.cn'

# NENU 用 Apereo CAS 标准票根名；这张票可反复换出新的业务会话
TICKET_COOKIE_NAMES = ('CASTGC',)

# 必须发给认证中心的 Cookie：票根 + 浏览器指纹（指纹用于通过多因子风控）
AUTH_COOKIE_NAMES = (
    'CASTGC',
    'MOD_AUTH_CAS',
    'MULTIFACTOR_BROWSER_FINGERPRINT',
    'iPlanetDirectoryPro',
    'WIS_PER_ENC',
    'REFERERCE_TOKEN',
    'happyVoyage',
)

# 认证中心自己域的会话 Cookie，随票根一起应归认证侧
AUTH_SESSION_COOKIE_NAMES = ('JSESSIONID', 'route', 'acw_tc')

# 出现任意一个，即可判定这段 Cookie 来自认证中心而非选课系统
AUTH_SIDE_MARKERS = (
    'CASTGC',
    'MOD_AUTH_CAS',
    'MULTIFACTOR_BROWSER_FINGERPRINT',
    'WIS_PER_ENC',
    'REFERERCE_TOKEN',
    'happyVoyage',
)

_default = {
    'cookies': {},           # cookie_dict（扁平镜像，兼容旧版本）
    'cookie_jar': [],        # [{name, value, domain, path, expires}] 多域会话，含自动续期票据
    'grab_list': [],         # [{kcrwdm, kcmc, jxbmc, teaxms, pkrs, jxbrs, xqjc}, ...]
    'config': {},            # 选课配置缓存
    'xklxdm': '08',          # 选课类型代码，预选=08
    'settings': {},          # 本地设置（保活开关等）
    'updated_at': '',
}


def classify_cookies(cookie_dict):
    """把一段 Cookie 归类成多域 jar。

    判定这段 Cookie 来自哪个域名：
      - 含认证中心特有 Cookie（CASTGC / MOD_AUTH_CAS / 指纹 等）
        说明来自认证中心：票根与指纹归 .nenu.edu.cn 才能递出去，
        其 JSESSIONID / route 等属于认证侧会话，直接丢弃以免混进选课系统请求
      - 否则视为来自选课系统，业务 Cookie 归 bkjx 域
    """
    auth_side = any(name in cookie_dict for name in AUTH_SIDE_MARKERS)
    jar = []
    for name, value in cookie_dict.items():
        if not name or not value:
            continue
        if name in AUTH_COOKIE_NAMES:
            domain = SHARED_COOKIE_DOMAIN
        elif auth_side and name in AUTH_SESSION_COOKIE_NAMES:
            continue
        else:
            domain = COOKIE_DOMAIN
        jar.append({
            'name': name,
            'value': value,
            'domain': domain,
            'path': '/',
            'expires': None,
        })
    return jar


def _migrate_legacy_cookies(flat):
    """旧格式（扁平 dict）→ 多域 jar，无需人工干预"""
    return classify_cookies(flat or {})


_lock = threading.RLock()


def _initial():
    if os.path.isfile(TEMPLATE_FILE):
        with open(TEMPLATE_FILE, encoding='utf-8') as f:
            return json.load(f)
    return json.loads(json.dumps(_default))


def load():
    with _lock:
        try:
            with open(DATA_FILE, encoding='utf-8') as f:
                data = json.load(f)
                if not isinstance(data, dict):
                    raise ValueError('invalid storage')
                return data
        except FileNotFoundError:
            pass
        except (ValueError, UnicodeError):
            # 保留损坏的原文件供本机恢复，备份也含敏感信息。
            os.replace(DATA_FILE, f'{DATA_FILE}.{uuid.uuid4().hex}.corrupt')
        data = _initial()
        save(data)
        return data


def save(data):
    with _lock:
        os.makedirs(DATA_DIR, exist_ok=True)
        data['updated_at'] = time.strftime('%Y-%m-%d %H:%M:%S')
        with tempfile.NamedTemporaryFile(mode='w', dir=DATA_DIR, prefix='storage.',
                                         suffix='.tmp', delete=False, encoding='utf-8') as f:
            path = f.name
        try:
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(path, DATA_FILE)
        finally:
            if os.path.exists(path):
                os.unlink(path)


def _update(**fields):
    with _lock:
        data = load()
        data.update(fields)
        save(data)


def get_cookies():
    return load().get('cookies', {})


def save_cookies(cookie_dict):
    _update(cookies=cookie_dict)


def get_cookie_jar():
    """读取多域会话 Cookie；旧数据自动迁移，无需人工干预"""
    data = load()
    if 'cookie_jar' in data:
        return data.get('cookie_jar') or []
    return _migrate_legacy_cookies(data.get('cookies', {}))


def save_cookie_jar(jar):
    """保存多域会话 Cookie，并同步扁平镜像供旧版本读取"""
    flat = {}
    for c in jar:
        name = c.get('name')
        if name:
            flat[name] = c.get('value', '')
    _update(cookies=flat, cookie_jar=jar)


def clear_login():
    """登录与课程列表共用一个文件，只替换登录相关字段。"""
    with _lock:
        data = load()
        settings = data.get('settings') or {}
        for field in ('session_mode', 'temporary_login'):
            settings.pop(field, None)
        data.update(cookies={}, cookie_jar=[], config={}, settings=settings)
        save(data)


def get_settings():
    return load().get('settings', {})


def save_settings(cfg):
    with _lock:
        _update(settings={**get_settings(), **cfg})


def grab_list_snapshot():
    data = load()
    return data.get('grab_list', []), data.get('grab_revision', 0)


def get_grab_list():
    return grab_list_snapshot()[0]


def save_grab_list(items, *, expected_revision):
    """单个程序实例内，版本核对和落盘不可分割。"""
    with _lock:
        data = load()
        current = data.get('grab_revision', 0)
        if type(expected_revision) is not int or expected_revision != current:
            return None
        data.update(grab_list=items, grab_revision=current + 1)
        save(data)
        return current + 1


def get_config():
    return load().get('config', {})


def save_config(cfg):
    _update(config=cfg)


def get_xklxdm():
    return load().get('xklxdm', '08')


def save_xklxdm(val):
    _update(xklxdm=val)
