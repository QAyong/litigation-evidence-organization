"""按清单和材料索引生成电子版、独立材料正面起印版及配套清单。"""
import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf as pdf
from PIL import Image, ImageOps
from render_evidence_list import clean, group_number, prepare, write_lists


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def material_files(root, entries):
    if len(entries) > 1:
        seq = [e.get('page') for e in entries]
        if any(type(p) is not int for p in seq) or sorted(seq) != list(range(1, len(seq)+1)):
            raise ValueError('同份散页页序缺失、重复或不连续，请核对材料索引')
        entries = sorted(entries, key=lambda e: e['page'])
    for entry in entries:
        path = (root / entry['organized_relative_path']).resolve(strict=True)
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError('材料路径超出整理目录或文件无效')
        if sha(path) != entry['source_sha256'] or entry['organized_sha256'] != entry['source_sha256']:
            raise ValueError(f'整理件与原件记录不一致：{path.name}')
        yield path


def sheet(doc, width, height):
    w, h = (842, 595) if width > height else (595, 842)
    page = doc.new_page(width=w, height=h)
    page.insert_textbox((36, h-35, w-36, h-10), str(len(doc)), fontsize=11, align=2)
    return page, pdf.Rect(36, 32, w-36, h-50)


def append_file(doc, path):
    if path.suffix.lower() == '.pdf':
        with pdf.open(path) as src:
            if not src.is_pdf or src.needs_pass or not len(src):
                raise ValueError('PDF 无法直接读取，请提供可打印副本')
            for p in src:
                page, box = sheet(doc, p.rect.width, p.rect.height)
                if p.first_annot or p.first_widget or p.rotation:
                    print(f'核对打印外观：{path.name} 原页 {p.number+1} 按可见效果转印')
                    page.insert_image(box, pixmap=p.get_pixmap(dpi=220, annots=True))
                else:
                    page.show_pdf_page(box, src, p.number, keep_proportion=True)
    elif path.suffix.lower() in ('.jpg', '.jpeg', '.png', '.tif', '.tiff', '.bmp', '.webp'):
        with Image.open(path) as image:
            for frame in range(getattr(image, 'n_frames', 1)):
                image.seek(frame)
                im = ImageOps.exif_transpose(image).convert('RGBA')
                flat = Image.new('RGB', im.size, 'white')
                flat.paste(im, mask=im.getchannel('A'))
                page, box = sheet(doc, *im.size)
                page.insert_image(box, pixmap=pdf.Pixmap(pdf.csRGB, *im.size, flat.tobytes(), False))
    else:
        raise ValueError(f'请先提供 PDF 或可打印图片：{path.name}')


def append_layout(doc, folder, mid, info, entries):
    if not mid.isascii() or not mid.isdigit():
        raise ValueError('排版材料编号无效')
    path = folder / f'{mid}.pdf'
    if path.is_symlink() or sha(path) != info['sha256']:
        raise ValueError('排版副本已变化')
    original = [(e['evidence_id'],e['source_sha256']) for e in sorted(entries,key=lambda e:e.get('page') or 1)]
    mapped = list(dict.fromkeys((r['id'],r['sha256']) for r in info['records']))
    if mapped != original:
        raise ValueError('排版副本与当前材料不匹配')
    if info['warnings']:
        print(mid, '；'.join(info['warnings']))
    with pdf.open(path) as src:
        if not len(src) or len(src) != info['records'][-1]['page']:
            raise ValueError('图片副本页数异常')
        for p in src:
            page, _ = sheet(doc, p.rect.width, p.rect.height)
            page.show_pdf_page(page.rect, src, p.number)


def compose(doc, plan, root, index, layout=None):
    copies = read(layout/'排版索引.json') if layout else {}
    materials = {}
    for entry in index['items']:
        key = clean(entry.get('material_number'))
        if key:
            materials.setdefault(key, []).append(entry)
    toc, starts = [], {}
    for i, group in enumerate(plan['groups'], 1):
        label = clean(group.get('title'))
        grouped = bool(label or len(plan['groups']) > 1)
        if grouped:
            toc.append([1, '第'+group_number(i)+'组'+('：'+label if label else ''), len(doc)+1])
        for item in group['items']:
            ids = item.get('material_numbers')
            if not isinstance(ids, list) or not ids:
                raise ValueError(f'证据{item["number"]}缺少独立材料编号列表 material_numbers')
            first = len(doc)+1
            for mid in ids:
                if not isinstance(mid, str) or mid not in materials:
                    raise ValueError(f'未找到材料编号 {mid}')
                if mid in starts:
                    raise ValueError(f'材料 {mid} 重复入册，请核对清单并交叉引用')
                entries = materials[mid]
                starts[mid] = len(doc)+1
                title = clean(entries[0].get('title')) or clean(item['name'])
                toc.append([2 if grouped else 1, f'证据{item["number"]} {title}（{mid}）', len(doc)+1])
                try:
                    if mid in copies:
                        list(material_files(root, entries))
                        append_layout(doc, layout, mid, copies[mid], entries)
                    else:
                        for path in material_files(root, entries):
                            append_file(doc, path)
                except Exception as exc:
                    raise ValueError(f'材料 {mid}：{exc}') from exc
            item['pages'] = str(first) if first == len(doc) else f'{first}-{len(doc)}'
            if 'page_count' in item:
                item['page_count'] = f'共{len(doc)-first+1}页'
    doc.set_toc(toc)
    doc.set_page_labels([dict(startpage=0, firstpagenum=1, style='D')])
    return toc, starts


def duplex(doc, toc, starts):
    # 在每份独立材料开始前判断正反面，最后一份之后不补白。
    boundaries = set(starts.values())
    mapping, blanks, labels = {}, [], []
    for logical in range(1, len(doc)+1):
        physical = logical + len(blanks)
        if logical in boundaries and physical % 2 == 0:
            blanks.append(physical)
            labels.append(dict(startpage=physical-1, prefix='', style=''))
            physical += 1
        if logical == 1 or (blanks and physical-1 == blanks[-1]):
            labels.append(dict(startpage=physical-1, firstpagenum=logical, style='D'))
        mapping[logical] = physical
    for pos in blanks:
        prev = doc[pos-2].rect
        doc.new_page(pno=pos-1, width=prev.width, height=prev.height)
    shifted = [[level, title, mapping[n]] for level, title, n in toc]
    doc.set_toc(shifted)
    doc.set_page_labels(labels)
    return mapping, blanks, shifted


def verify(electronic, printed, starts, toc, mapping, blanks, shifted):
    with pdf.open(electronic) as a, pdf.open(printed) as b:
        if len(a) != len(mapping) or len(b) != len(a)+len(blanks) or a.get_toc()!=toc or b.get_toc()!=shifted:
            raise ValueError('页数或书签核验失败')
        if any(mapping[n] % 2 == 0 for n in starts.values()):
            raise ValueError('材料没有在正面起印')
        for pos in blanks:
            if b[pos-1].get_contents():
                raise ValueError('补白面含有内容')
        for logical, physical in mapping.items():
            left, right = a[logical-1], b[physical-1]
            h = left.rect.height
            footer = left.get_text(clip=pdf.Rect(0,h-44,left.rect.width,h)).strip()
            if footer != str(logical) or right.get_label()!=footer or left.rect!=right.rect:
                raise ValueError(f'证据页码核验失败 {logical}')
            opts = dict(matrix=pdf.Matrix(.5,.5), colorspace=pdf.csGRAY)
            if left.get_pixmap(**opts).digest != right.get_pixmap(**opts).digest:
                raise ValueError(f'两版内容不一致 {logical}')


def build(plan_path, index_path, output, layout=None):
    if output.exists():
        raise FileExistsError('请用新的输出目录，避免覆盖旧版')
    plan, index = read(plan_path), read(index_path)
    for group in plan['groups']:
        for item in group['items']:
            item.pop('pages', None)
    prepare(plan)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        folder = Path(tmp)/'02_举证材料'
        with pdf.open() as doc:
            toc, starts = compose(doc, plan, index_path.resolve().parent, index, layout)
            write_lists(plan, folder, quiet=True)
            suffix = '_草稿' if prepare(plan)[0] else ''
            electronic = folder/f'证据册_电子版{suffix}.pdf'
            printed = folder/f'证据册_双面打印版{suffix}.pdf'
            doc.save(electronic, garbage=3, deflate=True)
            mapping, blanks, shifted = duplex(doc, toc, starts)
            doc.save(printed, garbage=3, deflate=True)
        verify(electronic, printed, starts, toc, mapping, blanks, shifted)
        folder.rename(output)
        print(f'{output}：{len(starts)} 份材料，电子版 {len(mapping)} 页，双面版 {len(mapping)+len(blanks)} 面，补白位置 {blanks}')


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    for arg in ('plan','index','output'):
        cli.add_argument(arg, type=Path)
    cli.add_argument('--layout', type=Path, help='仅按明确要求使用已核对的图片排版副本目录')
    args = cli.parse_args()
    build(args.plan, args.index, args.output, args.layout)
