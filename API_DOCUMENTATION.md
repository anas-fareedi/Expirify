# Expirify API Documentation

Welcome to the **Expirify Backend API Documentation**. This document provides all API endpoints, request payloads, response structures, and sample JavaScript code to connect your custom frontend to the deployed Expirify backend (e.g., on Render: `https://expirify.onrender.com`).

---

## 🚀 Base URL & Setup

- **Production Base URL**: `https://expirify.onrender.com` (or your Render deployed URL)
- **Local Testing Base URL**: `http://127.0.0.1:8000`
- **Interactive Swagger Docs**: `http://127.0.0.1:8000/docs` or `https://expirify.onrender.com/docs`
- **Database Engine**: **Supabase (PostgreSQL)** via `SUPABASE_DB_URL` environment variable.
- **CORS Support**: Enabled for all origins (`*`). Headers `Content-Type: application/json` and `Authorization: Bearer <token>` are fully supported.

---

## 🗄️ Supabase Database Setup

1. Copy `.env.example` to `.env`:
   ```bash
   cp .env.example .env
   ```
2. Get your Supabase connection string from **Supabase Dashboard > Project Settings > Database > Connection String (URI or Pooler URI)**.
3. Update `.env` or set environment variable on Render:
   ```env
   SUPABASE_DB_URL=postgresql://postgres.[PROJECT-REF]:[YOUR-PASSWORD]@aws-0-[REGION].pooler.supabase.com:6543/postgres
   SECRET_KEY=expirify_super_secret_jwt_key_2026
   ```

---

## 🔐 1. Authentication Endpoints

Expirify supports registration and login using **both Email and Phone Number**.

### A. Signup / Registration
- **Endpoint**: `POST /signup` (or `POST /api/auth/signup`)
- **Headers**: `Content-Type: application/json`
- **Request Body**:
```json
{
  "name": "Jane Doe",
  "email": "jane@example.com",
  "phone": "+1234567890",
  "password": "mySecurePassword123"
}
```
*(Note: At least one of `email` or `phone` must be provided)*

- **Response (200 OK)**:
```json
{
  "access_token": "eyJhbGciOiJIUzI1Ni...",
  "token_type": "bearer",
  "user": {
    "id": 1,
    "name": "Jane Doe",
    "email": "jane@example.com",
    "phone": "+1234567890",
    "created_at": "2026-09-02T18:50:00"
  }
}
```

---

### B. Login
- **Endpoint**: `POST /login` (or `POST /api/auth/login`)
- **Headers**: `Content-Type: application/json`
- **Request Body**:
```json
{
  "identifier": "jane@example.com", 
  "password": "mySecurePassword123"
}
```
*(Note: `identifier` can be either the user's **Email** or **Phone Number**)*

- **Response (200 OK)**:
```json
{
  "access_token": "eyJhbGciOiJIUzI1Ni...",
  "token_type": "bearer",
  "user": {
    "id": 1,
    "name": "Jane Doe",
    "email": "jane@example.com",
    "phone": "+1234567890",
    "created_at": "2026-09-02T18:50:00"
  }
}
```

---

### C. Get Current Profile
- **Endpoint**: `GET /me` (or `GET /api/auth/me`)
- **Headers**: `Authorization: Bearer <access_token>`
- **Response (200 OK)**:
```json
{
  "id": 1,
  "name": "Jane Doe",
  "email": "jane@example.com",
  "phone": "+1234567890",
  "created_at": "2026-09-02T18:50:00"
}
```

---

## 👥 2. Group Management Endpoints

Groups allow users to share item inventories across **Home**, **Office**, **Gym**, **Hostel**, etc.

### A. Create a Group
- **Endpoint**: `POST /groups` (or `POST /groups/create`)
- **Headers**: `Authorization: Bearer <token>`, `Content-Type: application/json`
- **Request Body**:
```json
{
  "name": "Our Office Pantry",
  "group_type": "Office" 
}
```
*(Options for `group_type`: `Home`, `Office`, `Hostel`, `Gym`, `Custom`)*

- **Response (200 OK)**:
```json
{
  "id": 2,
  "name": "Our Office Pantry",
  "group_type": "Office",
  "invite_code": "EXP-A892K1",
  "created_by": 1,
  "member_count": 1,
  "created_at": "2026-09-02T18:50:00"
}
```

---

### B. Join a Group using Invite Code
- **Endpoint**: `POST /groups/join`
- **Headers**: `Authorization: Bearer <token>`, `Content-Type: application/json`
- **Request Body**:
```json
{
  "invite_code": "EXP-A892K1"
}
```
- **Response (200 OK)**:
```json
{
  "id": 2,
  "name": "Our Office Pantry",
  "group_type": "Office",
  "invite_code": "EXP-A892K1",
  "created_by": 1,
  "member_count": 2,
  "created_at": "2026-09-02T18:50:00"
}
```

---

### C. List User's Groups
- **Endpoint**: `GET /groups`
- **Headers**: `Authorization: Bearer <token>`
- **Response (200 OK)**: Array of Group objects.

---

### D. Get Single Group Details
- **Endpoint**: `GET /groups/{group_id}`
- **Headers**: `Authorization: Bearer <token>`
- **Response (200 OK)**: Group object with current `member_count`.

---

### E. Update Group (Admin Only)
- **Endpoint**: `PUT /groups/{group_id}`
- **Headers**: `Authorization: Bearer <token>`, `Content-Type: application/json`
- **Request Body**:
```json
{
  "name": "Main Kitchen Pantry",
  "group_type": "Home"
}
```

---

### F. Delete Group (Admin Only)
- **Endpoint**: `DELETE /groups/{group_id}`
- **Headers**: `Authorization: Bearer <token>`
- **Response (200 OK)**: `{"message": "Group deleted successfully", "id": 2}`

---

### G. List Group Members
- **Endpoint**: `GET /groups/{group_id}/members`
- **Headers**: `Authorization: Bearer <token>`
- **Response (200 OK)**: Array of member details with name, email, phone, and role.

---

### H. Update Group Member Role (Admin Only)
- **Endpoint**: `PUT /groups/{group_id}/members/{user_id}`
- **Headers**: `Authorization: Bearer <token>`, `Content-Type: application/json`
- **Request Body**: `{"role": "admin"}` (Options: `admin`, `member`)

---

### I. Leave Group or Remove Member
- **Endpoint**: `POST /groups/{group_id}/leave` (self-leave) or `DELETE /groups/{group_id}/members/{user_id}` (admin remove)
- **Headers**: `Authorization: Bearer <token>`

---

## 📷 3. Barcode/QR & Smart Expiry Date Scanner APIs

### A. Scan Barcode / QR Code
Pass a scanned 1D barcode or QR code number to fetch product details and default shelf life from Open Food Facts & product database (with intelligent caching & response compression).

- **Endpoint**: `POST /products/scan-barcode` (or `POST /scan-barcode`)
- **Headers**: `Content-Type: application/json`
- **Request Body**:
```json
{
  "barcode": "5449000000996"
}
```
- **Response (200 OK)**:
```json
{
  "found": true,
  "barcode": "5449000000996",
  "name": "Coca-Cola Original Taste",
  "brand": "Coca-Cola",
  "category": "Beverage",
  "default_shelf_life_days": 180,
  "estimated_expiry_date": "2027-03-01",
  "image_url": "https://images.openfoodfacts.org/...",
  "source": "Open Food Facts API"
}
```

---

### B. Estimate Expiry Date from Mfg Date & AI Shelf Life Lookup
If only the **Mfg Date** or product name is detected on a bottle or packet without an explicit expiry date, this API estimates the shelf life (via Gemini 2.5 Flash AI + local category database) and calculates the exact **Expiry Date**.

- **Endpoint**: `POST /products/estimate-expiry` (or `POST /estimate-expiry`)
- **Headers**: `Content-Type: application/json`
- **Request Body**:
```json
{
  "mfg_date": "2026-09-01",
  "product_name": "Pasteurized Fresh Whole Milk",
  "category": "Dairy"
}
```
- **Response (200 OK)**:
```json
{
  "mfg_date": "2026-09-01",
  "product_name": "Pasteurized Fresh Whole Milk",
  "category": "Dairy",
  "estimated_shelf_life_days": 7,
  "calculated_expiry_date": "2026-09-08",
  "source": "Expirify Shelf Life Engine (7 days duration)"
}
```

---

### C. Extract Label (OCR Date Text Parsing)
Extracts `MFG` date and `EXP` date from camera OCR text with support for ISO dates, Month Names (`01 SEP 2026`, `OCT 2026`), and 2-part packaging formats (`MM/YYYY`).

- **Endpoint**: `POST /products/extract-label` (or `POST /extract-label`)
- **Headers**: `Content-Type: application/json`
- **Request Body**:
```json
{
  "text": "MFG: 01 SEP 2026 EXP: 15 SEP 2026 BATCH 402"
}
```
- **Response (200 OK)**:
```json
{
  "mfg_date": "2026-09-01",
  "expiry_date": "2026-09-15",
  "product_name": "Scanned Item",
  "category": "General",
  "estimated_shelf_life_days": 30,
  "raw_text": "MFG: 01 SEP 2026 EXP: 15 SEP 2026 BATCH 402"
}
```

---

## 📦 4. Product Inventory Endpoints

### A. Add New Product (Manual or Post-Scan)
- **Endpoint**: `POST /products`
- **Headers**: `Authorization: Bearer <token>`, `Content-Type: application/json`
- **Request Body**:
```json
{
  "group_id": 1,
  "name": "Fresh Organic Milk",
  "brand": "Amul",
  "barcode": "8901234567890",
  "category": "Dairy",
  "mfg_date": "2026-09-01",
  "expiry_date": "2026-09-10",
  "shelf_life_days": 9,
  "quantity": 2,
  "storage_location": "Fridge",
  "notes": "Keep chilled under 4°C"
}
```

---

### B. List Products (With Filters, Search, and Pagination)
- **Endpoint**: `GET /products`
- **Headers**: `Authorization: Bearer <token>`
- **Query Parameters (Optional)**:
  - `group_id=1`
  - `status=fresh` (Options: `fresh`, `expiring_soon`, `expired`)
  - `storage_location=Fridge` (Options: `Fridge`, `Pantry`, `Freezer`)
  - `category=Dairy`
  - `search=Milk`
  - `limit=50`
  - `offset=0`
- **Response (200 OK)**: Array of Product objects sorted by nearest expiry date.

---

### C. Inventory Summary & Analytics Dashboard
- **Endpoint**: `GET /products/summary`
- **Headers**: `Authorization: Bearer <token>`
- **Query Parameters (Optional)**: `group_id=1`
- **Response (200 OK)**:
```json
{
  "total_products": 24,
  "fresh_count": 18,
  "expiring_soon_count": 4,
  "expired_count": 2,
  "by_storage_location": {
    "Fridge": 12,
    "Pantry": 10,
    "Freezer": 2
  },
  "by_category": {
    "Dairy": 8,
    "Bakery": 6,
    "Produce": 10
  }
}
```

---

### D. Get Expiring Soon Products (0 <= Days Left <= N)
- **Endpoint**: `GET /products/expiring-soon` (or `GET /expiring-soon`)
- **Headers**: `Authorization: Bearer <token>`
- **Query Parameters (Optional)**: `days=7` (default 7, range 1-90)
- **Response (200 OK)**: Array of products expiring in the next N days (not yet expired).

---

### E. Get Expired Products
- **Endpoint**: `GET /products/expired`
- **Headers**: `Authorization: Bearer <token>`
- **Response (200 OK)**: Array of products where expiry date has passed.

---

### F. Update Product
- **Endpoint**: `PUT /products/{product_id}`
- **Headers**: `Authorization: Bearer <token>`, `Content-Type: application/json`
- **Request Body**: Any fields to update (`quantity`, `notes`, `expiry_date`, etc.). Modifying `expiry_date` automatically updates the database status.

---

### G. Delete Product
- **Endpoint**: `DELETE /products/{product_id}`
- **Headers**: `Authorization: Bearer <token>`

---

## 💻 5. Frontend JavaScript Code Snippet

You can copy and paste this standard JavaScript helper module directly into your existing frontend codebase:

```javascript
const API_BASE = "https://expirify.onrender.com"; // Replace with your Render URL

// Auth Helper
async function registerUser(name, emailOrPhone, password) {
  const isEmail = emailOrPhone.includes("@");
  const payload = {
    name: name,
    email: isEmail ? emailOrPhone : null,
    phone: !isEmail ? emailOrPhone : null,
    password: password
  };

  const res = await fetch(`${API_BASE}/signup`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload)
  });
  const data = await res.json();
  if (data.access_token) {
    localStorage.setItem("expirify_token", data.access_token);
  }
  return data;
}

// Login Helper (Email or Phone)
async function loginUser(emailOrPhone, password) {
  const res = await fetch(`${API_BASE}/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ identifier: emailOrPhone, password: password })
  });
  const data = await res.json();
  if (data.access_token) {
    localStorage.setItem("expirify_token", data.access_token);
  }
  return data;
}

// Barcode Scanner Integration
async function scanBarcode(barcodeString) {
  const res = await fetch(`${API_BASE}/products/scan-barcode`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ barcode: barcodeString })
  });
  return await res.json();
}

// Estimate Expiry Date from Mfg Date
async function calculateExpiryFromMfg(mfgDateString, productName, category) {
  const res = await fetch(`${API_BASE}/products/estimate-expiry`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      mfg_date: mfgDateString,
      product_name: productName,
      category: category
    })
  });
  return await res.json();
}

// Join Group using Invite Code
async function joinGroup(inviteCode) {
  const token = localStorage.getItem("expirify_token");
  const res = await fetch(`${API_BASE}/groups/join`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Authorization": `Bearer ${token}`
    },
    body: JSON.stringify({ invite_code: inviteCode })
  });
  return await res.json();
}
```

---

## 📸 6. Image OCR Scanning Endpoint (v1)

Upload a product label photo for automatic text extraction, date parsing, and product identification.

### A. Scan Label Image
- **Endpoint**: `POST /api/v1/scan`
- **Headers**: `Content-Type: multipart/form-data`, `Authorization: Bearer <supabase_jwt>` *(optional)*
- **Body**: `image` — file upload (JPEG, PNG, WebP, BMP, GIF, TIFF; max 10 MB)
- **Response (200 OK)**:
```json
{
  "success": true,
  "raw_text": "AMUL TAAZA HOMOGENISED TONED MILK\nMFG: 01/09/2026\nEXP: 15/09/2026\nBATCH 402\nNET: 500ml",
  "product_name": "Amul Taaza Homogenised Toned Milk",
  "mfg_date": "2026-09-01",
  "expiry_date": "2026-09-15",
  "category": "Milk",
  "estimated_shelf_life_days": 7,
  "confidence": "high"
}
```

**Confidence Levels:**
| Level | Meaning |
|:------|:--------|
| `high` | Both MFG and EXP dates found |
| `medium` | Only one date found (MFG or EXP) |
| `low` | No dates found, only text/product name |

**Error Response:**
```json
{
  "success": false,
  "error": "Could not extract text from image. Ensure the label is clearly visible."
}
```

**Frontend Integration (Supabase + Lovable):**
```typescript
const EXPIRIFY_API = import.meta.env.VITE_EXPIRIFY_API_URL;

async function scanLabelImage(imageFile: File, supabaseToken?: string) {
  const formData = new FormData();
  formData.append("image", imageFile);

  const headers: Record<string, string> = {};
  if (supabaseToken) {
    headers["Authorization"] = `Bearer ${supabaseToken}`;
  }

  const res = await fetch(`${EXPIRIFY_API}/api/v1/scan`, {
    method: "POST",
    headers,
    body: formData,
  });
  return await res.json();
}
```

---

## 🔔 7. Notification Endpoints (Supabase JWT Required)

In-app notifications for expiry alerts. All endpoints require a Supabase JWT in the `Authorization: Bearer <token>` header.

### A. List Notifications
- **Endpoint**: `GET /api/v1/notifications`
- **Headers**: `Authorization: Bearer <supabase_jwt>`
- **Query Parameters (Optional)**:
  - `limit=50` (1–200, default 50)
  - `offset=0` (default 0)
  - `unread_only=true` (default false)
- **Response (200 OK)**:
```json
[
  {
    "id": "a1b2c3d4-e5f6-...",
    "user_id": "f7e8d9c0-...",
    "item_id": "11223344-...",
    "list_id": "55667788-...",
    "type": "expiry_warning",
    "title": "🔴 Expires Tomorrow",
    "message": "Milk in Family Pantry expires tomorrow (Sep 10)!",
    "is_read": false,
    "created_at": "2026-09-09T06:00:00+00:00"
  }
]
```

---

### B. Unread Notification Count (Badge)
- **Endpoint**: `GET /api/v1/notifications/unread-count`
- **Headers**: `Authorization: Bearer <supabase_jwt>`
- **Response (200 OK)**:
```json
{
  "unread_count": 5
}
```

---

### C. Mark Notification as Read
- **Endpoint**: `PUT /api/v1/notifications/{notification_id}/read`
- **Headers**: `Authorization: Bearer <supabase_jwt>`
- **Response (200 OK)**:
```json
{
  "message": "Notification marked as read",
  "id": "a1b2c3d4-e5f6-..."
}
```

---

### D. Mark All Notifications as Read
- **Endpoint**: `PUT /api/v1/notifications/mark-all-read`
- **Headers**: `Authorization: Bearer <supabase_jwt>`
- **Response (200 OK)**:
```json
{
  "message": "All notifications marked as read"
}
```

---

## 🔧 8. Admin Endpoints

### A. Manually Trigger Expiry Check (Cron)
- **Endpoint**: `POST /api/v1/admin/run-expiry-check`
- **Headers**: `Authorization: Bearer <supabase_jwt>`
- **Response (200 OK)**:
```json
{
  "success": true,
  "checked_at": "2026-09-03T06:00:00+00:00",
  "total_notifications": 12,
  "windows": [
    { "window": "Expired Today", "target_date": "2026-09-03", "notifications_created": 2 },
    { "window": "Expires Tomorrow", "target_date": "2026-09-04", "notifications_created": 3 },
    { "window": "Expiring in 3 Days", "target_date": "2026-09-06", "notifications_created": 4 },
    { "window": "Expiring in 7 Days", "target_date": "2026-09-10", "notifications_created": 3 }
  ]
}
```

---

## 💻 9. Supabase Frontend Integration (Lovable/React)

For frontends using Supabase Auth, use the Supabase access token directly:

```typescript
import { supabase } from "@/lib/supabase";

const EXPIRIFY_API = import.meta.env.VITE_EXPIRIFY_API_URL || "http://127.0.0.1:8000";

// Helper to get current Supabase JWT
async function getSupabaseToken(): Promise<string | null> {
  const { data: { session } } = await supabase.auth.getSession();
  return session?.access_token || null;
}

// Fetch user's notifications
async function getNotifications(unreadOnly = false) {
  const token = await getSupabaseToken();
  const params = new URLSearchParams();
  if (unreadOnly) params.set("unread_only", "true");

  const res = await fetch(
    `${EXPIRIFY_API}/api/v1/notifications?${params}`,
    { headers: { Authorization: `Bearer ${token}` } }
  );
  return await res.json();
}

// Get unread count for badge
async function getUnreadCount(): Promise<number> {
  const token = await getSupabaseToken();
  const res = await fetch(
    `${EXPIRIFY_API}/api/v1/notifications/unread-count`,
    { headers: { Authorization: `Bearer ${token}` } }
  );
  const data = await res.json();
  return data.unread_count;
}

// Scan a product label image
async function scanLabel(imageFile: File) {
  const token = await getSupabaseToken();
  const formData = new FormData();
  formData.append("image", imageFile);

  const headers: Record<string, string> = {};
  if (token) headers["Authorization"] = `Bearer ${token}`;

  const res = await fetch(`${EXPIRIFY_API}/api/v1/scan`, {
    method: "POST",
    headers,
    body: formData,
  });
  return await res.json();
}

// Scan a barcode (no auth required)
async function scanBarcode(barcode: string) {
  const res = await fetch(`${EXPIRIFY_API}/scan-barcode`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ barcode }),
  });
  return await res.json();
}
```
