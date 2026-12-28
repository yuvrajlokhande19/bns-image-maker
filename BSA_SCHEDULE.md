# Automation Transition Plan — BNS 2023 → BSA 2023 (Jan 1, 2027)

## Summary
- **Earlier BNS Series (`v2/output/`):** Currently at **85/120** (`35` remaining — too many to finish safely before Dec 31, 2026).
  - Runs through **Dec 30, 2026** on the existing workflow (`.github/workflows/daily_post.yml`).
  - **Automatically retired starting Dec 31, 2026 (`00:00 IST`)** — no BNS posts on Dec 31 or after.
- **Dec 31, 2026:** Quiet transition day (old BNS tasks stopped).
- **New BSA 2023 Evidence Law Series (`bsa/output_120/`):**
  - **Drive Source Backup:** https://drive.google.com/drive/folders/159JSn-9yYcOXP95tQal6AxDN8taEy8We?usp=sharing (`output_120`: all 120 verified JPGs `BSA_sec-001.jpg` – `BSA_sec-120.jpg`)
  - **Start Date:** **January 1, 2027 (`~09:53 AM IST`)**
  - **Cadence:** **1 post per day** (`BSA_sec-001.jpg` → `BSA_sec-120.jpg`, **Jan 1 – Apr 30, 2027**)
  - **Platforms:** Instagram (`@linpane_legal_services`) + LinkedIn (`Ashish Linpane / Linpane Legal Services`)
  - **Workflow:** `.github/workflows/bsa_daily_post.yml`
  - **State Tracker:** `bsa/bsa_posting_state.json`
  - **Catalog:** `bsa/INDEX.md`

## Timeline
| Date (IST) | Task |
| :--- | :--- |
| **Dec 29 – Dec 30, 2026** | Earlier BNS series finishes its final allowed runs (no new BSA posts yet) |
| **Dec 31, 2026** | **BNS tasks retired automatically** (`BNS_RETIRE_DATE = 2026-12-31`) |
| **Jan 1, 2027** | **BSA 2023 starts:** `BSA_sec-001.jpg` (1/day, ~09:53 AM IST) |
| **Jan 2 – Apr 30, 2027** | `BSA_sec-002.jpg` → `BSA_sec-120.jpg` (1 section/day, IG + LinkedIn) |
