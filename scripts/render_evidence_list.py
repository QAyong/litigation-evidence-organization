"""从同一份清单生成法官、书记员两版 UTF-8 Markdown 文件。"""
import argparse
from html import escape
import json
import re
from pathlib import Path


def clean(value):
    if value is None:
        return ''
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        raise ValueError('字段须为单行文本或编号')
    value = str(value).strip()
    if any(x in value for x in '\t\r\n\u2028\u2029'):
        raise ValueError('请将字段整理为单行正文')
    return value


def format_pages(value):
    if value in ('', '待核'):
        return ''
    spans = []
    for part in re.split(r'[、,，]', value):
        match = re.fullmatch(r'第?\s*(\d+)\s*页?(?:\s*[-至到—–~～－]\s*第?\s*(\d+)\s*页?)?', part.strip())
        if not match:
            raise ValueError(f'页码请用 4、1-3 等数字格式：{value}')
        start = int(match[1])
        end = int(match[2] or match[1])
        if start < 1 or end < start:
            raise ValueError(f'请核对页码范围：{value}')
        spans.append(str(start) if start == end else f'{start}-{end}')
    return '、'.join(spans)


def prepare(data):
    meta = [clean(data.get(k)) for k in ('case_no', 'cause', 'party', 'date')]
    draft = data.get('draft') is not False or not all(meta)
    groups, seen = [], set()
    for group in data['groups']:
        rows = []
        common = clean(group.get('common'))
        for item in group['items']:
            no, name, source, form, purpose, pages = [clean(item.get(k)) for k in
                ('number', 'name', 'source', 'form', 'purpose', 'pages')]
            if not no or no in seen or no.startswith('证据') or not name:
                raise ValueError(f'请检查缺失、重复或带前缀的编号及名称 {no} {name}')
            seen.add(no)
            pages = format_pages(pages)
            draft |= not all((source, form, purpose or common, pages))
            details = [clean(item.get(key)) for key in ('copies', 'formed', 'page_count')]
            details.append(form or '待核')
            rows.append([no, name, source or '待核', '，'.join(filter(None, details)),
                         purpose or ('见本组共同证明事项' if common else '待核'), pages or '待核'])
        if not rows:
            raise ValueError('证据组不能为空')
        shared = '、'.join('证据'+r[0] for r in rows) + ('共同证明' if len(rows)>1 else '证明')
        groups.append((clean(group.get('title')), rows, shared+'：'+common if common else ''))
    if not groups:
        raise ValueError('清单为空')
    return draft, [x or '待核' for x in meta], groups, clean(data.get('role'))


def group_number(n):
    digits = '零一二三四五六七八九'
    if n >= 100:
        return str(n)
    tens, ones = divmod(n, 10)
    prefix = (digits[tens] if tens > 1 else '') + ('十' if tens else '')
    return prefix + (digits[ones] if ones else '')


def render(data, plain):
    draft, (case, cause, party, date), groups, role = data
    title = role + '证据清单' + ('（草稿）' if draft else '')
    blocks = [title if plain else '# ' + title, '案号：' + case + '　案由：' + cause]
    table = ['<table border="1">', '<thead><tr><th>序号</th><th>证据名称</th><th>证据来源</th><th>证明目的</th><th>页码</th></tr></thead>', '<tbody>']
    for i, (heading, rows, shared) in enumerate(groups, 1):
        label = ''
        if heading or len(groups) > 1:
            label = '第' + group_number(i) + '组' + ('：'+heading if heading else '')
        if plain:
            if label:
                blocks.append(label)
            for no, name, source, details, purpose, pages in rows:
                lines = [f'证据{no}（{pages}）：{name}，{details}；',
                         '证据来源：' + source.rstrip('。；') + '；',
                         '证明对象：' + purpose.rstrip('。；') + '。']
                blocks.append('  \n'.join(lines))
            if shared:
                blocks.append(shared.rstrip('。')+'。')
        else:
            if label or shared:
                contents = [f'<strong>{escape(label)}</strong>'] if label else []
                if shared:
                    contents.append(escape(shared.rstrip('。')+'。'))
                table.append('<tr><td colspan="5">' + '<br>'.join(contents) + '</td></tr>')
            for no, name, source, details, purpose, pages in rows:
                cells = [escape(no), escape(name)+'<br>'+escape(details), escape(source),
                         escape(purpose), escape(pages)]
                table.append('<tr>' + ''.join('<td>'+v+'</td>' for v in cells) + '</tr>')
    if not plain:
        blocks.append('\n'.join(table + ['</tbody>', '</table>']))
    blocks.extend(['提交人：'+party, '提交日期：'+date])
    return '\n\n'.join(blocks)+'\n'


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('plan', type=Path)
    cli.add_argument('output', type=Path)
    args = cli.parse_args()
    write_lists(json.loads(args.plan.read_text(encoding='utf-8-sig')), args.output)


def write_lists(plan, output, quiet=False):
    data = prepare(plan)
    docs = [render(data, plain) for plain in (False, True)]
    guide = (Path(__file__).resolve().parents[1] / 'references' / 'word-print-guide.md').read_bytes()
    output.mkdir(parents=True, exist_ok=False)
    for doc, label in zip(docs, ['传统表格版', '书记员非表格版']):
        path = output / ('证据清单_'+label+('_草稿' if data[0] else '')+'.md')
        path.write_text(doc, encoding='utf-8')
        if not quiet:
            print(path)
    guide_path = output / '证据清单_Word排版与打印方法.md'
    guide_path.write_bytes(guide)
    if not quiet:
        print(guide_path)


if __name__ == '__main__':
    main()
