"""网页入口和 API 蓝图注册。"""
from flask import Blueprint, current_app, render_template, send_from_directory

from .routes import courses, plans, sessions

api = Blueprint('api', __name__)
api.register_blueprint(sessions.api)
api.register_blueprint(courses.api)
api.register_blueprint(plans.api)


@api.route('/license')
def license_text():
    return send_from_directory(current_app.config['LICENSE_DIR'], 'LICENSE',
                               mimetype='text/plain')


@api.route('/')
def index():
    return render_template('index.html')
