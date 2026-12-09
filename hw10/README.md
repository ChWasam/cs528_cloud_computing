# CS528 HW10 — Infrastructure as Code (Terraform)

## Folder structure

```
hw10/
├── terraform/      HCL (service accounts, Pub/Sub, Cloud SQL, static IP,
│                   web-server VMs, load balancer) + tfvars + state
├── service-a/       web server app (GET/POST/404/501/400, DB logging)
├── service-b/       Pub/Sub listener app (banned-country monitor)
├── scripts/         query_db.py, failover_test.sh
├── evidence/        test logs
├── SS/              console screenshots (before/after cleanup)
└── REPORT.md/.pdf   full writeup
```

## Commands

**Deploy:**
```bash
cd terraform
terraform init
terraform plan
terraform apply
```

**Test:**
```bash
# HTTP client (10-20 requests), run from the listener VM against the LB
./http-client -d <LB_IP> -b none -w none -i 11999 -p 80 -n 15 -v -t 10

# curl checks
curl -i http://<LB_IP>/0.html                       # GET 200
curl -i -X POST -d "filename=1.html" http://<LB_IP>/ # POST 200
curl -i http://<LB_IP>/doesnotexist.html             # 404
curl -i -X PUT http://<LB_IP>/0.html                 # 501
curl -i -H "X-country: Syria" http://<LB_IP>/0.html  # 400

# DB contents
python3 scripts/query_db.py   # run on a web-server VM

# Failover test
./scripts/failover_test.sh    # run from hw10/ or scripts/
```

**Cleanup:**
```bash
cd terraform
terraform destroy
```

## Issues hit and fixes

- **Cloud SQL create failed**: `db-f1-micro` isn't valid under the
  project's default `ENTERPRISE_PLUS` edition. Fixed by setting
  `edition = "ENTERPRISE"` explicitly in `cloudsql.tf`.
- **Provider version**: switched from `~> 6.14` to an exact pin,
  `= 8.12.0`, per course instruction (supply-chain concern).
- **`http-client` failed on the listener VM** (`GLIBC_2.38' not found`):
  Debian 12's glibc is too old for the provided binary. Fixed by changing
  the listener VM's image to `ubuntu-2404-lts-amd64` (same fix HW9 used).
- **`pip3 install --break-system-packages` then failed on Ubuntu**
  (couldn't uninstall apt's `typing-extensions`, no RECORD file). Fixed by
  adding `--ignore-installed` to that install step in
  `service-b/startup-script.sh` only (Debian 12 web-server VMs don't hit
  this).
- **Internet bot/scanner traffic** (`wp-login.php` etc.) showed up in the
  database tables once the load balancer's IP was public for a while —
  not a bug, just real requests from internet scanners; called out
  explicitly in `REPORT.md` rather than hidden or mistaken for an error.
