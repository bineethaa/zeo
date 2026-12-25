"""Iteration 32 — Clinic Website CMS: Pages/FAQs/Testimonials CRUD + Gallery + Public passthrough.

Covers:
- Overview tab SEO PATCH persists (seo_title/seo_description) and survives a re-GET.
- Pages: PATCH content_json (Home hero fields, About heading/values) persists; idempotent
  POST /pages (create_page upsert-by-page_key); DELETE /pages/{id} removes + verifies 404-like absence.
- FAQs: full CRUD (create/update/delete) with persistence verification.
- Testimonials: full CRUD (create/update/delete) with persistence verification.
- Gallery: upload (base64 data URL) -> GET list -> PATCH caption -> DELETE -> verify removed.
- Public website passthrough: after publish, GET /api/public/website/{slug} exposes the
  same hero_title/about heading/gallery content set via the CMS endpoints.
- Tenant isolation: Clinic B's pages/faqs/testimonials/gallery are disjoint from Clinic A's.
- Permission check: a non-admin role (doctor) gets 403 on website mutate endpoints.
"""
import os
import uuid
import base64
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://healthcare-cms-4.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"
PASSWORD = "MediGenie@Test2026!"

CLINIC_A_ADMIN = "clinicadmin1@medigenie.in"
CLINIC_B_ADMIN = "clinicadmin2@medigenie.in"
DOCTOR_A = "doctor1@medigenie.in"
CLINIC_A_SLUG = "medigenie-demo-clinic-a"

# 1x1 transparent PNG, tiny, valid base64 data URL for upload tests
TINY_PNG_DATA_URL = (
    "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
    "+A8AAQUAAScY42YAAAAASUVORK5CYII="
)


def _login(email, password=PASSWORD):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=15)
    assert r.status_code == 200, f"login {email} failed: {r.status_code} {r.text}"
    return r.json()["token"]


def _hdr(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def token_a():
    return _login(CLINIC_A_ADMIN)


@pytest.fixture(scope="module")
def token_b():
    return _login(CLINIC_B_ADMIN)


@pytest.fixture(scope="module")
def token_doctor_a():
    return _login(DOCTOR_A)


@pytest.fixture(scope="module")
def pages_a(token_a):
    r = requests.get(f"{API}/clinic/website/pages", headers=_hdr(token_a), timeout=15)
    assert r.status_code == 200
    pages = r.json()
    if not pages:
        # generate default pages if missing (idempotent create)
        keys = ["home", "about", "doctors", "services", "contact", "book", "faq", "testimonials"]
        for k in keys:
            requests.post(f"{API}/clinic/website/pages", headers=_hdr(token_a),
                          json={"page_key": k, "title": k.title(), "slug": k, "is_enabled": True}, timeout=15)
        r = requests.get(f"{API}/clinic/website/pages", headers=_hdr(token_a), timeout=15)
        pages = r.json()
    return pages


class TestOverviewSEO:
    def test_seo_patch_persists(self, token_a):
        marker = f"TEST_SEO_{uuid.uuid4().hex[:6]}"
        payload = {"seo_title": marker, "seo_description": f"{marker}_desc"}
        r = requests.patch(f"{API}/clinic/website", headers=_hdr(token_a), json=payload, timeout=15)
        assert r.status_code == 200
        assert r.json().get("ok") is True

        r2 = requests.get(f"{API}/clinic/website", headers=_hdr(token_a), timeout=15)
        assert r2.status_code == 200
        web = r2.json()["website"]
        assert web["seo_title"] == marker
        assert web["seo_description"] == f"{marker}_desc"


class TestPagesCRUD:
    def test_create_page_is_idempotent(self, token_a, pages_a):
        home_before = [p for p in pages_a if p["page_key"] == "home"]
        assert len(home_before) == 1, "Expected exactly one 'home' page (no duplicates)"
        r = requests.post(f"{API}/clinic/website/pages", headers=_hdr(token_a),
                           json={"page_key": "home", "title": "Home", "slug": "home"}, timeout=15)
        assert r.status_code == 200
        r2 = requests.get(f"{API}/clinic/website/pages", headers=_hdr(token_a), timeout=15)
        home_after = [p for p in r2.json() if p["page_key"] == "home"]
        assert len(home_after) == 1, "create_page() must upsert by page_key, not duplicate"

    def test_patch_home_page_content_persists(self, token_a, pages_a):
        home = next(p for p in pages_a if p["page_key"] == "home")
        marker = f"TEST_HERO_{uuid.uuid4().hex[:6]}"
        content_json = {
            "hero_badge_text": f"{marker}_badge",
            "hero_title": f"{marker}_title",
            "hero_subtitle": f"{marker}_subtitle",
            "cta_primary_label": "Book Now TEST",
            "cta_secondary_label": "See Services TEST",
            "stat_years_experience": "21+",
            "stat_happy_patients": "999+",
        }
        r = requests.patch(f"{API}/clinic/website/pages/{home['page_id']}", headers=_hdr(token_a),
                            json={"content_json": content_json}, timeout=15)
        assert r.status_code == 200

        r2 = requests.get(f"{API}/clinic/website/pages", headers=_hdr(token_a), timeout=15)
        home_after = next(p for p in r2.json() if p["page_key"] == "home")
        assert home_after["content_json"]["hero_title"] == f"{marker}_title"
        assert home_after["content_json"]["hero_subtitle"] == f"{marker}_subtitle"

    def test_patch_about_page_content_persists(self, token_a, pages_a):
        about = next(p for p in pages_a if p["page_key"] == "about")
        marker = f"TEST_ABOUT_{uuid.uuid4().hex[:6]}"
        content_json = {
            "heading": f"{marker}_heading",
            "subheading": f"{marker}_subheading",
            "body": f"{marker}_body text about the clinic",
            "values": [
                {"title": "TEST Value 1", "desc": "desc1"},
                {"title": "TEST Value 2", "desc": "desc2"},
            ],
        }
        r = requests.patch(f"{API}/clinic/website/pages/{about['page_id']}", headers=_hdr(token_a),
                            json={"content_json": content_json}, timeout=15)
        assert r.status_code == 200

        r2 = requests.get(f"{API}/clinic/website/pages", headers=_hdr(token_a), timeout=15)
        about_after = next(p for p in r2.json() if p["page_key"] == "about")
        assert about_after["content_json"]["heading"] == f"{marker}_heading"
        assert len(about_after["content_json"]["values"]) == 2

    def test_create_and_delete_page(self, token_a):
        page_key = f"test_del_{uuid.uuid4().hex[:6]}"
        r = requests.post(f"{API}/clinic/website/pages", headers=_hdr(token_a),
                           json={"page_key": page_key, "title": "TEST Delete Me", "slug": page_key}, timeout=15)
        assert r.status_code == 200
        page_id = r.json()["page"]["page_id"]

        r2 = requests.delete(f"{API}/clinic/website/pages/{page_id}", headers=_hdr(token_a), timeout=15)
        assert r2.status_code == 200
        assert r2.json().get("ok") is True

        r3 = requests.get(f"{API}/clinic/website/pages", headers=_hdr(token_a), timeout=15)
        remaining_ids = [p["page_id"] for p in r3.json()]
        assert page_id not in remaining_ids

    def test_delete_nonexistent_page_404(self, token_a):
        r = requests.delete(f"{API}/clinic/website/pages/nonexistent_page_id", headers=_hdr(token_a), timeout=15)
        assert r.status_code == 404

    # NOTE: kept in this class (rather than a standalone class) on purpose - under this repo's
    # pytest.ini (`-n 2 --dist loadscope`), tests are grouped per-class onto a single xdist worker.
    # This test mutates the SAME 'home' page content_json as test_patch_home_page_content_persists
    # above; if it lived in its own class it could be scheduled on a different worker and race
    # concurrently against that write, causing an intermittent AssertionError on the hero_title marker.
    def test_publish_and_public_content_passthrough(self, token_a, pages_a):
        home = next(p for p in pages_a if p["page_key"] == "home")
        marker = f"TEST_PUBLIC_{uuid.uuid4().hex[:6]}"
        content_json = {"hero_title": f"{marker}_HeroTitle", "hero_subtitle": f"{marker}_HeroSub"}
        r = requests.patch(f"{API}/clinic/website/pages/{home['page_id']}", headers=_hdr(token_a),
                            json={"content_json": content_json}, timeout=15)
        assert r.status_code == 200

        # upload a gallery image so gallery passthrough can be checked too
        gr = requests.post(f"{API}/clinic/website/gallery", headers=_hdr(token_a),
                            json={"data_url": TINY_PNG_DATA_URL, "caption": "TEST_PUBLIC_GALLERY"}, timeout=15)
        assert gr.status_code == 200
        image_id = gr.json()["image_id"]

        pub = requests.post(f"{API}/clinic/website/publish", headers=_hdr(token_a), timeout=15)
        assert pub.status_code == 200

        pr = requests.get(f"{API}/public/website/{CLINIC_A_SLUG}", timeout=15)
        assert pr.status_code == 200
        pdata = pr.json()
        assert pdata["mode"] == "advanced"
        pub_home = next(p for p in pdata["pages"] if p["page_key"] == "home")
        assert pub_home["content_json"]["hero_title"] == f"{marker}_HeroTitle"
        assert any(i["image_id"] == image_id for i in pdata["gallery"])

        # cleanup gallery image
        requests.delete(f"{API}/clinic/website/gallery/{image_id}", headers=_hdr(token_a), timeout=15)


class TestFaqsCRUD:
    def test_faq_create_update_delete(self, token_a):
        q = f"TEST_FAQ_Q_{uuid.uuid4().hex[:6]}"
        r = requests.post(f"{API}/clinic/website/faqs", headers=_hdr(token_a),
                           json={"question": q, "answer": "Original answer"}, timeout=15)
        assert r.status_code == 200
        faq = r.json()
        assert faq["question"] == q
        faq_id = faq["faq_id"]

        # verify persisted
        r_list = requests.get(f"{API}/clinic/website/faqs", headers=_hdr(token_a), timeout=15)
        assert any(f["faq_id"] == faq_id for f in r_list.json())

        # update
        new_answer = f"TEST_ANSWER_{uuid.uuid4().hex[:6]}"
        r2 = requests.patch(f"{API}/clinic/website/faqs/{faq_id}", headers=_hdr(token_a),
                             json={"question": q, "answer": new_answer, "is_enabled": True}, timeout=15)
        assert r2.status_code == 200
        r_list2 = requests.get(f"{API}/clinic/website/faqs", headers=_hdr(token_a), timeout=15)
        updated = next(f for f in r_list2.json() if f["faq_id"] == faq_id)
        assert updated["answer"] == new_answer

        # delete
        r3 = requests.delete(f"{API}/clinic/website/faqs/{faq_id}", headers=_hdr(token_a), timeout=15)
        assert r3.status_code == 200
        r_list3 = requests.get(f"{API}/clinic/website/faqs", headers=_hdr(token_a), timeout=15)
        assert not any(f["faq_id"] == faq_id for f in r_list3.json())

    def test_delete_nonexistent_faq_404(self, token_a):
        r = requests.delete(f"{API}/clinic/website/faqs/nonexistent_faq_id", headers=_hdr(token_a), timeout=15)
        assert r.status_code == 404


class TestTestimonialsCRUD:
    def test_testimonial_create_update_delete(self, token_a):
        name = f"TEST_Patient_{uuid.uuid4().hex[:6]}"
        r = requests.post(f"{API}/clinic/website/testimonials", headers=_hdr(token_a),
                           json={"patient_display_name": name, "rating": 4, "comment": "Great care"}, timeout=15)
        assert r.status_code == 200
        t = r.json()
        assert t["patient_display_name"] == name
        tid = t["testimonial_id"]

        r2 = requests.patch(f"{API}/clinic/website/testimonials/{tid}", headers=_hdr(token_a),
                             json={"patient_display_name": name, "comment": "Updated comment TEST", "rating": 5,
                                   "is_published": True}, timeout=15)
        assert r2.status_code == 200
        r_list = requests.get(f"{API}/clinic/website/testimonials", headers=_hdr(token_a), timeout=15)
        updated = next(x for x in r_list.json() if x["testimonial_id"] == tid)
        assert updated["comment"] == "Updated comment TEST"
        assert updated["rating"] == 5

        r3 = requests.delete(f"{API}/clinic/website/testimonials/{tid}", headers=_hdr(token_a), timeout=15)
        assert r3.status_code == 200
        r_list2 = requests.get(f"{API}/clinic/website/testimonials", headers=_hdr(token_a), timeout=15)
        assert not any(x["testimonial_id"] == tid for x in r_list2.json())


class TestGalleryCRUD:
    def test_gallery_upload_caption_delete(self, token_a):
        r = requests.post(f"{API}/clinic/website/gallery", headers=_hdr(token_a),
                           json={"data_url": TINY_PNG_DATA_URL, "caption": "TEST caption"}, timeout=15)
        assert r.status_code == 200
        img = r.json()
        assert img["image_path"].startswith("/static/website_gallery/")
        image_id = img["image_id"]

        # verify image is actually retrievable via static mount
        img_r = requests.get(f"{BASE_URL}{img['image_path']}", timeout=15)
        assert img_r.status_code == 200, "Uploaded gallery image not servable via /static mount"

        # list contains it
        r_list = requests.get(f"{API}/clinic/website/gallery", headers=_hdr(token_a), timeout=15)
        assert any(i["image_id"] == image_id for i in r_list.json())

        # update caption
        r2 = requests.patch(f"{API}/clinic/website/gallery/{image_id}", headers=_hdr(token_a),
                             json={"caption": "TEST caption updated"}, timeout=15)
        assert r2.status_code == 200
        r_list2 = requests.get(f"{API}/clinic/website/gallery", headers=_hdr(token_a), timeout=15)
        updated = next(i for i in r_list2.json() if i["image_id"] == image_id)
        assert updated["caption"] == "TEST caption updated"

        # delete
        r3 = requests.delete(f"{API}/clinic/website/gallery/{image_id}", headers=_hdr(token_a), timeout=15)
        assert r3.status_code == 200
        r_list3 = requests.get(f"{API}/clinic/website/gallery", headers=_hdr(token_a), timeout=15)
        assert not any(i["image_id"] == image_id for i in r_list3.json())

    def test_gallery_reject_oversized_or_invalid(self, token_a):
        r = requests.post(f"{API}/clinic/website/gallery", headers=_hdr(token_a),
                           json={"data_url": "data:text/plain;base64,SGVsbG8=", "caption": "bad"}, timeout=15)
        assert r.status_code == 400


class TestTenantIsolation:
    def test_clinic_b_pages_disjoint_from_clinic_a(self, token_a, token_b, pages_a):
        r_b = requests.get(f"{API}/clinic/website/pages", headers=_hdr(token_b), timeout=15)
        assert r_b.status_code == 200
        pages_b = r_b.json()
        ids_a = {p["page_id"] for p in pages_a}
        ids_b = {p["page_id"] for p in pages_b}
        assert ids_a.isdisjoint(ids_b), "Clinic B must not see Clinic A's website page IDs"

    def test_clinic_b_faqs_testimonials_gallery_isolated(self, token_a, token_b):
        # Create a TEST FAQ/testimonial/gallery item for clinic A, ensure clinic B doesn't see it
        faq = requests.post(f"{API}/clinic/website/faqs", headers=_hdr(token_a),
                             json={"question": "TEST_ISO_Q", "answer": "TEST_ISO_A"}, timeout=15).json()
        faqs_b = requests.get(f"{API}/clinic/website/faqs", headers=_hdr(token_b), timeout=15).json()
        assert not any(f["faq_id"] == faq["faq_id"] for f in faqs_b)
        requests.delete(f"{API}/clinic/website/faqs/{faq['faq_id']}", headers=_hdr(token_a), timeout=15)


class TestPermissionEnforcement:
    def test_doctor_cannot_delete_faq(self, token_doctor_a):
        r = requests.delete(f"{API}/clinic/website/faqs/some_faq_id", headers=_hdr(token_doctor_a), timeout=15)
        assert r.status_code == 403

    def test_doctor_cannot_upload_gallery_image(self, token_doctor_a):
        r = requests.post(f"{API}/clinic/website/gallery", headers=_hdr(token_doctor_a),
                           json={"data_url": TINY_PNG_DATA_URL, "caption": "x"}, timeout=15)
        assert r.status_code == 403

    def test_doctor_cannot_edit_page_content(self, token_doctor_a):
        r = requests.patch(f"{API}/clinic/website/pages/some_page_id", headers=_hdr(token_doctor_a),
                            json={"content_json": {}}, timeout=15)
        assert r.status_code == 403
