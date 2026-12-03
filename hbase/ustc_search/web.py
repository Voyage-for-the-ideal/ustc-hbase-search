"""Local web interface for the public document archive."""

from flask import Flask, render_template, request
from thriftpy2.thrift import TException

from .store import parse_date, search


def create_app(search_func=search):
    app = Flask(__name__)

    @app.get("/")
    def index():
        query = request.args.get("q", "").strip()[:120]
        mode = "title" if request.args.get("mode") == "title" else "full"
        sort = "newest" if request.args.get("sort") == "newest" else "relevance"
        raw_from = request.args.get("date_from", "")
        raw_to = request.args.get("date_to", "")
        date_from, date_to = parse_date(raw_from), parse_date(raw_to)
        date_errors = {}
        if raw_from and date_from is None:
            date_errors["date_from"] = "请输入有效的起始日期（年-月-日）。"
        if raw_to and date_to is None:
            date_errors["date_to"] = "请输入有效的截止日期（年-月-日）。"
        reversed_dates = bool(date_from and date_to and date_from > date_to)
        if reversed_dates:
            date_errors["date_to"] = "截止日期应为起始日期当天或之后。"

        searched = bool(query or date_from or date_to)
        if searched and not query:
            sort = "newest"
        error = False
        results = []
        status = 400 if date_errors else 200
        if searched and not date_errors:
            try:
                results = search_func(query, mode, date_from=date_from, date_to=date_to, sort=sort)
            except (OSError, TException):
                app.logger.exception("HBase query failed")
                error = True
                status = 503
        return render_template(
            "search.html", q=query, mode=mode, sort=sort, searched=searched,
            date_from=date_from.isoformat() if date_from else "",
            date_to=date_to.isoformat() if date_to else "",
            date_errors=date_errors, reversed_dates=reversed_dates, results=results, error=error,
        ), status

    return app
