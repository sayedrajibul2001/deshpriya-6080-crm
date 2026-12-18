# Free Cloud Hosting Guide (PC-Independent, $0/month)
**Stack:** Render Free (Docker) + Neon Free Postgres + Private GitHub Repo  
**Cost:** `$0/month` forever (no credit card required on Neon or Render Free)

> **Privacy Guarantee:** `.gitignore` strictly excludes all `.XLSX`, `.csv`, `.pdf`, and `data/deshpriya_crm.db` files so **zero customer phone numbers or billing records ever touch GitHub**. Your pre-built database (`~14 MB` compressed) is pushed directly to your private Neon Postgres database.

---

## Step 1: Create a Free Neon Postgres Database (2 mins)
1. Sign up free at **https://neon.tech** (Google/GitHub login, no credit card).
2. Create a project named `deshpriya-6080-crm` (pick **AWS Asia Pacific — Mumbai** or **Singapore** for fastest speed in West Bengal).
3. Copy the **Connection String** (`postgresql://neondb_owner:...@...neon.tech/neondb?sslmode=require`).

---

## Step 2: Seed Your Pre-Built Database into Neon (1 min)
On your PC in PowerShell inside `c:\Users\sayed\Documents\antigravity\Deshpriya-PRO-CRM`:
```powershell
pip install "psycopg[binary]"
$env:DATABASE_URL = "PASTE_YOUR_NEON_CONNECTION_STRING_HERE"
python -m backend.cloud_seed
```
This compresses `data/deshpriya_crm.db` (`~14 MB`, well under Neon's 500 MB free limit) and uploads your full 7-source CRM + default workshop user accounts into Neon.

---

## Step 3: Push Code Only to a Private GitHub Repo (1 min)
```powershell
git init
git add .
git status   # Confirm NO .XLSX, .csv, .pdf, or data/ files appear!
git commit -m "Deshpriya 6080 CRM cloud-ready build"
git branch -M main
git remote add origin https://github.com/<YOUR_USER>/deshpriya-6080-crm.git
git push -u origin main
```

---

## Step 4: Deploy on Render Free (2 mins)
1. Sign up free at **https://render.com** with GitHub (no credit card required).
2. Click **New + → Blueprint** (or **Web Service**), connect your **private** `deshpriya-6080-crm` repo (`render.yaml` auto-configures `plan: free` & Docker).
3. Set the environment variables when prompted:
   - `DATABASE_URL`: paste your Neon connection string
   - `CRM_ADMIN_PASSWORD`: set a strong Admin password (for user `admin`)
   - `CRM_CRE_PASSWORD`: set a strong password for `sefali`, `mukesh`, `dinesh`
4. Click **Deploy**. Render builds the Docker image and gives you a permanent HTTPS URL like:
   `https://deshpriya-6080-crm.onrender.com`

**You can now turn off your PC completely** — Sefali, Mukesh, Dinesh, and Management can log in from any workshop PC or phone browser 24×7!

---

## Optional: Keep It Warm During Workshop Hours (`09:00–20:00 IST`)
Render Free sleeps after 15 minutes of inactivity (~30–50s wake-up on the first visit). To keep it instant all day for free:
1. Create a free monitor on **https://uptimerobot.com** (50 monitors free).
2. Set HTTP(s) monitor URL to `https://deshpriya-6080-crm.onrender.com/api/health` every **10 minutes**.

---

## Default Workshop Logins
- **Admin:** `admin` (password = `CRM_ADMIN_PASSWORD` env var, or `Deshpriya@6080` locally)
- **CRE / Advisors:** `sefali`, `mukesh`, `dinesh` (password = `CRM_CRE_PASSWORD` env var, or `Cre@6080` locally)
- You can add/disable staff accounts or change passwords anytime under **Users & Security** inside the app.
