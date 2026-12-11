# Monthly cost estimate

The prices below are Azure **retail** prices for West US 2, checked with the Azure Retail Prices API on 2026-12-10.
The subscription is a Visual Studio Enterprise subscription. Its monthly credit pays for the usage, and the
subscription's existing spending limit has **not** been changed. Budget alerts are notifications only. They
are **not** a hard spending cap.

## Always billed (whether the server is on or off)

| Item | Size | Price | $/month |
|---|---|---|---|
| World disk: Premium SSD v2 | 64 GiB, 3000 IOPS / 125 MB/s baseline (included in the price) | $0.00011 per GiB-hour | 5.14 |
| OS disk: Standard SSD E4 | 32 GiB | $2.40 per month | 2.40 |
| Static public IPv4 (Standard) | 1 | $0.005 per hour | 3.65 |
| Functions Flex Consumption, always-ready | 1 × 512 MB HTTP instance | $0.000004 per GB-second baseline | 5.26 |
| Functions on-demand executions (watchdog every minute, queue jobs) | about 45k runs | covered by the free monthly grant | ≈0 |
| Storage account (state, ledger, releases, packs, backups, transactions) | a few GB | | ≈2–3 |
| Log Analytics + App Insights | daily cap 0.2 GB | first 5 GB/month free | ≈0–1 |
| Key Vault, boot diagnostics, Terraform state | | | <0.5 |
| **Allowance for internet egress** (game traffic beyond the first free 100 GB) | | ~$0.087/GB | **10.00** |
| **Fixed subtotal (with egress allowance)** | | | **≈ 30** |

## Pay-per-hour (only while the VM is running)

`Standard_F8as_v7` (8 vCPU, 32 GiB, AMD EPYC, Linux): **$0.546/hour**. A deallocated VM costs $0.

| Scenario | Running hours | VM | Fixed | **Total** |
|---|---|---|---|---|
| ~3 h/day | 90 | 49.14 | ≈30 | **≈ $79** |
| ~6 h/day (default monthly ceiling) | 180 | 98.28 | ≈30 | **≈ $128** |
| 31 days × 6 h | 186 (above the 180 h ceiling; reachable only with owner extensions) | 101.56 | ≈30 | **≈ $132** |
| Hard ceiling with every owner extension used | 190 | 103.74 | ≈30 | **≈ $134** |

Everything counts toward the runtime limits: boot time, updates, failed starts, test runs and idle time.

## Guards

- **Runtime ledger** (UTC): 6 h/day, 6 h/session and 180 h/month. The owner can add up to 3 h at a time with
  `/extend`, but never past **190 h/month** (≈ $134).
- **Budget alerts** are emailed to the subscription Owner at **$100, $125 and $140** of actual spend, plus a
  forecast alert at $140.
- If the cold-start measurements allow it, setting `function_always_ready = 0` saves about $5.26/month
  (see the README's Verification section).
