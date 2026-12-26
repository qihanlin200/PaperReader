"""A compact, navigable evidence hierarchy for staged paper analysis."""
import re


INDEX_HEADING = re.compile(r'(?m)^#{1,3}\s*证据索引(?:（供汇总）)?\s*$')
TOPIC_LINE = re.compile(r'(?m)^\s*(?:[-*]\s*)?主题[：:]\s*(.+?)\s*$')
EVIDENCE_LINE = re.compile(r'^\s*[-*]\s*(.+?)\s*$')
PAGE_NUMBER = re.compile(r'(?:第\s*(\d+)\s*页|\bp\.?\s*(\d+)\b)', re.I)
GROUP_SIZE = 4


def split_segment_index(text):
    """Keep the model's internal index out of the readable segment report."""
    match = INDEX_HEADING.search(text)
    if match is None:
        return text.strip(), ''
    detail = text[:match.start()].strip()
    index = text[match.end():].strip()
    return (detail, index) if detail and index else (text.strip(), '')


def evidence_tree(segments):
    """Paper > adjacent topic groups > page-bounded segment references."""
    leaves = []
    for number, item in enumerate(segments, 1):
        detail, index = split_segment_index(item['text'])
        topic = TOPIC_LINE.search(index)
        entries = []
        for line in index.splitlines():
            match = EVIDENCE_LINE.match(line)
            if match is None:
                continue
            value = match.group(1)
            entries.append({
                'id': f'S{number}-E{len(entries) + 1}',
                'text': value,
                'pages': sorted({int(page) for found in PAGE_NUMBER.findall(value)
                                 for page in found if page}),
            })
        leaves.append({
            'id': f'S{number}',
            'title': item['title'],
            'pages': item['pages'],
            'topic': topic.group(1).strip() if topic else item['pages'],
            'index': index,
            'entries': entries,
            'detail_ref': f'S{number}',
            # Old checkpoints have no index; the full report is retained here
            # for final synthesis instead of being silently truncated.
            'fallback_detail': detail if not index else '',
        })
    groups = []
    for start in range(0, len(leaves), GROUP_SIZE):
        children = leaves[start:start + GROUP_SIZE]
        groups.append({
            'id': f'G{len(groups) + 1}',
            'pages': f"{children[0]['pages']}—{children[-1]['pages']}",
            'topics': list(dict.fromkeys(child['topic'] for child in children)),
            'segments': children,
        })
    return {
        'version': 1,
        'paper': {'id': 'P', 'groups': [group['id'] for group in groups],
                  'topics': list(dict.fromkeys(item['topic'] for item in leaves))},
        'groups': groups,
        'segment_count': len(leaves),
    }


def render_evidence_tree(tree):
    """Render all index levels with stable references for the final request."""
    overview = ['# 全文证据索引', '每条证据的 S 编号对应下方的分段报告；仅依据记录中的原文页码。']
    for group in tree['groups']:
        overview.append(f"- {group['id']} · {group['pages']} · {' / '.join(group['topics'])}")
    for group in tree['groups']:
        overview.append(f"\n## {group['id']} · {group['pages']}")
        for item in group['segments']:
            overview.append(f"\n### {item['id']} · {item['title']} · {item['pages']}")
            overview.append(item['index'] or item['fallback_detail'])
    return '\n'.join(overview)


def stored_evidence_tree(tree):
    """Persist references and compact indexes without duplicating full reports."""
    return {
        'version': tree['version'],
        'paper': tree['paper'],
        'segment_count': tree['segment_count'],
        'groups': [
            {**group, 'segments': [
                {key: value for key, value in segment.items() if key != 'fallback_detail'}
                for segment in group['segments']
            ]}
            for group in tree['groups']
        ],
        **({'legacy_groups': tree['legacy_groups']} if 'legacy_groups' in tree else {}),
    }


def visible_segment(text):
    return split_segment_index(text)[0]
