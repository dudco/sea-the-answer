"""Retired-document notices (FUNC-06).

Retired revisions are outside both search indexes and never become evidence.
This module only points at them: by the title or identifier written in the
question, or by bounded keyword overlap when current documents had no evidence.
Callers pass documents already filtered by the user's reading scope.
"""
from __future__ import annotations

import re

from .question_requests import document_matches, excluded_mention
from .rag_vocabulary import STOPWORDS

WARNING = 'RETIRED_DOCUMENT_MATCH'
MAX_MATCHES = 3
MIN_SHARED = 2
MIN_RATIO = 0.4
CHUNK_LIMIT = 2000

IDENTIFIER = re.compile(r'\bMEPC[\s.]*\d+(?:\s*\(\d+\)|/\d+(?:/Add\.\d+)?)?', re.I)
WORD = re.compile(r'[가-힣]{2,}|[A-Za-z][A-Za-z0-9]+|\d+(?:\.\d+)?')
PARTICLE = re.compile(r'(?:이야|에서는|에서|으로는|으로|로는|에는|에게|까지|부터|이란|이나|에|의|은|는|이|가|을|를|와|과|도|만|로|란|야)$')
KO_STOP = frozenset({
    '알려줘', '알려', '알려주세요', '주세요', '설명', '설명해', '설명해줘', '내용', '관련', '문서', '자료',
    '무엇', '무엇인가요', '뭐야', '뭔가요', '인가요', '어떻게', '어떤', '어디', '언제', '있어', '있나요',
    '해줘', '해주세요', '보여줘', '찾아줘', '정리', '요약', '질문', '대해', '대해서', '대한', '경우', '현재',
    '그리고', '또는', '해당', '까지', '부터', '기준으로', '지금',
})


def identifier(value):
    return re.sub(r'[\s.]', '', value).casefold()


def tokens(value):
    """Distinct question tokens: MEPC identifiers, 2+ letter words, numbers; common words removed."""
    value = str(value or '')
    found = {identifier(m[0]) for m in IDENTIFIER.finditer(value)}
    rest = IDENTIFIER.sub(' ', value)
    for word in WORD.findall(rest):
        word = word.casefold()
        if re.fullmatch(r'[가-힣]+', word):
            stem = PARTICLE.sub('', word)
            word = stem if len(stem) >= 2 else word
            if word in KO_STOP:
                continue
        elif word in STOPWORDS:
            continue
        found.add(word)
    return found


def shared(question_tokens, haystack):
    """Question tokens present in one chunk's title, heading and text."""
    text = ' '.join(str(haystack or '').casefold().split())
    ids = {identifier(m[0]) for m in IDENTIFIER.finditer(text)}
    hits = set()
    for token in question_tokens:
        if token.startswith('mepc') and token[4:5].isdigit():
            hit = token in ids
        elif re.fullmatch(r'[가-힣]+', token):
            hit = token in text
        elif re.fullmatch(r'[\d.]+', token):
            hit = re.search(r'(?<![\d.])' + re.escape(token) + r'(?![\d])', text) is not None
        else:
            hit = re.search(r'(?<![a-z0-9])' + re.escape(token) + r'(?![a-z0-9])', text) is not None
        if hit:
            hits.add(token)
    return hits


def score(question_tokens, haystack):
    """Number of distinct shared tokens, or 0 below the threshold."""
    if not question_tokens:
        return 0
    count = len(shared(question_tokens, haystack))
    return count if count >= MIN_SHARED and count / len(question_tokens) >= MIN_RATIO else 0


def entry(document, reason, meta=None):
    meta = meta if meta is not None else document.get('meta') or {}
    item = {'document_id': document['id'], 'title': document.get('title', ''),
            'version': document.get('version') or ''}
    if meta.get('issuedAt'):
        item['issuedAt'] = meta['issuedAt']
    item['reason'] = reason
    return item


def retired_only(documents):
    return [d for d in documents if d.get('currentRevision')
            and (d.get('meta') or {}).get('status') == 'retired']


def mentioned(question, documents):
    """Readable retired documents named in the question and not covered by a current match."""
    retired = retired_only(documents)
    if not retired:
        return []
    current = [d for d in documents if d.get('active', True)]
    taken = [(a, b) for a, b, _ in document_matches(question, current)]
    spans = [(a, b, doc_id) for a, b, doc_id in document_matches(question, [{**d, 'active': True} for d in retired])]
    # Resolution numbers written differently ("MEPC 338 (76)") still name the document,
    # unless a current document carries the same number.
    current_ids = {identifier(m[0]) for d in current for m in IDENTIFIER.finditer(d.get('title', ''))}
    for match in IDENTIFIER.finditer(question):
        code = identifier(match[0])
        if code in current_ids:
            continue
        spans += [(match.start(), match.end(), d['id']) for d in retired
                  if code in {identifier(m[0]) for m in IDENTIFIER.finditer(d.get('title', ''))}]
    ids = []
    for a, b, doc_id in sorted(spans):
        if excluded_mention(question, a, b) or any(a < e and c < b for c, e in taken):
            continue
        ids.append(doc_id)
    by_id = {d['id']: d for d in retired}
    return [entry(by_id[i], 'mentioned') for i in dict.fromkeys(ids)]


def keyword_matches(question, rows, exclude=()):
    """Up to three retired documents whose best chunk shares enough question tokens."""
    wanted = tokens(question)
    best = {}
    for row in rows:
        doc_id = row['document_id']
        if doc_id in exclude:
            continue
        value = score(wanted, ' '.join(str(row.get(k) or '') for k in ('title', 'heading', 'text')))
        if value and value > best.get(doc_id, (0, None))[0]:
            best[doc_id] = (value, row)
    ranked = sorted(best.values(), key=lambda item: (-item[0], item[1].get('title', ''), item[1]['document_id']))
    return [entry({'id': row['document_id'], 'title': row.get('title', ''), 'version': row.get('version')},
                  'keyword', row.get('meta') or {}) for _, row in ranked[:MAX_MATCHES]]


def label(item, en):
    parts = ', '.join(p for p in (item.get('version'), item.get('issuedAt')) if p)
    title = f"'{item['title']}'" if en else f"「{item['title']}」"
    return title + (f' ({parts})' if en and parts else f'({parts})' if parts else '')


def sentence(items, reason, en, answered):
    names = ', '.join(label(item, en) for item in items)
    if reason == 'mentioned':
        if en:
            return (f'The document named in the question, {names}, is retired and was not used as evidence.'
                    + (' The answer is based on documents currently in use.' if answered else ''))
        return (f'질문에서 지정한 문서 {names}는 폐기 상태라 근거로 사용하지 않았습니다.'
                + (' 현재 사용 중인 문서를 기준으로 답했습니다.' if answered else ''))
    if en:
        return (f'The retired document {names} contains related content. Retired documents are not used as '
                'answer evidence; confirm the current requirement with the person in charge.')
    return (f'폐기된 문서 {names}에 관련 내용이 있습니다. 폐기 문서는 답변 근거로 쓰지 않으니, '
            '현재 기준은 담당자에게 확인해 주세요.')


def annotate(answer, matches):
    """Add notices once per document; existing evidence and statements are left untouched."""
    present = {m['document_id'] for m in answer.get('retiredMatches') or []}
    added = []
    for item in matches:
        if item['document_id'] not in present:
            present.add(item['document_id'])
            added.append(item)
    if not added:
        return answer
    answer['retiredMatches'] = [*(answer.get('retiredMatches') or []), *added]
    answer['warnings'] = [*answer.get('warnings', []), *([] if WARNING in answer.get('warnings', []) else [WARNING])]
    en = answer.get('language') == 'en'
    answered = bool(answer.get('statements'))
    notes = [sentence([m for m in added if m['reason'] == reason], reason, en, answered)
             for reason in ('mentioned', 'keyword') if any(m['reason'] == reason for m in added)]
    answer['notice'] = ' '.join(part for part in (answer.get('notice') or '', *notes) if part)
    return answer


def current_mentions(mentions, documents):
    """Split model document mentions into current ones and retired matches."""
    kept, retired = [], []
    for mention in mentions:
        found = mentioned(mention, documents)
        if found:
            retired.extend(found)
        else:
            kept.append(mention)
    return kept, retired
