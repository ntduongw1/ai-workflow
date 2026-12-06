# OEM Quirks & Safety Notes (Android 11+)

Consult this reference as soon as `android_audit.py` reports `oem_family`.

## Xiaomi / Redmi / Poco (MIUI / HyperOS)

- **Safe high-impact bloatware candidates (only if `"Recommended"` in `uad_lists.json`):** `com.miui.msa.global` (system ads), `com.miui.analytics`, `com.xiaomi.mipicks` (GetApps, if unused), `com.miui.daemon` (telemetry).
- **Never touch (protected in `safety_policy.py`):** `com.miui.securitycenter` (bootloop risk), `com.miui.home`, `com.xiaomi.finddevice`, `com.miui.powerkeeper`.
- **Battery/RAM tip (Tier 3 guided via Device Hub):** Guide the user to **Settings -> Apps -> Manage apps -> Background autostart** to toggle heavy apps manually rather than force-killing them.

## Samsung (One UI)

- **Safe common candidates (only if `"Recommended"` in `uad_lists.json`):** Facebook/Meta preinstalled stubs (`com.facebook.system`, `com.facebook.appmanager`, `com.facebook.services`), unused Microsoft stubs, Samsung Free / Global Goals / AR Zone.
- **Never touch:** `com.sec.android.app.launcher`, `com.samsung.android.knox.*` / Enterprise / Keystore components, `com.samsung.android.honeyboard`, dialer/messaging unless replaced.
- **Battery/RAM tip (Tier 3 guided via Device Hub):** Guide the user to **Settings -> Battery -> Background usage limits -> Deep sleeping apps** inside One UI.

## Oppo / Realme / OnePlus (ColorOS / OxygenOS / Realme UI)

- **Never touch:** `com.oplus.athena` / `com.coloros.athena` (memory manager), `com.oppo.launcher`, `com.heytap.mcs` if local push notifications depend on it.
- **Battery/RAM tip (Tier 3 guided via Device Hub):** Guide the user to ColorOS Battery settings to disable **Auto-launch** per app manually.

## Vivo / iQOO (FuntouchOS / OriginOS)

- **Never touch:** `com.vivo.pem` (Power Engine Manager — removing breaks notifications/thermal control) and `com.bbk.launcher2`.

## Google Pixel / Motorola / Android One (AOSP)

- Minimal OEM bloatware; focus on **Tier 0** (trash/controlled cache trim), **Tier 1** (opt-in AI Vision media cleanup in `Screenshots`, `Download`), unused third-party apps from `usagestats`, and heavy videos listed in `audit_report.json`.
