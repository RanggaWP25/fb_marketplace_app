from flask import Flask

from routes import web


def create_app():
    app = Flask(__name__, template_folder="views", static_folder="static")
    app.register_blueprint(web)
    return app


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=5000)
