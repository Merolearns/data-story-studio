"""Data Story Studio: profile a CSV, build charts, assemble a story.

Profiling and charting are deterministic (see engine.py) and use only
the standard library for CSV work. No model calls, no external assets.
"""

import html
import os
import re
import secrets
from functools import wraps

from flask import (
    Flask,
    Response,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

import engine
from store import Store, check_password

DEMO_EMAIL = "demo@datastory.local"
DEMO_PASSWORD = "demo1234"
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_UPLOAD = engine.MAX_BYTES
SAMPLE_DIR = os.path.join(os.path.dirname(__file__), "data", "samples")
SAMPLES = {
    "sales": ("Monthly sales (sample)", "monthly_sales.csv"),
    "traffic": ("Website traffic (sample)", "website_traffic.csv"),
}
TAGLINE = "Upload a CSV, get a profile and chart ideas, then assemble a one-page story."


def load_sample(key):
    _, filename = SAMPLES[key]
    with open(os.path.join(SAMPLE_DIR, filename), encoding="utf-8") as fh:
        return fh.read()


def create_app(config=None):
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.environ.get("DATA_STORY_SECRET_KEY", "dev-only-change-me"),
        DB_PATH=os.environ.get("DATA_STORY_DB", "datastory.db"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=MAX_UPLOAD + 65536,
    )
    app.config.update(config or {})
    store = Store(app.config["DB_PATH"])
    app.extensions["store"] = store
    seed_demo(store)

    # -- helpers -------------------------------------------------------
    def csrf_token():
        if "csrf" not in session:
            session["csrf"] = secrets.token_hex(16)
        return session["csrf"]

    @app.before_request
    def load_user():
        g.user = store.user_by_id(session["user_id"]) if session.get("user_id") else None
        if request.method == "POST":
            # The JSON reorder endpoint is a POST too; it carries the
            # token in the JSON body instead of a form field.
            if request.is_json:
                sent = (request.get_json(silent=True) or {}).get("csrf_token", "")
            else:
                sent = request.form.get("csrf_token", "")
            if not session.get("csrf") or not secrets.compare_digest(sent, session["csrf"]):
                abort(400, "Invalid CSRF token.")

    @app.context_processor
    def helpers():
        return {"csrf_token": csrf_token, "user": g.get("user"), "tagline": TAGLINE}

    def login_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not g.user:
                return redirect(url_for("login"))
            return view(*args, **kwargs)
        return wrapped

    def own_dataset(dataset_id):
        row = store.dataset_for_user(dataset_id, g.user["id"])
        if row is None:
            abort(404)
        return row

    def own_story(story_id):
        row = store.story_for_user(story_id, g.user["id"])
        if row is None:
            abort(404)
        return row

    def rows_for(dataset):
        _, rows = engine.parse_csv(dataset["csv_text"])
        return rows

    def chart_svg_for(chart_row):
        dataset = store.dataset_for_user(chart_row["dataset_id"], g.user["id"])
        if dataset is None:
            return ""
        data = engine.build_chart_data(rows_for(dataset), chart_row["spec"])
        return engine.render_svg(data)

    app.jinja_env.filters["chart_svg"] = lambda chart: chart_svg_for(chart)

    # -- auth ----------------------------------------------------------
    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            user = store.user_by_email(request.form.get("email", "").strip())
            if user and check_password(request.form.get("password", ""), user["password_hash"]):
                session.clear()
                session["user_id"] = user["id"]
                return redirect(url_for("dashboard"))
            flash("Email or password did not match.", "error")
        return render_template("auth.html", mode="login")

    @app.route("/signup", methods=["GET", "POST"])
    def signup():
        if request.method == "POST":
            email = request.form.get("email", "").strip()
            password = request.form.get("password", "")
            if not EMAIL_RE.match(email):
                flash("Enter a valid email address.", "error")
            elif len(password) < 8:
                flash("Password needs at least 8 characters.", "error")
            else:
                user_id = store.create_user(email, password)
                if user_id is None:
                    flash("That email already has an account. Log in instead.", "error")
                else:
                    session.clear()
                    session["user_id"] = user_id
                    return redirect(url_for("dashboard"))
        return render_template("auth.html", mode="signup")

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.route("/healthz")
    def healthz():
        try:
            store.ping()
        except Exception:
            return {"ok": False}, 503
        return {"ok": True}

    # -- dashboard -------------------------------------------------------
    @app.route("/")
    @login_required
    def dashboard():
        stats = store.stats_for_user(g.user["id"])
        return render_template(
            "dashboard.html", stats=stats,
            datasets=store.datasets_for_user(g.user["id"], limit=5),
            stories=store.stories_for_user(g.user["id"], limit=5))

    # -- datasets --------------------------------------------------------
    @app.route("/datasets")
    @login_required
    def datasets():
        return render_template(
            "datasets.html", datasets=store.datasets_for_user(g.user["id"]))

    @app.route("/datasets/new", methods=["GET", "POST"])
    @login_required
    def new_dataset():
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            sample_key = request.form.get("sample", "")
            text, source = "", "paste"
            upload = request.files.get("file")
            if sample_key in SAMPLES:
                text, source = load_sample(sample_key), "sample"
                name = name or SAMPLES[sample_key][0]
            elif upload and upload.filename:
                if not upload.filename.lower().endswith(".csv"):
                    flash("Upload a .csv file.", "error")
                    return render_template("dataset_new.html", samples=SAMPLES)
                raw = upload.read()
                if len(raw) > MAX_UPLOAD:
                    flash("File is over the 1 MB limit.", "error")
                    return render_template("dataset_new.html", samples=SAMPLES)
                try:
                    text = raw.decode("utf-8-sig")
                except UnicodeDecodeError:
                    flash("That file is not readable as UTF-8 text.", "error")
                    return render_template("dataset_new.html", samples=SAMPLES)
                source = "upload"
                name = name or os.path.splitext(os.path.basename(upload.filename))[0]
            else:
                text = request.form.get("text", "")
            text = (text or "").strip()
            if not text:
                flash("Upload a CSV, paste CSV text, or pick a sample.", "error")
            else:
                try:
                    _, _, profile = engine.profile_csv(text)
                except ValueError as exc:
                    flash(str(exc), "error")
                    return render_template("dataset_new.html", samples=SAMPLES)
                dataset_id = store.create_dataset(
                    g.user["id"], name or "Untitled dataset", source, text, profile)
                return redirect(url_for("dataset_detail", dataset_id=dataset_id))
        return render_template("dataset_new.html", samples=SAMPLES)

    @app.route("/datasets/<int:dataset_id>")
    @login_required
    def dataset_detail(dataset_id):
        row = own_dataset(dataset_id)
        recs = engine.recommend_charts(row["profile"])
        stories = store.stories_for_user(g.user["id"])
        charts = store.charts_for_user(g.user["id"], dataset_id=dataset_id)
        previews = []
        rows = rows_for(row)
        for rec in recs:
            data = engine.build_chart_data(rows, rec)
            previews.append(engine.render_svg(data))
        return render_template(
            "dataset_detail.html", dataset=row, recommendations=recs,
            previews=previews, stories=stories, charts=charts)

    @app.route("/datasets/<int:dataset_id>/delete", methods=["POST"])
    @login_required
    def delete_dataset(dataset_id):
        if not store.delete_dataset(dataset_id, g.user["id"]):
            abort(404)
        flash("Dataset deleted.")
        return redirect(url_for("datasets"))

    # -- charts ----------------------------------------------------------
    @app.route("/datasets/<int:dataset_id>/charts/new", methods=["GET", "POST"])
    @login_required
    def new_chart(dataset_id):
        row = own_dataset(dataset_id)
        columns = [c["name"] for c in row["profile"]["columns"]]
        spec = {
            "chart_type": request.values.get("chart_type", "bar"),
            "x": request.values.get("x", columns[0] if columns else ""),
            "y": request.values.get("y", ""),
            "agg": request.values.get("agg", "sum"),
            "title": request.values.get("title", ""),
        }
        if request.method == "POST":
            if spec["chart_type"] not in engine.CHART_TYPES:
                flash("Pick a valid chart type.", "error")
            elif spec["x"] not in columns:
                flash("Pick a valid X column.", "error")
            elif spec["y"] and spec["y"] not in columns:
                flash("Pick a valid Y column.", "error")
            else:
                title = spec["title"] or f"{spec['y'] or 'Count'} by {spec['x']}"
                spec["title"] = title
                chart_id = store.create_chart(g.user["id"], dataset_id, title, spec)
                flash("Chart saved.")
                return redirect(url_for("dataset_detail", dataset_id=dataset_id,
                                        saved=chart_id))
        preview = ""
        try:
            data = engine.build_chart_data(rows_for(row), spec)
            preview = engine.render_svg(data)
        except Exception:
            preview = ""
        return render_template(
            "chart_builder.html", dataset=row, columns=columns, spec=spec,
            preview=preview, chart_types=engine.CHART_TYPES,
            aggregations=engine.AGGREGATIONS)

    @app.route("/api/chart-preview", methods=["POST"])
    @login_required
    def api_chart_preview():
        payload = request.get_json(silent=True) or {}
        dataset = store.dataset_for_user(payload.get("dataset_id", 0), g.user["id"])
        if dataset is None:
            return jsonify({"error": "dataset not found"}), 404
        spec = {
            "chart_type": payload.get("chart_type", "bar"),
            "x": payload.get("x", ""), "y": payload.get("y", ""),
            "agg": payload.get("agg", "sum"), "title": payload.get("title", ""),
        }
        if spec["chart_type"] not in engine.CHART_TYPES:
            return jsonify({"error": "invalid chart type"}), 400
        data = engine.build_chart_data(rows_for(dataset), spec)
        return jsonify({"svg": engine.render_svg(data), "data": data})

    @app.route("/charts/<int:chart_id>/delete", methods=["POST"])
    @login_required
    def delete_chart(chart_id):
        chart = store.chart_for_user(chart_id, g.user["id"])
        if chart is None:
            abort(404)
        store.delete_chart(chart_id, g.user["id"])
        flash("Chart deleted.")
        return redirect(url_for("dataset_detail", dataset_id=chart["dataset_id"]))

    # -- stories ---------------------------------------------------------
    @app.route("/stories")
    @login_required
    def stories():
        return render_template(
            "stories.html", stories=store.stories_for_user(g.user["id"]))

    @app.route("/stories/new", methods=["POST"])
    @login_required
    def new_story():
        title = request.form.get("title", "").strip() or "Untitled story"
        story_id = store.create_story(g.user["id"], title)
        return redirect(url_for("story_builder", story_id=story_id))

    @app.route("/stories/<int:story_id>")
    @login_required
    def story_view(story_id):
        story = own_story(story_id)
        rendered = render_blocks(story, store, g.user["id"])
        return render_template("story_view.html", story=story, rendered=rendered)

    @app.route("/stories/<int:story_id>/build")
    @login_required
    def story_builder(story_id):
        story = own_story(story_id)
        rendered = render_blocks(story, store, g.user["id"])
        charts = store.charts_for_user(g.user["id"])
        datasets = store.datasets_for_user(g.user["id"])
        return render_template(
            "story_builder.html", story=story, rendered=rendered,
            charts=charts, datasets=datasets)

    @app.route("/stories/<int:story_id>/add-chart", methods=["POST"])
    @login_required
    def story_add_chart(story_id):
        story = own_story(story_id)
        # Either an existing saved chart, or an ad-hoc spec from a
        # dataset recommendation ("Add to story").
        chart_id = request.form.get("chart_id", "")
        blocks = list(story["blocks"])
        if chart_id:
            chart = store.chart_for_user(int(chart_id), g.user["id"]) \
                if chart_id.isdigit() else None
            if chart is None:
                abort(404)
            blocks.append({"kind": "chart", "chart_id": chart["id"]})
        else:
            dataset_id = request.form.get("dataset_id", "")
            dataset = store.dataset_for_user(int(dataset_id), g.user["id"]) \
                if dataset_id.isdigit() else None
            if dataset is None:
                abort(404)
            spec = {
                "chart_type": request.form.get("chart_type", "bar"),
                "x": request.form.get("x", ""), "y": request.form.get("y", ""),
                "agg": request.form.get("agg", "sum"),
                "title": request.form.get("title", ""),
            }
            if spec["chart_type"] not in engine.CHART_TYPES:
                abort(400)
            title = spec["title"] or f"{spec['y'] or 'Count'} by {spec['x']}"
            spec["title"] = title
            new_id = store.create_chart(g.user["id"], dataset["id"], title, spec)
            blocks.append({"kind": "chart", "chart_id": new_id})
        store.update_story(story_id, g.user["id"], blocks=blocks)
        flash("Chart added to story.")
        return redirect(url_for("story_builder", story_id=story_id))

    @app.route("/stories/<int:story_id>/add-text", methods=["POST"])
    @login_required
    def story_add_text(story_id):
        story = own_story(story_id)
        text = request.form.get("text", "").strip()
        heading = request.form.get("heading", "").strip()
        if not text and not heading:
            flash("Write something for the text block first.", "error")
            return redirect(url_for("story_builder", story_id=story_id))
        blocks = list(story["blocks"])
        blocks.append({"kind": "text", "heading": heading, "text": text})
        store.update_story(story_id, g.user["id"], blocks=blocks)
        return redirect(url_for("story_builder", story_id=story_id))

    @app.route("/stories/<int:story_id>/blocks/<int:index>/move", methods=["POST"])
    @login_required
    def story_move_block(story_id, index):
        story = own_story(story_id)
        direction = request.form.get("direction", "")
        blocks = list(story["blocks"])
        if not (0 <= index < len(blocks)):
            abort(404)
        target = index - 1 if direction == "up" else index + 1 if direction == "down" else index
        if 0 <= target < len(blocks) and target != index:
            blocks[index], blocks[target] = blocks[target], blocks[index]
            store.update_story(story_id, g.user["id"], blocks=blocks)
        return redirect(url_for("story_builder", story_id=story_id))

    @app.route("/stories/<int:story_id>/blocks/<int:index>/delete", methods=["POST"])
    @login_required
    def story_delete_block(story_id, index):
        story = own_story(story_id)
        blocks = list(story["blocks"])
        if not (0 <= index < len(blocks)):
            abort(404)
        blocks.pop(index)
        store.update_story(story_id, g.user["id"], blocks=blocks)
        return redirect(url_for("story_builder", story_id=story_id))

    @app.route("/stories/<int:story_id>/reorder", methods=["POST"])
    @login_required
    def story_reorder(story_id):
        story = own_story(story_id)
        payload = request.get_json(silent=True) or {}
        order = payload.get("order", [])
        blocks = list(story["blocks"])
        if sorted(order) != list(range(len(blocks))):
            return jsonify({"error": "invalid order"}), 400
        store.update_story(story_id, g.user["id"],
                           blocks=[blocks[i] for i in order])
        return jsonify({"ok": True})

    @app.route("/stories/<int:story_id>/rename", methods=["POST"])
    @login_required
    def story_rename(story_id):
        own_story(story_id)
        title = request.form.get("title", "").strip()
        if title:
            store.update_story(story_id, g.user["id"], title=title)
        return redirect(url_for("story_builder", story_id=story_id))

    @app.route("/stories/<int:story_id>/delete", methods=["POST"])
    @login_required
    def delete_story(story_id):
        if not store.delete_story(story_id, g.user["id"]):
            abort(404)
        flash("Story deleted.")
        return redirect(url_for("stories"))

    @app.route("/stories/<int:story_id>/export.md")
    @login_required
    def story_export_md(story_id):
        story = own_story(story_id)
        body = story_markdown(story, store, g.user["id"])
        return Response(body, mimetype="text/markdown", headers={
            "Content-Disposition": f'attachment; filename="story-{story_id}.md"'})

    @app.route("/stories/<int:story_id>/export.html")
    @login_required
    def story_export_html(story_id):
        story = own_story(story_id)
        body = story_html(story, store, g.user["id"])
        return Response(body, mimetype="text/html", headers={
            "Content-Disposition": f'attachment; filename="story-{story_id}.html"'})

    return app


def render_blocks(story, store, user_id):
    """Resolve story blocks to renderable items (chart -> SVG)."""
    out = []
    for i, block in enumerate(story["blocks"]):
        if block.get("kind") == "chart":
            chart = store.chart_for_user(block.get("chart_id", 0), user_id)
            svg = ""
            if chart is not None:
                dataset = store.dataset_for_user(chart["dataset_id"], user_id)
                if dataset is not None:
                    _, rows = engine.parse_csv(dataset["csv_text"])
                    data = engine.build_chart_data(rows, chart["spec"])
                    svg = engine.render_svg(data)
            out.append({"index": i, "kind": "chart", "chart": chart, "svg": svg})
        else:
            out.append({"index": i, "kind": "text",
                        "heading": block.get("heading", ""),
                        "text": block.get("text", "")})
    return out


def story_markdown(story, store, user_id):
    lines = [f"# {story['title']}", ""]
    for block in render_blocks(story, store, user_id):
        if block["kind"] == "text":
            if block["heading"]:
                lines += [f"## {block['heading']}", ""]
            lines += [block["text"], ""]
        elif block["chart"] is not None:
            chart = block["chart"]
            spec = chart["spec"]
            lines += [f"## {chart['title']}", "",
                      f"Chart: {spec.get('chart_type')} of "
                      f"{spec.get('y') or 'count'} by {spec.get('x')} "
                      f"({spec.get('agg')}).", ""]
    lines += ["---", "Built with Data Story Studio."]
    return "\n".join(lines) + "\n"


def story_html(story, store, user_id):
    parts = [
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">",
        f"<title>{html.escape(story['title'])}</title>",
        "<style>body{font-family:system-ui,sans-serif;max-width:820px;"
        "margin:2rem auto;padding:0 1rem;color:#16222e;line-height:1.6}"
        "h1{letter-spacing:-.01em}.chart-svg{width:100%;height:auto}"
        ".chart-svg text{fill:#5b6a77;font-size:12px}"
        ".chart-svg .chart-title{fill:#16222e;font-size:16px;font-weight:700}"
        ".axis{stroke:#d9e0e7}</style></head><body>",
        f"<h1>{html.escape(story['title'])}</h1>",
    ]
    for block in render_blocks(story, store, user_id):
        if block["kind"] == "text":
            if block["heading"]:
                parts.append(f"<h2>{html.escape(block['heading'])}</h2>")
            parts.append(f"<p>{html.escape(block['text'])}</p>")
        elif block["svg"]:
            parts.append(block["svg"])
    parts.append("<hr><p><small>Built with Data Story Studio.</small></p></body></html>")
    return "".join(parts)


def seed_demo(store):
    if store.user_by_email(DEMO_EMAIL):
        return
    user_id = store.create_user(DEMO_EMAIL, DEMO_PASSWORD)
    text = load_sample("sales")
    _, _, profile = engine.profile_csv(text)
    dataset_id = store.create_dataset(
        user_id, SAMPLES["sales"][0], "sample", text, profile)
    recs = engine.recommend_charts(profile)
    chart_ids = []
    for rec in recs[:2]:
        chart_ids.append(store.create_chart(
            user_id, dataset_id, rec["title"], rec))
    blocks = [
        {"kind": "text", "heading": "Monthly sales at a glance",
         "text": "Revenue and units trend upward through the year. "
                 "The charts below are built from the bundled sample dataset."},
    ] + [{"kind": "chart", "chart_id": cid} for cid in chart_ids]
    store.create_story(user_id, "Monthly sales story", blocks)


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=int(os.environ.get("PORT", "5008")))
