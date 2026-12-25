"""Clinic Admin Website Configuration Routes."""
import base64
from pathlib import Path
from fastapi import APIRouter, HTTPException, Depends
from typing import Optional
from pydantic import BaseModel
from db import db
from models import gen_id, utcnow
from auth import get_current_user, require_role, log_audit
from permissions import require_permission
from billing_engine import get_active_subscription, categorised_features

router = APIRouter(prefix="/api/clinic/website", tags=["clinic_website"])

BACKEND_DIR = Path(__file__).resolve().parents[1]
GALLERY_DIR = BACKEND_DIR / "static" / "website_gallery"
GALLERY_DIR.mkdir(parents=True, exist_ok=True)

async def check_advanced_feature(clinic_id: str) -> bool:
    sub = await get_active_subscription(clinic_id)
    if not sub:
        return False
    plan = await db.plans.find_one({"plan_id": sub.get("plan_id")})
    if not plan:
        return False
    # Check overrides
    override = await db.feature_overrides.find_one({"clinic_id": clinic_id, "feature_key": "clinic_advanced_website"})
    if override:
        return override.get("enabled", False)
    feats = plan.get("features", {})
    if "clinic_advanced_website" in feats:
        return feats["clinic_advanced_website"].get("enabled", False)
    return False

@router.get("")
async def get_website_settings(user=Depends(require_permission("clinic_website.view"))):
    cid = user.get("clinic_id")
    has_advanced = await check_advanced_feature(cid)
    web = await db.clinic_websites.find_one({"clinic_id": cid}, {"_id": 0})
    if not web:
        # Auto-create if missing
        web_id = gen_id("web")
        web = {
            "website_id": web_id,
            "clinic_id": cid,
            "is_enabled": False,
            "mode": "basic",
            "status": "draft",
            "theme_preset": "Medical Blue",
            "primary_color": "#0EA5A4",
            "secondary_color": "#0F4C5C",
            "accent_color": "#F4B400",
            "background_color": "#FFFFFF",
            "text_color": "#1E293B",
            "button_style": "rounded",
            "font_style": "inter",
            "header_style": "standard",
            "footer_style": "standard",
            "created_by": user["user_id"],
            "created_at": utcnow(),
            "updated_at": utcnow()
        }
        await db.clinic_websites.insert_one(web.copy())
    return {"website": web, "has_advanced_feature": has_advanced}

@router.patch("")
async def update_website_settings(payload: dict, user=Depends(require_permission("clinic_website.edit", "clinic_website.theme_edit"))):
    cid = user.get("clinic_id")
    has_advanced = await check_advanced_feature(cid)
    if not has_advanced:
        raise HTTPException(403, "Advanced Website feature is locked on current plan.")
    
    allowed_keys = ["is_enabled", "status", "theme_preset", "primary_color", "secondary_color", 
                    "accent_color", "background_color", "text_color", "button_style", "font_style", 
                    "header_style", "footer_style", "seo_title", "seo_description", "seo_keywords", "mode"]
    
    update_data = {k: v for k, v in payload.items() if k in allowed_keys}
    update_data["updated_at"] = utcnow()
    update_data["updated_by"] = user["user_id"]
    
    if update_data.get("status") == "published":
        update_data["published_at"] = utcnow()

    await db.clinic_websites.update_one(
        {"clinic_id": cid},
        {"$set": update_data, "$setOnInsert": {
            "website_id": gen_id("web"), "clinic_id": cid, "created_by": user["user_id"],
            "created_at": utcnow(),
        }},
        upsert=True,
    )
    await log_audit(actor_user_id=user["user_id"], action="clinic_website_update", clinic_id=cid, entity_type="website", entity_id=cid)
    return {"ok": True}

@router.post("/publish")
async def publish_website(user=Depends(require_permission("clinic_website.publish"))):
    cid = user.get("clinic_id")
    has_advanced = await check_advanced_feature(cid)
    if not has_advanced:
        raise HTTPException(403, "Upgrade plan to publish advanced website")
    await db.clinic_websites.update_one(
        {"clinic_id": cid},
        {"$set": {"status": "published", "mode": "advanced", "is_enabled": True,
                  "published_at": utcnow(), "updated_at": utcnow(), "updated_by": user["user_id"]},
         "$setOnInsert": {"website_id": gen_id("web"), "clinic_id": cid,
                          "created_by": user["user_id"], "created_at": utcnow()}},
        upsert=True,
    )
    await log_audit(actor_user_id=user["user_id"], action="clinic_website_publish", clinic_id=cid, entity_type="website", entity_id=cid)
    return {"ok": True}

@router.get("/pages")
async def get_pages(user=Depends(require_permission("clinic_website.pages_view"))):
    cid = user.get("clinic_id")
    return await db.clinic_website_pages.find({"clinic_id": cid}, {"_id": 0}).sort("display_order", 1).to_list(100)

@router.post("/pages")
async def create_page(payload: dict, user=Depends(require_permission("clinic_website.pages_create"))):
    cid = user.get("clinic_id")
    page_key = payload.get("page_key", "custom")
    existing = await db.clinic_website_pages.find_one({"clinic_id": cid, "page_key": page_key}, {"_id": 0})
    if existing:
        # Idempotent: re-running "Generate Default Pages" must never create duplicates.
        return {"ok": True, "page": existing}
    web = await db.clinic_websites.find_one({"clinic_id": cid})
    page_id = gen_id("page")
    doc = {
        "page_id": page_id,
        "clinic_id": cid,
        "website_id": web["website_id"] if web else "",
        "page_key": page_key,
        "title": payload.get("title", "New Page"),
        "slug": payload.get("slug", "new-page"),
        "content_json": payload.get("content_json", {}),
        "is_enabled": payload.get("is_enabled", True),
        "created_by": user["user_id"],
        "created_at": utcnow()
    }
    await db.clinic_website_pages.insert_one(doc)
    doc.pop("_id", None)
    return {"ok": True, "page": doc}

@router.patch("/pages/{page_id}")
async def update_page(page_id: str, payload: dict, user=Depends(require_permission("clinic_website.pages_edit"))):
    cid = user.get("clinic_id")
    allowed_keys = ["title", "slug", "content_json", "is_enabled", "display_order", "seo_title", "seo_description"]
    upd = {k: v for k, v in payload.items() if k in allowed_keys}
    upd["updated_at"] = utcnow()
    await db.clinic_website_pages.update_one({"clinic_id": cid, "page_id": page_id}, {"$set": upd})
    return {"ok": True}


@router.delete("/pages/{page_id}")
async def delete_page(page_id: str, user=Depends(require_permission("clinic_website.pages_delete"))):
    cid = user.get("clinic_id")
    result = await db.clinic_website_pages.delete_one({"clinic_id": cid, "page_id": page_id})
    if result.deleted_count == 0:
        raise HTTPException(404, "Page not found")
    await log_audit(actor_user_id=user["user_id"], action="clinic_website_page_delete", clinic_id=cid, entity_type="website_page", entity_id=page_id)
    return {"ok": True}

@router.get("/faqs")
async def get_faqs(user=Depends(require_permission("clinic_website.view"))):
    cid = user.get("clinic_id")
    return await db.clinic_website_faqs.find({"clinic_id": cid}, {"_id": 0}).sort("display_order", 1).to_list(100)

@router.post("/faqs")
async def create_faq(payload: dict, user=Depends(require_permission("clinic_website.faq_manage"))):
    cid = user.get("clinic_id")
    web = await db.clinic_websites.find_one({"clinic_id": cid})
    doc = {
        "faq_id": gen_id("faq"),
        "clinic_id": cid,
        "website_id": web["website_id"] if web else "",
        "question": payload.get("question", ""),
        "answer": payload.get("answer", ""),
        "is_enabled": payload.get("is_enabled", True),
        "created_by": user["user_id"],
        "created_at": utcnow()
    }
    await db.clinic_website_faqs.insert_one(doc)
    doc.pop("_id", None)
    return doc

@router.patch("/faqs/{faq_id}")
async def update_faq(faq_id: str, payload: dict, user=Depends(require_permission("clinic_website.faq_manage"))):
    cid = user.get("clinic_id")
    await db.clinic_website_faqs.update_one({"clinic_id": cid, "faq_id": faq_id}, {"$set": {
        "question": payload.get("question"), "answer": payload.get("answer"), "is_enabled": payload.get("is_enabled"), "updated_at": utcnow()
    }})
    return {"ok": True}


@router.delete("/faqs/{faq_id}")
async def delete_faq(faq_id: str, user=Depends(require_permission("clinic_website.faq_manage"))):
    cid = user.get("clinic_id")
    result = await db.clinic_website_faqs.delete_one({"clinic_id": cid, "faq_id": faq_id})
    if result.deleted_count == 0:
        raise HTTPException(404, "FAQ not found")
    await log_audit(actor_user_id=user["user_id"], action="clinic_website_faq_delete", clinic_id=cid, entity_type="website_faq", entity_id=faq_id)
    return {"ok": True}

@router.get("/testimonials")
async def get_testimonials(user=Depends(require_permission("clinic_website.view"))):
    cid = user.get("clinic_id")
    return await db.clinic_website_testimonials.find({"clinic_id": cid}, {"_id": 0}).sort("display_order", 1).to_list(100)

@router.post("/testimonials")
async def create_testimonial(payload: dict, user=Depends(require_permission("clinic_website.testimonials_manage"))):
    cid = user.get("clinic_id")
    web = await db.clinic_websites.find_one({"clinic_id": cid})
    doc = {
        "testimonial_id": gen_id("test"),
        "clinic_id": cid,
        "website_id": web["website_id"] if web else "",
        "patient_display_name": payload.get("patient_display_name", ""),
        "rating": payload.get("rating", 5),
        "comment": payload.get("comment", ""),
        "is_published": payload.get("is_published", True),
        "created_by": user["user_id"],
        "created_at": utcnow()
    }
    await db.clinic_website_testimonials.insert_one(doc)
    doc.pop("_id", None)
    return doc

@router.patch("/testimonials/{tid}")
async def update_testimonial(tid: str, payload: dict, user=Depends(require_permission("clinic_website.testimonials_manage"))):
    cid = user.get("clinic_id")
    await db.clinic_website_testimonials.update_one({"clinic_id": cid, "testimonial_id": tid}, {"$set": {
        "patient_display_name": payload.get("patient_display_name"), "comment": payload.get("comment"), "rating": payload.get("rating"), "is_published": payload.get("is_published"), "updated_at": utcnow()
    }})
    return {"ok": True}


@router.delete("/testimonials/{tid}")
async def delete_testimonial(tid: str, user=Depends(require_permission("clinic_website.testimonials_manage"))):
    cid = user.get("clinic_id")
    result = await db.clinic_website_testimonials.delete_one({"clinic_id": cid, "testimonial_id": tid})
    if result.deleted_count == 0:
        raise HTTPException(404, "Testimonial not found")
    await log_audit(actor_user_id=user["user_id"], action="clinic_website_testimonial_delete", clinic_id=cid, entity_type="website_testimonial", entity_id=tid)
    return {"ok": True}


# -------------------- GALLERY --------------------
class GalleryUploadInput(BaseModel):
    data_url: str
    caption: Optional[str] = None


@router.get("/gallery")
async def get_gallery(user=Depends(require_permission("clinic_website.view"))):
    cid = user.get("clinic_id")
    return await db.clinic_website_gallery.find({"clinic_id": cid}, {"_id": 0}).sort("display_order", 1).to_list(200)


@router.post("/gallery")
async def upload_gallery_image(payload: GalleryUploadInput, user=Depends(require_permission("clinic_website.media_upload"))):
    cid = user.get("clinic_id")
    if not payload.data_url.startswith("data:image/"):
        raise HTTPException(400, "Invalid image data URL")
    try:
        header, b64 = payload.data_url.split(",", 1)
        ext = "png"
        if "image/jpeg" in header or "image/jpg" in header:
            ext = "jpg"
        elif "image/webp" in header:
            ext = "webp"
        data = base64.b64decode(b64, validate=True)
    except Exception:
        raise HTTPException(400, "Invalid base64 image")
    if len(data) > 5 * 1024 * 1024:
        raise HTTPException(400, "Image too large (max 5MB)")
    image_id = gen_id("img")
    clinic_dir = GALLERY_DIR / cid
    clinic_dir.mkdir(parents=True, exist_ok=True)
    fname = f"{image_id}.{ext}"
    with open(clinic_dir / fname, "wb") as f:
        f.write(data)
    rel = f"/static/website_gallery/{cid}/{fname}"
    doc = {
        "image_id": image_id,
        "clinic_id": cid,
        "image_path": rel,
        "caption": payload.caption or "",
        "is_enabled": True,
        "display_order": 0,
        "created_by": user["user_id"],
        "created_at": utcnow(),
    }
    await db.clinic_website_gallery.insert_one(doc.copy())
    await log_audit(actor_user_id=user["user_id"], action="clinic_website_gallery_upload", clinic_id=cid, entity_type="website_gallery", entity_id=image_id)
    doc.pop("_id", None)
    return doc


@router.patch("/gallery/{image_id}")
async def update_gallery_image(image_id: str, payload: dict, user=Depends(require_permission("clinic_website.gallery_manage"))):
    cid = user.get("clinic_id")
    allowed_keys = ["caption", "is_enabled", "display_order"]
    upd = {k: v for k, v in payload.items() if k in allowed_keys}
    upd["updated_at"] = utcnow()
    await db.clinic_website_gallery.update_one({"clinic_id": cid, "image_id": image_id}, {"$set": upd})
    return {"ok": True}


@router.delete("/gallery/{image_id}")
async def delete_gallery_image(image_id: str, user=Depends(require_permission("clinic_website.media_delete"))):
    cid = user.get("clinic_id")
    img = await db.clinic_website_gallery.find_one({"clinic_id": cid, "image_id": image_id}, {"_id": 0})
    if not img:
        raise HTTPException(404, "Image not found")
    await db.clinic_website_gallery.delete_one({"clinic_id": cid, "image_id": image_id})
    try:
        fs_path = BACKEND_DIR / img["image_path"].lstrip("/")
        if fs_path.exists():
            fs_path.unlink()
    except Exception:
        pass
    await log_audit(actor_user_id=user["user_id"], action="clinic_website_gallery_delete", clinic_id=cid, entity_type="website_gallery", entity_id=image_id)
    return {"ok": True}
