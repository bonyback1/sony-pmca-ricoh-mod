import xml.etree.ElementTree as ET
import re
import argparse
import os
import sys

FILTERS = {
    'pop-color': ('理光 GR 正片', '理光 GR 正片'),
    'retro-photo': ('理光负片', '理光负片'),
    'richtone-mono': ('高对比黑白', '高对比黑白'),
    'rough-mono': ('森山大道风', '森山大道风'),
    'watercolor': ('麦凯瑞 Kodachrome', '麦凯瑞 Kodachrome')
}

RICOH_ORDER = ['pop-color', 'retro-photo', 'richtone-mono', 'rough-mono', 'watercolor']

def update_menu_data(menu_file):
    if not os.path.exists(menu_file):
        raise FileNotFoundError(f"Menu file not found: {menu_file}")

    with open(menu_file, 'r', encoding='utf-8') as f:
        content = f.read()

    # 1. Update each Ricoh filter tag attributes (Title, DisplayName, NextMenuID="", ExecType="SET_VALUE")
    for item_id, (title, disp_name) in FILTERS.items():
        pattern = rf'(<Layer2\b(?=[^>]*ItemId="{item_id}")[^>]*>)'
        m = re.search(pattern, content)
        if not m:
            pattern = rf'(<Layer2\b[^>]*ItemId="{item_id}"[^>]*>)'
            m = re.search(pattern, content)

        if m:
            tag = m.group(1)
            # Update Title
            if 'Title="' in tag:
                tag = re.sub(r'Title="[^"]*"', f'Title="{title}"', tag)
            else:
                tag = tag[:-1] + f' Title="{title}">'

            # Update DisplayName
            if 'DisplayName="' in tag:
                tag = re.sub(r'DisplayName="[^"]*"', f'DisplayName="{disp_name}"', tag)
            else:
                tag = tag[:-1] + f' DisplayName="{disp_name}">'

            # Set NextMenuID="" so it applies directly without submenu
            if 'NextMenuID="' in tag:
                tag = re.sub(r'NextMenuID="[^"]*"', 'NextMenuID=""', tag)

            # Ensure ExecType="SET_VALUE"
            if 'ExecType="' in tag:
                tag = re.sub(r'ExecType="[^"]*"', 'ExecType="SET_VALUE"', tag)

            content = content[:m.start(1)] + tag + content[m.end(1):]
            print(f'Updated {item_id} -> Title: {title}')
        else:
            raise RuntimeError(f'MenuData.xml update failed: could not find Layer2 for {item_id}')

    # 2. Reorder Layer2 blocks inside ApplicationTop so Ricoh presets are at the very top (0..4)
    app_top_match = re.search(r'(<Layer1\b[^>]*ItemId="ApplicationTop"[^>]*>)([\s\S]*?)(</Layer1>)', content)
    if app_top_match:
        body = app_top_match.group(2)
        layer2_blocks = list(re.finditer(r'(<Layer2\b[\s\S]*?</Layer2>)', body))
        block_map = {}
        other_blocks = []

        for b in layer2_blocks:
            b_text = b.group(1)
            id_m = re.search(r'ItemId="([^"]+)"', b_text)
            item_id = id_m.group(1) if id_m else None
            if item_id in RICOH_ORDER:
                block_map[item_id] = b_text
            else:
                other_blocks.append(b_text)

        if len(block_map) == len(RICOH_ORDER):
            new_body = "\n" + "\n".join([block_map[k] for k in RICOH_ORDER]) + "\n"
            content = content[:app_top_match.start(2)] + new_body + content[app_top_match.end(2):]
            print(f'Successfully updated ApplicationTop: only 5 Ricoh presets retained!')
        else:
            raise RuntimeError(f'MenuData.xml update failed: only found {len(block_map)}/{len(RICOH_ORDER)} Ricoh presets in ApplicationTop')
    else:
        raise RuntimeError('MenuData.xml update failed: ApplicationTop Layer1 not found')

    # 3. Add RAW & JPEG and RAW to setPictureStorageFormat Layer1
    quality_match = re.search(r'(<Layer1\b[^>]*ItemId="setPictureStorageFormat"[^>]*>)([\s\S]*?)(</Layer1>)', content)
    if quality_match:
        q_body = quality_match.group(2)
        if 'ItemId="setPictureStorageFormat_rawjpeg"' not in q_body:
            raw_entries = '''
            <Layer2
                CautionID="CAUTION_GRP_ID_STILL_IMAGE_QUALITY_RAW_JPEG_INVALID_GUIDE"
                ConfigClass="com.sony.imaging.app.base.shooting.camera.PictureQualityController"
                DisplayName="RAW &amp; JPEG"
                ExecType="SET_VALUE"
                GuideRes=""
                IconRes="drawable/p_16_dd_parts_5w_shoot_icon_imgquality_uncompressed_raw_j"
                ItemId="setPictureStorageFormat_rawjpeg"
                SelectedIconRes="drawable/p_16_dd_parts_5w_shoot_icon_imgquality_uncompressed_raw_j"
                TextRes=""
                Title="RAW &amp; JPEG"
                Value="rawjpeg" >
            </Layer2>

            <Layer2
                CautionID="CAUTION_GRP_ID_STILL_IMAGE_QUALITY_RAW_INVALID_GUIDE"
                ConfigClass="com.sony.imaging.app.base.shooting.camera.PictureQualityController"
                DisplayName="RAW"
                ExecType="SET_VALUE"
                GuideRes=""
                IconRes="drawable/p_16_dd_parts_5w_shoot_icon_imgquality_uncompressed_raw"
                ItemId="setPictureStorageFormat_raw"
                SelectedIconRes="drawable/p_16_dd_parts_5w_shoot_icon_imgquality_uncompressed_raw"
                TextRes=""
                Title="RAW"
                Value="raw" >
            </Layer2>
'''
            new_q_body = raw_entries + q_body
            content = content[:quality_match.start(2)] + new_q_body + content[quality_match.end(2):]
            print("Successfully added RAW & JPEG and RAW options to setPictureStorageFormat in MenuData.xml")
        else:
            print("setPictureStorageFormat_rawjpeg already present in MenuData.xml")
    else:
        raise RuntimeError("MenuData.xml update failed: setPictureStorageFormat Layer1 not found")

    # 4. Remove dead ApplicationSettings Layer1 from Page1 (permanently greyed out by AppSettingController for all 5 preset IDs)
    # Use non-greedy attribute matching and (?<!/)> so a self-closing '/>' can never enter the '>...</Layer1>' branch
    pat_app_settings = r'\s*<Layer1\b[^>]*?ItemId="ApplicationSettings"[^>]*?(?:/>|(?<!/)>[\s\S]*?</Layer1>)'
    content, c_as = re.subn(pat_app_settings, '', content, count=1)
    if c_as > 0:
        print("Removed permanently disabled ApplicationSettings item from MenuData.xml Page1")
    else:
        print("Notice: ApplicationSettings item already absent from MenuData.xml")

    # Validate XML well-formedness and structural integrity before writing
    root = ET.fromstring(content)
    global_ids = {g.attrib.get("ItemId") for g in root.findall("Global")}
    for required_page in ("Page1", "Page2"):
        if required_page not in global_ids:
            raise RuntimeError(f"MenuData.xml integrity check failed: missing Global '{required_page}' (found {sorted(global_ids)})")

    layer1_ids = {el.attrib.get("ItemId") for el in root.findall(".//Layer1")}
    for required_l1 in ("ExitApplication", "ApplicationTop", "ExposureMode", "setPictureStorageFormat", "drivemode", "WhiteBalance"):
        if required_l1 not in layer1_ids:
            raise RuntimeError(f"MenuData.xml integrity check failed: missing critical Layer1 '{required_l1}'")

    if "ApplicationSettings" in layer1_ids:
        raise RuntimeError("MenuData.xml integrity check failed: ApplicationSettings was not removed")

    with open(menu_file, 'w', encoding='utf-8') as f:
        f.write(content)

    print(f'MenuData updated successfully: {menu_file}')

def main():
    parser = argparse.ArgumentParser(description="Update MenuData.xml filter titles to Ricoh presets")
    parser.add_argument('menu_file', help="Path to assets/MenuData.xml")
    args = parser.parse_args()
    update_menu_data(args.menu_file)

if __name__ == '__main__':
    main()

