from flask import Blueprint, redirect, render_template, request, send_file, send_from_directory, url_for

import main as controller

web = Blueprint("web", __name__)


@web.get("/")
def index():
    return render_template("index.html", **controller.get_page_data())


@web.post("/search")
def search():
    controller.handle_search(request.form)
    return redirect(url_for("web.index"))


@web.post("/reset")
def reset():
    controller.handle_reset()
    return redirect(url_for("web.index"))


@web.get("/photos/<name>")
def photo(name):
    return send_from_directory(controller.PHOTO_DIR, name)


@web.get("/export")
def export():
    return send_file(
        controller.build_excel(),
        as_attachment=True,
        download_name="listings.xlsx",
    )