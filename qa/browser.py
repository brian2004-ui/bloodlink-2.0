"""Run from repository root with Playwright and Chromium available."""

import os
import secrets
import shutil
import socket
import subprocess
import tempfile
import time

from playwright.sync_api import sync_playwright


def check(p, path):
    assert p.goto(path).ok
    for width in (375, 768, 1440):
        p.set_viewport_size({"width": width, "height": 900})
        assert p.evaluate("document.documentElement.scrollWidth<=innerWidth"), (
            path,
            width,
        )


def donation_journey(browser, url, password):
    def session(path):
        page = browser.new_page(base_url=url)
        page.set_default_timeout(4000)
        page.on("dialog", lambda dialog: dialog.accept())
        page.goto(path)
        return page

    def register(name, phone, group=None):
        role = "donor" if group else "hospital"
        page = session(f"/join/{role}/")
        for field, value in dict(
            username=name + "@example.invalid",
            password1=password,
            password2=password,
            name=name,
            city="Kisumu",
            phone=phone,
        ).items():
            page.fill("#id_" + field, value)
        if group:
            page.select_option("#id_group", group)
            page.check("#id_available")
        else:
            page.fill("#id_license", "QA-456")
            page.fill("#id_address", "Test Avenue")
        page.get_by_text("Create account").click()
        page.wait_for_url("**/dashboard/")
        return page

    hospital = register("Harbour", "+12025550144")
    hospital.get_by_text("Verification pending").wait_for()
    assert not hospital.get_by_text("New request").count()
    admin = session("/accounts/login/")
    admin.fill("#id_username", "owner")
    admin.fill("#id_password", password)
    admin.click("main button")
    admin.get_by_text("Verify hospital").click()
    admin.get_by_text("No pending verifications.").wait_for()
    hospital.reload()
    hospital.get_by_text("Hospital verified.", exact=False).wait_for()
    first = register("Jo", "+12025550145", "O-")
    second = register("Ali", "+12025550146", "A+")
    hospital.get_by_text("New request").click()
    hospital.select_option("#id_group", "A+")
    hospital.fill("#id_units", "2")
    hospital.select_option("#id_urgency", "2")
    hospital.fill("#id_expires", "2099-05-12T14:00")
    hospital.fill("#id_details", "QA collection desk")
    hospital.get_by_text("Publish request").click()
    hospital.get_by_text("2 current matches").wait_for()
    assert "+12025550145" not in hospital.content()
    for donor in (first, second):
        donor.reload()
        donor.locator("#alerts").get_by_text("Urgent request", exact=False).wait_for()
        card = donor.locator("article").filter(has_text="QA collection desk")
        card.get_by_text("Share contact & respond").click()
        card.get_by_text("Withdraw", exact=True).wait_for()
    for index, (person, phone, state) in enumerate(
        ((first, "+12025550145", "Partial"), (second, "+12025550146", "Fulfilled")), 1
    ):
        hospital.reload()
        hospital.locator(".bar").filter(has_text=phone).get_by_text(
            "Record 1 unit"
        ).click()
        hospital.get_by_text("Urgent · " + state, exact=True).wait_for()
        assert f"{index}/2 units" in hospital.inner_text("main")
        assert phone not in hospital.content()
        person.reload()
        person.get_by_text("Review required").wait_for()
        person.get_by_text("Harbour · Confirmed", exact=False).wait_for()
        admin.reload()
        admin.get_by_text(f"{state} {index}/2").wait_for()
        print("Verified", state, index)
    assert not hospital.get_by_text("Record 1 unit").count()
    assert (
        admin.locator("article")
        .filter(has_text="Fulfilled")
        .first.locator("h2")
        .inner_text()
        == "1"
    )
    for person in (first, second):
        person.reload()
        assert "Fulfilled · 2/2 units" in person.inner_text("#alerts"), (
            "Missing final donor update"
        )


def smoke(url, password):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        p = browser.new_page(base_url=url)
        p.set_default_timeout(5000)
        p.on("dialog", lambda d: d.accept())
        for path in [
            "/",
            "/accounts/login/",
            "/accounts/password_reset/",
            "/join/hospital/",
            "/join/donor/",
        ]:
            check(p, path)
        for field, value in dict(
            username="browser@example.invalid",
            password1=password,
            password2=password,
            name="Browser Check",
            city="Nairobi",
            phone="+12025550110",
        ).items():
            p.fill("#id_" + field, value)
        p.select_option("#id_group", "O-")
        p.check("#id_available")
        p.click("main button")
        p.wait_for_url("**/dashboard/")
        check(p, "/dashboard/")
        p.get_by_text("Share contact & respond").first.click()
        p.get_by_text("Withdraw", exact=True).first.click()
        p.get_by_text("Sign out").click()
        for name in ["demo0@example.invalid", "owner"]:
            p.goto("/accounts/login/")
            p.fill("#id_username", name)
            p.fill("#id_password", password)
            p.click("main button")
            p.wait_for_url("**/dashboard/")
            check(p, "/dashboard/")
            if name == "owner":
                p.get_by_text("Network overview").wait_for()
            else:
                check(p, "/requests/new/")
                p.select_option("#id_group", "O-")
                p.fill("#id_units", "2")
                p.select_option("#id_urgency", "2")
                p.fill("#id_expires", "2099-05-12T14:00")
                p.get_by_text("Publish request").click()
                p.get_by_text("Request saved.").wait_for()
                p.get_by_text("Cancel request").first.click()
                p.get_by_text("Update recorded.").wait_for()
            p.get_by_text("Sign out").click()
        donation_journey(browser, url, password)
        browser.close()


with tempfile.TemporaryDirectory() as temp:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("PG", "SMTP", "TWILIO", "PRODUCTION"))
    }
    password = secrets.token_urlsafe(28)
    env.update(
        DEV_DB=temp + "/test.sqlite3",
        QA_SECRET=password,
        SECRET_KEY=secrets.token_urlsafe(50),
        HOSTS="127.0.0.1",
    )
    cmd = [os.getenv("APP_PYTHON", ".venv/bin/python"), "manage.py"]
    for args in [
        ["migrate", "--noinput"],
        ["seed"],
        [
            "shell",
            "-c",
            """import os
from django.contrib.auth.models import User
u=User.objects.get(username='demo0@example.invalid')
u.set_password(os.environ['QA_SECRET'])
u.save()
User.objects.create_superuser('owner',password=os.environ['QA_SECRET'])""",
        ],
    ]:
        subprocess.run(cmd + args, env=env, check=True, stdout=subprocess.DEVNULL)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = subprocess.Popen(
        cmd + ["runserver", f"127.0.0.1:{port}", "--noreload"], env=env
    )
    try:
        for _ in range(50):
            with socket.socket() as probe:
                if probe.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.1)
        smoke(f"http://127.0.0.1:{port}", password)
        print("Browser checks passed")
    finally:
        server.terminate()
        server.wait()
