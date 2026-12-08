import React from 'react';
import {UiControl, UiText} from './ui-language';

// Retired documents are named for reference only; they are never answer evidence (FUNC-06).
export default function RetiredMatches({items, en}) {
  if (!Array.isArray(items) || !items.length) return null;
  return <UiControl as="section" className="notice warning mt" data-testid="retired-matches" aria-label="폐기 문서 안내">
    <div>
      <strong><UiText>{en ? 'Retired documents' : '폐기 문서 안내'}</UiText></strong>
      <ul>{items.map(item => <li key={item.document_id} data-retired-document={item.document_id}>
        <span className="badge warn"><UiText>{en ? 'Retired' : '폐기'}</UiText></span>{' '}
        <strong>{item.title}</strong>
        {item.version && <>{' · '}<UiText>{en ? 'Version' : '버전'}</UiText>{' '}{item.version}</>}
        {item.issuedAt && <>{' · '}<UiText>{en ? 'Issued' : '발행일'}</UiText>{' '}{item.issuedAt}</>}
        {' · '}<small><UiText>{item.reason === 'mentioned'
          ? (en ? 'Named in the question' : '질문에서 지정한 문서')
          : (en ? 'Contains related content' : '관련 내용 있음')}</UiText></small>
      </li>)}</ul>
      <p className="small"><UiText>{en
        ? 'Retired documents are not used as answer evidence. Confirm the current requirement with the person in charge.'
        : '폐기 문서는 답변 근거로 쓰지 않습니다. 현재 기준은 담당자에게 확인해 주세요.'}</UiText></p>
    </div>
  </UiControl>;
}
