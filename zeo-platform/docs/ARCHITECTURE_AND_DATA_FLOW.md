# Architecture & Data Flow

This document details the system architecture, entity relationships, and core data flows of the MediGenie platform. All flowcharts are written in [Mermaid.js](https://mermaid.js.org/) syntax and will render automatically in GitHub or any compatible Markdown viewer.

## 1. High-Level System Architecture

MediGenie operates on a monolithic React frontend and a FastAPI backend, utilizing MongoDB for flexible schema management.

```mermaid
graph TD
    Client[Web Browser / User] -->|HTTPS / REST| Ingress(Kubernetes Ingress)
    
    subindex [Frontend]
        Ingress -->|Route: /| ReactApp[React SPA - Port 3000]
    end

    subindex [Backend]
        Ingress -->|Route: /api/*| FastAPI[FastAPI App - Port 8001]
        FastAPI --> AuthMiddleware[Auth & RBAC Middleware]
        AuthMiddleware --> Router[API Routers]
        Router --> MotorDriver[Motor Async Driver]
        Router --> IntEngine[Integration Engine]
    end
    
    subindex [External Services]
        IntEngine -->|REST| ExternalAPIs(Stripe, Twilio, SendGrid, OpenAI)
    end

    subindex [Database]
        MotorDriver -->|mongodb://| MongoDB[(MongoDB Container)]
    end
```

## 2. Core Data Flow: Appointment to Billing Lifecycle

The most critical data flow in the system is the transition of a Patient from booking an appointment to paying an invoice.

```mermaid
sequenceDiagram
    autonumber
    actor Patient
    participant PublicWeb as Public Website (React)
    participant API as FastAPI Backend
    participant DB as MongoDB
    actor Doctor
    actor Reception

    Patient->>PublicWeb: Selects Doctor, Service & Date
    PublicWeb->>API: GET /api/public/slots
    API->>DB: Query Schedules & Existing Appts
    API-->>PublicWeb: Return Available Slots
    
    Patient->>PublicWeb: Submits Booking Form
    PublicWeb->>API: POST /api/appointments
    API->>DB: Insert Appointment (status: Scheduled)
    API-->>Patient: Confirm Booking
    
    Note over Patient, Reception: Patient arrives at Clinic
    Reception->>API: POST /api/clinic/appointments-x/{id}/check-in
    API->>DB: Update Appt (status: Checked In)
    API->>DB: Insert Encounter (status: waiting_for_doctor)
    
    Note over Doctor, API: Doctor starts consultation
    Doctor->>API: POST /api/encounters (Start)
    API->>DB: Update Encounter (status: in_consultation, started_at)
    
    Doctor->>API: PATCH /api/encounters/{id} (Close)
    API->>DB: Update Encounter (status: Completed, closed_at)
    API->>DB: Update Appt (status: Completed)
    API->>DB: Auto-Generate Follow-up (if selected)
    
    Note over Reception, DB: Billing Phase
    Reception->>API: POST /api/billing/invoices
    API->>DB: Insert Invoice (Calculates Tax & Discount)
    
    Reception->>API: POST /api/billing/invoices/{id}/payments
    API->>DB: Insert Payment Record
    API->>DB: Update Invoice (status: Paid, balance: 0)
    API->>DB: Update Appt (payment_status: Paid)
```

## 3. Tenant Isolation & RBAC Flow (Security Model)

How MediGenie ensures Clinic A cannot access Clinic B's data, while allowing Super Admins platform-wide access.

```mermaid
flowchart TD
    Req[Incoming API Request] --> Token[Extract JWT Token]
    Token --> Decode{Decode & Validate}
    Decode -- Invalid --> 401[401 Unauthorized]
    Decode -- Valid --> RBAC[Evaluate RBAC Dependencies]
    
    RBAC --> HasPerm{Has Permission Slug?}
    HasPerm -- No --> 403[403 Forbidden]
    HasPerm -- Yes --> Scope[Determine Tenant Scope]
    
    Scope --> IsSuper{Is Super Admin?}
    IsSuper -- Yes --> SuperQuery[Query DB: No Clinic Filter OR Query Param Filter]
    IsSuper -- No --> ClinicQuery[Query DB: Add {clinic_id: user.clinic_id} to ALL filters]
    
    ClinicQuery --> DBExecution[Execute MongoDB Query]
    SuperQuery --> DBExecution
    
    DBExecution --> Return[Return Data to User]
```

## 4. Entity Relationship Diagram (ERD)

Though MongoDB is NoSQL, the application enforces the following relational schema via Pydantic:

```mermaid
erDiagram
    CLINIC ||--o{ USER : "employs"
    CLINIC ||--o{ DOCTOR : "has"
    CLINIC ||--o{ PATIENT : "treats"
    CLINIC ||--|| CLINIC_WEBSITE : "configures"
    
    USER ||--o| DOCTOR : "acts as"
    USER ||--o{ USER_ROLE : "assigned"
    
    DOCTOR ||--o{ APPOINTMENT : "scheduled for"
    PATIENT ||--o{ APPOINTMENT : "books"
    
    APPOINTMENT ||--o| ENCOUNTER : "generates"
    ENCOUNTER ||--o| INVOICE : "billed via"
    
    ENCOUNTER ||--o{ PRESCRIPTION : "includes"
    ENCOUNTER }o--o| TREATMENT_CHAIN : "belongs to"
    
    INVOICE ||--o{ PAYMENT : "paid by"
```

## 5. Integration Engine Data Flow (External SDKs)

How MediGenie handles external providers securely.

```mermaid
flowchart LR
    Route[API Route] --> Trigger[trigger_integration()]
    Trigger --> Engine[Integration Engine]
    
    Engine --> GetKeys[Fetch from DB: integration_settings]
    GetKeys --> Decrypt[crypto_helper: Fernet Decrypt]
    
    Decrypt --> Provider{Which Provider?}
    Provider -- Stripe --> StripeSDK[Execute Stripe API]
    Provider -- Twilio --> TwilioSDK[Execute Twilio API]
    Provider -- SendGrid --> SendGridSDK[Execute SendGrid API]
    
    StripeSDK --> Log[log_audit & return response]
    TwilioSDK --> Log
    SendGridSDK --> Log
```