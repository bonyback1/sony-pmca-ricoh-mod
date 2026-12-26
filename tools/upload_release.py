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

DEFAULT_BODY = """### Sony PMCA Ricoh Camera Mod v2.3.1 (B3.3.1) Released

**Recommended hotfix release** for all users on v2.3.0! Fixes a critical `MenuData.xml` regex truncation bug that could remove `Page2` and `ExposureMode` (P/A/S/M Mode Dial) items, adds strict XML structural verification to both the build pipeline and Tier 5 testbench, and refines the Leica Steve McCurry Kodachrome white balance shift.

#### Key Fixes & Refinements
- **Critical Fix — `MenuData.xml` Mode Dial (`Page2` / `ExposureMode`) Truncation**:
  - Fixed a regex bug in `tools/update_menu_data.py` when removing the permanently disabled self-closing `<Layer1 ItemId="ApplicationSettings" ... />` item: switched to non-greedy matching with a negative lookbehind `(?<!/)>` so a self-closing tag can never consume subsequent XML nodes up to the next `</Layer1>`.
  - Added structural XML integrity validation in `tools/update_menu_data.py` ensuring `Page1`, `Page2`, `ExitApplication`, `ApplicationTop`, `ExposureMode`, `setPictureStorageFormat`, `drivemode`, and `WhiteBalance` remain intact and `ApplicationSettings` is removed.
  - Added matching structural assertions to Tier 5 `check_menudata_entries` in `tools/testbench/test_patched_apk.py`, verifying `Page1`-`Page5`, `ExposureMode` (`ProgramAuto`, `Aperture`, `Shutter`, `Manual`), and `RAW & JPEG` / `RAW` entries (**29/29 checks PASS**).
- **Leica Steve McCurry Kodachrome (`watercolor`) WB Shift Refinement**:
  - Refined pre-ISP WB shift from `LB=+2, CC=-1` to **`LB=+1, CC=0`** across `RicohHook.smali`, `generate_ricoh_hook.py`, `isp_simulator.py`, and DPReview reference data for a cleaner, natural warm amber balance without green shift.
- **Inherited from v2.3.0**:
  - Linear-light ISP simulator calibration (`GR3-HiBW Plady.cube` decomposition and corrected Sony CC polarity).
  - Smali hook & menu deadlock hardening (`closeMenuLayout(null)`), JAR-spec compliant V1 signing (<= 72-byte wrapped headers), and persistent `tools/debug.pem` key.
  - Full 5-tier automated verification + adversarial/stress CI suite.

#### Attachments
- `PictureEffectPlus_Ricoh.apk`: Production signed release APK (Pure V1 JAR signature + 4-byte ZipAlign).
- `Ricoh_Camera.apk`: Exact mirror of the production APK.

#### Installation
```bash
./scripts/install.sh <CAMERA_IP> PictureEffectPlus_Ricoh.apk
```
"""

def publish_release(token, tag="v2.3.1", apk_path="PictureEffectPlus_Ricoh.apk", title=None, body=None):
    if not os.path.exists(apk_path):
        raise FileNotFoundError(f"APK not found: {apk_path}")

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "Sony-PMCA-Publisher"
    }

    title = title or f"{tag} (B3.3.1) - Hotfix: MenuData Mode Dial Integrity & Kodachrome WB Refinement"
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
    parser.add_argument('--tag', default="v2.3.1", help="Release tag (default: v2.3.1)")
    parser.add_argument('--apk', default="PictureEffectPlus_Ricoh.apk", help="Path to APK binary")
    args = parser.parse_args()

    if not args.token:
        print("Error: GitHub Token is required.")
        print("Provide via --token <TOKEN> or set GITHUB_TOKEN environment variable.")
        sys.exit(1)

    publish_release(args.token, tag=args.tag, apk_path=args.apk)

if __name__ == '__main__':
    main()
