import io
import json
import re

import pytest

from app import create_app

CSV = "date,region,revenue\n2026-01-01,North,100\n2026-01-02,South,200\n2026-01-03,North,300\n"


@pytest.fixture()
def client(tmp_path):
    app = create_app({"DB_PATH": str(tmp_path / "test.db"), "SECRET_KEY": "test",
                      "TESTING": True})
    return app.test_client()


def csrf(client, path="/login"):
    html = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def csrf_any(client):
    # Any page that renders a form works; the dashboard always does (logout).
    return csrf(client, "/")


def login(client, email="demo@datastory.local", password="demo1234"):
    return client.post("/login", data={
        "email": email, "password": password, "csrf_token": csrf(client)})


def signup(client, email="new@example.com", password="password123"):
    return client.post("/signup", data={
        "email": email, "password": password, "csrf_token": csrf(client, "/signup")})


def first_id(client, path, pattern):
    html = client.get(path).get_data(as_text=True)
    return int(re.search(pattern, html).group(1))


def demo_dataset_id(client):
    return first_id(client, "/datasets", r"/datasets/(\d+)")


def make_dataset(client, text=CSV, name="Test data"):
    token = csrf(client, "/datasets/new")
    resp = client.post("/datasets/new", data={
        "name": name, "text": text, "sample": "", "csrf_token": token})
    assert resp.status_code == 302, resp.get_data(as_text=True)
    return int(resp.headers["Location"].rstrip("/").split("/")[-1])


def make_story(client, title="My story"):
    token = csrf_any(client)
    resp = client.post("/stories/new", data={"title": title, "csrf_token": token})
    assert resp.status_code == 302
    return int(resp.headers["Location"].rstrip("/").split("/")[-2])


def test_healthz(client):
    resp = client.get("/healthz")
    assert resp.status_code == 200 and resp.get_json() == {"ok": True}


def test_dashboard_requires_login(client):
    resp = client.get("/")
    assert resp.status_code == 302 and "/login" in resp.headers["Location"]


def test_demo_login_seeded(client):
    assert login(client).status_code == 302
    html = client.get("/").get_data(as_text=True)
    assert "datasets" in html and "Monthly sales" in html
    ds = client.get("/datasets").get_data(as_text=True)
    assert "Monthly sales (sample)" in ds
    stories = client.get("/stories").get_data(as_text=True)
    assert "Monthly sales story" in stories


def test_auth_validation(client):
    assert "did not match" in login(client, password="nope-nope").get_data(as_text=True)
    assert "valid email" in signup(client, email="nope").get_data(as_text=True)
    assert "at least 8" in signup(client, password="short").get_data(as_text=True)
    assert "already has an account" in signup(
        client, email="demo@datastory.local").get_data(as_text=True)


def test_csrf_required(client):
    assert client.post("/login", data={
        "email": "demo@datastory.local", "password": "demo1234"}).status_code == 400
    login(client)
    assert client.post("/logout").status_code == 400


def test_paste_upload_and_profile_page(client):
    login(client)
    ds_id = make_dataset(client)
    page = client.get(f"/datasets/{ds_id}").get_data(as_text=True)
    assert "Column profile" in page
    assert "Recommended charts" in page
    assert "revenue" in page and "numeric" in page
    assert "<svg" in page  # recommendation previews are server-rendered


def test_file_upload_flow(client):
    login(client)
    token = csrf(client, "/datasets/new")
    resp = client.post("/datasets/new", data={
        "csrf_token": token,
        "file": (io.BytesIO(CSV.encode()), "sales.csv"),
    }, content_type="multipart/form-data")
    assert resp.status_code == 302


def test_upload_errors(client):
    login(client)
    token = csrf(client, "/datasets/new")
    resp = client.post("/datasets/new", data={
        "csrf_token": token,
        "file": (io.BytesIO(b"a,b\n1,2\n"), "data.txt"),
    }, content_type="multipart/form-data")
    assert ".csv file" in resp.get_data(as_text=True)
    token = csrf(client, "/datasets/new")
    resp = client.post("/datasets/new", data={
        "csrf_token": token, "text": "a,b\n1,2,3\n", "sample": ""})
    assert "Row 2" in resp.get_data(as_text=True)
    token = csrf(client, "/datasets/new")
    resp = client.post("/datasets/new", data={"csrf_token": token, "text": "  "})
    assert "Upload a CSV" in resp.get_data(as_text=True)


def test_sample_flow(client):
    login(client)
    token = csrf(client, "/datasets/new")
    resp = client.post("/datasets/new", data={"sample": "traffic", "csrf_token": token})
    assert resp.status_code == 302
    page = client.get(resp.headers["Location"]).get_data(as_text=True)
    assert "Website traffic (sample)" in page and "sessions" in page


def test_chart_builder_and_api_preview(client):
    login(client)
    ds_id = make_dataset(client)
    page = client.get(f"/datasets/{ds_id}/charts/new").get_data(as_text=True)
    assert "Chart builder" in page and "<svg" in page
    token = csrf(client, f"/datasets/{ds_id}/charts/new")
    resp = client.post("/api/chart-preview",
                       data=json.dumps({"dataset_id": ds_id, "chart_type": "bar",
                                        "x": "region", "y": "revenue", "agg": "sum",
                                        "title": "Rev", "csrf_token": token}),
                       content_type="application/json")
    assert resp.status_code == 200
    assert "<svg" in resp.get_json()["svg"]
    resp = client.post(f"/datasets/{ds_id}/charts/new", data={
        "chart_type": "bar", "x": "region", "y": "revenue", "agg": "sum",
        "title": "Revenue by region", "csrf_token": token})
    assert resp.status_code == 302
    detail = client.get(f"/datasets/{ds_id}").get_data(as_text=True)
    assert "Revenue by region" in detail


def test_per_user_isolation(client):
    login(client)
    ds_id = demo_dataset_id(client)
    story_id = first_id(client, "/stories", r"/stories/(\d+)")
    client.post("/logout", data={"csrf_token": csrf_any(client)})
    signup(client, email="other@example.com")
    assert client.get(f"/datasets/{ds_id}").status_code == 404
    assert client.get(f"/stories/{story_id}").status_code == 404
    assert client.get(f"/stories/{story_id}/export.md").status_code == 404
    resp = client.post("/api/chart-preview",
                       data=json.dumps({"dataset_id": ds_id, "chart_type": "bar",
                                        "x": "region", "y": "revenue", "agg": "sum",
                                        "csrf_token": csrf_any(client)}),
                       content_type="application/json")
    assert resp.status_code == 404


def test_story_crud_and_reorder(client):
    login(client)
    ds_id = make_dataset(client)
    story_id = make_story(client)
    token = csrf(client, f"/stories/{story_id}/build")
    # Add a text block, then a chart block via an ad-hoc recommendation spec.
    resp = client.post(f"/stories/{story_id}/add-text", data={
        "heading": "Intro", "text": "Revenue grew.", "csrf_token": token})
    assert resp.status_code == 302
    token = csrf(client, f"/stories/{story_id}/build")
    resp = client.post(f"/stories/{story_id}/add-chart", data={
        "dataset_id": str(ds_id), "chart_type": "bar", "x": "region",
        "y": "revenue", "agg": "sum", "title": "Revenue by region",
        "csrf_token": token})
    assert resp.status_code == 302
    page = client.get(f"/stories/{story_id}").get_data(as_text=True)
    assert "Revenue grew." in page and "<svg" in page
    # Move the chart block up so it comes first.
    token = csrf(client, f"/stories/{story_id}/build")
    client.post(f"/stories/{story_id}/blocks/1/move",
                data={"direction": "up", "csrf_token": token})
    page = client.get(f"/stories/{story_id}").get_data(as_text=True)
    assert page.index("Revenue by region") < page.index("Revenue grew.")
    # JSON reorder back, then delete a block.
    token = csrf(client, f"/stories/{story_id}/build")
    resp = client.post(f"/stories/{story_id}/reorder",
                       data=json.dumps({"order": [1, 0], "csrf_token": token}),
                       content_type="application/json")
    assert resp.get_json() == {"ok": True}
    token = csrf(client, f"/stories/{story_id}/build")
    client.post(f"/stories/{story_id}/blocks/0/delete", data={"csrf_token": token})
    page = client.get(f"/stories/{story_id}").get_data(as_text=True)
    assert "Revenue grew." not in page
    # Bad reorder is rejected.
    resp = client.post(f"/stories/{story_id}/reorder",
                       data=json.dumps({"order": [5], "csrf_token": token}),
                       content_type="application/json")
    assert resp.status_code == 400


def test_story_add_saved_chart_and_rename(client):
    login(client)
    ds_id = make_dataset(client)
    token = csrf(client, f"/datasets/{ds_id}/charts/new")
    client.post(f"/datasets/{ds_id}/charts/new", data={
        "chart_type": "bar", "x": "region", "y": "revenue", "agg": "sum",
        "title": "Saved chart", "csrf_token": token})
    chart_id = first_id(client, f"/datasets/{ds_id}", r"/charts/(\d+)/delete")
    story_id = make_story(client)
    token = csrf(client, f"/stories/{story_id}/build")
    client.post(f"/stories/{story_id}/add-chart",
                data={"chart_id": str(chart_id), "csrf_token": token})
    page = client.get(f"/stories/{story_id}").get_data(as_text=True)
    assert "Saved chart" in page
    token = csrf(client, f"/stories/{story_id}/build")
    client.post(f"/stories/{story_id}/rename",
                data={"title": "Renamed story", "csrf_token": token})
    assert "Renamed story" in client.get("/stories").get_data(as_text=True)


def test_exports(client):
    login(client)
    story_id = first_id(client, "/stories", r"/stories/(\d+)")
    md = client.get(f"/stories/{story_id}/export.md")
    assert md.status_code == 200 and "attachment" in md.headers["Content-Disposition"]
    body = md.get_data(as_text=True)
    assert body.startswith("# Monthly sales story")
    assert "Data Story Studio" in body
    html_resp = client.get(f"/stories/{story_id}/export.html")
    assert html_resp.status_code == 200
    body = html_resp.get_data(as_text=True)
    assert "<h1>Monthly sales story</h1>" in body and "<svg" in body


def test_delete_flows(client):
    login(client)
    ds_id = make_dataset(client)
    token = csrf(client, "/datasets")
    resp = client.post(f"/datasets/{ds_id}/delete", data={"csrf_token": token})
    assert resp.status_code == 302
    assert client.get(f"/datasets/{ds_id}").status_code == 404
    story_id = make_story(client, title="Disposable")
    token = csrf_any(client)
    client.post(f"/stories/{story_id}/delete", data={"csrf_token": token})
    assert client.get(f"/stories/{story_id}").status_code == 404
