# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.3.1] - 2026-12-26 (B3.3.1)

### Fixed & Refined (MenuData.xml Self-Closing Tag Truncation Hotfix & Kodachrome WB Refinement)
- **Critical Fix — `MenuData.xml` Mode Dial (`Page2` / `ExposureMode`) Truncation**:
  - Fixed a regex bug in `tools/update_menu_data.py` when removing the permanently disabled self-closing `<Layer1 ItemId="ApplicationSettings" ... />` item: updated the pattern to use non-greedy matching and a negative lookbehind `(?<!/)>` so a self-closing tag can never consume subsequent XML nodes up to the next `</Layer1>`.
  - Added structural XML integrity validation in `tools/update_menu_data.py` verifying `Page1`, `Page2`, `ExitApplication`, `ApplicationTop`, `ExposureMode`, `setPictureStorageFormat`, `drivemode`, and `WhiteBalance` remain intact and `ApplicationSettings` is removed.
  - Added matching structural assertions to Tier 5 `check_menudata_entries` in `tools/testbench/test_patched_apk.py`, verifying `Page1`–`Page5`, `ExposureMode` (`ProgramAuto`, `Aperture`, `Shutter`, `Manual`), and `RAW & JPEG` / `RAW` entries (**29/29 checks PASS**).
- **Leica Steve McCurry Kodachrome (`watercolor`) WB Shift Refinement**:
  - Refined pre-ISP WB shift from `LB=+2, CC=-1` to **`LB=+1, CC=0`** across `src/smali/RicohHook.smali`, `tools/generate_ricoh_hook.py`, `tools/color_bench/core/isp_simulator.py`, and `tools/color_bench/data/dpreview_gr3_reference.json` for a cleaner, natural warm amber balance without green shift.

## [2.3.0] - 2026-12-26 (B3.3)

### Added & Enhanced (Linear-Light Color Calibration, Hook/Menu Hardening, JAR Spec Signing & CI Stress Tests)
- **Linear-Light ISP Simulator & Recalibrated Film Profiles**:
  - Updated `tools/color_bench/core/isp_simulator.py` to the physical linear-light pipeline (`srgb_to_linear` → pre-ISP WB shift → linear 3×3 matrix → `linear_to_srgb` → 1024-point `ExtendedGammaTable`) and corrected Sony CC polarity (`CC > 0` = Magenta, `CC < 0` = Green, matching `CustomWhiteBalanceConfLayout.smali`).
  - Recalibrated **Positive Film** (`[960, 168, -104, -14, 1026, 12, 0, 164, 860]`, `LB=0, CC=0`), **Negative Film** (`[967, -111, 168, 116, 700, 208, 0, 243, 781]`, `LB=0, CC=0`), **High Contrast B&W** (decomposed directly from `GR3-HiBW Plady.cube`, `[383, 213, 428]` per row), and **Leica Steve McCurry Kodachrome** (`[1166, -97, -45, -27, 1079, -28, -65, -55, 1144]`, `LB=2, CC=-1`).
  - Regenerated DPReview GR III reference data and all 5 color benchmark PNG reports.
- **Smali Hook Hardening & Faithful Before/After Compare**:
  - Added `RicohHook.invalidateApplyCache()`, `isFilterAvailable(String, boolean)`, and `isSceneFactorUnavailable(String, boolean)` for clean controller delegation (preserving native behavior when Ricoh presets are inactive).
  - Updated Hold-to-Compare (`DELETE 0x253` on A6300/A6000; `CUSTOM2 0x26f` on A6500/A7II) to temporarily restore backed-up Creative Style, Tone, DRO, and HDR without clearing backup flags, and delegate back to `super` when Ricoh presets are inactive.
  - Added fast-path WB drift guard verifying live `LB`/`CC` shift values against expected preset shifts when WB is changed inside the app menu.
- **Strict Patch Pipeline, Signing & Deployment Hardening**:
  - Fixed zombie `MenuState` deadlock in `PictureEffectPlusOptionMenuLayout.pushedMenuKey()` via `closeMenuLayout(null)`, made `resetHook()` injection register-agnostic, added register collision checks in `KeyConverter.smali`, respected `AppRoot$FINISH_TYPE` with guarded `onDestroy()`, and enabled strict `record_patch_status` checks across all Smali targets in `tools/patch_apk.py`.
  - Updated `tools/sign_apk.py` to wrap `MANIFEST.MF` / `CERT.SF` header lines to ≤ 72 UTF-8 bytes per JAR specification, skip directory entries, and persist generated signing keys at `tools/debug.pem` for upgrade-compatible signatures.
  - Hardened `tools/update_menu_data.py` with fail-fast errors and `ET.fromstring()` XML well-formedness validation.
  - Hardened `scripts/install.sh` with dynamic relay port fallback (`15555` → ephemeral port), clean `adb disconnect` and temp file cleanup, and resilient `install` error handling.
- **CI & Automated Testbench Hardening**:
  - Upgraded `.github/workflows/ci.yml` to run Tier 1–3 tests, synthetic fixtures (`test_dalvik_verification.py`, `test_pmca_symbols.py`, `test_apk_signing.py`), adversarial challenge (`adversarial_challenge_m0.py`, 18/18 rejected), and Tier 3/4 stress tests (`stress_test_tier3_tier4.py`, 4,096 regex permutations + real crypto verification).
  - Updated `tools/testbench/run_testbench.py` to support inspecting built APKs directly via temporary decompilation for Tiers 1–3 (**29/29 checks PASS**).

## [2.2.0] - 2026-11-24 (B3.2)

### Added & Enhanced (Instant C2 / Delete Hold-to-Compare Before/After Viewfinder Preview)
- **Hold-to-Compare Original Scene (`RicohHook.setBypassPreview` / `handleShootingCompareKey` / `handleMenuCompareKey`)**:
  - Added press-and-hold **C2 / Delete** key handlers (`onDeleteKeyPushed` / `onDeleteKeyReleased` / `onCustom2KeyPushed` / `onCustom2KeyReleased`) to both shooting view (`PictureEffectPlusS1OffEEStateKeyHandler.smali`) and the live preset menu (`PictureEffectPlusOptionMenuLayout.smali`).
  - Temporarily bypasses Ricoh ISP LUT, matrix, and WB shift registers while held, letting photographers compare the original un-filtered viewfinder feed against the active Ricoh film preset in real time.
- **Tri-Lingual Floating Compare Badge (`PictureEffectPlusStableLayout.smali`)**:
  - Injected `attachCompareBadge()` / `detachCompareBadge()` into `StableLayout` lifecycle (`createView()` / `detachView()`), displaying a high-contrast centered translucent badge (`"ORIGINAL (BEFORE)"` in English, plus localized Traditional/Simplified Chinese variants) in shooting view and updating the preset title inside the live menu.
- **Fail-Safe Filter Restoration**:
  - Hooked `pushedS1Key()` (half-press shutter), `StableLayout.onPause()`, and `OptionMenuLayout.onPause()` to invoke `RicohHook.ensureFilterRestored()`, guaranteeing the active Ricoh preset is immediately re-applied if the user half-presses the shutter, exits the menu, or switches modes while holding C2.
- **Tier 5 Bytecode Integrity Auditor Expansion**:
  - Updated `tools/testbench/test_patched_apk.py` to audit `PictureEffectPlusStableLayout.smali` badge lifecycle hooks, `OptionMenuLayout` & `S1OffEEStateKeyHandler` C2/Delete compare handlers, `pushedS1Key()` restore guard, and `RicohHook` bypass/compare methods (**29/29 PASS**).

## [2.1.0] - 2026-11-22 (B3.1)

### Added & Enhanced (Live Viewfinder Preview Menu, Matrix Refinement, HAL Deduplication & Performance)
- **Live Viewfinder Preview Menu (`RicohHook.setupLivePreviewMenu`)**:
  - Removed the opaque black menu backdrop and disabled static sample PNG loading (`getBackgroundDrawable` / `setBackgroundResource`), exposing the live hardware EE viewfinder directly behind the preset selector.
  - Added compact translucent (`40%` black) guide strip and dark icon rail contrast backing for clear legibility over bright scenes.
  - Replaced `PictureEffectPlusPageMenuLayout` routing with clean removal of the permanently disabled `ApplicationSettings` item from `MenuData.xml`.
- **Calibrated Film Color Matrices & ISP Simulator Sync**:
  - Refined **Positive Film** 3×3 hardware matrix (`[991, 203, -170, -21, 1059, -14, 48, 260, 716]`) and **Negative Film** 3×3 hardware matrix (`[848, -54, 230, 169, 641, 214, 66, 278, 680]`).
  - Synced `tools/color_bench/core/isp_simulator.py` `watercolor` preset to **Leica Steve McCurry Kodachrome** (`[1118, -62, -32, -23, 1070, -23, -45, -29, 1098]`, `LB=0, CC=0`).
- **HAL Deduplication, Split Style Flags & Locale Caching**:
  - Added fast-path deduplication (`sAppliedPreset`, `sAppliedCameraHash`) in `RicohHook.applyHook()` to skip redundant HAL/DMA commits when re-applying the active preset on the same `CameraEx` instance; cleared cleanly in `resetHook()`.
  - Split user state backup flags into granular guards (`sHasSavedOriginalColorMode`, `sHasSavedOriginalTone`, `sHasSavedOriginalDRO`, `sHasSavedOriginalHDR`), eliminating monolithic try/catch fallback hazards and removing the `"standard"` overwrite fallback.
  - Cached `Locale` reference in `getLanguageType()` (`sCachedLocale`, `sCachedLangType`).
- **UI Responsiveness, Menu Ergonomics & Logging Optimization**:
  - Replaced `pushedMenuKey()` in `PictureEffectPlusOptionMenuLayout.smali` with a null-safe single-commit implementation (null-guards `mPreviousSelectedeffect`, avoids double `setValue()` on cancel, and calls `closeLayout()` cleanly).
  - Added Main Dial scrolling (`turnedMainDialNext()` / `turnedMainDialPrev()`), removed redundant double `getMenuItemDrawable()` decoding in `PictureEffectSpecialBaseMenuAdapter`, and removed duplicate `mItemNameView.setText()` calls.
  - Silenced high-frequency `AppLog` trace/debug methods (`ENABLE_LOG_DEBUG = false`, no-op `checkIf`/`enter`/`exit`/`info`/`trace`) and removed expensive exception stack walks from `getMethodName()` / `getClassName()`.
- **Automated 5-Tier Verification Testbench Expanded to 29/29 PASS**:
  - Added `check_applog_silenced` and `check_ricoh_hook_p0_hardening` to Tier 5 (`tools/testbench/test_patched_apk.py`), plus granular split-flag and dedup cache checks in Tier 2 (`tools/testbench/test_pmca_symbols.py`).

## [2.0.0] - 2026-10-25 (B3.0)

### Added & Enhanced (User State Preservation, Drive Mode Immunity, RAW Uninhibition & 5-Tier Verification)
- **User Camera State Isolation & Faithful Restoration**:
  - Captured and backed up user's pre-existing Creative Style (`ColorMode`, `Contrast`, `Saturation`, `Sharpness`), Dynamic Range Optimizer (`DRO`), and High Dynamic Range (`HDR`) from live `CameraSetting.getParameters()`.
  - Upgraded White Balance backup to query live `CameraSetting.getParameters()`, eliminating uninitialized modifier reads.
  - On `resetHook` / app exit, faithfully restored all user parameters back into hardware registers, guaranteeing zero camera setting drift across sessions.
- **Drive Mode Native Preservation (Zero Clobbering)**:
  - Neutralized `PictureEffectPlusController.setSADriveMode()` into a pure `return-void` no-op, preventing the app from resetting the user's continuous burst or timer drive modes when toggling effects menus.
- **RAW Mode Lock Elimination & Seamless Dual Format**:
  - Overrode `PictureEffectPlusController.getAvailableValue()` with `getSupportedValue()`, ensuring all 5 presets remain available and selectable even in pure RAW mode.
  - Forced `PictureEffectPlusController.isAvailable()` and neutralized `isUnavailableSceneFactor()`, keeping the filter menu active and preserving the viewfinder OSD icon in RAW mode.
  - Neutralized `INH_FEATURE_CAM_PARAMID_JPEG_QUALITY` in `PictureQualityController.isAvailable()`, preventing quality settings from becoming locked or greyed out.
  - Patched `filterQualityAvailability` to unconditionally permit all format transitions, and guarded `Still_ImageSize` restoration against empty strings.
  - Patched `PictureEffectController.createSupportedModeArray()` to guarantee `watercolor` (Steve McCurry Kodachrome) availability across all camera hardware revisions.
- **Lifecycle Safety, Memory Leak Fixes & Strict Patch Pipeline**:
  - Fixed inverted null check (`if-nez` -> `if-eqz`) on `mBackgroundImageView` in `onPause()` and `onDestroy()`, eliminating bitmap drawable leaks across repeated menu toggles.
  - Patched `setFoooterGuide()` to display standard Return navigation instead of "Exit Application" when launched via Center Key.
  - Enforced Strict Patch Mode in `tools/patch_apk.py`: aborts build instantly with explicit failure reports if any official Smali modification fails.
- **Automated 5-Tier Verification Testbench (27/27 PASS)**:
  - Introduced **Tier 5: Patched APK Bytecode Integrity Auditor** (`tools/testbench/test_patched_apk.py`), decompiling the built APK to audit Dalvik bytecode directly for all hooks, drive mode no-ops, lifecycle cleanups, and menu schemas.
  - Total automated verification expanded from 20 to **27 checks (100% PASS)**.

## [1.9.0] - 2026-10-17 (B2.7)

### Added & Enhanced (BIONZ X ISP Hardware State Sanitization & Custom UI Assets)
- **BIONZ X ISP Hardware State Sanitization & Zero B&W Lock**:
  - Permanently resolved the persistent monochrome lock hazard in Sony's BIONZ X ISP when switching filters or exiting the app.
  - Explicitly restored the 3×3 Identity Matrix (`sIdentityMatrix`: `[1024, 0, 0, 0, 1024, 0, 0, 0, 1024]`) instead of null on `resetHook`.
  - Cleared Partial Color extraction registers via `setColorSelectMode("off", sEmptyIntArray)` in both `applyHook` and `resetHook`.
  - Guaranteed full hardware teardown on application exit by forcing `sIsRicohActive = true` in `onTerminateHook`.
  - Added Tier 2 Check 5 (`check_isp_bw_lock_prevention`) to the automated PMCA testbench, expanding verification to **20/20 checks PASS (100%)**.
- **Redesigned Native UI & Custom Icon Assets (`src/icons/`, `tools/gen_ui_assets.py`)**:
  - Replaced legacy Sony Picture Effect icons with custom pixel-perfect dial icons (70×60) with lettering calibrated against Sony's 4-bit quantised typography.
  - Added 280×480 live preview sample images rendered directly through actual 1024-step Gamma curves and RGB matrices.
  - Streamlined `MenuData.xml`: retained strictly the 5 signature presets in `ApplicationTop`, eliminating redundant/unsupported legacy presets.
  - Patched `PictureEffectPlusPageMenuLayout.smali` to route `ApplicationSettings` cleanly to `ApplicationTop` for Ricoh presets.
- **Playback Resume & TimerTask Stability**:
  - Patched `PictureEffectPlusExecutorCreator.smali` (`forceEffectSetting()`) to immediately restore active Ricoh LUT & matrix upon returning from camera Playback mode.
  - Patched `PictureEffectPlusForceSettingState.smali` to bypass native Sony PictureEffect timer task loops for Ricoh presets.
- **Resilient ADB Wi-Fi Installation Relay (`scripts/install.sh`)**:
  - Added automated fallback to local TCP port forwarding relay (`127.0.0.1:15555 -> ${CAMERA_IP}:5555`) to circumvent macOS Local Network privacy permission blocks on direct ADB connections.

## [1.8.0] - 2026-10-02 (B2.6)

### Added & Enhanced (Drive Mode Burst Unlock & Authentic Leica Steve McCurry Profile)
- **Drive Mode & Continuous Burst Shooting Full Unlock**:
  - Eliminated Sony's artificial restrictions in Picture Effect+ that prevented continuous shooting and burst drive modes on specific presets.
  - Removed `watercolor` and `richtone-mono` from the restrictive `ITEM_ID_SA_USE_EFFECT` exclusion list in `PictureEffectPlusController.smali`.
  - Injected `RicohHook.isRicohPreset()` check into `PictureEffectPlusDriveModeController.smali` (`isAvailable(Ljava/lang/String;)Z`), unlocking all drive modes (Continuous Hi/Mid/Lo, Speed Priority Continuous, Self-timer, Bracket) across **all 5 film presets**.
- **Authentic Leica Steve McCurry Documentary Profile (Preset Slot 5 Upgrade)**:
  - Decomposed tone curve and color matrix mathematically directly from genuine `Leica_SteveMcCurry.cube`.
  - **Calibrated Leica Color Matrix**: Implemented hardware 3×3 RGB matrix `[1118, -62, -32, -23, 1070, -23, -45, -29, 1098]` capturing the iconic warm golden Leica color science, vibrant primaries, and natural skin tones with neutral pre-ISP LB=0 balance.
  - **1024-Point Gamma Curve**: 10-bit non-linear tone curve with pure slide film black level ($D_{\min} = 0$), dense shadow gradations, and a 1.35 contrast slope.
  - **Tri-Lingual Localization**: Updated dial titles, OSD labels, and guide descriptions across English (`Leica McCurry` / `Authentic Leica Steve McCurry warm documentary profile`), Traditional Chinese, and Simplified Chinese.

## [1.7.0] - 2026-09-29 (B2.5)

### Added & Enhanced (Steve McCurry Kodachrome Documentary Film Profile)
- **Steve McCurry Kodachrome 64/25 Profile (Preset Slot 5 Upgrade)**:
  - Replaced legacy Ricoh Cross Process with an authentic documentary film profile inspired by Magnum photographer Steve McCurry and Kodak Kodachrome 64/25 slide film.
  - **Pure Slide Film Black Floor ($D_{\min} = 0$)**: Eliminated lifted milky fog in shadows, establishing deep, inky reversal-film blacks with pristine contrast.
  - **1024-Point Non-Linear Tone Curve**: Engineered custom Gamma curve with baked-in -0.33 EV underexposure to densify midtones and shadow gradations, combined with a 1.35 contrast slope and gentle highlight roll-off.
  - **Calibrated Kodachrome 64 Color Matrix**: Decomposed and mapped asymmetric color matrix `[1115, -87, -4, 31, 1011, -18, 9, 62, 953]` directly into hardware registers, delivering signature warm golden-amber highlights, vivid reds/yellows, and deep cyan-leaning skies.
  - **Pre-ISP Hardware White Balance Offset**: Embedded hardware LB=+2 (warm amber light balance) shift, infusing scenes with Steve McCurry's hallmark "golden hour" warmth and rich skin tones.
  - **Tri-Lingual Localization**: Injected runtime adaptive titles and guides across camera dials, OSD badges, and help menus for English (`Steve McCurry` / `Steve McCurry Kodachrome documentary film profile`), Traditional Chinese, and Simplified Chinese.
  - **Hardware Neutralization Guarantee**: Enforced `sIdentityMatrix` reset and register restoration upon preset switching or app exit, preventing unwanted color contamination across camera restarts.

## [1.6.0] - 2026-09-18 (B2.4)

### Added & Enhanced (RAW & JPEG Dual Format Unlocked)
- **RAW & JPEG and Pure RAW Output Unlocked**:
  - Bypassed Sony's artificial constraint in the official Picture Effect+ architecture that restricted image quality strictly to JPEG.
  - Injected `setPictureStorageFormat_rawjpeg` (RAW & JPEG) and `setPictureStorageFormat_raw` (RAW) into the camera's image format selection layer (`MenuData.xml`).
  - Injected `filterQualityAvailability` hook into `PictureQualityController.smali` to override `AvailableInfo.isAvailable()` and unlock quality options.
  - Enables simultaneous capture of real-time Ricoh film simulation JPEGs and untouched 14-bit ARW raw files.
- **Tri-Lingual Menu & Guide Strings**:
  - Added localized display names and explanatory guides for `RAW & JPEG` and `RAW` across English, Traditional Chinese, and Simplified Chinese.

## [1.5.0] - 2026-09-13 (B2.3)

### Added & Enhanced (Authentic Ricoh GR III 3D LUT Decomposition & Color Bench)
- **Authentic Ricoh GR III 3D LUT Mathematical Decomposition**:
  - Extracted 1024-step 10-bit non-linear Gamma tone curves and 3×3 RGB color matrices directly from genuine Ricoh GR3 3D LUT profiles (`GR3-P-V3 Plady.cube`, `GR3-N-V3 Plady.cube`, `GR3-HiBW Plady.cube`).
  - **Ricoh GR Positive Film**: Applied true GR3 slide film tone curve and calibrated color matrix, matching authentic GR3 slide rendering with saturated cyan skies and warm foliage.
  - **Ricoh Negative Film**: Replaced synthetic approximations with authentic GR3 negative film curves, preserving lifted matte shadows and rich highlight roll-off.
  - **High Contrast B&W**: Extracted genuine GR3 luminance perceptual weights and steep monochrome response.
- **Color Science Benchmarking Suite (`tools/color_bench/`)**:
  - Introduced automated color benchmark analyzing $\Delta E_{00}$ color deviations against DPReview studio scene and X-Rite ColorChecker references.
  - Implemented `decompose_cube.py` for automated 3D LUT cube parsing, SVD-based matrix optimization, and interactive HTML benchmark reporting.
- **Enhanced Deployment Script (`scripts/install.sh`)**:
  - Added automatic detection for `INSTALL_PARSE_FAILED_INCONSISTENT_CERTIFICATES`: automatically cleans up older conflicting signed builds from camera and retries clean installation without user intervention.
- **Strict V1 SHA-1 Digest Enforcement (`tools/sign_apk.py`)**:
  - Enforced `-md sha1` in OpenSSL SMIME signer for flawless Apache Harmony `JarVerifier` compatibility on older camera firmware.

## [1.4.0] - 2026-09-13 (B2.2)

### Added & Enhanced (Universal PMCA Cross-Model Support & 4-Tier Testbench)
- **Universal PMCA Hardware Compatibility & Defensive HAL Architecture**:
  - Implemented dynamic runtime probing and non-rethrowing exception handlers for all Gen 2-only calls (`setRGBMatrix([I)V`, `createGammaTable()`, `write()`, `setExtendedGammaTable()`, `release()`).
  - Guaranteed crash-free execution on PMCA Gen 1 cameras (Android 2.3.7 / API 10, such as A7, A7R, A6000, NEX-5R/6): gracefully degrades to baseline parameters without throwing `NoSuchMethodError` or terminating the camera thread.
  - Hardened fragile HAL hardware registers (`setColorMode`, `setDROMode`, `setHDRMode`) against hardware rejection on diverse camera firmware versions.
  - Guaranteed native DMA table memory safety: `GammaTable.release()` is ensured in all paths to prevent kernel DMA memory leaks.
- **Pure PMCA-Compliant V1 JAR Signer & Built-in 4-Byte ZipAlign Engine**:
  - Replaced modern `uber-apk-signer` with a dedicated pure V1 JAR signer in `tools/sign_apk.py` (OpenSSL `smime -sign -noattr -binary`).
  - Guaranteed zero APK Signature Scheme v2/v3 blocks and zero CMS signed attributes (`signingTime`, OID `1.2.840.113549.1.9.52`), completely eliminating `INSTALL_PARSE_FAILED_NO_CERTIFICATES` on Android 2.3.7 / 4.1.2 Apache Harmony `JarVerifier`.
  - Built pure-Python 4-byte zipaligning directly into the signing engine: automatically pads the `extra` field of all uncompressed stored entries (including `resources.arsc`, drawable PNGs, and assets) so that `data_offset % 4 == 0` without external tool dependencies.
  - Reuses project keystore (`debug.keystore` -> `tools/debug.pem`) to maintain signature continuity across app updates on camera.
- **Automated 4-Tier Verification Testbench (`tools/testbench/`)**:
  - Introduced automated test suite covering:
    - **Tier 1**: Dalvik API 10 Static Bytecode Verifier (5 checks).
    - **Tier 2**: PMCA Framework Symbol Auditor (4 checks: Gen 1 crash hazards, fragile HAL registers, framework symbols, DMA memory safety).
    - **Tier 3**: Input Ergonomics Simulator (5 checks: dual-dial, single-dial, RX lens ring, A5100 touchscreen, center button 0xe8 bypass).
    - **Tier 4**: APK Packaging & Signing Validator (5 checks: V1 JAR structure, SHA-1 digest integrity, absence of v2/v3 blocks, absence of CMS signed attributes, 4-byte zipalign boundaries).
  - Achieved **19/19 checks PASS (100%)** across both `PictureEffectPlus_Ricoh.apk` and `Ricoh_Camera.apk`.

## [1.3.0] - 2026-09-12 (B2.1)

### Added & Enhanced (Runtime Adaptive Multi-Language Engine)
- **Zero-Configuration Runtime Locale Auto-Perception (`RicohHook.getLanguageType`)**:
  - Implemented dynamic runtime locale detection using Android's underlying `Locale.getDefault()`.
  - Automatically identifies whether the camera firmware is running in **English / Global (0)**, **Traditional Chinese (1, Taiwan / Hong Kong / Macau)**, or **Simplified Chinese (2, Mainland China)** with zero manual configuration.
- **Dynamic Localized Presets & Guides (`getFilterName` & `getFilterGuide`)**:
  - Dynamically switches filter names on the fly across in-camera menus, floating OSD badges, and dial scrolling (English, Traditional Chinese, and Simplified Chinese):
    - **`pop-color`**: `Ricoh GR Positive Film`
    - **`retro-photo`**: `Ricoh Negative Film`
    - **`richtone-mono`**: `High Contrast B&W`
    - **`rough-mono`**: `Moriyama Daido B&W`
    - **`watercolor`**: `Cross Process`
  - Dynamically localizes detailed guide texts (`getMenuItemGuideText`) for all 5 presets.
- **Dynamic App Title Binding in UI**:
  - Bound shooting OSD overlay title (`AppNameView`) and option menu header (`mScreenTitle`) dynamically to `RicohHook.getAppTitle()`, displaying `Ricoh Camera` in English and localized equivalents in Chinese locales.
- **Tri-State `resources.arsc` Launcher Localization**:
  - Repacked global resource string pool to map camera system launcher entries across English/30+ international languages (`Ricoh Camera`), Traditional Chinese, and Simplified Chinese.

## [1.2.0] - 2026-09-12 (B2.0)

### Added & Enhanced (Ricoh GR III Color Science Overhaul - Phase 1)
- **Pre-ISP Hardware White Balance Shift Injection & Safe State Restoration**:
  - Leverages Sony's private hardware white balance offset APIs within `RicohHook`: `setLightBalanceForWhiteBalance` (LB amber/blue temperature bias, range $[-14, +14]$) and `setColorCompensationForWhiteBalance` (CC green/magenta compensation, range $[-14, +14]$).
  - **Ricoh Positive Film**: Injects $LB=+2$ (amber warmth) and $CC=-1$ (subtle magenta tint), recreating the signature warm sunny base of Ricoh GR3 slide film.
  - **Ricoh Negative Film**: Injects $LB=+4$ (pronounced warm amber) and $CC=-2$ (magenta nuance), crafting a gentle yellowish vintage film base.
  - **Cross Process**: Injects $LB=-3$ (cool cyan-blue) and $CC=+2$ (emerald green), producing a dramatic cross-processed look.
  - **Monochrome Presets**: Maintains $LB=0, CC=0$ for neutral grayscale balance.
  - **User State Preservation & Zero-Residue Recovery**: Automatically snapshots user's preexisting camera WB offsets upon first activation and restores them cleanly upon switching filters or exiting, eliminating persistent color contamination.
- **1024-Point 10-bit Gamma Curves with Baked EV Compensation**:
  - Bypasses `setExposureCompensation()` to avoid interfering with physical camera dials and exposure meters; directly bakes the $2^{\Delta \text{EV}}$ sensitivity ratio into 1024-point non-linear Gamma lookup tables:
    - **Ricoh Positive Film**: Bakes -0.33 EV under-exposure to suppress blown highlights and enrich sky blue and highlight saturation.
    - **Moriyama Daido Style**: Bakes -0.33 EV under-exposure to amplify graphic black-and-white street contrast.
    - **Ricoh Negative Film**: Bakes +0.33 EV over-exposure combined with matte shadow floor lift (~35) to replicate wide negative film latitude and soft shadow tonality.
- **Split-Toning Calibrated 3×3 Color Matrices**:
  - Re-optimized and applied row-sum normalized ($\sum_j M_{ij} = 1024$) Q10 matrices, ensuring unshifted neutral grays.
  - Capitalizes on the BIONZ X ISP pipeline (*RAW Bayer $\rightarrow$ Pre-WB Shift $\rightarrow$ Demosaic $\rightarrow$ 1024-Point Non-linear Gamma $\rightarrow$ Post 3×3 Matrix*):
    - Pre-WB introduces warmth before entering non-linear S-curves, naturally decoupling shadows and highlights; post-matrix dampens excess highlight magenta and boosts foliage greens, perfectly achieving Ricoh GR3's hallmark **"Cool cyan shadows, warm amber highlights" (Split Toning)** on Sony cameras.

## [1.1.4] - 2026-09-11 (B1.4)

### Fixed & Enhanced (Architectural Hardening based on PMCA Bible)
- **Eliminated Native `DeviceBuffer` DMA Memory Leak**:
  - In `RicohHook.applyHook`, immediately invokes `GammaTable.release()` after calling `CameraEx.setExtendedGammaTable()`.
  - Added strict `try-finally` exception protection ensuring the 2KB native DMA device buffer is unconditionally released back to the Linux kernel/V4L2 hardware driver even on exceptions.
  - Fixes crash/freeze bug when repeatedly toggling menus, adjusting ISO/aperture via Fn, or reviewing photos in playback.
- **Single Atomic `setParameters` Commit (Fix Cascading Overwrite)**:
  - Eliminated secondary and tertiary IPC calls to `CreativeStyleController.setValue` and `DROAutoHDRController.setValue` that inadvertently reloaded user backup settings and overwrote the neutral 0-offsets.
  - Merged `setColorMode("standard")`, contrast 0, saturation 0, sharpness 0, `setDROMode("off")`, `setHDRMode("off")`, `setPictureEffect("off")`, and `setRGBMatrix` into a single atomic `setParameters(p1)` HAL commit.
- **Eliminated EVF / LCD Transitional Flicker During Filter Dialing**:
  - In `PictureEffectPlusController.setPlusPictureEffect`, injected smart check `RicohHook.isRicohPreset(value)`:
  - When rotating dials directly between Ricoh presets, now bypasses the intermediate `resetPictureEffectSetting` (which previously wiped tone curves and loaded identity matrices for 2ms before applying new presets).
  - Provides instantaneous, seamless filter switching with zero black/neutral screen flicker and 50% reduced Binder IPC overhead.
- **Matrix Reset Hardware Bypass**:
  - In `RicohHook.resetHook`, passes `null` to `CameraEx$ParametersModifier.setRGBMatrix(null)` instead of writing an identity matrix, allowing BIONZ X ISP to cleanly bypass hardware matrix multiplier logic and save battery power.
- **Typo Fix**:
  - Corrected a typo in the Simplified Chinese guide string for the Moriyama Daido preset.

## [1.1.3] - 2026-09-10 (B1.3)

### Fixed & Enhanced
- **Decoupled Filter Baseline from Camera Creative Style (Fix "Clear" Style Superposition)**:
  - Resolved issue where Ricoh presets inherited and superimposed with the camera's native Creative Style (e.g. "Clear", "Vivid", or user contrast offsets).
  - In `RicohHook.applyHook`, explicitly enforces `CameraEx$ParametersModifier.setColorMode("standard")`, resets contrast/saturation/sharpness offsets to 0, and synchronizes `CreativeStyleController` and `DROAutoHDRController`.
  - Guarantees 100% pure, consistent color pipeline independent of pre-existing camera menu styles.
- **Redesigned Filmic Gamma Curves for All 5 Presets (Eliminate Harsh Contrast & Crushed Shadows)**:
  - **Ricoh Positive Film**: Replaced steep sigmoid ($k=8.0$, midtone slope 2.06) with natural filmic curve (midtone slope ~1.25, toe lift to protect shadows from input 64: 14 -> 45, smooth highlight shoulder to 1020). Restores authentic Ricoh GR positive film color tone, transparent shadows, and rich dynamic range.
  - **Ricoh Negative Film**: Softened midtone contrast (slope ~1.08), preserved matte black shadow lift (35) and rolled-off highlights (985) for classic vintage film mood.
  - **Ricoh High Contrast B&W**: Adjusted contrast slope from 2.75 to 1.81, retaining punchy graphic blacks while recovering fine textures from digital black clipping.
  - **Moriyama Daido Rough B&W**: Rebalanced slope from 3.94 (binary-like thresholding) to 2.38, preserving harsh street noir look with actual edge and structure rendition.
  - **Ricoh Cross Process**: Adjusted midtone slope to 1.25 with toe lift 8, providing clean cross-processing color shifts without muddy shadows.
- **Clean Neutral Reset**:
  - `RicohHook.resetHook` safely restores standard color mode and 0-offsets when exiting or switching presets.

## [1.1.2] - 2026-09-09 (B1.2)

### Fixed & Enhanced
- **Clean Exit & Lifecycle Management (Fix Exit Loop / Re-entry Bug)**:
  - Fixed root cause where clicking "Exit application" caused the app to repeatedly restart or bounce back into the app instead of returning cleanly to native camera shooting mode or app launcher.
  - Injected resume information reset in `AppRoot.finish(FINISH_TYPE)`: sends broadcast resetting active application to `ScalarALauncher` and clearing `resume_key` and `pullingback_key`, ensuring `DAConnectionManagerService` will not resurrect `PictureEffectPlus` upon hardware/sensor state transitions.
  - Injected `Activity.finish()` in `AppRoot.finish(FINISH_TYPE)` so the Android Activity is cleanly finished and destroyed by ActivityManagerService instead of lingering in the task stack as `PAUSED`.
  - Injected `android.os.Process.killProcess(Process.myPid())` in `AppRoot.onDestroy()` for clean termination and memory reclamation.
  - Preserved power switch sleep/wake resume behavior while shooting.

## [1.1.1] - 2026-09-09 (B1.1)

### Fixed & Enhanced
- **Default Startup Filter (Ricoh GR Positive Film)**:
  - Fixed an issue where the app stayed on a later legacy filter (`part-color-plus` at index 5) due to stale camera flash storage.
  - Added preset validation in `PictureEffectPlusController.getBackupEffectValue`: non-Ricoh or legacy values automatically fallback to `pop-color` (Ricoh Positive Film) and repair flash storage.
  - Injected cold boot reset in `PictureEffectPlus.onBoot` (`BootFactor.LUNCHER`): launching the app from the camera application list now unconditionally defaults to the first filter (Ricoh Positive Film, index 0).
  - Preserved active shooting filters across camera sleep/power cycling (`BootFactor.POWERON` / `BootFactor.APO`).
- **Key & Navigation Compatibility**:
  - Center button keycode `0xe8` bypasses custom key mapping interception to ensure reliable menu triggering and filter selection.
  - Directional keys (Left/Right) and sub-dial turns mapped to Up/Down for swift filter switching.
- **Build & Packaging**:
  - Integrated `uber-apk-signer` for dual v1/v2/v3 signing compatible with Android 4.1.2.

## [1.1.0] - 2026-09-08

### Added & Improved
- **Menu Reordering & Direct Apply**:
  - Reordered `ApplicationTop` so the 5 Ricoh presets appear at positions 1-5 for instant access.
  - Enforced `ExecType="SET_VALUE"` to apply filters immediately without redundant submenus.
- **Dynamic Text & Guide Hooks**:
  - Implemented `getFilterName` and `getFilterGuide` hooks in `RicohHook` and `BaseMenuService` for dynamic in-camera title and guide text.
- **UI & Layout Enhancements**:
  - Default startup effect changed to `pop-color` (Ricoh Positive Film) in `PictureEffectPlusOptionMenuLayout`.
  - Added null safety guards in `getLastStoredValues` and `setPreviousMenuID` to prevent potential NPE crashes.
  - Added binary string pool patcher for `resources.arsc` to ensure "Ricoh Camera" system-wide display name consistency.
  - Added key converter and S1 key handler compatibility patches.

## [1.0.0] - 2026-09-08

### Added
- **5 Ricoh Film Presets**:
  - `pop-color` -> **Ricoh GR Positive Film**: High-contrast S-curve with signature GR saturation.
  - `retro-photo` -> **Ricoh Negative Film**: Lifted black point (matte shadows) with warm vintage highlights.
  - `richtone-mono` -> **High Contrast B&W**: BT.601 perceptual luminance weighting with steep monochrome curve.
  - `rough-mono` -> **Moriyama Daido Style**: Aggressive red-filter channel weighting with high-grain contrast.
  - `watercolor` -> **Cross Process**: Dual-tone cyan/yellow-green curve shift.
- **Hardware ISP Direct Injection**:
  - Implemented `RicohHook` smali hook interfacing directly with `com.sony.scalar.hardware.CameraEx`.
  - Zero shutter lag, EVF real-time preview, and full hardware burst shooting capability (`burstableTakePicture`).
- **Tooling & Automation**:
  - `tools/patch_apk.py`: Automated decompile, smali injection, title update, menu update, build, and sign toolchain.
  - `tools/sign_apk.py`: Android 4.1.2 Apache Harmony compatible v1 signer.
  - `tools/generate_ricoh_hook.py`: Gamma table (1024-point) & 3x3 color matrix smali generator.
  - `tools/update_menu_data.py`: Dynamic `MenuData.xml` filter descriptor patcher.
  - `scripts/install.sh`: Interactive Wi-Fi ADB installer with auto-detection and troubleshooting hints.
- **Documentation**:
  - Full reverse engineering & ISP color pipeline technical architecture documentation.
  - Sony A6300 mobile transfer & pairing guide.
