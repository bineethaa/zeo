"""Pydantic models for MediGenie."""
from datetime import datetime, timezone
from typing import Optional, List, Any, Literal
from pydantic import BaseModel, Field, EmailStr, ConfigDict
import uuid


def gen_id(prefix: str = "id") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------- AUTH / USERS ----------
class User(BaseModel):
    model_config = ConfigDict(extra="ignore")
    user_id: str
    name: str
    email: str
    phone: Optional[str] = None
    role: str  # super_admin, clinic_admin, doctor, receptionist, patient
    clinic_id: Optional[str] = None
    status: str = "active"
    password_hash: Optional[str] = None
    picture: Optional[str] = None
    created_at: str = Field(default_factory=utcnow)


class UserPublic(BaseModel):
    user_id: str
    name: str
    email: str
    phone: Optional[str] = None
    role: str
    clinic_id: Optional[str] = None
    status: str = "active"
    picture: Optional[str] = None


class LoginInput(BaseModel):
    email: EmailStr
    password: str


class RegisterClinicInput(BaseModel):
    clinic_name: str
    clinic_slug: str
    admin_name: str
    admin_email: EmailStr
    admin_password: str
    admin_phone: Optional[str] = None
    plan_id: Optional[str] = None


# ---------- CLINIC / PLAN ----------
class Plan(BaseModel):
    plan_id: str
    name: str
    price: float
    billing_cycle: str = "monthly"
    features: List[str] = []
    limits: dict = {}
    status: str = "active"


class ClinicWebsite(BaseModel):
    website_id: str
    clinic_id: str
    is_enabled: bool = False
    mode: str = "basic"  # basic, advanced
    status: str = "draft"  # draft, published, unpublished
    theme_preset: str = "Medical Blue"
    primary_color: str = "#0EA5A4"
    secondary_color: str = "#0F4C5C"
    accent_color: str = "#F4B400"
    background_color: str = "#FFFFFF"
    text_color: str = "#1E293B"
    button_style: str = "rounded" # rounded, sharp, pill
    font_style: str = "inter"
    header_style: str = "standard"
    footer_style: str = "standard"
    logo_url: Optional[str] = None
    favicon_url: Optional[str] = None
    seo_title: Optional[str] = None
    seo_description: Optional[str] = None
    seo_keywords: Optional[str] = None
    og_image_url: Optional[str] = None
    published_at: Optional[str] = None
    created_by: str
    updated_by: Optional[str] = None
    created_at: str = Field(default_factory=utcnow)
    updated_at: str = Field(default_factory=utcnow)

class ClinicWebsitePage(BaseModel):
    page_id: str
    clinic_id: str
    website_id: str
    page_key: str  # home, about, doctors, services, book, contact, gallery, faq, testimonials, custom
    title: str
    slug: str
    content_json: dict = {}
    seo_title: Optional[str] = None
    seo_description: Optional[str] = None
    banner_image_url: Optional[str] = None
    is_enabled: bool = True
    display_order: int = 0
    status: str = "published"
    created_by: str
    updated_by: Optional[str] = None
    created_at: str = Field(default_factory=utcnow)
    updated_at: str = Field(default_factory=utcnow)

class ClinicWebsiteSection(BaseModel):
    section_id: str
    clinic_id: str
    website_id: str
    page_id: Optional[str] = None
    section_key: str
    section_type: str
    title: Optional[str] = None
    subtitle: Optional[str] = None
    content_json: dict = {}
    image_url: Optional[str] = None
    is_enabled: bool = True
    display_order: int = 0
    created_by: str
    updated_by: Optional[str] = None
    created_at: str = Field(default_factory=utcnow)
    updated_at: str = Field(default_factory=utcnow)

class ClinicWebsiteMedia(BaseModel):
    media_id: str
    clinic_id: str
    website_id: str
    media_type: str = "image"
    category: str = "general"
    title: Optional[str] = None
    caption: Optional[str] = None
    file_path: str
    alt_text: Optional[str] = None
    display_order: int = 0
    is_enabled: bool = True
    uploaded_by: str
    created_at: str = Field(default_factory=utcnow)
    updated_at: str = Field(default_factory=utcnow)

class ClinicWebsiteTestimonial(BaseModel):
    testimonial_id: str
    clinic_id: str
    website_id: str
    patient_display_name: str
    rating: Optional[int] = None
    comment: str
    image_url: Optional[str] = None
    is_published: bool = True
    display_order: int = 0
    created_by: str
    updated_by: Optional[str] = None
    created_at: str = Field(default_factory=utcnow)
    updated_at: str = Field(default_factory=utcnow)

class ClinicWebsiteFAQ(BaseModel):
    faq_id: str
    clinic_id: str
    website_id: str
    question: str
    answer: str
    category: Optional[str] = None
    display_order: int = 0
    is_enabled: bool = True
    created_by: str
    updated_by: Optional[str] = None
    created_at: str = Field(default_factory=utcnow)
    updated_at: str = Field(default_factory=utcnow)

class Clinic(BaseModel):
    clinic_id: str
    name: str
    slug: str
    logo_url: Optional[str] = None
    address: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    website: Optional[str] = None
    description: Optional[str] = None
    status: str = "active"
    plan_id: Optional[str] = None
    trial_ends_at: Optional[str] = None
    created_at: str = Field(default_factory=utcnow)


# ---------- SERVICE ----------
class ServiceCategory(BaseModel):
    category_id: str
    clinic_id: str
    name: str
    description: Optional[str] = None
    status: str = "active"
    created_at: str = Field(default_factory=utcnow)
    updated_at: str = Field(default_factory=utcnow)

class ServiceCategoryInput(BaseModel):
    name: str
    description: Optional[str] = None
    status: str = "active"

class Service(BaseModel):
    service_id: str
    clinic_id: str
    name: str
    description: Optional[str] = None
    duration_minutes: int = 30
    price: float = 0
    tax_applicable: bool = False
    category: Optional[str] = None
    color: str = "#2090CF"
    online_booking_enabled: bool = True
    status: str = "active"


class ServiceInput(BaseModel):
    name: str
    description: Optional[str] = None
    duration_minutes: int = 30
    price: float = 0
    tax_applicable: bool = False
    category: Optional[str] = None
    color: str = "#2090CF"
    online_booking_enabled: bool = True


# ---------- DOCTOR ----------
class DoctorProfile(BaseModel):
    doctor_id: str
    user_id: str
    clinic_id: str
    salutation: str = "Dr."
    name: str
    email: str
    phone: Optional[str] = None
    specialization: Optional[str] = None
    qualification: Optional[str] = None
    registration_number: Optional[str] = None
    consultation_fee: float = 0
    bio: Optional[str] = None
    profile_photo_url: Optional[str] = None
    services: List[str] = []  # service_ids
    calendar_connected: bool = False
    status: str = "active"


class DoctorInput(BaseModel):
    salutation: str = "Dr."
    name: str
    email: EmailStr
    phone: Optional[str] = None
    specialization: Optional[str] = None
    qualification: Optional[str] = None
    registration_number: Optional[str] = None
    consultation_fee: float = 0
    bio: Optional[str] = None
    password: Optional[str] = None


class StaffInput(BaseModel):
    name: str
    email: EmailStr
    phone: Optional[str] = None
    password: Optional[str] = None


class DoctorAvailability(BaseModel):
    availability_id: str
    doctor_id: str
    clinic_id: str
    day_of_week: int  # 0=Mon..6=Sun
    start_time: str  # "09:00"
    end_time: str  # "17:00"
    break_start: Optional[str] = None
    break_end: Optional[str] = None
    is_available: bool = True


class AvailabilityInput(BaseModel):
    day_of_week: int
    start_time: str
    end_time: str
    break_start: Optional[str] = None
    break_end: Optional[str] = None
    is_available: bool = True


# ---------- PATIENT ----------
class Patient(BaseModel):
    patient_id: str
    clinic_id: str
    user_id: Optional[str] = None
    patient_code: Optional[str] = None
    name: str
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    gender: Optional[str] = None
    date_of_birth: Optional[str] = None
    age: Optional[int] = None
    address: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    country: Optional[str] = None
    blood_group: Optional[str] = None
    emergency_contact_name: Optional[str] = None
    emergency_contact_phone: Optional[str] = None
    profile_image_path: Optional[str] = None
    allergies: Optional[str] = None # legacy
    allergies_json: Optional[str] = None
    chronic_conditions_json: Optional[str] = None
    current_medications_json: Optional[str] = None
    medical_history: Optional[str] = None # legacy
    medical_history_text: Optional[str] = None
    risk_flags_json: Optional[str] = None
    portal_enabled: bool = False
    status: str = "Active"
    created_by: Optional[str] = None
    updated_by: Optional[str] = None
    created_at: str = Field(default_factory=utcnow)
    updated_at: str = Field(default_factory=utcnow)
    deleted_at: Optional[str] = None

class PatientInput(BaseModel):
    name: str
    phone: Optional[str] = None
    email: Optional[EmailStr] = None
    gender: Optional[str] = None
    date_of_birth: Optional[str] = None
    age: Optional[int] = None
    address: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    country: Optional[str] = None
    blood_group: Optional[str] = None
    emergency_contact_name: Optional[str] = None
    emergency_contact_phone: Optional[str] = None
    allergies_json: Optional[str] = None
    chronic_conditions_json: Optional[str] = None
    current_medications_json: Optional[str] = None
    medical_history_text: Optional[str] = None
    risk_flags_json: Optional[str] = None
    portal_enabled: Optional[bool] = False
    status: Optional[str] = "Active"


# ---------- APPOINTMENT ----------
class Appointment(BaseModel):
    appointment_id: str
    clinic_id: str
    patient_id: str
    doctor_id: str
    service_id: str
    appointment_datetime: str  # ISO
    duration_minutes: int = 30
    status: str = "Scheduled"  # Scheduled, Confirmed, Checked In, In Consultation, Completed, Cancelled, No Show, Rescheduled
    source: str = "Online"
    notes: Optional[str] = None
    cancellation_reason: Optional[str] = None
    rescheduled_from_id: Optional[str] = None
    created_by: Optional[str] = None
    created_at: str = Field(default_factory=utcnow)
    checked_in_at: Optional[str] = None
    checked_in_by: Optional[str] = None
    encounter_id: Optional[str] = None
    payment_status: str = "Unpaid"
    invoice_id: Optional[str] = None


class AppointmentInput(BaseModel):
    patient_id: Optional[str] = None  # if existing
    new_patient: Optional[PatientInput] = None  # if walk-in/new
    doctor_id: str
    service_id: str
    appointment_datetime: str
    notes: Optional[str] = None
    consultation_mode: Optional[str] = None


class PublicBookingInput(BaseModel):
    doctor_id: str
    service_id: str
    appointment_datetime: str
    patient_name: str
    patient_phone: str
    patient_email: Optional[str] = None
    patient_gender: Optional[str] = None
    notes: Optional[str] = None
    consent: bool = False
    consultation_mode: Optional[str] = None


# ---------- ENCOUNTER / TREATMENT CHAIN ----------
class TreatmentChain(BaseModel):
    chain_id: str
    clinic_id: str
    patient_id: str
    primary_doctor_id: str
    title: str
    main_problem: Optional[str] = None
    reason: Optional[str] = None
    status: str = "Active"  # Active, Resolved, Closed
    start_date: str = Field(default_factory=utcnow)
    closed_date: Optional[str] = None
    closed_by: Optional[str] = None
    outcome_notes: Optional[str] = None
    notes: Optional[str] = None
    created_by: Optional[str] = None
    updated_by: Optional[str] = None


class Encounter(BaseModel):
    encounter_id: str
    clinic_id: str
    patient_id: str
    doctor_id: str
    service_id: Optional[str] = None
    appointment_id: Optional[str] = None
    treatment_chain_id: Optional[str] = None
    encounter_datetime: str = Field(default_factory=utcnow)
    chief_complaint: Optional[str] = None
    symptoms: Optional[str] = None
    vitals: dict = {}
    problems: list = []
    observations_list: list = []
    observations: Optional[str] = None
    diagnosis: Optional[str] = None
    clinical_notes: Optional[str] = None
    doctor_comments: Optional[str] = None
    internal_notes: Optional[str] = None
    status: str = "In Progress"  # Draft, In Progress, Completed, Closed
    started_at: Optional[str] = None
    closed_at: Optional[str] = None
    closed_by: Optional[str] = None
    created_by: Optional[str] = None
    updated_by: Optional[str] = None
    created_at: str = Field(default_factory=utcnow)
    updated_at: str = Field(default_factory=utcnow)


class EncounterUpdate(BaseModel):
    chief_complaint: Optional[str] = None
    symptoms: Optional[str] = None
    vitals: Optional[dict] = None
    problems: Optional[list] = None
    observations_list: Optional[list] = None
    observations: Optional[str] = None
    diagnosis: Optional[str] = None
    clinical_notes: Optional[str] = None
    doctor_comments: Optional[str] = None
    internal_notes: Optional[str] = None
    status: Optional[str] = None
    treatment_chain_id: Optional[str] = None
    started_at: Optional[str] = None
    closed_at: Optional[str] = None
    # Phase 4 follow-up auto-create on close
    requires_followup: Optional[bool] = None
    followup_due_in_days: Optional[int] = None
    followup_reason: Optional[str] = None
    followup_priority: Optional[str] = None



class BodyChart(BaseModel):
    chart_id: str
    clinic_id: str
    patient_id: str
    encounter_id: str
    doctor_id: str
    chart_name: str = "Body Chart"
    pain_score: int = 0
    overall_severity: str = "Normal"
    regions: list = []  # list of dicts: {"region_id": "head", "name": "Head", "x": 10, "y": 20, "side": "anterior", "notes": "Headache", "color": "red"}
    created_at: str
    updated_at: str


# ---------- PRESCRIPTION ----------
class PrescriptionItem(BaseModel):
    medicine_name: str
    strength: Optional[str] = None
    dosage: Optional[str] = None
    frequency: Optional[str] = None
    duration: Optional[str] = None
    timing: Optional[str] = None
    instructions: Optional[str] = None
    quantity: Optional[str] = None


class Prescription(BaseModel):
    prescription_id: str
    clinic_id: str
    encounter_id: str
    patient_id: str
    doctor_id: str
    items: List[PrescriptionItem] = []
    notes: Optional[str] = None
    created_at: str = Field(default_factory=utcnow)


class PrescriptionInput(BaseModel):
    idempotency_key: Optional[str] = None
    encounter_id: str
    items: List[PrescriptionItem]
    notes: Optional[str] = None


# ---------- FOLLOW UP ----------
class FollowUp(BaseModel):
    followup_id: str
    clinic_id: str
    patient_id: str
    doctor_id: str
    treatment_chain_id: Optional[str] = None
    previous_encounter_id: Optional[str] = None
    recommended_date: str
    reason: Optional[str] = None
    notes: Optional[str] = None
    appointment_id: Optional[str] = None
    status: str = "Pending"  # Pending, Scheduled, Completed, Missed


class FollowUpInput(BaseModel):
    patient_id: str
    doctor_id: str
    treatment_chain_id: Optional[str] = None
    previous_encounter_id: Optional[str] = None
    recommended_date: Optional[str] = None
    reason: Optional[str] = None
    notes: Optional[str] = None
    service_id: Optional[str] = None
    appointment_datetime: Optional[str] = None
    consultation_mode: Optional[str] = None
    patient_confirmed: bool = False
    confirmation_channel: str = "in_person"


# ---------- BILLING ----------
class InvoiceItem(BaseModel):
    description: str
    service_id: Optional[str] = None
    quantity: float = 1
    unit_price: float = 0
    tax_rate: Optional[float] = None
    tax_type: Optional[str] = None
    hsn_sac: Optional[str] = None
    total: float = 0


class Invoice(BaseModel):
    invoice_id: str
    clinic_id: str
    patient_id: str
    appointment_id: Optional[str] = None
    encounter_id: Optional[str] = None
    invoice_number: str
    items: List[InvoiceItem] = []
    subtotal: float = 0
    discount: float = 0
    tax_amount: float = 0
    total: float = 0
    paid_amount: float = 0
    balance_amount: float = 0
    status: str = "Pending"  # Pending, Partial, Paid, Cancelled
    invoice_date: str = Field(default_factory=utcnow)
    due_date: Optional[str] = None
    notes: Optional[str] = None


class InvoiceInput(BaseModel):
    patient_id: str
    appointment_id: Optional[str] = None
    encounter_id: Optional[str] = None
    items: List[InvoiceItem]
    discount: float = 0
    notes: Optional[str] = None
    due_date: Optional[str] = None
    place_of_supply: Optional[str] = None
    idempotency_key: Optional[str] = None
    status: Literal["Draft", "Issued"] = "Draft"


class PaymentInput(BaseModel):
    amount: float
    method: str = "Cash"  # Cash, Card, UPI, Online, Insurance, Other
    transaction_reference: Optional[str] = None
    notes: Optional[str] = None
    idempotency_key: Optional[str] = None
    proof_url: Optional[str] = None


class Payment(BaseModel):
    payment_id: str
    clinic_id: str
    invoice_id: str
    patient_id: str
    amount: float
    method: str
    transaction_reference: Optional[str] = None
    status: str = "Success"
    collected_by: Optional[str] = None
    payment_date: str = Field(default_factory=utcnow)
    notes: Optional[str] = None


# ---------- AUDIT / IMPERSONATION ----------
class AuditLog(BaseModel):
    log_id: str
    clinic_id: Optional[str] = None
    actor_user_id: str
    target_user_id: Optional[str] = None
    action: str
    entity_type: Optional[str] = None
    entity_id: Optional[str] = None
    description: Optional[str] = None
    metadata: dict = {}
    created_at: str = Field(default_factory=utcnow)


class ImpersonationStart(BaseModel):
    impersonated_user_id: str
    reason: str = Field(min_length=5, max_length=500)

class PlatformInvoiceItem(BaseModel):
    description: str
    quantity: float = 1
    unit_price: float = 0
    tax_rate: float = 0
    total: float = 0

class PlatformInvoice(BaseModel):
    invoice_id: str
    clinic_id: str
    invoice_number: str
    items: List[PlatformInvoiceItem] = []
    subtotal: float = 0
    discount: float = 0
    tax_amount: float = 0
    total: float = 0
    paid_amount: float = 0
    balance_amount: float = 0
    status: str = "Pending"
    invoice_date: str = Field(default_factory=utcnow)
    due_date: Optional[str] = None
    notes: Optional[str] = None
    created_by: str
    created_at: str = Field(default_factory=utcnow)
    updated_at: str = Field(default_factory=utcnow)

class PlatformInvoiceInput(BaseModel):
    clinic_id: str
    items: List[PlatformInvoiceItem]
    discount: float = 0
    due_date: Optional[str] = None
    notes: Optional[str] = None

class PatientVital(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    clinic_id: str
    patient_id: str
    encounter_id: Optional[str] = None
    appointment_id: Optional[str] = None
    height: Optional[float] = None
    weight: Optional[float] = None
    bmi: Optional[float] = None
    temperature: Optional[float] = None
    blood_pressure: Optional[str] = None
    pulse: Optional[int] = None
    spo2: Optional[float] = None
    respiratory_rate: Optional[int] = None
    blood_sugar: Optional[str] = None
    pain_score: Optional[int] = None
    notes: Optional[str] = None
    recorded_by: str
    recorded_at: str = Field(default_factory=utcnow)
    created_at: str = Field(default_factory=utcnow)
    updated_at: str = Field(default_factory=utcnow)

class PatientDocument(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    clinic_id: str
    patient_id: str
    encounter_id: Optional[str] = None
    appointment_id: Optional[str] = None
    treatment_chain_id: Optional[str] = None
    title: str
    document_type: str
    file_path: str
    original_filename: Optional[str] = None
    mime_type: Optional[str] = None
    size_bytes: Optional[int] = None
    notes: Optional[str] = None
    visibility: str = "internal" # internal/clinical/patient_visible
    uploaded_by: str
    uploaded_at: str = Field(default_factory=utcnow)
    created_at: str = Field(default_factory=utcnow)
    updated_at: str = Field(default_factory=utcnow)
    deleted_at: Optional[str] = None
    deleted_by: Optional[str] = None

class PatientNote(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    clinic_id: str
    patient_id: str
    linked_entity_type: Optional[str] = None
    linked_entity_id: Optional[str] = None
    note_type: str
    note_content: str
    visibility: str = "internal" # internal/clinical/billing/patient_visible
    created_by: str
    updated_by: Optional[str] = None
    created_at: str = Field(default_factory=utcnow)
    updated_at: str = Field(default_factory=utcnow)
    deleted_at: Optional[str] = None

class PatientCommunication(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    clinic_id: str
    patient_id: str
    communication_type: str # call/sms/whatsapp/email/in_app/manual
    direction: str # sent/received/manual
    subject: Optional[str] = None
    message_summary: Optional[str] = None
    status: str = "Completed"
    staff_id: Optional[str] = None
    linked_entity_type: Optional[str] = None
    linked_entity_id: Optional[str] = None
    communicated_at: str = Field(default_factory=utcnow)
    created_at: str = Field(default_factory=utcnow)
    updated_at: str = Field(default_factory=utcnow)

class PatientTimelineEvent(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    clinic_id: str
    patient_id: str
    event_type: str
    entity_type: str
    entity_id: str
    title: str
    description: Optional[str] = None
    occurred_at: str = Field(default_factory=utcnow)
    created_by: Optional[str] = None
    metadata_json: Optional[str] = None
