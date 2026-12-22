"""可选图片排版。按材料编号另存打印副本，不改原图和总索引。"""
import argparse
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf as pdf
from PIL import Image, ImageOps
from build_bundle import material_files, read, sha


def spans(im, manual):
    w, h = im.size
    limit = max(1, round(w * 760 / 523))
    if manual is not None:
        if (not isinstance(manual, list) or any(type(y) is not int or not 0 < y < h for y in manual)
                or sorted(set(manual)) != manual):
            raise ValueError('cuts 必须是图内严格递增的整数纵坐标')
        edges = [0, *manual, h]
        return list(zip(edges, edges[1:]))
    if h <= limit * 1.12:
        return [(0, h)]
    gray = im.convert('L').resize((min(w, 480), h), Image.Resampling.BOX)
    result, start = [], 0
    while h-start > limit * 1.12:
        count = (h-start+limit-1)//limit
        target = start + (h-start)//count
        low = max(start+1, target-limit//4)
        high = min(h-1, start+limit, target+limit//4)
        gaps, first = [], low
        for y in range(low, high+1):
            dark, light = gray.crop((0, y, gray.width, y+1)).getextrema()
            if y < high and light-dark <= 8:
                continue
            if y-first >= max(6, w//75):
                mid = (first+y)//2
                gaps.append((min(y-first, w*.16)-.18*abs(mid-target), mid))
            first = y+1
        if not gaps:
            return []
        stop = max(gaps)[1]
        result.append((start, stop))
        start = stop
    return result + [(start, h)]


def load_image(path):
    with Image.open(path) as src:
        if getattr(src, 'n_frames', 1) != 1:
            raise ValueError('多帧文件请沿用原编册方式')
        im = ImageOps.exif_transpose(src).convert('RGBA')
        flat = Image.new('RGB', im.size, 'white')
        flat.paste(im, mask=im.getchannel('A'))
    return flat


def draw(doc, images):
    pair = len(images)==2
    wide = not pair and images[0][0].width > images[0][0].height
    w, h = (842,595) if wide else (595,842)
    page = doc.new_page(width=w,height=h)
    for i,(im, record) in enumerate(images):
        box = pdf.Rect(36,32,w-36,h-50)
        if pair:
            box.x0, box.x1 = ((36,291),(304,559))[i]
        page.insert_image(box, pixmap=pdf.Pixmap(pdf.csRGB,*im.size,im.tobytes(),False))
        record.update(page=len(doc), position=('左','右')[i] if pair else '整页')


def render(entries, root, settings, dest):
    paths = list(material_files(root, entries))
    options = settings.get('files', {})
    if set(options)-{e['evidence_id'] for e in entries}:
        raise ValueError('图片设置含不属于本材料的文件编号')
    audit, pending, warnings = [], [], []
    with pdf.open() as doc:
        for entry, path in zip(sorted(entries,key=lambda e:e.get('page') or 1), paths):
            fid = entry['evidence_id']
            opt = options.get(fid,{})
            if set(opt) - {'single', 'cuts'}:
                raise ValueError(f'{fid} 仅支持 single 和 cuts 文件选项')
            im = load_image(path)
            w,h = im.size
            regions = [(0,h)]
            if settings.get('split') is True or 'cuts' in opt:
                regions = spans(im,opt.get('cuts'))
                if not regions:
                    warnings.append(f'{fid} 无可靠留白，保留整图，请指定 cuts 后复核')
                    regions = [(0,h)]
            pair = (settings.get('pair') is True and 1.45 <= h/w <= 2.9
                    and len(regions)==1 and not opt.get('single'))
            if pending and not pair:
                draw(doc,pending)
                pending = []
            for y0,y1 in regions:
                record = dict(id=fid, sha256=entry['source_sha256'],
                              size=[w,h], y=[y0,y1])
                audit.append(record)
                pending.append((im if (y0,y1)==(0,h) else im.crop((0,y0,w,y1)),record))
                if not pair or len(pending)==2:
                    draw(doc,pending)
                    pending = []
        if pending:
            draw(doc,pending)
        doc.save(dest,deflate=True,garbage=3)
    return dict(sha256=sha(dest), records=audit, warnings=warnings)


def run(index, plan, output):
    if output.exists() or not isinstance(plan,dict) or not plan:
        raise ValueError('请指定非空排版方案和新输出目录')
    items = read(index)['items']
    output.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        folder = Path(tmp)/'副本'
        folder.mkdir()
        report = {}
        for mid, settings in plan.items():
            entries = [e for e in items if e.get('material_number')==mid]
            if not re.fullmatch('[0-9]+',mid) or not entries:
                raise ValueError(f'请核对材料编号 {mid}')
            report[mid] = render(entries,index.resolve().parent,settings,folder/f'{mid}.pdf')
            print(mid, '；'.join(report[mid]['warnings']) or '已排版，请核对阅读顺序及分页')
        (folder/'排版索引.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
        folder.rename(output)


if __name__=='__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ('index','plan','output'):
        cli.add_argument(key,type=Path)
    args=cli.parse_args()
    run(args.index,read(args.plan),args.output)
