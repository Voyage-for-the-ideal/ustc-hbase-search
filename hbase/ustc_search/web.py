"""Minimal local search UI."""

from flask import Flask, render_template, request
from thriftpy2.thrift import TException

from .store import search


def create_app(search_func=search):
    app = Flask(__name__)

    @app.get("/")
    def index():
        query = request.args.get("q", "").strip()[:120]
        mode = "title" if request.args.get("mode") == "title" else "full"
        error = False
        results = []
        if query:
            try:
                results = search_func(query, mode)
            except (OSError, TException):
                app.logger.exception("HBase query failed")
                error = True
        return render_template(
            "search.html", q=query, mode=mode, results=results, error=error,
        ), 503 if error else 200

    return app
