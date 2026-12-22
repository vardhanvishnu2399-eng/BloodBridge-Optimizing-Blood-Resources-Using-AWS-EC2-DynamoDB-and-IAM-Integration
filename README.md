# BloodBridge – Optimizing Blood Resources Using AWS EC2, DynamoDB, and IAM Integration

## 1. Project Overview
**BloodBridge** is a centralized, cloud-ready Blood Bank Management System connecting **Administrators**, **Blood Donors**, and **Recipients / Hospitals**. It manages user authentication, real-time blood inventory tracking across all 8 ABO/Rh blood groups, ABO/Rh compatibility lookup, urgent and standard blood requests, donor appointment scheduling, and emergency notifications.

The application runs on **Python / Flask** with **Boto3** integration for **Amazon DynamoDB** and **Amazon SNS**, designed for deployment on **Amazon EC2** behind an **Nginx HTTPS gateway** using **AWS IAM Roles / Instance Profiles** (with zero hardcoded AWS credentials). For local development and evaluation without cloud resources, BloodBridge includes a persistent **Local Demo Mode** backed by `instance/demo_data.json` and local SNS simulation.

---

## 2. Problem Statement
Blood banks and hospitals require fast, accurate coordination across donor availability, emergency blood requests, and blood bank stock levels. Manual processes delay responses during critical trauma emergencies and introduce errors in inventory accounting. BloodBridge solves this by providing:
- A centralized role-protected web interface for administrators, donors, and recipients.
- Atomic inventory deductions and replenishments using DynamoDB `TransactWriteItems`.
- Automated emergency alerts and low-stock notifications via Amazon SNS.
- Secure IAM instance-profile authentication on EC2 without embedding access keys.

---

## 3. Key Features
- **Protected Initial Admin Setup (`/setup-admin`):** Public registration allows only `donor` and `recipient` accounts. The first administrator can only be created when zero administrators exist and a valid server-side `ADMIN_SETUP_TOKEN` is supplied.
- **Secure Authentication & RBAC:** Password hashing via Werkzeug (`scrypt`/`pbkdf2`), HTTP-only `SameSite=Lax` sessions, and `@login_required` / `@roles_required` route guards.
- **Real-Time Blood Inventory & Compatibility Matrix:** Tracks units and low-stock thresholds across `A+`, `A-`, `B+`, `B-`, `AB+`, `AB-`, `O+`, `O-`, plus an interactive ABO/Rh compatibility lookup.
- **Atomic Request Fulfillment & Donation Completion:**
  - Fulfilling a request atomically checks stock (`units_available >= units_requested`), decrements inventory, and marks the request `Fulfilled`.
  - Completing a scheduled donation atomically increments inventory, marks the donation `Completed`, and updates the donor's `last_donation_date`.
- **Emergency SNS Alerts & Local Simulation:** Publishes real Amazon SNS messages in AWS Mode and persists simulated SNS messages (`sim-sns-*`) in Local Demo Mode.
- **Strict Mode Separation:** Setting `BLOODBRIDGE_MODE=aws` enforces AWS DynamoDB and SNS strictly without silently falling back to local JSON storage.

---

## 4. Technology Stack
- **Backend:** Python 3.12+, Flask 3.1, Werkzeug, Gunicorn
- **AWS SDK:** Boto3 / Botocore (default credential provider chain)
- **Frontend:** HTML5, CSS3, Vanilla JavaScript (Fetch API)
- **Database:** Amazon DynamoDB (AWS Mode) / `instance/demo_data.json` (Local Demo Mode)
- **Cloud Hosting & Gateway:** Amazon EC2 + Nginx HTTPS Reverse Proxy
- **Access Management:** AWS IAM Roles & EC2 Instance Profiles
- **Notifications:** Amazon SNS

---

## 5. Project Folder Structure

```text
BloodBridge/
├── app.py                        # Single-file Flask backend (routes, APIs, DynamoDB & SNS engine)
├── requirements.txt              # Python dependencies
├── .env.example                  # Non-secret environment variable template
├── .gitignore                    # Git ignore rules
├── README.md                     # Complete documentation & AWS setup guide
│
├── deploy/
│   ├── iam-policy.json           # Least-privilege IAM policy for DynamoDB & SNS
│   ├── nginx-bloodbridge.conf    # Nginx HTTPS reverse proxy configuration
│   └── bloodbridge.service       # Systemd service for Gunicorn
│
├── templates/
│   ├── base.html                 # Shared navigation, mode pill, flash messages, footer
│   ├── index.html                # Landing portal & live blood availability snapshot
│   ├── login.html                # Sign-in page (+ local demo helper accounts)
│   ├── register.html             # Donor / Recipient registration
│   ├── setup_admin.html          # Protected one-time initial administrator setup
│   ├── dashboard.html            # Role-adaptive overview & compatibility finder
│   ├── inventory.html            # 8-group stock view, admin editor & compatibility matrix
│   ├── requests.html             # Request submission, filters & atomic fulfillment
│   ├── donors.html               # Donor appointment scheduling & directory
│   ├── notifications.html        # SNS audit feed & admin emergency broadcast
│   └── error.html                # Styled error template
│
├── static/
│   ├── css/style.css             # Responsive medical UI stylesheet
│   ├── js/script.js              # API fetch handlers, modals, filters & toast alerts
│   └── images/bloodbridge-logo.svg
│
└── instance/
    └── demo_data.json            # Persistent local demo dataset (auto-seeded on first run)
```

---

## 6. Application Architecture

```text
Browser (HTTPS)
   │
   ▼
Nginx HTTPS Gateway (Port 443 -> 127.0.0.1:8000)
   │
   ▼
Gunicorn + Flask (app.py) on Amazon EC2
   ├── Attached IAM Instance Profile (BloodBridgeEC2Role)
   ├── Boto3 Default Credential Chain (Zero Hardcoded Keys)
   ├──► Amazon DynamoDB (Users, Inventory, Requests, Donations, Notifications)
   └──► Amazon SNS (Emergency Requests, Low-Stock & Donation Alerts)
```

---

## 7. DynamoDB Table Design & Creation Commands

| Table Name | Partition Key | Type | Notes |
| :--- | :--- | :--- | :--- |
| `BloodBridge_Users` | `user_id` | String (`S`) | Stores Donors, Recipients, Admin; email uniqueness enforced in app |
| `BloodBridge_Inventory` | `blood_group` | String (`S`) | One item per blood group (`A+`..`O-`); supports conditional atomic updates |
| `BloodBridge_Requests` | `request_id` | String (`S`) | Blood requests (`Pending`, `Approved`, `Fulfilled`, `Rejected`, `Cancelled`) |
| `BloodBridge_Donations` | `donation_id` | String (`S`) | Donor schedules (`Scheduled`, `Completed`, `Cancelled`) |
| `BloodBridge_Notifications` | `notification_id` | String (`S`) | Audit log of SNS / simulated notifications |

### AWS CLI Table Creation Commands

```bash
aws dynamodb create-table \
  --table-name BloodBridge_Users \
  --attribute-definitions AttributeName=user_id,AttributeType=S \
  --key-schema AttributeName=user_id,KeyType=HASH \
  --billing-mode PAY_PER_REQUEST \
  --region us-east-1

aws dynamodb create-table \
  --table-name BloodBridge_Inventory \
  --attribute-definitions AttributeName=blood_group,AttributeType=S \
  --key-schema AttributeName=blood_group,KeyType=HASH \
  --billing-mode PAY_PER_REQUEST \
  --region us-east-1

aws dynamodb create-table \
  --table-name BloodBridge_Requests \
  --attribute-definitions AttributeName=request_id,AttributeType=S \
  --key-schema AttributeName=request_id,KeyType=HASH \
  --billing-mode PAY_PER_REQUEST \
  --region us-east-1

aws dynamodb create-table \
  --table-name BloodBridge_Donations \
  --attribute-definitions AttributeName=donation_id,AttributeType=S \
  --key-schema AttributeName=donation_id,KeyType=HASH \
  --billing-mode PAY_PER_REQUEST \
  --region us-east-1

aws dynamodb create-table \
  --table-name BloodBridge_Notifications \
  --attribute-definitions AttributeName=notification_id,AttributeType=S \
  --key-schema AttributeName=notification_id,KeyType=HASH \
  --billing-mode PAY_PER_REQUEST \
  --region us-east-1
```

---

## 8. IAM Role & Permission Requirements
1. In the **AWS IAM Console**, create a policy named `BloodBridgeLeastPrivilegePolicy` using [`deploy/iam-policy.json`](deploy/iam-policy.json).
2. Create an IAM Role (`BloodBridgeEC2Role`) with **EC2** as the trusted entity and attach `BloodBridgeLeastPrivilegePolicy`.
3. Attach `BloodBridgeEC2Role` as the **Instance Profile** on your EC2 instance.
4. **Security Guarantee:** BloodBridge never reads or stores `AWS_ACCESS_KEY_ID` or `AWS_SECRET_ACCESS_KEY`. Boto3 automatically uses the EC2 Instance Metadata Service (IMDSv2) credentials from the IAM role.

---

## 9. Amazon SNS Topic Configuration

```bash
# Create the SNS Topic
aws sns create-topic --name BloodBridgeEmergencyAlerts --region us-east-1

# Subscribe a blood bank coordinator email
aws sns subscribe \
  --topic-arn arn:aws:sns:us-east-1:<ACCOUNT_ID>:BloodBridgeEmergencyAlerts \
  --protocol email \
  --notification-endpoint coordinator@hospital.org \
  --region us-east-1
```

Copy the resulting Topic ARN into the `SNS_TOPIC_ARN` environment variable.

---

## 10. Local Installation Instructions

```bash
# 1. Create virtual environment
python -m venv .venv

# 2. Activate virtual environment
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Linux / macOS:
source .venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt
```

---

## 11. How to Run Locally

```bash
python app.py
```

Open `http://127.0.0.1:5000` in your browser.
- On first startup in **Local Demo Mode**, BloodBridge seeds `instance/demo_data.json` with realistic inventory, donors, recipients, requests, donations, and simulated SNS alerts.
- To create the initial Administrator account in Local Demo Mode, visit `http://127.0.0.1:5000/setup-admin` and supply the one-time token generated in `instance/.admin_setup_token` (or your `ADMIN_SETUP_TOKEN` environment variable).
- Demo Donor & Recipient accounts can be filled with one click on `/login` (password: `BloodBridge@2026`).

---

## 12. AWS EC2 Deployment Steps

1. **Launch an EC2 Instance** (Ubuntu 24.04 LTS or Amazon Linux 2023) with Security Group allowing inbound **22 (SSH)**, **80 (HTTP)**, and **443 (HTTPS)**, and attach the `BloodBridgeEC2Role` IAM Instance Profile.
2. **Create DynamoDB Tables & SNS Topic** using the commands in Sections 7 and 9.
3. **Install Runtime Dependencies on EC2:**
   ```bash
   sudo apt update && sudo apt install -y python3-venv python3-pip nginx certbot python3-certbot-nginx
   sudo mkdir -p /opt/bloodbridge && sudo chown ubuntu:ubuntu /opt/bloodbridge
   ```
4. **Deploy Application & Configure `.env`:**
   ```bash
   cd /opt/bloodbridge
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   cp .env.example .env
   # Edit .env: set BLOODBRIDGE_MODE=aws, FLASK_SECRET_KEY, SESSION_COOKIE_SECURE=true,
   # ADMIN_SETUP_TOKEN, AWS_REGION, and SNS_TOPIC_ARN
   ```
5. **Configure Systemd & Nginx HTTPS:**
   ```bash
   sudo cp deploy/bloodbridge.service /etc/systemd/system/bloodbridge.service
   sudo systemctl daemon-reload && sudo systemctl enable --now bloodbridge
   sudo cp deploy/nginx-bloodbridge.conf /etc/nginx/sites-available/bloodbridge
   sudo ln -s /etc/nginx/sites-available/bloodbridge /etc/nginx/sites-enabled/bloodbridge
   sudo nginx -t && sudo systemctl reload nginx
   sudo certbot --nginx -d bloodbridge.example.com
   ```
6. **Initialize First Administrator:** Visit `https://bloodbridge.example.com/setup-admin` and complete the protected setup using your `ADMIN_SETUP_TOKEN`.

---

## 13. Environment Variable Configuration

| Variable | Example / Default | Purpose |
| :--- | :--- | :--- |
| `BLOODBRIDGE_MODE` | `auto` (`local` \| `aws` \| `auto`) | Storage engine mode (`aws` enforces strict AWS without fallback) |
| `FLASK_SECRET_KEY` | Strong random hex string | Signs Flask session cookies |
| `SESSION_COOKIE_SECURE` | `false` (`true` on HTTPS EC2) | Restricts session cookie to HTTPS |
| `ADMIN_SETUP_TOKEN` | One-time secret token | Required to create the initial administrator account |
| `AWS_REGION` | `us-east-1` | Target AWS region for DynamoDB & SNS |
| `DYNAMODB_USERS_TABLE` | `BloodBridge_Users` | DynamoDB users table name |
| `DYNAMODB_INVENTORY_TABLE` | `BloodBridge_Inventory` | DynamoDB inventory table name |
| `DYNAMODB_REQUESTS_TABLE` | `BloodBridge_Requests` | DynamoDB blood requests table name |
| `DYNAMODB_DONATIONS_TABLE` | `BloodBridge_Donations` | DynamoDB donations table name |
| `DYNAMODB_NOTIFICATIONS_TABLE` | `BloodBridge_Notifications` | DynamoDB SNS audit log table name |
| `SNS_TOPIC_ARN` | `arn:aws:sns:...` | Amazon SNS topic ARN for emergency broadcasts |

---

## 14. Testing Instructions

1. Verify `/api/health` returns `200 OK` with `"status": "ok"`.
2. Verify `/setup-admin` creates the initial admin with a valid token and permanently locks afterward (`403` on subsequent attempts).
3. Verify `/api/auth/register` rejects `"role": "admin"` (`403`) and accepts `donor` / `recipient`.
4. Verify role protection: Donors/Recipients receive `403` on inventory updates and request fulfillment.
5. Verify Recipient submitting a `Critical` request triggers a simulated SNS alert (`EMERGENCY_BLOOD_REQUEST`).
6. Verify Admin fulfilling a request atomically decrements inventory and marks the request `Fulfilled`, and Donor donation completion atomically increments inventory.
7. Restart `app.py` and confirm all changes persist in `instance/demo_data.json`.
