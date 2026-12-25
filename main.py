#!/usr/bin/env python3
"""NENU 选课辅助 — 入口"""
import os
import sys
import socket
import webbrowser
import logging

if getattr(sys, 'frozen', False):
    _BASE = sys._MEIPASS
else:
    _BASE = os.path.abspath(os.path.dirname(__file__))
# 确保能正确 import app 包
sys.path.insert(0, _BASE)

import threading

from flask import Flask
from werkzeug.serving import make_server
from app.web import api
from app import session_manager, storage

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')


def _resume_browser():
    """上次用的是内置浏览器登录，则在后台静默恢复，登录态自动续上"""
    try:
        settings = storage.get_settings()
        if settings.get('temporary_login') or settings.get('session_mode') != session_manager.MODE_BROWSER:
            return
        ok, msg = session_manager.start_browser(headless=True)
        if ok:
            logging.getLogger(__name__).info('已恢复内置浏览器登录态')
        else:
            logging.getLogger(__name__).warning('恢复内置浏览器失败: %s', msg)
    except Exception as e:
        logging.getLogger(__name__).warning('恢复内置浏览器异常: %s', e)


def create_app():
    template_dir = os.path.join(_BASE, 'app', 'templates')
    static_dir = os.path.join(_BASE, 'app', 'static')
    app = Flask(__name__, template_folder=template_dir, static_folder=static_dir, static_url_path='/static')
    app.config['LICENSE_DIR'] = _BASE
    app.secret_key = os.urandom(32)
    app.register_blueprint(api)
    session_manager.start_heartbeat()
    threading.Thread(target=_resume_browser, name='browser-resume', daemon=True).start()
    return app


def find_free_port(start=5000):
    """从 start 起递增查找可用端口"""
    for port in range(start, start + 100):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(('127.0.0.1', port))
                return port
            except OSError:
                continue
    return None


APP_VERSION = 'v3.0.11'


if __name__ == '__main__':
    app = create_app()
    port = find_free_port(5000)
    if port is None:
        print("错误: 无法找到可用端口")
        sys.exit(1)
    print("=" * 50)
    print(f"NENU 选课辅助 {APP_VERSION}")
    print("=" * 50)
    print(f"\n  地址: http://127.0.0.1:{port}")
    print("仅限非商业学习交流，禁止倒卖、恶意抢课与攻击服务。请先阅读 LICENSE。")
    print("关闭网页不会停止任务，请先在页面停止任务再退出程序。")
    print("\n使用说明:")
    print("  推荐：点击网页上的「打开登录窗口」，在弹出的浏览器里登录一次")
    print("        （勾选「7天免登录」）——之后登录态由该窗口自动维持，无需再复制 Cookie")
    print("  备选：手动粘贴 Cookie（仅尽力保活，失效后需重新粘贴）")
    print("=" * 50)
    # 先绑定回环地址，确保浏览器打开时服务已经就绪。
    with make_server('127.0.0.1', port, app, threaded=True) as server:
        if getattr(sys, 'frozen', False) and '--no-open' not in sys.argv:
            threading.Thread(target=webbrowser.open, args=(f'http://127.0.0.1:{port}/',),
                             daemon=True).start()
        server.serve_forever()
