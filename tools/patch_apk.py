#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
One-click Automated Patcher for Sony PMCA "Picture Effect+" -> "Ricoh Camera".
Decompiles official APK, injects Ricoh hardware ISP hook, patches controller,
updates MenuData.xml titles, rebuilds, and signs.
"""

import os
import sys
import shutil
import subprocess
import tempfile
import argparse
import re
import struct

# Import local tools
try:
    from update_menu_data import update_menu_data
    from sign_apk import sign_apk
except ImportError:
    from tools.update_menu_data import update_menu_data
    from tools.sign_apk import sign_apk

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_SMALI = os.path.join(PROJECT_ROOT, 'src', 'smali', 'RicohHook.smali')

PATCH_FAILURES = []

def record_patch_status(success: bool, patch_name: str):
    if not success:
        PATCH_FAILURES.append(patch_name)
        print(f"❌ PATCH FAILED: {patch_name}")
    else:
        print(f"✅ Applied: {patch_name}")

def check_requirements():
    if not shutil.which('apktool'):
        raise SystemExit("Error: 'apktool' not found in PATH. Please install apktool (e.g. `brew install apktool`).")

def patch_controller_smali(controller_path):
    print(f"Patching {controller_path}...")
    with open(controller_path, 'r', encoding='utf-8') as f:
        content = f.read()

    # 1. Reset hook injection in setMode
    # 0. Expose mMode and mEnabledCh as public static so RicohHook can clear Partial Color state
    content = content.replace('.field private static mMode:Ljava/lang/String;', '.field public static mMode:Ljava/lang/String;')
    content = content.replace('.field private static mEnabledCh:[I', '.field public static mEnabledCh:[I')

    # 1. Inject RicohHook.resetHook(this, params) into resetPictureEffectSetting(Pair)
    if "RicohHook;->resetHook" not in content:
        # Match enter log before mMode = "off" (register-agnostic)
        pat1 = r'(invoke-static\s+\{[^}]+\},\s*Lcom/sony/imaging/app/pictureeffectplus/AppLog;->enter\(Ljava/lang/String;Ljava/lang/String;\)V\s*(?:\.line\s+\d+\s*)?(sget-object\s+(v\d+),\s*Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;->mMode:Ljava/lang/String;\s*const-string\s+(v\d+),\s*"off"))'
        def repl1(m):
            return (
                'invoke-static {p0, p1}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->resetHook(Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;Landroid/util/Pair;)V\n\n    '
                + m.group(2)
            )
        new_content, count = re.subn(pat1, repl1, content, count=1)
        if count == 0:
            print("Warning: Could not inject RicohHook resetHook via regex. Trying fuzzy fallback...")
            sub_pat = r'(sget-object\s+v\d+,\s*Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;->mMode:Ljava/lang/String;)'
            new_content, _ = re.subn(sub_pat, r'invoke-static {p0, p1}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->resetHook(Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;Landroid/util/Pair;)V\n\n    \1', content, count=1)
        content = new_content
    record_patch_status("RicohHook;->resetHook" in content, "PictureEffectPlusController.smali: resetHook()")

    # 2. Smart dispatch in setPlusPictureEffect: bypass resetPictureEffectSetting for Ricoh presets
    target_reset_call = 'invoke-direct {p0, p1}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;->resetPictureEffectSetting(Landroid/util/Pair;)V'
    if "isRicohPreset" not in content and target_reset_call in content:
        smart_dispatch = '''invoke-static {p2}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->isRicohPreset(Ljava/lang/String;)Z

    move-result v2

    if-eqz v2, :cond_ricoh_reset

    invoke-static {p0, p1, p2}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->applyHook(Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;Landroid/util/Pair;Ljava/lang/String;)Z

    const/4 v1, 0x1

    goto/16 :cond_2

    :cond_ricoh_reset
    invoke-direct {p0, p1}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;->resetPictureEffectSetting(Landroid/util/Pair;)V'''
        content = content.replace(target_reset_call, smart_dispatch, 1)
        print("Successfully injected smart Ricoh dispatch in setPlusPictureEffect (eliminating EVF flicker and reset IPC)")
    elif "RicohHook;->applyHook" not in content:
        pat2 = r'(invoke-static\s+\{v\d+,\s*v\d+\},\s*Landroid/util/Log;->i\(Ljava/lang/String;Ljava/lang/String;\)I\s*(?:\.line\s+\d+\s*)?const-string\s+v2,\s*"part-color-plus")'
        repl2 = '''invoke-static {p0, p1, p2}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->applyHook(Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;Landroid/util/Pair;Ljava/lang/String;)Z

    move-result v2

    if-eqz v2, :cond_ricoh_skip

    const/4 v1, 0x1

    goto/16 :cond_2

    :cond_ricoh_skip
    const-string v2, "part-color-plus"'''
        new_content, count = re.subn(pat2, repl2, content, count=1)
        if count == 0:
            print("Warning: Could not inject RicohHook applyHook via regex. Trying fuzzy fallback...")
            sub_target2 = 'const-string v2, "part-color-plus"'
            if sub_target2 in content:
                new_content = content.replace(sub_target2, repl2, 1)
        content = new_content

    # 3. Add getCameraSetting() method if missing
    if "getCameraSetting()Lcom/sony/imaging/app/base/shooting/camera/CameraSetting;" not in content:
        cam_method = '''
.method public getCameraSetting()Lcom/sony/imaging/app/base/shooting/camera/CameraSetting;
    .locals 1

    iget-object v0, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;->mCamSet:Lcom/sony/imaging/app/base/shooting/camera/CameraSetting;

    return-object v0
.end method
'''
        # Insert before onTerminate
        term_idx = content.find('.method public onTerminate()V')
        if term_idx != -1:
            content = content[:term_idx] + cam_method + '\n' + content[term_idx:]
        else:
            content += cam_method

    # 4. Terminate hook injection in onTerminate
    if "RicohHook;->onTerminateHook" not in content:
        pat4 = r'(\.method public onTerminate\(\)V[\s\S]*?Lcom/sony/imaging/app/pictureeffectplus/AppLog;->enter\(Ljava/lang/String;Ljava/lang/String;\)V\s*(?:\.line\s+\d+\s*)?invoke-virtual\s+\{p0\},\s*Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;->getBackupEffectValue)'
        def repl4(m):
            return m.group(1).replace(
                m.group(1)[m.group(1).rfind('invoke-static'):m.group(1).rfind('invoke-virtual')],
                'invoke-static {p0}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->onTerminateHook(Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;)V\n\n    '
            )
        new_content, count = re.subn(pat4, repl4, content, count=1)
        if count == 0:
            term_str = 'invoke-virtual {p0}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;->getBackupEffectValue()Ljava/lang/String;'
            if term_str in content:
                new_content = content.replace(term_str, 'invoke-static {p0}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->onTerminateHook(Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;)V\n    ' + term_str, 1)
        content = new_content

    # 5. Default backup effect to pop-color and validate in getBackupEffectValue
    target_backup = """    const-string v2, "ID_PICTUREEFFECTPLUS_CURRENT_EFFECT"

    const-string v3, "part-color-plus"

    invoke-virtual {v1, v2, v3}, Lcom/sony/imaging/app/util/BackUpUtil;->getPreferenceString(Ljava/lang/String;Ljava/lang/String;)Ljava/lang/String;

    move-result-object v0"""

    repl_backup = """    const-string v2, "ID_PICTUREEFFECTPLUS_CURRENT_EFFECT"

    const-string v3, "pop-color"

    invoke-virtual {v1, v2, v3}, Lcom/sony/imaging/app/util/BackUpUtil;->getPreferenceString(Ljava/lang/String;Ljava/lang/String;)Ljava/lang/String;

    move-result-object v0

    invoke-static {v0}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->getRGBMatrix(Ljava/lang/String;)[I

    move-result-object v1

    if-nez v1, :cond_ricoh_preset_ok

    const-string v0, "pop-color"

    sget-object v1, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;->mBackupUtil:Lcom/sony/imaging/app/util/BackUpUtil;

    const-string v2, "ID_PICTUREEFFECTPLUS_CURRENT_EFFECT"

    invoke-virtual {v1, v2, v0}, Lcom/sony/imaging/app/util/BackUpUtil;->setPreference(Ljava/lang/String;Ljava/lang/Object;)Z

    :cond_ricoh_preset_ok"""

    if target_backup in content:
        content = content.replace(target_backup, repl_backup, 1)
        print("Successfully injected Ricoh preset validation & persistent cleanup in getBackupEffectValue()")
    else:
        print("Warning: target_backup not found in PictureEffectPlusController.smali")

    # 6. Unlock continuous shooting for watercolor and richtone-mono by removing them from ITEM_ID_SA_USE_EFFECT
    pat_sa_wc = r'sget-object\s+v0,\s*Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;->ITEM_ID_SA_USE_EFFECT:Ljava/util/ArrayList;\s*(?:\.line\s+\d+\s*)?const-string\s+v1,\s*"watercolor"\s*invoke-virtual\s+\{v0,\s*v1\},\s*Ljava/util/ArrayList;->add\(Ljava/lang/Object;\)Z'
    pat_sa_rt = r'sget-object\s+v0,\s*Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;->ITEM_ID_SA_USE_EFFECT:Ljava/util/ArrayList;\s*(?:\.line\s+\d+\s*)?const-string\s+v1,\s*"richtone-mono"\s*invoke-virtual\s+\{v0,\s*v1\},\s*Ljava/util/ArrayList;->add\(Ljava/lang/Object;\)Z'
    content, c1 = re.subn(pat_sa_wc, '# Unlocked burst for watercolor', content, count=1)
    content, c2 = re.subn(pat_sa_rt, '# Unlocked burst for richtone-mono', content, count=1)
    if c1 > 0 and c2 > 0:
        print("Successfully unlocked continuous shooting (removed watercolor & richtone-mono from ITEM_ID_SA_USE_EFFECT)")
    else:
        print(f"Notice: ITEM_ID_SA_USE_EFFECT removal results (c1={c1}, c2={c2})")

    # 7. Keep all 5 Ricoh presets available in getAvailableValue() even when Burst or RAW/RAW+JPEG is active
    target_avail_val = 'invoke-super {p0, v1}, Lcom/sony/imaging/app/base/shooting/camera/PictureEffectController;->getAvailableValue(Ljava/lang/String;)Ljava/util/List;'
    repl_avail_val = 'invoke-super {p0, v1}, Lcom/sony/imaging/app/base/shooting/camera/PictureEffectController;->getSupportedValue(Ljava/lang/String;)Ljava/util/List;'
    if target_avail_val in content:
        content = content.replace(target_avail_val, repl_avail_val, 1)
        print("Successfully patched PictureEffectPlusController.getAvailableValue() to bypass RAW/Burst hardware inhibition")

    # 8. Keep ApplicationTop and Ricoh presets enabled in isAvailable() via RicohHook helper
    target_is_avail = """    invoke-super {p0, p1}, Lcom/sony/imaging/app/base/shooting/camera/PictureEffectController;->isAvailable(Ljava/lang/String;)Z

    move-result v0"""
    repl_is_avail = """    invoke-super {p0, p1}, Lcom/sony/imaging/app/base/shooting/camera/PictureEffectController;->isAvailable(Ljava/lang/String;)Z

    move-result v0

    invoke-static {p1, v0}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->isFilterAvailable(Ljava/lang/String;Z)Z

    move-result v0"""
    if target_is_avail in content and "RicohHook;->isFilterAvailable" not in content:
        content = content.replace(target_is_avail, repl_is_avail, 1)
        print("Successfully patched PictureEffectPlusController.isAvailable() via RicohHook.isFilterAvailable()")
    record_patch_status("RicohHook;->isFilterAvailable" in content, "PictureEffectPlusController.smali: isAvailable()")

    # 9. Prevent PictureEffectIcon OSD hiding & caution dialogs in RAW mode via RicohHook helper
    target_scene_1 = """    invoke-super {p0, v0}, Lcom/sony/imaging/app/base/shooting/camera/PictureEffectController;->isUnavailableSceneFactor(Ljava/lang/String;)Z

    move-result v0"""
    repl_scene_1 = """    invoke-super {p0, v0}, Lcom/sony/imaging/app/base/shooting/camera/PictureEffectController;->isUnavailableSceneFactor(Ljava/lang/String;)Z

    move-result v0

    invoke-static {p1, v0}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->isSceneFactorUnavailable(Ljava/lang/String;Z)Z

    move-result v0"""
    target_scene_2 = """    invoke-super {p0, p1}, Lcom/sony/imaging/app/base/shooting/camera/PictureEffectController;->isUnavailableSceneFactor(Ljava/lang/String;)Z

    move-result v0"""
    repl_scene_2 = """    invoke-super {p0, p1}, Lcom/sony/imaging/app/base/shooting/camera/PictureEffectController;->isUnavailableSceneFactor(Ljava/lang/String;)Z

    move-result v0

    invoke-static {p1, v0}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->isSceneFactorUnavailable(Ljava/lang/String;Z)Z

    move-result v0"""
    if "RicohHook;->isSceneFactorUnavailable" not in content and target_scene_1 in content and target_scene_2 in content:
        content = content.replace(target_scene_1, repl_scene_1, 1)
        content = content.replace(target_scene_2, repl_scene_2, 1)
        print("Successfully patched PictureEffectPlusController.isUnavailableSceneFactor() via RicohHook.isSceneFactorUnavailable()")
    record_patch_status(
        content.count("RicohHook;->isSceneFactorUnavailable") >= 2,
        "PictureEffectPlusController.smali: isUnavailableSceneFactor()"
    )

    # 10. Make setSADriveMode() a no-op so closing PictureEffectPlusOptionMenuLayout never clobbers user's Drive Mode
    pat_sa_dm = r'\.method public setSADriveMode\(\)V[\s\S]*?\.end method'
    repl_sa_dm = '''.method public setSADriveMode()V
    .locals 0

    .prologue
    return-void
.end method'''
    content, c_sadm = re.subn(pat_sa_dm, repl_sa_dm, content, count=1)
    if c_sadm > 0:
        print("Successfully patched PictureEffectPlusController.setSADriveMode() to preserve user Drive Mode")

    record_patch_status("RicohHook;->applyHook" in content, "PictureEffectPlusController.smali: applyHook()")
    record_patch_status(
        "getAvailableValue" not in target_avail_val or "getSupportedValue(Ljava/lang/String;)Ljava/util/List;" in content,
        "PictureEffectPlusController.smali: getAvailableValue() -> getSupportedValue()"
    )
    record_patch_status(c_sadm > 0, "PictureEffectPlusController.smali: setSADriveMode() no-op")

    with open(controller_path, 'w', encoding='utf-8') as f:
        f.write(content)
    print("Successfully patched PictureEffectPlusController.smali")

def patch_base_menu_service_smali(bms_path):
    print(f"Patching {bms_path}...")
    with open(bms_path, 'r', encoding='utf-8') as f:
        content = f.read()

    # 1. Hook getMenuItemText
    if "RicohHook;->getFilterName" not in content:
        pat_text = r'(\.method public getMenuItemText\(Ljava/lang/String;\)Ljava/lang/CharSequence;[\s\S]*?\.prologue\s*)'
        repl_text = r'''\1invoke-static {p1}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->getFilterName(Ljava/lang/String;)Ljava/lang/String;

    move-result-object v0

    if-eqz v0, :cond_ricoh_name_skip

    return-object v0

    :cond_ricoh_name_skip
    '''
        content, c = re.subn(pat_text, repl_text, content, count=1)
        if c > 0:
            print("Successfully hooked getMenuItemText in BaseMenuService.smali")
        else:
            print("Warning: Could not hook getMenuItemText in BaseMenuService.smali")

    # 2. Hook getMenuItemGuideText
    if "RicohHook;->getFilterGuide" not in content:
        pat_guide = r'(\.method public getMenuItemGuideText\(Ljava/lang/String;\)Ljava/lang/CharSequence;[\s\S]*?\.prologue\s*)'
        repl_guide = r'''\1invoke-static {p1}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->getFilterGuide(Ljava/lang/String;)Ljava/lang/String;

    move-result-object v0

    if-eqz v0, :cond_ricoh_guide_skip

    return-object v0

    :cond_ricoh_guide_skip
    '''
        content, c = re.subn(pat_guide, repl_guide, content, count=1)
        if c > 0:
            print("Successfully hooked getMenuItemGuideText in BaseMenuService.smali")
        else:
            print("Warning: Could not hook getMenuItemGuideText in BaseMenuService.smali")

    record_patch_status("RicohHook;->getFilterName" in content, "BaseMenuService.smali: getFilterName()")
    record_patch_status("RicohHook;->getFilterGuide" in content, "BaseMenuService.smali: getFilterGuide()")

    with open(bms_path, 'w', encoding='utf-8') as f:
        f.write(content)

def patch_option_menu_layout_smali(layout_path):
    print(f"Patching {layout_path}...")
    with open(layout_path, 'r', encoding='utf-8') as f:
        content = f.read()

    # 1. Default effect to pop-color (ONLY in constructor initialization)
    target_init = 'const-string v0, "part-color-plus"\n\n    iput-object v0, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mSelectedItemId:Ljava/lang/String;'
    repl_init = 'const-string v0, "pop-color"\n\n    iput-object v0, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mSelectedItemId:Ljava/lang/String;'
    if target_init in content:
        content = content.replace(target_init, repl_init, 1)
        print("Successfully set initial mSelectedItemId to 'pop-color'")
    else:
        print("Warning: target_init not found in PictureEffectPlusOptionMenuLayout.smali")

    # 2. Patch title to dynamic RicohHook.getAppTitle()
    title_target = 'iget-object v0, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mScreenTitle:Landroid/widget/TextView;\n\n    const v1, 0x7f090028\n\n    invoke-virtual {v0, v1}, Landroid/widget/TextView;->setText(I)V'
    title_repl = 'iget-object v0, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mScreenTitle:Landroid/widget/TextView;\n\n    invoke-static {}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->getAppTitle()Ljava/lang/String;\n\n    move-result-object v1\n\n    invoke-virtual {v0, v1}, Landroid/widget/TextView;->setText(Ljava/lang/CharSequence;)V'
    if title_target in content:
        content = content.replace(title_target, title_repl)
        print("Successfully hooked mScreenTitle to RicohHook.getAppTitle()")
    elif 'const-string v1, "\\u7406\\u5149\\u76f8\\u673a"' in content:
        old_repl = 'const-string v1, "\\u7406\\u5149\\u76f8\\u673a"'
        new_repl = 'invoke-static {}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->getAppTitle()Ljava/lang/String;\n\n    move-result-object v1'
        content = content.replace(old_repl, new_repl, 1)
        print("Successfully updated mScreenTitle to RicohHook.getAppTitle()")

    # 3. Patch getLastStoredValues() to prevent NullPointerException
    pat_glsv = r'\.method private getLastStoredValues\(\)V[\s\S]*?\.end method'
    repl_glsv = '''.method private getLastStoredValues()V
    .locals 3

    .prologue
    iget-object v1, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->data:Landroid/os/Bundle;

    if-eqz v1, :cond_ricoh_null

    const-string v2, "MenuData"

    invoke-virtual {v1, v2}, Landroid/os/Bundle;->getParcelable(Ljava/lang/String;)Landroid/os/Parcelable;

    move-result-object v0

    check-cast v0, Lcom/sony/imaging/app/base/menu/MenuDataParcelable;

    if-nez v0, :cond_ricoh_chk

    goto :cond_ricoh_null

    :cond_ricoh_chk
    const-string v1, "back"

    invoke-virtual {v0}, Lcom/sony/imaging/app/base/menu/MenuDataParcelable;->getItemId()Ljava/lang/String;

    move-result-object v2

    invoke-virtual {v1, v2}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z

    move-result v1

    if-nez v1, :cond_0

    :cond_ricoh_null
    invoke-direct {p0}, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->setPreviousMenuID()V

    iget-object v1, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mController:Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;

    invoke-virtual {v1}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;->getBackupEffectValue()Ljava/lang/String;

    move-result-object v1

    iput-object v1, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mPreviousSelectedeffect:Ljava/lang/String;

    :cond_0
    return-void
.end method'''
    content, c_glsv = re.subn(pat_glsv, repl_glsv, content, count=1)
    if c_glsv > 0:
        print("Successfully patched getLastStoredValues() with null safety")

    # 4. Patch setPreviousMenuID() to guard null mLastItemId
    pat_spmid = r'\.method private setPreviousMenuID\(\)V[\s\S]*?\.end method'
    repl_spmid = '''.method private setPreviousMenuID()V
    .locals 2

    .prologue
    iget-object v0, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mService:Lcom/sony/imaging/app/base/menu/BaseMenuService;

    invoke-virtual {v0}, Lcom/sony/imaging/app/base/menu/BaseMenuService;->popMenuHistory()Lcom/sony/imaging/app/base/menu/HistoryItem;

    move-result-object v0

    iput-object v0, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mLastItemId:Lcom/sony/imaging/app/base/menu/HistoryItem;

    if-eqz v0, :cond_ricoh_skip_push

    iget-object v0, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mService:Lcom/sony/imaging/app/base/menu/BaseMenuService;

    iget-object v1, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mLastItemId:Lcom/sony/imaging/app/base/menu/HistoryItem;

    invoke-virtual {v0, v1}, Lcom/sony/imaging/app/base/menu/BaseMenuService;->pushMenuHistory(Lcom/sony/imaging/app/base/menu/HistoryItem;)V

    :cond_ricoh_skip_push
    return-void
.end method'''
    content, c_spmid = re.subn(pat_spmid, repl_spmid, content, count=1)
    if c_spmid > 0:
        print("Successfully patched setPreviousMenuID() with null check")

    # 5. Replace pushedMenuKey() to null-guard mPreviousSelectedeffect, avoid double setValue on cancel, and call closeMenuLayout(null) (prevents zombie MenuState deadlock)
    pat_pmk = r'\.method public pushedMenuKey\(\)I[\s\S]*?\.end method'
    repl_pmk = '''.method public pushedMenuKey()I
    .locals 4

    .prologue
    const/4 v0, 0x1

    iget-object v1, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mPreviousSelectedeffect:Ljava/lang/String;

    if-eqz v1, :cond_1

    iget-object v2, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mSelectedItemId:Ljava/lang/String;

    invoke-virtual {v1, v2}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z

    move-result v1

    if-nez v1, :cond_1

    iget-object v1, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mController:Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;

    const-string v2, "ApplicationTop"

    iget-object v3, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mPreviousSelectedeffect:Ljava/lang/String;

    invoke-virtual {v1, v2, v3}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;->setValue(Ljava/lang/String;Ljava/lang/String;)V

    :cond_1
    iget-object v1, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mLastItemId:Lcom/sony/imaging/app/base/menu/HistoryItem;

    if-nez v1, :cond_2

    const/4 v2, 0x0

    invoke-virtual {p0, v2}, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->closeMenuLayout(Landroid/os/Bundle;)V

    :goto_0
    return v0

    :cond_2
    const/4 v2, 0x0

    iput-boolean v2, p0, Lcom/sony/imaging/app/base/menu/layout/SpecialScreenMenuLayout;->mIsChangedValue:Z

    invoke-super {p0}, Lcom/sony/imaging/app/base/menu/layout/SpecialScreenMenuLayout;->pushedMenuKey()I

    move-result v0

    goto :goto_0
.end method'''
    content, c_pmk = re.subn(pat_pmk, repl_pmk, content, count=1)
    record_patch_status(c_pmk > 0, "PictureEffectPlusOptionMenuLayout.smali: safe single-commit pushedMenuKey()")

    # 6. Patch pushedRightKey() and pushedLeftKey()
    pat_right = r'\.method public pushedRightKey\(\)I[\s\S]*?\.end method'
    repl_right = '''.method public pushedRightKey()I
    .locals 1

    .prologue
    invoke-virtual {p0}, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->pushedDownKey()I

    move-result v0

    return v0
.end method'''
    content, c_right = re.subn(pat_right, repl_right, content, count=1)
    if c_right > 0:
        print("Successfully mapped pushedRightKey() to pushedDownKey() (move next)")

    pat_left = r'\.method public pushedLeftKey\(\)I[\s\S]*?\.end method'
    repl_left = '''.method public pushedLeftKey()I
    .locals 1

    .prologue
    invoke-virtual {p0}, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->pushedUpKey()I

    move-result v0

    return v0
.end method'''
    content, c_left = re.subn(pat_left, repl_left, content, count=1)
    if c_left > 0:
        print("Successfully mapped pushedLeftKey() to pushedUpKey() (move prev)")

    # 7. Add turnedMainDialNext() and turnedMainDialPrev()
    if ".method public turnedMainDialNext()I" not in content:
        main_dial_methods = '''
.method public turnedMainDialNext()I
    .locals 1

    .prologue
    invoke-virtual {p0}, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->pushedDownKey()I

    move-result v0

    return v0
.end method

.method public turnedMainDialPrev()I
    .locals 1

    .prologue
    invoke-virtual {p0}, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->pushedUpKey()I

    move-result v0

    return v0
.end method
'''
        content += main_dial_methods
        print("Successfully added turnedMainDialNext() and turnedMainDialPrev()")

    # 8. Patch turnedSubDialNext() and turnedSubDialPrev() to directly call pushedDownKey() and pushedUpKey()
    pat_sub_next = r'(\.method public turnedSubDialNext\(\)I[\s\S]*?)invoke-super \{p0\}, Lcom/sony/imaging/app/base/menu/layout/SpecialScreenMenuLayout;->turnedMainDialNext\(\)I'
    repl_sub_next = r'\1invoke-virtual {p0}, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->pushedDownKey()I'
    content, c_snext = re.subn(pat_sub_next, repl_sub_next, content, count=1)
    if c_snext > 0:
        print("Successfully mapped turnedSubDialNext() to pushedDownKey() (move next)")

    pat_sub_prev = r'(\.method public turnedSubDialPrev\(\)I[\s\S]*?)invoke-super \{p0\}, Lcom/sony/imaging/app/base/menu/layout/SpecialScreenMenuLayout;->turnedMainDialPrev\(\)I'
    repl_sub_prev = r'\1invoke-virtual {p0}, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->pushedUpKey()I'
    content, c_sprev = re.subn(pat_sub_prev, repl_sub_prev, content, count=1)
    if c_sprev > 0:
        print("Successfully mapped turnedSubDialPrev() to pushedUpKey() (move prev)")

    # 9. Fix inverted null check (if-nez -> if-eqz) in onPause() and onDestroy() leaking mBackgroundImageView drawable
    leak_target = """    iget-object v0, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mBackgroundImageView:Landroid/widget/ImageView;

    if-nez v0, :cond_0"""
    leak_repl = """    iget-object v0, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mBackgroundImageView:Landroid/widget/ImageView;

    if-eqz v0, :cond_0"""
    if leak_target in content:
        content = content.replace(leak_target, leak_repl)
        print("Successfully fixed mBackgroundImageView drawable leak in onPause() and onDestroy()")

    # 10. Fix setFoooterGuide() to show standard Return guide instead of "Exit Application" when opened via Center key
    fg_target = """    iget-object v0, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mLastItemId:Lcom/sony/imaging/app/base/menu/HistoryItem;

    if-nez v0, :cond_0"""
    fg_repl = """    goto :cond_0"""
    if fg_target in content:
        content = content.replace(fg_target, fg_repl, 1)
        print("Successfully patched setFoooterGuide() to display Return guide instead of Exit Application")

    # 11a. Configure live-view preview menu in onCreateView() via RicohHook.setupLivePreviewMenu()
    ocv_locals_pat = (
        r'(\.method public onCreateView\(Landroid/view/LayoutInflater;Landroid/view/ViewGroup;Landroid/os/Bundle;\)Landroid/view/View;\s*)'
        r'\.locals (\d+)\b'
    )
    m_ocv_loc = re.search(ocv_locals_pat, content)
    if m_ocv_loc:
        if int(m_ocv_loc.group(2)) < 5:
            content, c_ocv_locals = re.subn(ocv_locals_pat, r'\1.locals 5', content, count=1)
        else:
            c_ocv_locals = 1
    else:
        c_ocv_locals = 0

    ocv_ret_pat = (
        r'(    const-string v\d+, "onCreateView optionMenuLayout"\s*'
        r'invoke-static \{v\d+\}, Lcom/sony/imaging/app/util/PTag;->end\(Ljava/lang/String;\)V\s*(?:\.line \d+\s*)?)'
        r'iget-object (v\d+), p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mCurrentView:Landroid/view/ViewGroup;\s*'
        r'return-object \2'
    )
    ocv_ret_repl = (
        r'\1iget-object v0, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mCurrentView:Landroid/view/ViewGroup;\n\n'
        r'    iget-object v1, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mBackgroundImageView:Landroid/widget/ImageView;\n\n'
        r'    iget-object v2, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mItemNameView:Landroid/widget/TextView;\n\n'
        r'    iget-object v3, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mGuideTextView:Landroid/widget/TextView;\n\n'
        r'    iget-object v4, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mSpecialScreenView:Lcom/sony/imaging/app/base/menu/layout/SpecialScreenView;\n\n'
        r'    invoke-static {v0, v1, v2, v3, v4}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->setupLivePreviewMenu(Landroid/view/ViewGroup;Landroid/widget/ImageView;Landroid/widget/TextView;Landroid/widget/TextView;Landroid/view/View;)V\n\n'
        r'    return-object v0'
    )
    content, c_ocv_ret = re.subn(ocv_ret_pat, ocv_ret_repl, content, count=1)
    record_patch_status(
        c_ocv_locals > 0 and c_ocv_ret > 0 and 'RicohHook;->setupLivePreviewMenu' in content,
        "PictureEffectPlusOptionMenuLayout.smali: configure live-view preview menu in onCreateView()"
    )

    # 11b. Skip static sample PNG loading in onItemSelected() and onResume() for live viewfinder preview
    static_bg_pat = (
        r'\s*iget-object v\d+, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mBackgroundImageView:Landroid/widget/ImageView;\s*'
        r'iget-object v\d+, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->(?:mSelectedItemId|mPreviousSelectedeffect):Ljava/lang/String;\s*'
        r'invoke-direct \{p0, v\d+\}, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->getBackgroundDrawable\(Ljava/lang/String;\)I\s*'
        r'move-result v\d+\s*'
        r'invoke-virtual \{v\d+, v\d+\}, Landroid/widget/ImageView;->setBackgroundResource\(I\)V'
    )
    content, c_bg = re.subn(static_bg_pat, '', content)
    record_patch_status(
        c_bg == 2,
        "PictureEffectPlusOptionMenuLayout.smali: skip static sample PNG loading for live preview"
    )

    # 12. Remove duplicate mItemNameView.setText() in onItemSelected() (already updated by super.onItemSelected())
    dup_title_pat = (
        r'(iput-object v\d+, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mSelectedItemId:Ljava/lang/String;'
        r'(?:\s*(?:\.line \d+\s*)?iget-object v\d+, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mSelectedItemId:Ljava/lang/String;\s*'
        r'iput-object v\d+, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->SELECT_EFFECT_ID:Ljava/lang/String;)?)'
        r'\s*(?:\.line \d+\s*)?'
        r'iget-object v\d+, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mItemNameView:Landroid/widget/TextView;\s*'
        r'iget-object v\d+, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mService:Lcom/sony/imaging/app/base/menu/BaseMenuService;\s*'
        r'iget-object v\d+, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mSelectedItemId:Ljava/lang/String;\s*'
        r'invoke-virtual \{v\d+, v\d+\}, Lcom/sony/imaging/app/base/menu/BaseMenuService;->getMenuItemText\(Ljava/lang/String;\)Ljava/lang/CharSequence;\s*'
        r'move-result-object v\d+\s*'
        r'invoke-virtual \{v\d+, v\d+\}, Landroid/widget/TextView;->setText\(Ljava/lang/CharSequence;\)V'
    )
    content, c_dup_title = re.subn(dup_title_pat, r'\1', content, count=1)
    record_patch_status(c_dup_title > 0, "PictureEffectPlusOptionMenuLayout.smali: remove duplicate mItemNameView.setText() in onItemSelected()")

    # 13. Restore Ricoh filter cleanly in onPause() if user exits while holding C2
    if 'RicohHook;->ensureFilterRestored()V' not in content:
        pat_pause = r'(\.method public onPause\(\)V[\s\S]*?\.prologue\s*)'
        repl_pause = r'\1invoke-static {}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->ensureFilterRestored()V\n\n    '
        content, c_pause = re.subn(pat_pause, repl_pause, content, count=1)
    else:
        c_pause = 1
    record_patch_status(
        'RicohHook;->ensureFilterRestored()V' in content,
        "PictureEffectPlusOptionMenuLayout.smali: restore filter in onPause() if comparing original"
    )

    # 14. Append C2 (Delete / Custom2) Hold-to-Compare handlers for live menu preview
    if '.method public onDeleteKeyPushed(Landroid/view/KeyEvent;)I' not in content:
        menu_compare_methods = '''
.method public onDeleteKeyPushed(Landroid/view/KeyEvent;)I
    .locals 4
    .param p1, "event"    # Landroid/view/KeyEvent;

    .prologue
    const/4 v0, 0x1

    iget-object v1, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mItemNameView:Landroid/widget/TextView;

    iget-object v2, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mSelectedItemId:Ljava/lang/String;

    invoke-static {p1, v0, v1, v2}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->handleMenuCompareKey(Landroid/view/KeyEvent;ZLandroid/widget/TextView;Ljava/lang/String;)I

    move-result v3

    return v3
.end method

.method public onDeleteKeyReleased(Landroid/view/KeyEvent;)I
    .locals 4
    .param p1, "event"    # Landroid/view/KeyEvent;

    .prologue
    const/4 v0, 0x0

    iget-object v1, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mItemNameView:Landroid/widget/TextView;

    iget-object v2, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mSelectedItemId:Ljava/lang/String;

    invoke-static {p1, v0, v1, v2}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->handleMenuCompareKey(Landroid/view/KeyEvent;ZLandroid/widget/TextView;Ljava/lang/String;)I

    move-result v3

    return v3
.end method

.method public onCustom2KeyPushed(Landroid/view/KeyEvent;)I
    .locals 4
    .param p1, "event"    # Landroid/view/KeyEvent;

    .prologue
    const/4 v0, 0x1

    iget-object v1, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mItemNameView:Landroid/widget/TextView;

    iget-object v2, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mSelectedItemId:Ljava/lang/String;

    invoke-static {p1, v0, v1, v2}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->handleMenuCompareKey(Landroid/view/KeyEvent;ZLandroid/widget/TextView;Ljava/lang/String;)I

    move-result v3

    return v3
.end method

.method public onCustom2KeyReleased(Landroid/view/KeyEvent;)I
    .locals 4
    .param p1, "event"    # Landroid/view/KeyEvent;

    .prologue
    const/4 v0, 0x0

    iget-object v1, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mItemNameView:Landroid/widget/TextView;

    iget-object v2, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout;->mSelectedItemId:Ljava/lang/String;

    invoke-static {p1, v0, v1, v2}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->handleMenuCompareKey(Landroid/view/KeyEvent;ZLandroid/widget/TextView;Ljava/lang/String;)I

    move-result v3

    return v3
.end method
'''
        content += menu_compare_methods

    for sig in (
        'onDeleteKeyPushed(Landroid/view/KeyEvent;)I',
        'onDeleteKeyReleased(Landroid/view/KeyEvent;)I',
        'onCustom2KeyPushed(Landroid/view/KeyEvent;)I',
        'onCustom2KeyReleased(Landroid/view/KeyEvent;)I',
    ):
        record_patch_status(
            sig in content,
            f"PictureEffectPlusOptionMenuLayout.smali: {sig}"
        )

    with open(layout_path, 'w', encoding='utf-8') as f:
        f.write(content)

def patch_option_menu_adapter_smali(adapter_path):
    """Remove redundant double BaseMenuService.getMenuItemDrawable() call in PictureEffectSpecialBaseMenuAdapter."""
    print(f"Patching {adapter_path}...")
    with open(adapter_path, 'r', encoding='utf-8') as f:
        content = f.read()

    draw_call_sig = 'Lcom/sony/imaging/app/base/menu/BaseMenuService;->getMenuItemDrawable(Ljava/lang/String;)Landroid/graphics/drawable/Drawable;'
    draw_count = content.count(draw_call_sig)
    if draw_count == 1:
        record_patch_status(True, "PictureEffectSpecialBaseMenuAdapter.smali: single getMenuItemDrawable() call")
    else:
        pat_double_decode = (
            r'(iget-object v\d+, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout\$PictureEffectSpecialBaseMenuAdapter;->mService:Lcom/sony/imaging/app/base/menu/BaseMenuService;\s*'
            r'invoke-virtual \{v\d+, v\d+\}, Lcom/sony/imaging/app/base/menu/BaseMenuService;->getMenuItemDrawable\(Ljava/lang/String;\)Landroid/graphics/drawable/Drawable;\s*(?:\.line \d+\s*)?)'
            r'(iget-object v\d+, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusOptionMenuLayout\$PictureEffectSpecialBaseMenuAdapter;->mService:Lcom/sony/imaging/app/base/menu/BaseMenuService;\s*'
            r'invoke-virtual \{v\d+, v\d+\}, Lcom/sony/imaging/app/base/menu/BaseMenuService;->getMenuItemDrawable\(Ljava/lang/String;\)Landroid/graphics/drawable/Drawable;\s*move-result-object v\d+)'
        )
        content, c_dec = re.subn(pat_double_decode, r'\2', content, count=1)
        record_patch_status(c_dec > 0 and content.count(draw_call_sig) == 1, "PictureEffectSpecialBaseMenuAdapter.smali: remove double getMenuItemDrawable() call")

    with open(adapter_path, 'w', encoding='utf-8') as f:
        f.write(content)

def patch_ee_state_smali(ee_state_path):
    print(f"Patching {ee_state_path}...")
    with open(ee_state_path, 'r', encoding='utf-8') as f:
        content = f.read()

    if "forceEffectSetting()V" not in content:
        pat_ee = (
            r'(invoke-static \{\}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;->getInstance\(\)Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;\s*'
            r'(?:\.line \d+\s*)?'
            r'move-result-object (v\d+)\s*'
            r'(?:\.line \d+\s*)?'
            r'invoke-virtual \{\2\}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;->forceEffectOptionSetting\(\)V)'
        )
        def repl_ee(m):
            reg = m.group(2)
            return (
                f'invoke-static {{}}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;->getInstance()Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;\n\n'
                f'    move-result-object {reg}\n\n'
                f'    invoke-virtual {{{reg}}}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;->forceEffectSetting()V\n\n'
                + m.group(1)
            )
        content, c_ee = re.subn(pat_ee, repl_ee, content, count=1)
        if c_ee > 0:
            print("Successfully injected forceEffectSetting() in PictureEffectEEState.onResume()")
    record_patch_status("forceEffectSetting()V" in content, "PictureEffectEEState.smali: forceEffectSetting() in onResume()")

    with open(ee_state_path, 'w', encoding='utf-8') as f:
        f.write(content)

def patch_app_root_smali(app_root_path):
    print(f"Patching {app_root_path}...")
    with open(app_root_path, 'r', encoding='utf-8') as f:
        content = f.read()

    # 1. Patch finish(Lcom/sony/imaging/app/fw/AppRoot$FINISH_TYPE;)V respecting FINISH_TYPE
    pat_finish = r'\.method public finish\(Lcom/sony/imaging/app/fw/AppRoot\$FINISH_TYPE;\)V[\s\S]*?\.end method'
    repl_finish = '''.method public finish(Lcom/sony/imaging/app/fw/AppRoot$FINISH_TYPE;)V
    .locals 7
    .param p1, "type"    # Lcom/sony/imaging/app/fw/AppRoot$FINISH_TYPE;

    .prologue
    const-string v1, "DLApp Shutdown"

    invoke-static {v1}, Lcom/sony/imaging/app/util/PTag;->start(Ljava/lang/String;)V

    sget-object v1, Lcom/sony/imaging/app/fw/AppRoot$FINISH_TYPE;->ONLY_DACONNECTIONMANAGER:Lcom/sony/imaging/app/fw/AppRoot$FINISH_TYPE;

    if-ne v1, p1, :cond_check_activity

    const/4 v0, 0x1

    sput-boolean v0, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->sShouldKillProcessOnDestroy:Z

    :try_start_0
    const/4 v0, 0x0

    new-array v5, v0, [Ljava/lang/String;

    new-array v6, v0, [Ljava/lang/String;

    const-string v3, ""

    const-string v4, ""

    const-string v1, "com.sony.scalar.dlsys.scalaralauncher"

    const-string v2, "com.sony.scalar.dlsys.scalaralauncher.ScalarALauncher"

    move-object v0, p0

    invoke-static/range {v0 .. v6}, Lcom/sony/imaging/app/util/AppInfo;->notifyAppInfo(Landroid/content/Context;Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;[Ljava/lang/String;[Ljava/lang/String;)V

    new-instance v0, Landroid/app/DAConnectionManager;

    invoke-direct {v0, p0}, Landroid/app/DAConnectionManager;-><init>(Landroid/content/Context;)V

    invoke-virtual {v0}, Landroid/app/DAConnectionManager;->finish()V
    :try_end_0
    .catch Ljava/lang/Throwable; {:try_start_0 .. :try_end_0} :catch_0

    :goto_dacm_done
    invoke-super {p0}, Landroid/app/Activity;->finish()V

    goto :goto_status

    :catch_0
    move-exception v0

    goto :goto_dacm_done

    :cond_check_activity
    sget-object v1, Lcom/sony/imaging/app/fw/AppRoot$FINISH_TYPE;->ONLY_ACTIVITY:Lcom/sony/imaging/app/fw/AppRoot$FINISH_TYPE;

    if-ne v1, p1, :goto_status

    invoke-super {p0}, Landroid/app/Activity;->finish()V

    :goto_status
    const/4 v1, 0x3

    invoke-static {v1}, Lcom/sony/imaging/app/fw/RunStatus;->setStatus(I)V

    return-void
.end method'''

    new_content, c1 = re.subn(pat_finish, repl_finish, content, count=1)
    if c1 > 0:
        print("Successfully patched AppRoot.finish(FINISH_TYPE) respecting ONLY_DACONNECTIONMANAGER / ONLY_ACTIVITY")
    record_patch_status(c1 > 0, "AppRoot.smali: finish(FINISH_TYPE)")

    # 2. Patch onDestroy()V with guarded process kill
    pat_destroy = r'\.method protected final onDestroy\(\)V[\s\S]*?\.end method'
    repl_destroy = '''.method protected final onDestroy()V
    .locals 1

    .prologue
    invoke-super {p0}, Landroid/app/Activity;->onDestroy()V

    sget-boolean v0, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->sShouldKillProcessOnDestroy:Z

    if-eqz v0, :cond_no_kill

    const/4 v0, 0x0

    sput-boolean v0, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->sShouldKillProcessOnDestroy:Z

    invoke-static {}, Landroid/os/Process;->myPid()I

    move-result v0

    invoke-static {v0}, Landroid/os/Process;->killProcess(I)V

    :cond_no_kill
    return-void
.end method'''

    new_content, c2 = re.subn(pat_destroy, repl_destroy, new_content, count=1)
    if c2 > 0:
        print("Successfully patched AppRoot.onDestroy() with guarded process kill")
    record_patch_status(c2 > 0, "AppRoot.smali: guarded onDestroy()")

    with open(app_root_path, 'w', encoding='utf-8') as f:
        f.write(new_content)

def patch_key_handler_smali(key_handler_path):
    print(f"Patching {key_handler_path}...")
    with open(key_handler_path, 'r', encoding='utf-8') as f:
        content = f.read()

    # Restore Ricoh filter before opening Menu when Center key is pushed
    if 'RicohHook;->ensureFilterRestored()V' not in content:
        pat_center = r'(\.method public pushedCenterKey\(\)I[\s\S]*?\.prologue\s*)'
        repl_center = r'\1invoke-static {}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->ensureFilterRestored()V\n\n    '
        content, _ = re.subn(pat_center, repl_center, content, count=1)
    record_patch_status(
        'RicohHook;->ensureFilterRestored()V' in content,
        "PictureEffectPlusS1OffEEStateKeyHandler.smali: ensureFilterRestored() in pushedCenterKey()"
    )

    # Add pushedEnter5WayFuncKey and pushedEnterJoyStickFuncKey if not present
    if 'pushedEnter5WayFuncKey' not in content:
        extra_methods = '''
.method public pushedEnter5WayFuncKey()I
    .locals 1

    .prologue
    invoke-virtual {p0}, Lcom/sony/imaging/app/pictureeffectplus/shooting/trigger/PictureEffectPlusS1OffEEStateKeyHandler;->pushedCenterKey()I

    move-result v0

    return v0
.end method

.method public pushedEnterJoyStickFuncKey()I
    .locals 1

    .prologue
    invoke-virtual {p0}, Lcom/sony/imaging/app/pictureeffectplus/shooting/trigger/PictureEffectPlusS1OffEEStateKeyHandler;->pushedCenterKey()I

    move-result v0

    return v0
.end method
'''
        content += extra_methods
        print("Successfully appended pushedEnter5WayFuncKey and pushedEnterJoyStickFuncKey to key handler")

    # Add C2 (Delete / Custom2) Hold-to-Compare handlers (delegate to super when Ricoh inactive) + S1 auto-restore guard
    if '.method public onDeleteKeyPushed(Landroid/view/KeyEvent;)I' not in content:
        compare_methods = '''
.method public onDeleteKeyPushed(Landroid/view/KeyEvent;)I
    .locals 1
    .param p1, "event"    # Landroid/view/KeyEvent;

    .prologue
    const/4 v0, 0x1

    invoke-static {p1, v0}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->handleShootingCompareKey(Landroid/view/KeyEvent;Z)I

    move-result v0

    if-nez v0, :cond_del_p_done

    invoke-super {p0, p1}, Lcom/sony/imaging/app/base/shooting/trigger/S1OffEEStateKeyHandler;->onDeleteKeyPushed(Landroid/view/KeyEvent;)I

    move-result v0

    :cond_del_p_done
    return v0
.end method

.method public onDeleteKeyReleased(Landroid/view/KeyEvent;)I
    .locals 1
    .param p1, "event"    # Landroid/view/KeyEvent;

    .prologue
    const/4 v0, 0x0

    invoke-static {p1, v0}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->handleShootingCompareKey(Landroid/view/KeyEvent;Z)I

    move-result v0

    if-nez v0, :cond_del_r_done

    invoke-super {p0, p1}, Lcom/sony/imaging/app/base/shooting/trigger/S1OffEEStateKeyHandler;->onDeleteKeyReleased(Landroid/view/KeyEvent;)I

    move-result v0

    :cond_del_r_done
    return v0
.end method

.method public onCustom2KeyPushed(Landroid/view/KeyEvent;)I
    .locals 1
    .param p1, "event"    # Landroid/view/KeyEvent;

    .prologue
    const/4 v0, 0x1

    invoke-static {p1, v0}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->handleShootingCompareKey(Landroid/view/KeyEvent;Z)I

    move-result v0

    if-nez v0, :cond_c2_p_done

    invoke-super {p0, p1}, Lcom/sony/imaging/app/base/shooting/trigger/S1OffEEStateKeyHandler;->onCustom2KeyPushed(Landroid/view/KeyEvent;)I

    move-result v0

    :cond_c2_p_done
    return v0
.end method

.method public onCustom2KeyReleased(Landroid/view/KeyEvent;)I
    .locals 1
    .param p1, "event"    # Landroid/view/KeyEvent;

    .prologue
    const/4 v0, 0x0

    invoke-static {p1, v0}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->handleShootingCompareKey(Landroid/view/KeyEvent;Z)I

    move-result v0

    if-nez v0, :cond_c2_r_done

    invoke-super {p0, p1}, Lcom/sony/imaging/app/base/shooting/trigger/S1OffEEStateKeyHandler;->onCustom2KeyReleased(Landroid/view/KeyEvent;)I

    move-result v0

    :cond_c2_r_done
    return v0
.end method

.method public pushedS1Key()I
    .locals 1

    .prologue
    invoke-static {}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->ensureFilterRestored()V

    invoke-super {p0}, Lcom/sony/imaging/app/base/shooting/trigger/S1OffEEStateKeyHandler;->pushedS1Key()I

    move-result v0

    return v0
.end method
'''
        content += compare_methods

    for sig in (
        'onDeleteKeyPushed(Landroid/view/KeyEvent;)I',
        'onDeleteKeyReleased(Landroid/view/KeyEvent;)I',
        'onCustom2KeyPushed(Landroid/view/KeyEvent;)I',
        'onCustom2KeyReleased(Landroid/view/KeyEvent;)I',
        'pushedS1Key()I',
    ):
        record_patch_status(
            sig in content,
            f"PictureEffectPlusS1OffEEStateKeyHandler.smali: {sig}"
        )

    with open(key_handler_path, 'w', encoding='utf-8') as f:
        f.write(content)

def patch_stable_layout_smali(stable_layout_path):
    """Attach floating Original/Before badge and auto-restore Ricoh filter on pause/detach."""
    print(f"Patching {stable_layout_path}...")
    with open(stable_layout_path, 'r', encoding='utf-8') as f:
        content = f.read()

    if 'RicohHook;->attachCompareBadge' not in content:
        stable_methods = '''
.method protected createView()V
    .locals 1

    .prologue
    invoke-super {p0}, Lcom/sony/imaging/app/base/shooting/layout/StableLayout;->createView()V

    iget-object v0, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusStableLayout;->mCurrentBaseView:Landroid/view/ViewGroup;

    invoke-static {v0}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->attachCompareBadge(Landroid/view/ViewGroup;)V

    return-void
.end method

.method protected detachView()V
    .locals 1

    .prologue
    iget-object v0, p0, Lcom/sony/imaging/app/pictureeffectplus/shooting/layout/PictureEffectPlusStableLayout;->mCurrentBaseView:Landroid/view/ViewGroup;

    invoke-static {v0}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->detachCompareBadge(Landroid/view/ViewGroup;)V

    invoke-super {p0}, Lcom/sony/imaging/app/base/shooting/layout/StableLayout;->detachView()V

    return-void
.end method

.method public onPause()V
    .locals 0

    .prologue
    invoke-static {}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->ensureFilterRestored()V

    invoke-super {p0}, Lcom/sony/imaging/app/base/shooting/layout/StableLayout;->onPause()V

    return-void
.end method
'''
        content += stable_methods

    record_patch_status(
        'RicohHook;->attachCompareBadge(Landroid/view/ViewGroup;)V' in content
        and 'RicohHook;->detachCompareBadge(Landroid/view/ViewGroup;)V' in content
        and 'RicohHook;->ensureFilterRestored()V' in content,
        "PictureEffectPlusStableLayout.smali: Before/After compare badge lifecycle"
    )

    with open(stable_layout_path, 'w', encoding='utf-8') as f:
        f.write(content)

KEY_CONVERTER_PATCH_REGEX = (
    r'(invoke-interface\s+\{(v\d+),\s*(v\d+)\},\s*'
    r'Lcom/sony/imaging/app/fw/ICustomKeyMgr;->get\(I\)Lcom/sony/imaging/app/fw/ICustomKey;\s*'
    r'(?:\.line\s+\d+\s*)?'
    r'move-result-object\s+(v\d+))'
)

def patch_key_converter_smali(key_converter_path):
    print(f"Patching {key_converter_path}...")
    with open(key_converter_path, 'r', encoding='utf-8') as f:
        content = f.read()

    if ":cond_ricoh_not_center" in content:
        record_patch_status(True, "KeyConverter.smali: scanCode 0xe8 center bypass already present")
        return

    m = re.search(KEY_CONVERTER_PATCH_REGEX, content)
    if m:
        full_match, mgr_reg, code_reg, res_reg = m.group(1), m.group(2), m.group(3), m.group(4)
        if mgr_reg != res_reg and mgr_reg != code_reg:
            repl = (
                f"{full_match}\n\n"
                f"    const/16 {mgr_reg}, 0xe8\n\n"
                f"    if-ne {code_reg}, {mgr_reg}, :cond_ricoh_not_center\n\n"
                f"    const/4 {res_reg}, 0x0\n\n"
                f"    :cond_ricoh_not_center"
            )
            content = content[:m.start(1)] + repl + content[m.end(1):]
            print(f"Successfully patched KeyConverter.smali ({mgr_reg}, {code_reg}, {res_reg}): scanCode 0xe8 bypass -> pushedCenterKey()")
            record_patch_status(True, "KeyConverter.smali: scanCode 0xe8 center bypass")
        else:
            record_patch_status(False, f"KeyConverter.smali: register collision ({mgr_reg}, {code_reg}, {res_reg})")
    else:
        record_patch_status(False, "KeyConverter.smali: target invoke-interface mCustomKeyMgr not found")

    with open(key_converter_path, 'w', encoding='utf-8') as f:
        f.write(content)

def patch_drive_mode_controller_smali(dmc_path):
    print(f"Patching {dmc_path}...")
    with open(dmc_path, 'r', encoding='utf-8') as f:
        content = f.read()

    # Hook isAvailable(Ljava/lang/String;)Z to allow burst and all drive modes for Ricoh presets
    target = """invoke-virtual {v2}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;->getBackupEffectValue()Ljava/lang/String;

    move-result-object v0"""

    repl = """invoke-virtual {v2}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;->getBackupEffectValue()Ljava/lang/String;

    move-result-object v0

    invoke-static {v0}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->isRicohPreset(Ljava/lang/String;)Z

    move-result v2

    if-eqz v2, :cond_ricoh_not_preset

    return v1

    :cond_ricoh_not_preset"""

    if target in content and "isRicohPreset" not in content:
        content = content.replace(target, repl, 1)
        print("Successfully unlocked continuous shooting & drive modes in PictureEffectPlusDriveModeController.smali")
    elif "isRicohPreset" in content:
        print("PictureEffectPlusDriveModeController.smali already hooked.")
    else:
        print("Warning: target getBackupEffectValue not found in PictureEffectPlusDriveModeController.smali")
    record_patch_status("RicohHook;->isRicohPreset" in content, "PictureEffectPlusDriveModeController.smali: isAvailable()")

    with open(dmc_path, 'w', encoding='utf-8') as f:
        f.write(content)

def patch_force_setting_state_smali(fss_path):
    print(f"Patching {fss_path}...")
    with open(fss_path, 'r', encoding='utf-8') as f:
        content = f.read()

    if "cond_ricoh_fss_skip" in content:
        print("PictureEffectPlusForceSettingState.smali already hooked.")
        return

    pat = r'(invoke-virtual\s+\{v\d+\},\s*Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;->getBackupEffectValue\(\)Ljava/lang/String;\s*(?:\.line\s+\d+\s*)?move-result-object\s+(v\d+))'
    def repl_fss(m):
        full_match = m.group(1)
        res_reg = m.group(2)
        return (
            f"{full_match}\n\n"
            f"    invoke-static {{{res_reg}}}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->isRicohPreset(Ljava/lang/String;)Z\n\n"
            f"    move-result v2\n\n"
            f"    if-eqz v2, :cond_ricoh_fss_skip\n\n"
            f"    iget-object v2, p1, Landroid/util/Pair;->second:Ljava/lang/Object;\n\n"
            f"    check-cast v2, Lcom/sony/scalar/hardware/CameraEx$ParametersModifier;\n\n"
            f"    const-string v3, \"off\"\n\n"
            f"    invoke-virtual {{v2, v3}}, Lcom/sony/scalar/hardware/CameraEx$ParametersModifier;->setPictureEffect(Ljava/lang/String;)V\n\n"
            f"    goto :goto_0\n\n"
            f"    :cond_ricoh_fss_skip"
        )

    new_content, count = re.subn(pat, repl_fss, content, count=1)
    if count > 0:
        content = new_content
        print("Successfully patched PictureEffectPlusForceSettingState.smali: prevent native Sony PictureEffect and ForceSettingTimerTask loop")
    else:
        print("Warning: target getBackupEffectValue not found in PictureEffectPlusForceSettingState.smali")
    record_patch_status("cond_ricoh_fss_skip" in content, "PictureEffectPlusForceSettingState.smali: onSetForceSetting()")

    with open(fss_path, 'w', encoding='utf-8') as f:
        f.write(content)

def patch_executor_creator_smali(ec_path):
    print(f"Patching {ec_path}...")
    with open(ec_path, 'r', encoding='utf-8') as f:
        content = f.read()

    if "forceEffectOptionSetting()V" not in content:
        print("Notice: forceEffectOptionSetting() absent in PictureEffectPlusExecutorCreator.smali (older firmware layout), skipping.")
        return

    if "forceEffectSetting()V" not in content:
        pat_ec = r'(invoke-virtual \{(v\d+)\}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;->forceEffectOptionSetting\(\)V)'
        repl_ec = r'invoke-virtual {\2}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/PictureEffectPlusController;->forceEffectSetting()V\n\n    \1'
        content, c_ec = re.subn(pat_ec, repl_ec, content, count=1)
        if c_ec > 0:
            print("Successfully patched PictureEffectPlusExecutorCreator.smali: restore Ricoh LUT & matrix when returning from Playback")
    record_patch_status("forceEffectSetting()V" in content, "PictureEffectPlusExecutorCreator.smali: forceEffectSetting()")

    with open(ec_path, 'w', encoding='utf-8') as f:
        f.write(content)

def patch_menu_icons(work_dir):
    print("Patching menu icons from src/icons/...")
    src_icons_dir = os.path.join(PROJECT_ROOT, 'src', 'icons')
    if not os.path.exists(src_icons_dir):
        print("Warning: src/icons directory not found, skipping icon patch.")
        return

    replaced_count = 0
    for root, dirs, files in os.walk(work_dir):
        base = os.path.basename(root)
        # drawable-long-* hold 1x1 placeholders; the A6300 only uses notlong.
        if 'drawable' in base and 'notlong' in base:
            for icon_name in os.listdir(src_icons_dir):
                if icon_name.endswith('.png') and icon_name in files:
                    src_path = os.path.join(src_icons_dir, icon_name)
                    dst_path = os.path.join(root, icon_name)
                    shutil.copyfile(src_path, dst_path)
                    replaced_count += 1
                    print(f"  Replaced icon: {os.path.relpath(dst_path, work_dir)}")
    print(f"Successfully patched {replaced_count} menu icons!")

def patch_resources_arsc(arsc_path):
    print(f"Patching {arsc_path}...")
    with open(arsc_path, 'rb') as f:
        data = bytearray(f.read())

    res_type, header_size, file_size, pkg_cnt = struct.unpack('<HHII', data[:12])
    sp_offset = header_size
    sp_type, sp_hdr_size, sp_chunk_size, str_cnt, sty_cnt, flags, str_start, sty_start = struct.unpack('<HHIIIIII', data[sp_offset:sp_offset+28])
    if (flags & 0x100) == 0:
        raise RuntimeError(f"Unsupported UTF-16 resources.arsc string pool (flags=0x{flags:x}). Expected UTF-8 (0x100).")
    offsets = struct.unpack(f'<{str_cnt}I', data[sp_offset+28 : sp_offset+28+4*str_cnt])
    strings_data_start = sp_offset + str_start

    strings = []
    for idx in range(str_cnt):
        s_ptr = strings_data_start + offsets[idx]
        u16len = data[s_ptr]
        s_ptr += 1
        if u16len & 0x80:
            u16len = ((u16len & 0x7f) << 8) | data[s_ptr]
            s_ptr += 1
        u8len = data[s_ptr]
        s_ptr += 1
        if u8len & 0x80:
            u8len = ((u8len & 0x7f) << 8) | data[s_ptr]
            s_ptr += 1
        s_bytes = data[s_ptr : s_ptr + u8len]
        strings.append(s_bytes.decode('utf-8', errors='replace'))

    target_names = {
        'Picture Effect+', 'Picture\nEffect+', '照片效果+', '照片\n效果+',
        '相片效果+', '相片\n效果+', 'ピクチャーエフェクト＋', 'ピクチャー\nエフェクト＋',
        'Эффект\nрисунка+', 'Foto\nefekat+', 'جلوه تصویر+', 'Kép effektus+',
        'Kesan\nGambar+', 'Εφέ φωτογραφ.+', 'Effet photo+', 'Efeito Foto+',
        'Kuvateh.+', 'Effet de\nphoto+', 'Efek Gambar+', 'Efekt\nwizualny+',
        'Efeito\nFoto+', 'Resim\nEfekti+', 'เอฟเฟ็คของภาพ+', 'Effetto\nimmagine+',
        'Kesan Gambar+', 'Hiệu ứng Hình ảnh+', 'Efect\nimagine+', 'Obrazový\nefekt+',
        '사진 효과+', 'เอฟเฟ็ค\nของภาพ+', 'Resim Efekti+', 'Эффект рисунка+',
        'Ефект малюнка+', 'Obrazový efekt+', 'تأثير الصورة+', 'Bildeeffekt+',
        'Bildeffekt+', 'Foto efekat+', 'Billedeffekt+', 'Efeito de Imagem+',
        'Εφέ\nφωτογραφ.+', 'Billed-\neffekt+', 'Фотоефект+', 'Efecto de\nfoto+',
        'Ефект\nмалюнка+', 'Foto-effect+', 'Efeito de\nImagem+', 'Efekt wizualny+',
        'Effetto immagine+', 'Bilde-\neffekt+', 'Hiệu ứng\nHình ảnh+', 'Efect imagine+',
        'Effet de photo+', 'Efecto de foto+'
    }

    simp_names = {'照片效果+', '照片\n效果+'}
    trad_names = {'相片效果+', '相片\n效果+'}

    replaced_count = 0
    for idx in range(len(strings)):
        s = strings[idx]
        if s in simp_names:
            strings[idx] = '理光相机'
            replaced_count += 1
        elif s in trad_names:
            strings[idx] = '理光相機'
            replaced_count += 1
        elif s in target_names:
            strings[idx] = 'Ricoh Camera'
            replaced_count += 1

    print(f"Replaced {replaced_count} localized app titles in resources.arsc with adaptive multi-language names ('Ricoh Camera' / '理光相機' / '理光相机')")

    def encode_str(s):
        u8 = s.encode('utf-8')
        u16_len = len(s.encode('utf-16-le')) // 2
        u8_len = len(u8)
        buf = bytearray()
        if u16_len > 0x7f:
            buf.append((u16_len >> 8) | 0x80)
            buf.append(u16_len & 0xff)
        else:
            buf.append(u16_len)
        if u8_len > 0x7f:
            buf.append((u8_len >> 8) | 0x80)
            buf.append(u8_len & 0xff)
        else:
            buf.append(u8_len)
        buf.extend(u8)
        buf.append(0)
        return bytes(buf)

    repacked_str_data = bytearray()
    repacked_offsets = []
    for s in strings:
        repacked_offsets.append(len(repacked_str_data))
        repacked_str_data.extend(encode_str(s))

    while len(repacked_str_data) % 4 != 0:
        repacked_str_data.append(0)

    styles_data = b''
    new_sty_start = sty_start
    if sty_cnt > 0 and sty_start > 0:
        styles_data = bytes(data[sp_offset + sty_start : sp_offset + sp_chunk_size])
        new_sty_start = str_start + len(repacked_str_data)

    new_sp_chunk_size = str_start + len(repacked_str_data) + len(styles_data)
    diff = new_sp_chunk_size - sp_chunk_size

    new_offsets_bytes = struct.pack(f'<{str_cnt}I', *repacked_offsets)
    new_sp_chunk = bytearray()
    new_sp_chunk.extend(struct.pack('<HHIIIIII', sp_type, sp_hdr_size, new_sp_chunk_size, str_cnt, sty_cnt, flags, str_start, new_sty_start))
    new_sp_chunk.extend(new_offsets_bytes)
    while len(new_sp_chunk) < str_start:
        new_sp_chunk.append(0)
    new_sp_chunk.extend(repacked_str_data)
    new_sp_chunk.extend(styles_data)

    rest_of_data = data[sp_offset + sp_chunk_size:]
    new_file_size = file_size + diff
    new_header = struct.pack('<HHII', res_type, header_size, new_file_size, pkg_cnt)

    final_data = new_header + new_sp_chunk + rest_of_data
    with open(arsc_path, 'wb') as f:
        f.write(final_data)
    print("Successfully patched resources.arsc string pool!")

def patch_app_name_smali(app_smali_path):
    print(f"Patching {app_smali_path}...")
    with open(app_smali_path, 'r', encoding='utf-8') as f:
        content = f.read()

    target_hook_tmpl = 'invoke-static {}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->getAppTitle()Ljava/lang/String;\n\n    move-result-object {reg}'
    if 'RicohHook;->getAppTitle()Ljava/lang/String;' not in content:
        if r'const-string v3, "\u7406\u5149\u76f8\u673a"' in content:
            content = content.replace(r'const-string v3, "\u7406\u5149\u76f8\u673a"', target_hook_tmpl.replace('{reg}', 'v3'), 1)
            record_patch_status(True, "PictureEffectPlus.smali: dynamic getAppTitle")
        else:
            pat = r'invoke-virtual\s+\{p0\},\s*Lcom/sony/imaging/app/pictureeffectplus/PictureEffectPlus;->getResources\(\)Landroid/content/res/Resources;[\s\S]*?invoke-virtual\s+\{v\d+,\s*v\d+\},\s*Landroid/content/res/Resources;->getString\(I\)Ljava/lang/String;\s*(?:\.line\s+\d+\s*)?move-result-object\s+(v\d+)'
            content, c = re.subn(pat, lambda m: target_hook_tmpl.replace('{reg}', m.group(1)), content, count=1)
            record_patch_status(c > 0, "PictureEffectPlus.smali: dynamic getAppTitle regex")
        with open(app_smali_path, 'w', encoding='utf-8') as f:
            f.write(content)
    else:
        record_patch_status(True, "PictureEffectPlus.smali: getAppTitle already present")

    # Q2: Preserving user's last selected preset on cold boot (no force reset to pop-color)
    print("Cold boot preset preservation active: Camera will remember last used Ricoh preset.")

def patch_app_log_smali(applog_path):
    """Silence high-frequency debug/trace AppLog helpers and Exception stack walks while preserving error/warning."""
    print(f"Patching {applog_path}...")
    with open(applog_path, 'r', encoding='utf-8') as f:
        content = f.read()

    content, c_flag = re.subn(
        r'\.field public static final ENABLE_LOG_DEBUG:Z\s*=\s*(?:true|false)',
        '.field public static final ENABLE_LOG_DEBUG:Z = false',
        content,
        count=1,
    )
    record_patch_status(c_flag > 0, "AppLog.smali: ENABLE_LOG_DEBUG = false")

    noop_void_methods = ("checkIf", "enter", "exit", "info", "trace")
    for method_name in noop_void_methods:
        pat = rf'\.method public static (?:final )?{method_name}\(Ljava/lang/String;Ljava/lang/String;\)V[\s\S]*?\.end method'
        repl = (
            f'.method public static final {method_name}(Ljava/lang/String;Ljava/lang/String;)V\n'
            f'    .locals 0\n\n'
            f'    return-void\n'
            f'.end method'
        )
        content, count = re.subn(pat, repl, content, count=1)
        record_patch_status(count > 0, f"AppLog.smali: silence {method_name}()")

    pat_method_name = r'\.method public static getMethodName\(\)Ljava/lang/String;[\s\S]*?\.end method'
    repl_method_name = (
        '.method public static getMethodName()Ljava/lang/String;\n'
        '    .locals 1\n\n'
        '    const-string v0, ""\n\n'
        '    return-object v0\n'
        '.end method'
    )
    content, c_mname = re.subn(pat_method_name, repl_method_name, content, count=1)
    record_patch_status(c_mname > 0, "AppLog.smali: remove stack trace from getMethodName()")

    pat_class_name = r'\.method public static getClassName\(\)Ljava/lang/String;[\s\S]*?\.end method'
    repl_class_name = (
        '.method public static getClassName()Ljava/lang/String;\n'
        '    .locals 1\n\n'
        '    const-string v0, "PE+"\n\n'
        '    return-object v0\n'
        '.end method'
    )
    content, c_cname = re.subn(pat_class_name, repl_class_name, content, count=1)
    record_patch_status(c_cname > 0, "AppLog.smali: remove stack trace from getClassName()")

    with open(applog_path, 'w', encoding='utf-8') as f:
        f.write(content)

def patch_picture_quality_smali(pqc_path):
    print(f"Patching {pqc_path}...")
    with open(pqc_path, 'r', encoding='utf-8') as f:
        content = f.read()

    target = """    invoke-static {v6}, Lcom/sony/imaging/app/util/AvailableInfo;->isAvailable([Ljava/lang/Object;)Z

    move-result v6"""

    repl = """    invoke-static {v6}, Lcom/sony/imaging/app/util/AvailableInfo;->isAvailable([Ljava/lang/Object;)Z

    move-result v6

    invoke-static {v3, v6}, Lcom/sony/imaging/app/pictureeffectplus/shooting/camera/RicohHook;->filterQualityAvailability(Ljava/lang/String;Z)Z

    move-result v6"""

    if target in content and "filterQualityAvailability" not in content:
        content = content.replace(target, repl, 1)
        print("Successfully injected filterQualityAvailability in PictureQualityController.smali")
    elif "filterQualityAvailability" in content:
        print("filterQualityAvailability already present in PictureQualityController.smali")
    else:
        print("Warning: target not found in PictureQualityController.smali")

    # 2. Prevent pure RAW mode from locking/greying out the PictureQuality menu item via INH_FEATURE_CAM_PARAMID_JPEG_QUALITY
    target_inh = """    const-string v0, "INH_FEATURE_CAM_PARAMID_JPEG_QUALITY"

    invoke-static {v0}, Lcom/sony/imaging/app/util/AvailableInfo;->isInhibition(Ljava/lang/String;)Z

    move-result v0

    if-nez v0, :cond_1"""
    repl_inh = """    const/4 v0, 0x0"""
    if target_inh in content:
        content = content.replace(target_inh, repl_inh, 1)
        print("Successfully patched PictureQualityController.isAvailable() to prevent RAW mode lock")

    # 3. Guard empty string "" in ID_PICTURE_SIZE_FOR_RAW_QUALITY when switching between non-RAW qualities
    target_size = """    .restart local v7    # "size":Ljava/lang/String;
    if-eqz v7, :cond_1

    .line 189
    const-string v8, "Still_ImageSize"

    invoke-virtual {v5, v8, v7}, Lcom/sony/imaging/app/base/shooting/camera/PictureSizeController;->setValue(Ljava/lang/String;Ljava/lang/String;)V"""
    repl_size = """    .restart local v7    # "size":Ljava/lang/String;
    if-eqz v7, :cond_1

    invoke-virtual {v7}, Ljava/lang/String;->length()I

    move-result v8

    if-eqz v8, :cond_1

    .line 189
    const-string v8, "Still_ImageSize"

    invoke-virtual {v5, v8, v7}, Lcom/sony/imaging/app/base/shooting/camera/PictureSizeController;->setValue(Ljava/lang/String;Ljava/lang/String;)V"""
    if target_size in content:
        content = content.replace(target_size, repl_size, 1)
        print("Successfully guarded empty string in PictureQualityController.setValue() Still_ImageSize restore")

    record_patch_status("RicohHook;->filterQualityAvailability" in content, "PictureQualityController.smali: filterQualityAvailability()")
    if "INH_FEATURE_CAM_PARAMID_JPEG_QUALITY" in content:
        record_patch_status(False, "PictureQualityController.smali: neutralize INH_FEATURE_CAM_PARAMID_JPEG_QUALITY")

    with open(pqc_path, 'w', encoding='utf-8') as f:
        f.write(content)

def patch_base_picture_effect_controller_smali(pec_path):
    print(f"Patching {pec_path}...")
    with open(pec_path, 'r', encoding='utf-8') as f:
        content = f.read()

    # Keep watercolor (Preset 5: Steve McCurry Kodachrome) in mSupportedPictureEffects on all HW versions
    target_wc = """    :cond_3
    invoke-static {}, Lcom/sony/imaging/app/util/Environment;->getVersionOfHW()I

    move-result v4

    if-ge v4, v5, :cond_4

    const-string v4, "watercolor"

    invoke-virtual {v2, v4}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z

    move-result v4

    if-nez v4, :cond_1"""
    repl_wc = """    :cond_3
    goto :cond_4"""
    if target_wc in content:
        content = content.replace(target_wc, repl_wc, 1)
        print("Successfully patched PictureEffectController.createSupportedModeArray() to include watercolor on all HW versions")
    record_patch_status(target_wc not in content, "PictureEffectController.smali: allow watercolor on all HW versions")

    with open(pec_path, 'w', encoding='utf-8') as f:
        f.write(content)

def run_cmd(cmd, cwd=None):
    res = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"Command failed ({' '.join(cmd)}):\n{res.stderr or res.stdout}")
    return res.stdout

def patch_apk(input_apk, output_apk, custom_key=None, keep_work_dir=False):
    PATCH_FAILURES.clear()
    check_requirements()

    if not os.path.exists(input_apk):
        raise FileNotFoundError(f"Input APK not found: {input_apk}")

    if not os.path.exists(SRC_SMALI):
        raise FileNotFoundError(f"Source smali not found: {SRC_SMALI}. Please run tools/generate_ricoh_hook.py first.")

    work_dir = tempfile.mkdtemp(prefix='sony_ricoh_patch_')
    print(f"==> Working directory: {work_dir}")

    try:
        # Step 1: Decompile (-r to keep resources intact, avoiding aapt private framework resource errors)
        print(f"==> [1/6] Decompiling {input_apk} (no-res mode) ...")
        run_cmd(['apktool', 'd', '-r', '-f', os.path.abspath(input_apk), '-o', work_dir])

        # Step 2: Inject RicohHook.smali
        print("==> [2/6] Injecting RicohHook.smali ...")
        target_hook_dir = os.path.join(work_dir, 'smali', 'com', 'sony', 'imaging', 'app', 'pictureeffectplus', 'shooting', 'camera')
        os.makedirs(target_hook_dir, exist_ok=True)
        shutil.copyfile(SRC_SMALI, os.path.join(target_hook_dir, 'RicohHook.smali'))

        # Step 3: Patch Smali
        print("==> [3/7] Patching Smali controller, menu service, layout, key handlers, and AppRoot ...")
        ctrl_smali = os.path.join(target_hook_dir, 'PictureEffectPlusController.smali')
        if not os.path.exists(ctrl_smali):
            raise FileNotFoundError(f"Controller smali not found at {ctrl_smali}")
        patch_controller_smali(ctrl_smali)

        bms_smali = os.path.join(work_dir, 'smali', 'com', 'sony', 'imaging', 'app', 'base', 'menu', 'BaseMenuService.smali')
        if os.path.exists(bms_smali):
            patch_base_menu_service_smali(bms_smali)
        else:
            record_patch_status(False, "BaseMenuService.smali file not found")

        layout_smali = os.path.join(work_dir, 'smali', 'com', 'sony', 'imaging', 'app', 'pictureeffectplus', 'shooting', 'layout', 'PictureEffectPlusOptionMenuLayout.smali')
        if os.path.exists(layout_smali):
            patch_option_menu_layout_smali(layout_smali)
        else:
            record_patch_status(False, "PictureEffectPlusOptionMenuLayout.smali file not found")

        stable_layout_smali = os.path.join(work_dir, 'smali', 'com', 'sony', 'imaging', 'app', 'pictureeffectplus', 'shooting', 'layout', 'PictureEffectPlusStableLayout.smali')
        if os.path.exists(stable_layout_smali):
            patch_stable_layout_smali(stable_layout_smali)
        else:
            record_patch_status(False, "PictureEffectPlusStableLayout.smali file not found")

        adapter_smali = os.path.join(work_dir, 'smali', 'com', 'sony', 'imaging', 'app', 'pictureeffectplus', 'shooting', 'layout', 'PictureEffectPlusOptionMenuLayout$PictureEffectSpecialBaseMenuAdapter.smali')
        if os.path.exists(adapter_smali):
            patch_option_menu_adapter_smali(adapter_smali)
        else:
            record_patch_status(False, "PictureEffectSpecialBaseMenuAdapter.smali file not found")

        ee_state_smali = os.path.join(work_dir, 'smali', 'com', 'sony', 'imaging', 'app', 'pictureeffectplus', 'shooting', 'PictureEffectEEState.smali')
        if os.path.exists(ee_state_smali):
            patch_ee_state_smali(ee_state_smali)
        else:
            record_patch_status(False, "PictureEffectEEState.smali file not found")

        fss_smali = os.path.join(work_dir, 'smali', 'com', 'sony', 'imaging', 'app', 'pictureeffectplus', 'shooting', 'PictureEffectPlusForceSettingState.smali')
        if os.path.exists(fss_smali):
            patch_force_setting_state_smali(fss_smali)
        else:
            record_patch_status(False, "PictureEffectPlusForceSettingState.smali file not found")

        ec_smali = os.path.join(work_dir, 'smali', 'com', 'sony', 'imaging', 'app', 'pictureeffectplus', 'shooting', 'PictureEffectPlusExecutorCreator.smali')
        if os.path.exists(ec_smali):
            patch_executor_creator_smali(ec_smali)
        else:
            record_patch_status(False, "PictureEffectPlusExecutorCreator.smali file not found")

        app_smali = os.path.join(work_dir, 'smali', 'com', 'sony', 'imaging', 'app', 'pictureeffectplus', 'PictureEffectPlus.smali')
        if os.path.exists(app_smali):
            patch_app_name_smali(app_smali)
        else:
            record_patch_status(False, "PictureEffectPlus.smali file not found")

        applog_smali = os.path.join(work_dir, 'smali', 'com', 'sony', 'imaging', 'app', 'pictureeffectplus', 'AppLog.smali')
        if os.path.exists(applog_smali):
            patch_app_log_smali(applog_smali)
        else:
            record_patch_status(False, "AppLog.smali file not found")

        app_root_smali = os.path.join(work_dir, 'smali', 'com', 'sony', 'imaging', 'app', 'fw', 'AppRoot.smali')
        if os.path.exists(app_root_smali):
            patch_app_root_smali(app_root_smali)
        else:
            record_patch_status(False, "AppRoot.smali file not found")

        key_handler_smali = os.path.join(work_dir, 'smali', 'com', 'sony', 'imaging', 'app', 'pictureeffectplus', 'shooting', 'trigger', 'PictureEffectPlusS1OffEEStateKeyHandler.smali')
        if os.path.exists(key_handler_smali):
            patch_key_handler_smali(key_handler_smali)
        else:
            record_patch_status(False, "PictureEffectPlusS1OffEEStateKeyHandler.smali file not found")

        key_converter_smali = os.path.join(work_dir, 'smali', 'com', 'sony', 'imaging', 'app', 'fw', 'KeyConverter.smali')
        if os.path.exists(key_converter_smali):
            patch_key_converter_smali(key_converter_smali)
        else:
            record_patch_status(False, "KeyConverter.smali file not found")

        pqc_smali = os.path.join(work_dir, 'smali', 'com', 'sony', 'imaging', 'app', 'base', 'shooting', 'camera', 'PictureQualityController.smali')
        if os.path.exists(pqc_smali):
            patch_picture_quality_smali(pqc_smali)
        else:
            record_patch_status(False, "PictureQualityController.smali file not found")

        pec_smali = os.path.join(work_dir, 'smali', 'com', 'sony', 'imaging', 'app', 'base', 'shooting', 'camera', 'PictureEffectController.smali')
        if os.path.exists(pec_smali):
            patch_base_picture_effect_controller_smali(pec_smali)
        else:
            record_patch_status(False, "PictureEffectController.smali file not found")

        dmc_smali = os.path.join(target_hook_dir, 'PictureEffectPlusDriveModeController.smali')
        if os.path.exists(dmc_smali):
            patch_drive_mode_controller_smali(dmc_smali)
        else:
            record_patch_status(False, "PictureEffectPlusDriveModeController.smali file not found")

        # Step 3.5: Strict Mode Validation
        if PATCH_FAILURES:
            fail_list = "\n".join(f"  - {f}" for f in PATCH_FAILURES)
            raise RuntimeError(f"Strict Patch Mode Failure: {len(PATCH_FAILURES)} patch(es) failed:\n{fail_list}")
        print("✅ Strict Patch Mode: All required official smali patches verified successfully!")

        # Step 4: Update MenuData.xml
        print("==> [4/7] Updating filter names in MenuData.xml ...")
        menu_xml = os.path.join(work_dir, 'assets', 'MenuData.xml')
        if os.path.exists(menu_xml):
            update_menu_data(menu_xml)
        else:
            print("Warning: assets/MenuData.xml not found, skipping menu update.")

        # Step 4.5: Update menu icons
        patch_menu_icons(work_dir)

        # Step 5: Patch resources.arsc string pool
        print("==> [5/7] Patching resources.arsc string pool for app display name ...")
        arsc_file = os.path.join(work_dir, 'resources.arsc')
        if os.path.exists(arsc_file):
            patch_resources_arsc(arsc_file)
        else:
            print("Warning: resources.arsc not found, skipping arsc patch.")

        # Step 6: Rebuild APK
        print("==> [6/7] Rebuilding APK with apktool ...")
        unsigned_apk = os.path.join(work_dir, 'unsigned.apk')
        run_cmd(['apktool', 'b', work_dir, '-o', unsigned_apk])

        # Step 7: Sign APK with pure V1 JAR signature and 4-byte zipalign
        print(f"==> [7/7] Signing APK with PMCA-compliant V1 signer -> {output_apk} ...")
        sign_apk(unsigned_apk, output_apk, pem_path=custom_key)

        print("\n" + "=" * 60)
        print("🎉 SUCCESS! Modded Ricoh Camera APK built successfully!")
        print(f"Output APK: {os.path.abspath(output_apk)}")
        print("Includes 5 Ricoh film presets:")
        print("  1. 理光 GR 正片 (Ricoh Positive Film)")
        print("  2. 理光负片    (Ricoh Negative Film)")
        print("  3. 高对比黑白  (Ricoh High Contrast B&W)")
        print("  4. 森山大道风  (Moriyama Daido Style)")
        print("  5. 麦凯瑞 Kodachrome (Steve McCurry Kodachrome)")
        print("\nInstall to camera using: ./scripts/install.sh <CAMERA_IP>")
        print("=" * 60 + "\n")

    finally:
        if not keep_work_dir and os.path.exists(work_dir):
            shutil.rmtree(work_dir, ignore_errors=True)

def main():
    parser = argparse.ArgumentParser(description="One-click Patcher: Sony Picture Effect+ -> Ricoh Camera")
    parser.add_argument('-i', '--input', required=True, help="Path to original official PictureEffectPlus.apk")
    parser.add_argument('-o', '--output', default="Ricoh_Camera.apk", help="Path to output signed APK (default: Ricoh_Camera.apk)")
    parser.add_argument('-k', '--key', default=None, help="Custom PEM signing key (auto-generated if omitted)")
    parser.add_argument('--keep', action='store_true', help="Keep temporary decompiled working directory")
    args = parser.parse_args()

    patch_apk(args.input, args.output, custom_key=args.key, keep_work_dir=args.keep)

if __name__ == '__main__':
    main()
