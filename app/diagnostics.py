"""仅为任务日志提取诊断文本，不参与业务判断。"""
import re

SENSITIVE = re.compile(
    r'https?://|cookie|authorization|bearer\s|ticket|token|password|passwd|密码|口令|'
    r'jsessionid|castgc|session[_-]?id|(?:ST|TGT)-[A-Za-z0-9]|[A-Za-z0-9_-]{40,}|'
    r'<(?:html|script|form|input)\b', re.I)
COURSE = re.compile(r'《([^《》]{1,100})》\s*(?:上课)?时间(?:有|发生)?冲突')


def _message(data):
    message = next((data[k] for k in ('message', 'msg')
                    if isinstance(data.get(k), str) and data[k].strip()), '')
    text = ' '.join(message.split())
    return text


def brief(data):
    text = _message(data)
    if SENSITIVE.search(text):
        return '提示含敏感信息，已隐藏'
    if not text:
        return '服务端未提供提示'
    return text if len(text) <= 80 else text[:79] + '…'


def describe(data):
    """只读取标量业务码和提示。冲突名称仅从明确的冲突语句中提取。"""
    if isinstance(data, ClientFailure):
        return data.detail
    if not isinstance(data, dict):
        return '无有效业务响应'
    code = data.get('code')
    parts = [f'code={code}' if type(code) is int or (
        isinstance(code, str) and re.fullmatch(r'-?[0-9]{1,12}', code)) else '未返回有效业务码']
    text = _message(data)
    if SENSITIVE.search(text):
        parts.append('提示含敏感信息，已隐藏')
    elif text:
        names = list(dict.fromkeys(COURSE.findall(text)))[:3]
        if names:
            parts.append('冲突课程' + '、'.join(f'《{name}》' for name in names))
        parts.append('服务端提示「' + text[:300] + ('…' if len(text) > 300 else '') + '」')
    else:
        parts.append('服务端未提供提示')
    return ' · '.join(parts)


class ClientFailure(dict):
    """保留原有 API 字段，额外诊断仅在进程内使用，不随字典序列化。"""

    def __init__(self, code, message, status=None, data=None, cause=None):
        super().__init__(code=code, message=message)
        parts = [f'HTTP {status}'] if status is not None else []
        if cause:
            parts.append(cause)
        if isinstance(data, dict):
            parts.append(describe(data))
        parts.append(f'本地错误码 {code}')
        self.detail = ' · '.join(parts)
