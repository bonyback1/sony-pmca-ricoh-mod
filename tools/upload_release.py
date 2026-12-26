#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GitHub Release Publisher for Sony PMCA Ricoh Camera Mod.
Uploads APK binary assets to GitHub Releases using GitHub REST API.
"""

import os
import sys
import json
import urllib.request
import urllib.error
import argparse

REPO = "bonyback1/sony-pmca-ricoh-mod"
API_URL = f"https://api.github.com/repos/{REPO}/releases"

DEFAULT_BODY = """### Sony PMCA Ricoh Camera Mod v2.3.0 (B3.3) Released

This release delivers **Linear-Light Color Calibration** (with `GR3-HiBW Plady.cube` decomposition and corrected Sony CC polarity), **Smali Hook & Menu Deadlock Hardening**, **JAR-Spec Compliant Signing**, and **Expanded Adversarial / Stress CI Verification** (**29/29 5-Tier checks PASS**)!

#### Key Highlights & Features
- **Linear-Light ISP Simulator & Recalibrated Film Profiles**:
  - Updated `tools/color_bench/core/isp_simulator.py` to the physical linear-light pipeline (`srgb_to_linear` -> pre-ISP WB shift -> linear 3x3 matrix -> `linear_to_srgb` -> 1024-point `ExtendedGammaTable`) and corrected Sony CC polarity (`CC > 0` = Magenta, `CC < 0` = Green).
  - Recalibrated **Positive Film** (`[960, 168, -104, -14, 1026, 12, 0, 164, 860]`, `LB=0, CC=0`), **Negative Film** (`[967, -111, 168, 116, 700, 208, 0, 243, 781]`, `LB=0, CC=0`), **High Contrast B&W** (decomposed directly from `GR3-HiBW Plady.cube`, `[383, 213, 428]` per row), and **Leica Steve McCurry Kodachrome** (`[1166, -97, -45, -27, 1079, -28, -65, -55, 1144]`, `LB=2, CC=-1`).
  - Regenerated DPReview GR III reference data and all 5 color benchmark PNG reports.
- **Smali Hook Hardening & Faithful Before/After Compare**:
  - Added `RicohHook.invalidateApplyCache()`, `isFilterAvailable(String, boolean)`, and `isSceneFactorUnavailable(String, boolean)` for clean controller delegation (preserving native behavior when Ricoh presets are inactive).
  - Updated Hold-to-Compare (`DELETE 0x253` on A6300/A6000; `CUSTOM2 0x26f` on A6500/A7II) to temporarily restore backed-up Creative Style, Tone, DRO, and HDR without clearing backup flags, and delegate back to `super` when Ricoh presets are inactive.
  - Added fast-path WB drift guard verifying live `LB`/`CC` shift values against expected preset shifts when WB is changed inside the app menu.
- **Strict Patch Pipeline, Signing & Deployment Hardening**:
  - Fixed zombie `MenuState` deadlock in `PictureEffectPlusOptionMenuLayout.pushedMenuKey()` via `closeMenuLayout(null)`, made `resetHook()` injection register-agnostic, added register collision checks in `KeyConverter.smali`, respected `AppRoot$FINISH_TYPE` with guarded `onDestroy()`, and enabled strict `record_patch_status` checks across all Smali targets in `tools/patch_apk.py`.
  - Updated `tools/sign_apk.py` to wrap `MANIFEST.MF` / `CERT.SF` header lines to <= 72 UTF-8 bytes per JAR specification, skip directory entries, and persist generated signing keys at `tools/debug.pem` for upgrade-compatible signatures.
  - Hardened `tools/update_menu_data.py` with fail-fast errors and `ET.fromstring()` XML well-formedness validation.
  - Hardened `scripts/install.sh` with dynamic relay port fallback (`15555` -> ephemeral port), clean `adb disconnect` and temp file cleanup, and resilient `install` error handling.
- **CI & Automated Testbench Hardening**:
  - Upgraded `.github/workflows/ci.yml` to run Tier 1-3 tests, synthetic fixtures, adversarial challenge (18/18 rejected), and Tier 3/4 stress tests (4,096 regex permutations + real crypto verification).
  - Verified end-to-end against official A6300 and A6000 `PictureEffect+` base APKs (**29/29 5-Tier checks PASS**).

#### Attachments
- `PictureEffectPlus_Ricoh.apk`: Production signed release APK (Pure V1 JAR signature + 4-byte ZipAlign).
- `Ricoh_Camera.apk`: Exact mirror of the production APK.

#### Installation
```bash
./scripts/install.sh <CAMERA_IP> PictureEffectPlus_Ricoh.apk
```
"""

def publish_release(token, tag="v2.3.0", apk_path="PictureEffectPlus_Ricoh.apk", title=None, body=None):
    if not os.path.exists(apk_path):
        raise FileNotFoundError(f"APK not found: {apk_path}")

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "Sony-PMCA-Publisher"
    }

    title = title or f"{tag} (B3.3) - Linear-Light Color Calibration, Hook/Menu Hardening & Stress-Tested CI"
    body = body or DEFAULT_BODY

    # 1. Check if release already exists for this tag
    tag_url = f"https://api.github.com/repos/{REPO}/releases/tags/{tag}"
    req = urllib.request.Request(tag_url, headers=headers)
    release_data = None
    try:
        with urllib.request.urlopen(req) as resp:
            release_data = json.loads(resp.read().decode('utf-8'))
            print(f"Release for {tag} already exists (ID: {release_data['id']}).")
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise

    # 2. Create release if not exists
    if not release_data:
        print(f"Creating new GitHub Release for tag {tag}...")
        payload = {
            "tag_name": tag,
            "name": title,
            "body": body,
            "draft": False,
            "prerelease": False
        }
        data = json.dumps(payload).encode('utf-8')
        req = urllib.request.Request(API_URL, data=data, headers=headers, method='POST')
        with urllib.request.urlopen(req) as resp:
            release_data = json.loads(resp.read().decode('utf-8'))
        print(f"Created Release {tag} successfully (ID: {release_data['id']})!")

    # 3. Upload APK asset
    upload_url_template = release_data['upload_url'] # e.g. https://uploads.github.com/.../assets{?name,label}
    upload_url = upload_url_template.split('{')[0]
    filename = os.path.basename(apk_path)
    final_upload_url = f"{upload_url}?name={filename}"

    print(f"Uploading {apk_path} ({os.path.getsize(apk_path)} bytes) to GitHub Release...")
    with open(apk_path, 'rb') as f:
        apk_bytes = f.read()

    upload_headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/vnd.android.package-archive",
        "Content-Length": str(len(apk_bytes)),
        "User-Agent": "Sony-PMCA-Publisher"
    }

    req = urllib.request.Request(final_upload_url, data=apk_bytes, headers=upload_headers, method='POST')
    try:
        with urllib.request.urlopen(req) as resp:
            asset_info = json.loads(resp.read().decode('utf-8'))
            print(f"SUCCESS! Asset uploaded successfully!")
            print(f"Download URL: {asset_info['browser_download_url']}")
    except urllib.error.HTTPError as e:
        err_msg = e.read().decode('utf-8')
        if "already_exists" in err_msg:
            print(f"Asset '{filename}' already exists in this Release.")
        else:
            raise RuntimeError(f"Failed to upload asset: {err_msg}")

    print(f"\nRelease URL: {release_data['html_url']}")

def main():
    parser = argparse.ArgumentParser(description="Publish Release to GitHub")
    parser.add_argument('-t', '--token', default=os.environ.get('GITHUB_TOKEN'), help="GitHub Personal Access Token")
    parser.add_argument('--tag', default="v2.3.0", help="Release tag (default: v2.3.0)")
    parser.add_argument('--apk', default="PictureEffectPlus_Ricoh.apk", help="Path to APK binary")
    args = parser.parse_args()

    if not args.token:
        print("Error: GitHub Token is required.")
        print("Provide via --token <TOKEN> or set GITHUB_TOKEN environment variable.")
        sys.exit(1)

    publish_release(args.token, tag=args.tag, apk_path=args.apk)

if __name__ == '__main__':
    main()
